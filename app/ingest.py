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
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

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
JOB_TTL_DAYS = int(os.environ.get("JOB_TTL_DAYS", "21"))
FRAUD_RISK_THRESHOLD = float(os.environ.get("FRAUD_RISK_THRESHOLD", "0.6"))
VALIDITY_THRESHOLD = float(os.environ.get("VALIDITY_THRESHOLD", "40.0"))

# Full-dump / ATS sources only need to be fetched once per cycle with query=""
_FULL_DUMP_SOURCES = [
    "ats", "companies", "remoteok", "remotive", "arbeitnow", "himalayas",
    "jobicy", "weworkremotely", "hackernews", "pythonorg", "landingjobs",
    "workingnomads", "skipthedrive", "jobspresso", "rss",
]
# Query-driven / paginated search boards benefit from multi-keyword fan-out
_QUERY_DRIVEN_SOURCES = [
    "indeed", "linkedin", "naukri", "glassdoor", "cutshort",
    "internshala", "foundit", "freshersworld", "shine", "ncs", "eurojobs",
]

# Seed keywords for multi-query sweeps across query-capped job boards
SEED_KEYWORDS = [
    "software engineer", "frontend", "backend", "fullstack",
    "devops cloud", "data science ai", "product manager", "designer ux",
    "sales marketing", "security analyst",
    "python developer", "java developer", "react developer", "node.js",
    "machine learning", "data engineer", "qa automation", "mobile android ios",
    "finance analyst", "hr recruiter", "business analyst", "operations manager",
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
    expires_at  TEXT DEFAULT '',
    is_active   INTEGER DEFAULT 1,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    times_seen  INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_ingested_source ON ingested_jobs(source);
CREATE INDEX IF NOT EXISTS idx_ingested_seen   ON ingested_jobs(last_seen);
CREATE INDEX IF NOT EXISTS idx_ingested_active ON ingested_jobs(is_active);
"""

_FIELDS = ("id", "title", "company", "location", "description", "skills",
           "url", "source", "category", "job_type", "work_mode", "salary",
           "posted_date", "expires_at")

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
            # Create base table first, then migrate missing columns on existing DBs
            conn.execute("""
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
                    expires_at  TEXT DEFAULT '',
                    is_active   INTEGER DEFAULT 1,
                    first_seen  TEXT NOT NULL,
                    last_seen   TEXT NOT NULL,
                    times_seen  INTEGER DEFAULT 1
                )
            """)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(ingested_jobs)").fetchall()}
            if "expires_at" not in cols:
                conn.execute("ALTER TABLE ingested_jobs ADD COLUMN expires_at TEXT DEFAULT ''")
            if "is_active" not in cols:
                conn.execute("ALTER TABLE ingested_jobs ADD COLUMN is_active INTEGER DEFAULT 1")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ingested_source ON ingested_jobs(source)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ingested_seen   ON ingested_jobs(last_seen)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ingested_active ON ingested_jobs(is_active)")
            conn.commit()
            _last_schema_path = current_path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_url(url: str) -> str:
    """Normalize job URL for deduplication (strip trailing slash and UTM params)."""
    u = (url or "").strip()
    if not u:
        return ""
    try:
        from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
        parsed = urlparse(u)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return ""
        clean_qs = [
            (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in ("ref", "source", "fbclid", "gclid")
        ]
        path = parsed.path.rstrip("/") or "/"
        return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", urlencode(clean_qs), ""))
    except Exception:
        return u


def _is_valid_job_url(url: str) -> bool:
    """Return True if URL is a credible, non-placeholder http(s) job link."""
    norm = _normalize_url(url)
    if not norm:
        return False
    lower = norm.lower()
    bad_hosts = ("example.com", "yourcompany.com", "localhost", "127.0.0.1", "bit.ly", "tinyurl.com")
    from urllib.parse import urlparse
    host = urlparse(lower).netloc
    if any(host == b or host.endswith("." + b) for b in bad_hosts):
        return False
    return True


def filter_genuine_jobs(jobs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Filter out demo, placeholder, fraudulent, and invalid/expired postings.

    Returns (genuine_jobs, stats_dict).
    """
    genuine: List[Dict[str, Any]] = []
    stats = {"rejected_demo": 0, "rejected_url": 0, "rejected_fraud": 0, "rejected_validity": 0}
    for job in jobs:
        if not job.get("title"):
            continue
        if str(job.get("source", "")).strip().lower() == "demo":
            stats["rejected_demo"] += 1
            continue
        if not _is_valid_job_url(job.get("url", "")):
            stats["rejected_url"] += 1
            continue

        fraud_score = 0.0
        if _ALGORITHMS_AVAILABLE:
            fraud_score, reasons = detect_fraud(job, risk_threshold=FRAUD_RISK_THRESHOLD)
            job["_fraud_risk_score"] = round(fraud_score, 4)
            job["_fraud_reasons"] = reasons
            job["_fraud_suspicious"] = fraud_score >= FRAUD_RISK_THRESHOLD
            if fraud_score >= FRAUD_RISK_THRESHOLD:
                stats["rejected_fraud"] += 1
                continue

            v_result = check_job_validity(job, min_applicable_score=VALIDITY_THRESHOLD)
            job["_validity_is_applicable"] = v_result.is_applicable
            job["_validity_score"] = v_result.eligibility_score
            job["_validity_blocking_issues"] = v_result.blocking_issues
            job["_validity_warnings"] = v_result.warnings
            job["_validity_reasons"] = v_result.reasons
            if not v_result.is_applicable:
                stats["rejected_validity"] += 1
                continue
            job["_trust_score"] = round(max(0.0, min(100.0, v_result.eligibility_score * (1.0 - fraud_score * 0.5))), 1)
        else:
            job["_trust_score"] = 75.0

        genuine.append(job)
    return genuine, stats


