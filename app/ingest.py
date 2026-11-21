"""Job accumulation layer.

The live scrapers produce a pool per request; this module makes the pool
*grow*: every job the engine ever fetches is upserted into SQLite, and search
results merge stored jobs back in. A daemon thread re-ingests all sources
every INGEST_INTERVAL seconds (default 15 min).
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

try:
    from app import db as _db
except Exception:  # pragma: no cover
    _db = None

try:
    from app.scrapers.fetch_algorithm import get_engine
except Exception:  # pragma: no cover
    get_engine = None

try:
    from app.ranking import query_matches
except Exception:  # pragma: no cover
    query_matches = None

try:
    from app.algorithms.dedup import deduplicate_jobs
    from app.algorithms.fraud import detect_fraud
    from app.algorithms.job_validity import check_job_validity
    _ALGORITHMS_AVAILABLE = True
except Exception:  # pragma: no cover
    _ALGORITHMS_AVAILABLE = False

logger = logging.getLogger(__name__)

INGEST_INTERVAL = int(os.environ.get("INGEST_INTERVAL", "300"))
MAX_STORED_JOBS = int(os.environ.get("MAX_STORED_JOBS", "150000"))
FRAUD_RISK_THRESHOLD = float(os.environ.get("FRAUD_RISK_THRESHOLD", "0.6"))
VALIDITY_THRESHOLD = float(os.environ.get("VALIDITY_THRESHOLD", "40.0"))

# Seed keywords for multi-query deep sweeps to maximize yield from query-capped job boards
SEED_KEYWORDS = [
    "software engineer", "frontend", "backend", "fullstack",
    "devops cloud", "data science ai", "product manager", "designer ux",
    "sales marketing", "security analyst"
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingested_jobs (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    company     TEXT DEFAULT '',
    location    TEXT DEFAULT '',
    description TEXT DEFAULT '',
    skills      TEXT DEFAULT '',
    url         TEXT DEFAULT '',
    source      TEXT DEFAULT '',
    category    TEXT DEFAULT '',
    job_type    TEXT DEFAULT '',
    work_mode   TEXT DEFAULT '',
    salary      TEXT DEFAULT '',
    posted_date TEXT DEFAULT '',
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    times_seen  INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_ingested_source ON ingested_jobs(source);
CREATE INDEX IF NOT EXISTS idx_ingested_seen   ON ingested_jobs(last_seen);
"""

_FIELDS = ("id", "title", "company", "location", "description", "skills",
           "url", "source", "category", "job_type", "work_mode", "salary",
           "posted_date")

_init_lock = threading.Lock()
_write_lock = threading.Lock()
_last_schema_path = None


def _db_path() -> str:
    if _db is not None and getattr(_db, "DB_PATH", None):
        return _db.DB_PATH
    return "hireco.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    global _last_schema_path
    current_path = _db_path()
    if _last_schema_path == current_path:
        return
    with _init_lock:
        if _last_schema_path != current_path:
            conn.executescript(_SCHEMA)
            _last_schema_path = current_path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Write path
# ---------------------------------------------------------------------------

def upsert_jobs(jobs: Iterable[Dict[str, Any]]) -> int:
    """Insert/refresh jobs; returns number of NEW jobs added."""
    now = _now_iso()
    added = 0
    conn = _connect()
    try:
        _ensure_schema(conn)
        with _write_lock, conn:
            for job in jobs:
                if not job.get("id") or not job.get("title"):
                    continue
                cur = conn.execute(
                    "SELECT 1 FROM ingested_jobs WHERE id = ?", (job["id"],))
                if cur.fetchone():
                    conn.execute(
                        "UPDATE ingested_jobs SET last_seen = ?, times_seen = times_seen + 1 "
                        "WHERE id = ?", (now, job["id"]))
                    continue
                conn.execute(
                    "INSERT INTO ingested_jobs ({fields}, first_seen, last_seen) "
                    "VALUES ({ph}, ?, ?)".format(
                        fields=", ".join(_FIELDS), ph=", ".join("?" * len(_FIELDS))),
                    tuple(str(job.get(f, "") or "") for f in _FIELDS) + (now, now))
                added += 1
    except Exception:
        logger.exception("upsert failed")
        added = 0
    finally:
        conn.close()
    return added


def _enforce_job_retention(max_jobs: int) -> int:
    """Delete oldest jobs beyond the cap to bound DB growth.

    Returns the number of jobs pruned.
    """
    conn = _connect()
    try:
        _ensure_schema(conn)
        current = conn.execute(
            "SELECT COUNT(*) FROM ingested_jobs"
        ).fetchone()[0]
        excess = current - max_jobs
        if excess > 0:
            conn.execute(
                """
                DELETE FROM ingested_jobs
                WHERE id IN (
                    SELECT id FROM ingested_jobs
                    ORDER BY last_seen ASC
                    LIMIT ?
                )
                """, (excess,)
            )
            conn.commit()
            logger.info("Retention: pruned %d oldest jobs (cap %d)", excess, max_jobs)
        return excess
    except Exception:
        logger.exception("job retention pruning failed")
        return 0
    finally:
        conn.close()


