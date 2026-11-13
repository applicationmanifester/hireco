"""SQLite persistence for Hireco.

Stores the *user-generated* data that previously lived only in memory and
vanished on every restart:

    posted_jobs     — employer Direct Postings (with verified/promoted flags)
    saved_jobs      — jobs saved from the feed (full JSON payload)
    saved_searches  — job alerts (query/location/category/… + email delivery state)
    tracked_jobs    — application tracker (applied → interview → offer / rejected)

Scraped job caches intentionally remain in-memory with the aggregator's
30-minute TTL — re-scraping is cheap; user data is not.

Set HIRECO_DB_PATH to override the database file location.
"""
from typing import List, Dict, Any, Optional
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

_DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hireco.db")
DB_PATH = os.environ.get("HIRECO_DB_PATH", _DEFAULT_PATH)
_LOCK = threading.Lock()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS posted_jobs (
                uid              TEXT PRIMARY KEY,
                title            TEXT NOT NULL,
                company          TEXT NOT NULL,
                location         TEXT NOT NULL,
                job_type         TEXT DEFAULT 'full-time',
                work_mode        TEXT DEFAULT 'onsite',
                category         TEXT DEFAULT 'other',
                salary           TEXT DEFAULT '',
                description      TEXT DEFAULT '',
                url              TEXT DEFAULT '#',
                source           TEXT DEFAULT 'employer',
                posted_date      TEXT DEFAULT '',
                skills           TEXT DEFAULT '',
                company_size     TEXT DEFAULT '',
                company_industry TEXT DEFAULT '',
                company_logo     TEXT DEFAULT '',
                verified         INTEGER NOT NULL DEFAULT 0,
                promoted         INTEGER NOT NULL DEFAULT 0,
                website          TEXT DEFAULT '',
                contact_email    TEXT DEFAULT '',
                created_at       TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS saved_jobs (
                uid        TEXT PRIMARY KEY,
                payload    TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS saved_searches (
                id                 TEXT PRIMARY KEY,
                name               TEXT NOT NULL,
                email              TEXT DEFAULT '',
                query              TEXT DEFAULT '',
                location           TEXT DEFAULT '',
                category           TEXT DEFAULT '',
                job_type           TEXT DEFAULT '',
                work_mode          TEXT DEFAULT '',
                source             TEXT DEFAULT '',
                active             INTEGER NOT NULL DEFAULT 1,
                created_at         TEXT NOT NULL,
                last_run_at        TEXT DEFAULT '',
                last_result_count  INTEGER DEFAULT 0,
                last_error         TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS tracked_jobs (
                id         TEXT PRIMARY KEY,
                uid        TEXT DEFAULT '',
                url        TEXT DEFAULT '',
                title      TEXT NOT NULL,
                company    TEXT DEFAULT '',
                location   TEXT DEFAULT '',
                source     TEXT DEFAULT '',
                status     TEXT NOT NULL DEFAULT 'applied',
                note       TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_tracked_status ON tracked_jobs(status);
            CREATE INDEX IF NOT EXISTS idx_saved_searches_active ON saved_searches(active);
            """)
            conn.commit()
        finally:
            conn.close()
    logger.info("Hireco DB ready at %s", DB_PATH)


# ---------------------------------------------------------------------------
# Posted jobs
# ---------------------------------------------------------------------------

def _posted_row_to_job(row: sqlite3.Row) -> Dict[str, Any]:
    job = dict(row)
    job["verified"] = bool(job.pop("verified", 0))
    job["promoted"] = bool(job.pop("promoted", 0))
    return job


def load_posted_jobs() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            return [_posted_row_to_job(r) for r in conn.execute(
                "SELECT * FROM posted_jobs ORDER BY promoted DESC, created_at DESC")]
        finally:
            conn.close()


def add_posted_job(job: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO posted_jobs
                   (uid, title, company, location, job_type, work_mode, category, salary,
                    description, url, source, posted_date, skills, company_size,
                    company_industry, company_logo, verified, promoted, website, contact_email, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job.get("uid"), job.get("title", ""), job.get("company", ""), job.get("location", ""),
                 job.get("job_type", "full-time"), job.get("work_mode", "onsite"),
                 job.get("category", "other"), job.get("salary", ""),
                 job.get("description", ""), job.get("url", "#"), job.get("source", "employer"),
                 job.get("posted_date", ""), job.get("skills", ""),
                 job.get("company_size", ""), job.get("company_industry", ""), job.get("company_logo", ""),
                 int(bool(job.get("verified"))), int(bool(job.get("promoted"))),
                 job.get("website", ""), job.get("contact_email", ""), _utcnow()),
            )
            conn.commit()
        finally:
            conn.close()
    return job


def set_posted_job_flag(uid: str, field: str, value: bool) -> bool:
    if field not in ("verified", "promoted"):
        return False
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(f"UPDATE posted_jobs SET {field} = ? WHERE uid = ?", (int(value), uid))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Saved jobs
# ---------------------------------------------------------------------------

def load_saved_jobs() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            return [json.loads(r["payload"]) for r in conn.execute(
                "SELECT payload FROM saved_jobs ORDER BY created_at DESC")]
        finally:
            conn.close()


def add_saved_job(job: Dict[str, Any]) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO saved_jobs (uid, payload, created_at) VALUES (?,?,?)",
                (job.get("uid") or str(uuid.uuid4()), json.dumps(job, ensure_ascii=False), _utcnow()),
            )
            conn.commit()
        finally:
            conn.close()


def remove_saved_job(uid: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM saved_jobs WHERE uid = ?", (uid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Saved searches (job alerts)
# ---------------------------------------------------------------------------

def list_alerts(active_only: bool = False) -> List[Dict[str, Any]]:
    query = "SELECT * FROM saved_searches" + (" WHERE active = 1" if active_only else "") + " ORDER BY created_at DESC"
    with _LOCK:
        conn = _connect()
        try:
            return [dict(r) for r in conn.execute(query)]
        finally:
            conn.close()


def add_alert(data: Dict[str, Any]) -> Dict[str, Any]:
    alert_id = str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO saved_searches
                   (id, name, email, query, location, category, job_type, work_mode, source, active, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,1,?)""",
                (alert_id, (data.get("name") or "Job alert").strip(),
                 (data.get("email") or "").strip(),
                 (data.get("query") or "").strip(), (data.get("location") or "").strip(),
                 (data.get("category") or "").strip(), (data.get("job_type") or "").strip(),
                 (data.get("work_mode") or "").strip(), (data.get("source") or "").strip(),
                 _utcnow()),
            )
            conn.commit()
        finally:
            conn.close()
    return {**data, "id": alert_id, "active": 1, "created_at": _utcnow(),
            "last_run_at": "", "last_result_count": 0, "last_error": ""}


def delete_alert(alert_id: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM saved_searches WHERE id = ?", (alert_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def mark_alert_run(alert_id: str, count: int, error: str = "") -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "UPDATE saved_searches SET last_run_at = ?, last_result_count = ?, last_error = ? WHERE id = ?",
                (_utcnow(), int(count), (error or "")[:500], alert_id),
            )
            conn.commit()
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Tracked jobs (application tracker)
# ---------------------------------------------------------------------------

TRACK_STATUSES = ("applied", "interview", "offer", "rejected", "withdrawn")

def track_job(job: Dict[str, Any], status: str = "applied", note: str = "") -> Dict[str, Any]:
    if status not in TRACK_STATUSES:
        status = "applied"
    tid = str(uuid.uuid4())
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO tracked_jobs
                   (id, uid, url, title, company, location, source, status, note, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (tid, job.get("uid", ""), job.get("url", ""), job.get("title", "(untitled)"),
                 job.get("company", ""), job.get("location", ""), job.get("source", ""),
                 status, (note or "")[:1000], now, now),
            )
            conn.commit()
        finally:
            conn.close()
    return {**job, "track_id": tid, "status": status, "note": note, "tracked_at": now}


def list_tracked(status: str = "") -> List[Dict[str, Any]]:
    query = "SELECT * FROM tracked_jobs" + (" WHERE status = ?" if status else "") + " ORDER BY updated_at DESC"
    params = (status,) if status else ()
    with _LOCK:
        conn = _connect()
        try:
            return [dict(r) for r in conn.execute(query, params)]
        finally:
            conn.close()


def update_tracked(track_id: str, status: str = "", note: Optional[str] = None) -> Optional[Dict[str, Any]]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM tracked_jobs WHERE id = ?", (track_id,)).fetchone()
            if not row:
                return None
            new_status = (status if status in TRACK_STATUSES else row["status"])
            new_note = note if note is not None else row["note"]
            conn.execute(
                "UPDATE tracked_jobs SET status = ?, note = ?, updated_at = ? WHERE id = ?",
                (new_status, (new_note or "")[:1000], now, track_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM tracked_jobs WHERE id = ?", (track_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()


def untrack_job(track_id: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM tracked_jobs WHERE id = ?", (track_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Scheduler hook
# ---------------------------------------------------------------------------

def counts() -> Dict[str, int]:
    with _LOCK:
        conn = _connect()
        try:
            return {
                "posted_jobs": conn.execute("SELECT COUNT(*) FROM posted_jobs").fetchone()[0],
                "saved_jobs": conn.execute("SELECT COUNT(*) FROM saved_jobs").fetchone()[0],
                "saved_searches": conn.execute("SELECT COUNT(*) FROM saved_searches WHERE active = 1").fetchone()[0],
                "tracked_jobs": conn.execute("SELECT COUNT(*) FROM tracked_jobs").fetchone()[0],
            }
        finally:
            conn.close()