# ---------------------------------------------------------------------------
# Write path
# ---------------------------------------------------------------------------

def upsert_jobs(jobs: Iterable[Dict[str, Any]]) -> int:
    """Insert/refresh jobs with URL deduplication; returns number of NEW jobs added."""
    now = _now_iso()
    added = 0
    conn = _connect()
    try:
        _ensure_schema(conn)
        with _write_lock, conn:
            for job in jobs:
                if not job.get("id") or not job.get("title"):
                    continue
                url = str(job.get("url", "") or "").strip()
                if not _is_valid_job_url(url):
                    continue
                cur = conn.execute(
                    "SELECT id, company, salary, skills, description, expires_at FROM ingested_jobs WHERE id = ?",
                    (job["id"],),
                ).fetchone()
                if cur is None and url:
                    cur = conn.execute(
                        "SELECT id, company, salary, skills, description, expires_at FROM ingested_jobs WHERE url = ? LIMIT 1",
                        (url,),
                    ).fetchone()
                if cur:
                    # Refresh last_seen, reactivate, and backfill any previously empty metadata fields
                    updates = ["last_seen = ?", "times_seen = times_seen + 1", "is_active = 1"]
                    params: List[Any] = [now]
                    for col in ("company", "salary", "skills", "description", "expires_at"):
                        new_val = str(job.get(col, "") or "").strip()
                        if new_val and not (cur[col] or "").strip():
                            updates.append(f"{col} = ?")
                            params.append(new_val)
                    params.append(cur["id"])
                    conn.execute(
                        f"UPDATE ingested_jobs SET {', '.join(updates)} WHERE id = ?",
                        params,
                    )
                    continue
                conn.execute(
                    "INSERT INTO ingested_jobs ({fields}, is_active, first_seen, last_seen) "
                    "VALUES ({ph}, 1, ?, ?)".format(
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


def expire_stale_jobs(ttl_days: int = JOB_TTL_DAYS) -> Dict[str, int]:
    """Deactivate jobs past expires_at or unseen for > ttl_days, and purge very old inactive rows."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")
    stale_cutoff = (now_dt - timedelta(days=max(1, int(ttl_days)))).isoformat(timespec="seconds")
    purge_cutoff = (now_dt - timedelta(days=max(2, int(ttl_days) * 2))).isoformat(timespec="seconds")
    expired_count = 0
    purged_count = 0
    conn = _connect()
    try:
        _ensure_schema(conn)
        with _write_lock, conn:
            cur_exp = conn.execute(
                """
                UPDATE ingested_jobs
                SET is_active = 0
                WHERE is_active = 1
                  AND (
                      (expires_at IS NOT NULL AND expires_at != '' AND expires_at < ?)
                      OR last_seen < ?
                  )
                """,
                (now_iso, stale_cutoff),
            )
            expired_count = cur_exp.rowcount or 0
            cur_purge = conn.execute(
                "DELETE FROM ingested_jobs WHERE is_active = 0 AND last_seen < ?",
                (purge_cutoff,),
            )
            purged_count = cur_purge.rowcount or 0
        if expired_count or purged_count:
            logger.info("Expiration sweep: deactivated %d stale/expired jobs, purged %d old rows",
                        expired_count, purged_count)
    except Exception:
        logger.exception("expire_stale_jobs failed")
    finally:
        conn.close()
    return {"expired": expired_count, "purged": purged_count}


def cleanup_ingested_jobs() -> Dict[str, int]:
    """Remove demo, invalid-URL, duplicate-URL, and stale/expired rows from ingested_jobs."""
    conn = _connect()
    removed_invalid = 0
    removed_dups = 0
    try:
        _ensure_schema(conn)
        with _write_lock, conn:
            cur_inv = conn.execute(
                "DELETE FROM ingested_jobs WHERE LOWER(source) = 'demo' "
                "OR url IS NULL OR url = '' OR url = '#' "
                "OR (LOWER(url) NOT LIKE 'http://%' AND LOWER(url) NOT LIKE 'https://%')"
            )
            removed_invalid = cur_inv.rowcount or 0
            # Keep the most recently seen (and richest) row per unique URL
            cur_dup = conn.execute(
                """
                DELETE FROM ingested_jobs
                WHERE rowid NOT IN (
                    SELECT MAX(rowid)
                    FROM ingested_jobs
                    GROUP BY url
                )
                """
            )
            removed_dups = cur_dup.rowcount or 0
        logger.info("Cleanup: removed %d invalid, %d duplicate URLs", removed_invalid, removed_dups)
    except Exception:
        logger.exception("cleanup_ingested_jobs failed")
    finally:
        conn.close()
    exp_stats = expire_stale_jobs()
    return {
        "removed_invalid": removed_invalid,
        "removed_duplicates": removed_dups,
        **exp_stats,
        "stored_total": stored_count(),
    }


def ingest_once(deep_scan: bool = False, query: str = "") -> Dict[str, Any]:
    """Fetch a fresh pool from all sources, filter for genuinity, and store it."""
    started = time.time()
    if get_engine is None:
        return {"ok": False, "error": "engine unavailable"}

    engine = get_engine()
    all_jobs: List[Dict[str, Any]] = []
    sources_summary: Dict[str, int] = {}
    sources_failed: List[str] = []
    total_fetched = 0

    def _run_fetch(q: str, srcs: Optional[List[str]] = None) -> None:
        nonlocal total_fetched
        try:
            result = engine.fetch(
                query=q,
                limit=1000000,
                per_page=1000000,
                sources=srcs,
                use_cache=False,
                auto_categorize=True,
                return_all=True,
            )
            all_jobs.extend(result.jobs)
            total_fetched += result.total
            for s, cnt in result.sources.items():
                sources_summary[s] = sources_summary.get(s, 0) + cnt
            for sf in result.sources_failed:
                if sf not in sources_failed:
                    sources_failed.append(sf)
        except Exception as exc:
            logger.warning("Ingest query %r (sources=%s) failed: %s", q, srcs, exc)

    if query:
        _run_fetch(query)
    else:
        # 1. Fetch full-dump / ATS boards once without redundant keyword loops
        _run_fetch("", _FULL_DUMP_SOURCES)
        # 2. Fan out seed keywords across query-driven search boards
        kw_list = [""] + (SEED_KEYWORDS if deep_scan else SEED_KEYWORDS[:6])
        for q in kw_list:
            _run_fetch(q, _QUERY_DRIVEN_SOURCES)

    jobs_list = all_jobs

    # Step 1: Near-duplicate removal (MinHash LSH)
    dedup_removed = 0
    if _ALGORITHMS_AVAILABLE and jobs_list:
        unique_jobs, dedup_removed = deduplicate_jobs(jobs_list, threshold=0.85)
        jobs_list = unique_jobs
        logger.info("Ingest dedup: removed %d near-duplicates", dedup_removed)

    # Step 2: Genuinity filtering (demo, placeholder URLs, fraud, validity/expiry)
    genuine_jobs, genuinity_stats = filter_genuine_jobs(jobs_list)
    fraud_flagged = genuinity_stats["rejected_fraud"]
    validity_flagged = genuinity_stats["rejected_validity"]
    logger.info(
        "Ingest genuinity: kept %d/%d (fraud=%d, invalid=%d, bad_url=%d, demo=%d)",
        len(genuine_jobs), len(jobs_list), fraud_flagged, validity_flagged,
        genuinity_stats["rejected_url"], genuinity_stats["rejected_demo"],
    )

    added = upsert_jobs(genuine_jobs)
    # Only run expiration sweep when live fetch actually succeeded (avoid wiping DB if offline)
    exp_stats = expire_stale_jobs() if len(genuine_jobs) > 0 else {"expired": 0, "purged": 0}
    pruned = _enforce_job_retention(MAX_STORED_JOBS)
    report = {
        "ok": True,
        "fetched": total_fetched,
        "dedup_removed": dedup_removed,
        "fraud_flagged": fraud_flagged,
        "validity_flagged": validity_flagged,
        "genuinity_rejected": genuinity_stats,
        "genuine_kept": len(genuine_jobs),
        "new_stored": added,
        "expired": exp_stats["expired"],
        "purged": exp_stats["purged"],
        "pruned": pruned,
        "stored_total": stored_count(),
        "sources": sources_summary,
        "sources_failed": sources_failed,
        "seconds": round(time.time() - started, 1),
        "at": _now_iso(),
    }
    logger.info("ingest: +%d new (pool %d, genuine %d, stored %d)", added, total_fetched,
                len(genuine_jobs), report["stored_total"])
    return report


# ---------------------------------------------------------------------------
# Read path
# ---------------------------------------------------------------------------

def stored_count() -> int:
    conn = _connect()
    try:
        _ensure_schema(conn)
        return conn.execute("SELECT COUNT(*) FROM ingested_jobs WHERE is_active = 1").fetchone()[0]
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
        where: List[str] = ["is_active = 1"]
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
            "SELECT COUNT(*) AS n, MAX(last_seen) AS last FROM ingested_jobs WHERE is_active = 1"
        ).fetchone()
        by_source = dict(conn.execute(
            "SELECT source, COUNT(*) FROM ingested_jobs WHERE is_active = 1 GROUP BY source"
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
            "SELECT * FROM ingested_jobs WHERE is_active = 1 ORDER BY last_seen DESC"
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
    cycle = 0
    while True:
        try:
            # Deep scan on first cycle and every 3rd cycle to maximize job count across query-capped boards
            ingest_once(deep_scan=(cycle % 3 == 0))
        except Exception:
            logger.exception("ingest cycle failed")
        cycle += 1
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