def ingest_once(deep_scan: bool = False, query: str = "") -> Dict[str, Any]:
    """Fetch a fresh pool from all sources and store it. Returns a report."""
    started = time.time()
    if get_engine is None:
        return {"ok": False, "error": "engine unavailable"}

    all_jobs: List[Dict[str, Any]] = []
    queries = [query] if query else ([""] + (SEED_KEYWORDS[:5] if deep_scan else []))
    sources_summary = {}
    sources_failed = []
    total_fetched = 0

    for q in queries:
        try:
            result = get_engine().fetch(
                query=q,
                limit=1000000,
                per_page=1000000,
                use_cache=False,
                auto_categorize=True,
                return_all=True
            )
            all_jobs.extend(result.jobs)
            total_fetched += result.total
            for s, cnt in result.sources.items():
                sources_summary[s] = sources_summary.get(s, 0) + cnt
            sources_failed.extend(result.sources_failed)
        except Exception as exc:
            logger.warning("Ingest query %r failed: %s", q, exc)

    jobs_list = all_jobs
    
    # Step 1: Near-duplicate removal (MinHash LSH)
    dedup_removed = 0
    if _ALGORITHMS_AVAILABLE and jobs_list:
        unique_jobs, dedup_removed = deduplicate_jobs(jobs_list, threshold=0.85)
        jobs_list = unique_jobs
        logger.info("Ingest dedup: removed %d near-duplicates", dedup_removed)
    
    # Step 2: Fraud detection (flag suspicious jobs, store score)
    fraud_flagged = 0
    if _ALGORITHMS_AVAILABLE and jobs_list:
        for job in jobs_list:
            score, reasons = detect_fraud(job, risk_threshold=FRAUD_RISK_THRESHOLD)
            job["_fraud_risk_score"] = round(score, 4)
            job["_fraud_reasons"] = reasons
            job["_fraud_suspicious"] = score >= FRAUD_RISK_THRESHOLD
            if score >= FRAUD_RISK_THRESHOLD:
                fraud_flagged += 1
        logger.info("Ingest fraud: flagged %d suspicious jobs", fraud_flagged)
    
    # Step 3: Validity / eligibility check (expired, closed, missing fields, etc.)
    validity_flagged = 0
    if _ALGORITHMS_AVAILABLE and jobs_list:
        for job in jobs_list:
            v_result = check_job_validity(
                job,
                min_applicable_score=VALIDITY_THRESHOLD,
            )
            job["_validity_is_applicable"] = v_result.is_applicable
            job["_validity_score"] = v_result.eligibility_score
            job["_validity_blocking_issues"] = v_result.blocking_issues
            job["_validity_warnings"] = v_result.warnings
            job["_validity_reasons"] = v_result.reasons
            if not v_result.is_applicable:
                validity_flagged += 1
        logger.info("Ingest validity: flagged %d non-applicable jobs", validity_flagged)
    
    added = upsert_jobs(jobs_list)
    pruned = _enforce_job_retention(MAX_STORED_JOBS)
    report = {
        "ok": True,
        "fetched": result.total,
        "dedup_removed": dedup_removed,
        "fraud_flagged": fraud_flagged,
        "validity_flagged": validity_flagged,
        "new_stored": added,
        "pruned": pruned,
        "stored_total": stored_count(),
        "sources": result.sources,
        "sources_failed": result.sources_failed,
        "seconds": round(time.time() - started, 1),
        "at": _now_iso(),
    }
    logger.info("ingest: +%d new (pool %d, stored %d)", added, result.total,
                report["stored_total"])
    return report


# ---------------------------------------------------------------------------
# Read path
# ---------------------------------------------------------------------------

def stored_count() -> int:
    conn = _connect()
    try:
        _ensure_schema(conn)
        return conn.execute("SELECT COUNT(*) FROM ingested_jobs").fetchone()[0]
    except Exception:
        return 0
    finally:
        conn.close()


def get_stored_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Fetch one stored (ingested) job by its id, regardless of recency caps.

    search_stored() returns only the most recently seen rows, so a valid but
    older job can fall outside search results; this looks it up directly.
    """
    if not job_id:
        return None
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            "SELECT * FROM ingested_jobs WHERE id = ?", (str(job_id),)
        ).fetchone()
        return dict(row) if row else None
    except Exception:
        logger.exception("stored job fetch failed")
        return None
    finally:
        conn.close()


def find_stored_job(title: str = "", company: str = "", url: str = "") -> Optional[Dict[str, Any]]:
    """Best-effort lookup of a stored job by url, then title+company, then title.

    Used to recover jobs whose runtime uid (randomly regenerated per list call)
    is no longer resolvable. Exact, case-insensitive matches only.
    """
    conn = _connect()
    try:
        _ensure_schema(conn)
        if url and url != "#":
            row = conn.execute(
                "SELECT * FROM ingested_jobs WHERE url = ? ORDER BY last_seen DESC LIMIT 1",
                (url,)).fetchone()
            if row:
                return dict(row)
        title_l = (title or "").strip().lower()
        company_l = (company or "").strip().lower()
        if title_l:
            if company_l:
                row = conn.execute(
                    "SELECT * FROM ingested_jobs WHERE LOWER(title) = ? AND LOWER(company) = ? "
                    "ORDER BY last_seen DESC LIMIT 1", (title_l, company_l)).fetchone()
                if row:
                    return dict(row)
            row = conn.execute(
                "SELECT * FROM ingested_jobs WHERE LOWER(title) = ? "
                "ORDER BY last_seen DESC LIMIT 1", (title_l,)).fetchone()
            if row:
                return dict(row)
    except Exception:
        logger.exception("stored job find failed")
        return None
    finally:
        conn.close()
    return None


def search_stored(query: str = "", location: str = "", job_type: str = "",
                  work_mode: str = "", category: str = "", source: str = "",
                  limit: int = 1000000) -> List[Dict[str, Any]]:
    """Stored jobs matching the token-OR query and the structured filters."""
    conn = _connect()
    try:
        _ensure_schema(conn)
        where: List[str] = []
        params: List[Any] = []
        if query.strip():
            # OR across tokens (same semantics as the live filter), each token
            # matched against the searchable text.
            tokens = [t for t in query.lower().split() if t]
            token_clauses = []
            for tok in tokens[:8]:
                like = f"%{tok}%"
                token_clauses.append(
                    "(LOWER(title) LIKE ? OR LOWER(company) LIKE ? OR "
                    "LOWER(description) LIKE ? OR LOWER(skills) LIKE ? OR "
                    "LOWER(location) LIKE ?)")
                params.extend([like] * 5)
            if token_clauses:
                where.append("(" + " OR ".join(token_clauses) + ")")
        if location:
            where.append("LOWER(location) LIKE ?")
            params.append(f"%{location.lower()}%")
        for col, val in (("job_type", job_type), ("work_mode", work_mode),
                         ("category", category), ("source", source)):
            if val:
                where.append(f"LOWER({col}) = ?")
                params.append(val.lower())
        sql = ("SELECT * FROM ingested_jobs"
               + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY last_seen DESC LIMIT ?")
        params.append(int(limit))
        return [dict(row) for row in conn.execute(sql, params)]
    except Exception:
        logger.exception("stored search failed")
        return []
    finally:
        conn.close()


def ingest_status() -> Dict[str, Any]:
    conn = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            "SELECT COUNT(*) AS n, MAX(last_seen) AS last FROM ingested_jobs"
        ).fetchone()
        by_source = dict(conn.execute(
            "SELECT source, COUNT(*) FROM ingested_jobs GROUP BY source"
        ).fetchall())
        return {"stored": row["n"], "last_ingest": row["last"],
                "interval_s": INGEST_INTERVAL, "by_source": by_source}
    except Exception as exc:
        return {"stored": 0, "error": str(exc)}
    finally:
        conn.close()


def export_to_static_json(output_path: str = "public/data/jobs.json") -> int:
    """Export all stored jobs to public/data/jobs.json for client-side search engine."""
    import json
    import os
    conn = _connect()
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT * FROM ingested_jobs ORDER BY last_seen DESC"
        ).fetchall()
        jobs = []
        for r in rows:
            d = dict(r)
            d["uid"] = d["id"]
            jobs.append(d)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"jobs": jobs, "total": len(jobs)}, f, ensure_ascii=False)
        logger.info("Exported %d jobs to %s", len(jobs), output_path)
        return len(jobs)
    except Exception:
        logger.exception("Failed to export static jobs")
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Background loop
# ---------------------------------------------------------------------------

_loop_started = False


def _loop() -> None:
    while True:
        try:
            ingest_once()
        except Exception:
            logger.exception("ingest cycle failed")
        time.sleep(max(60, INGEST_INTERVAL))


def start_ingest_loop() -> bool:
    """Start the daemon crawler once per process."""
    global _loop_started
    if _loop_started:
        return False
    thread = threading.Thread(target=_loop, name="hireco-ingest", daemon=True)
    thread.start()
    _loop_started = True
    logger.info("ingest loop started (interval %ss)", INGEST_INTERVAL)
    return True
