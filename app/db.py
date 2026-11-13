"""SQLite persistence for Hireco.

Stores user-generated data:
    posted_jobs     — employer Direct Postings
    saved_jobs      — jobs saved from the feed
    saved_searches  — job alerts
    tracked_jobs    — application tracker
    users           — authentication accounts

Scraped job caches stay in-memory with the aggregator's 30-minute TTL.
Set HIRECO_DB_PATH to override the database file location.
"""
from contextlib import contextmanager
from typing import List, Dict, Any, Optional, Generator
import json
import logging
import os
import sqlite3
import threading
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


@contextmanager
def get_db() -> Generator[sqlite3.Connection, None, None]:
    """Yield a sqlite3 connection and ensure it is closed afterwards."""
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    email            TEXT NOT NULL UNIQUE,
    password_hash    TEXT NOT NULL,
    full_name        TEXT DEFAULT '',
    role             TEXT NOT NULL DEFAULT 'jobseeker',
    is_active        INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL
);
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
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT DEFAULT '',
    role          TEXT DEFAULT 'jobseeker',
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
            """)
            conn.commit()
        finally:
            conn.close()
    logger.info("Hireco DB ready at %s", DB_PATH)


# Posted jobs

def load_posted_jobs() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM posted_jobs ORDER BY promoted DESC, created_at DESC").fetchall()
            return [{k: (bool(v) if k in ("verified", "promoted") else v) for k, v in dict(r).items()} for r in rows]
        finally:
            conn.close()


def add_posted_job(job: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT OR REPLACE INTO posted_jobs
               (uid, title, company, location, job_type, work_mode, category, salary,
                description, url, source, posted_date, skills, company_size,
                company_industry, company_logo, verified, promoted, website, contact_email, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (job.get("uid"), job.get("title", ""), job.get("company", ""), job.get("location", ""),
                job.get("job_type", "full-time"), job.get("work_mode", "onsite"), job.get("category", "other"),
                job.get("salary", ""), job.get("description", ""), job.get("url", "#"), job.get("source", "employer"),
                job.get("posted_date", ""), job.get("skills", ""), job.get("company_size", ""),
                job.get("company_industry", ""), job.get("company_logo", ""), int(job.get("verified", False)),
                int(job.get("promoted", False)), job.get("website", ""), job.get("contact_email", ""), _utcnow()))
            conn.commit()
            return job
        finally:
            conn.close()


def set_posted_job_flag(uid: str, flag: str, value: bool) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(f"UPDATE posted_jobs SET {flag} = ? WHERE uid = ?", (1 if value else 0, uid))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# Saved jobs

def add_saved_job(job: Dict[str, Any]) -> Dict[str, Any]:
    uid = job.get("uid") or str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("INSERT OR IGNORE INTO saved_jobs (uid, payload, created_at) VALUES (?, ?, ?)",
                         (uid, json.dumps(job), _utcnow()))
            conn.commit()
            return {"uid": uid}
        finally:
            conn.close()


def load_saved_jobs() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT payload FROM saved_jobs ORDER BY created_at DESC").fetchall()
            return [json.loads(r["payload"]) for r in rows]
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


# Saved searches / alerts

def add_alert(alert: Dict[str, Any]) -> Dict[str, Any]:
    alert_id = alert.get("id") or str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT OR REPLACE INTO saved_searches
                           (id, name, email, query, location, category, job_type,
                            work_mode, source, active, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (alert_id, alert.get("name", "Unnamed Alert"), alert.get("email", ""),
                          alert.get("query", ""), alert.get("location", ""), alert.get("category", ""),
                          alert.get("job_type", ""), alert.get("work_mode", ""), alert.get("source", ""), 1, _utcnow()))
            conn.commit()
            return {"id": alert_id}
        finally:
            conn.close()


def list_alerts() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM saved_searches ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def mark_alert_run(alert_id: str, result_count: int, error: str = ""):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE saved_searches SET active = 1, last_run_at = ?, last_result_count = ?, last_error = ? WHERE id = ?",
                         (_utcnow(), result_count, error, alert_id))
            conn.commit()
        finally:
            conn.close()


def delete_alert(alert_id: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM saved_searches WHERE id = ?", (alert_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# Application tracker
TRACK_STATUSES = ["applied", "interview", "offer", "rejected", "withdrawn"]


def track_job(job: Dict[str, Any], status: str = "applied", note: str = "") -> Dict[str, Any]:
    track_id = str(uuid.uuid4())
    entry = {
        "track_id": track_id,
        "uid": job.get("uid", "") if isinstance(job, dict) else "",
        "url": job.get("url", "#") if isinstance(job, dict) else "",
        "title": job.get("title", "") if isinstance(job, dict) else "",
        "company": job.get("company", "") if isinstance(job, dict) else "",
        "location": job.get("location", "") if isinstance(job, dict) else "",
        "source": job.get("source", "unknown") if isinstance(job, dict) else "unknown",
        "status": status if status in TRACK_STATUSES else "applied",
        "note": note,
        "created_at": _utcnow(),
        "updated_at": _utcnow(),
    }
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT INTO tracked_jobs
               (id, uid, url, title, company, location, source, status, note, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
               (entry["track_id"], entry["uid"], entry["url"], entry["title"], entry["company"], entry["location"], entry["source"], entry["status"], entry["note"], entry["created_at"], entry["updated_at"]))
            conn.commit()
            return entry
        finally:
            conn.close()


def list_tracked(status: str = "") -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            if status:
                rows = conn.execute("SELECT * FROM tracked_jobs WHERE status = ? ORDER BY updated_at DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM tracked_jobs ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def update_tracked(track_id: str, status: Optional[str] = None, note: Optional[str] = None):
    with _LOCK:
        conn = _connect()
        try:
            fields = []
            params = []
            if status is not None:
                fields.append("status = ?")
                params.append(status)
            if note is not None:
                fields.append("note = ?")
                params.append(note)
            fields.append("updated_at = ?")
            params.append(_utcnow())
            params.append(track_id)
            sql = f"UPDATE tracked_jobs SET {', '.join(fields)} WHERE id = ?"
            cur = conn.execute(sql, params)
            conn.commit()
            if cur.rowcount == 0:
                return None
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


def counts() -> Dict[str, int]:
    with _LOCK:
        conn = _connect()
        try:
            return {
                "posted_jobs": conn.execute("SELECT COUNT(*) FROM posted_jobs").fetchone()[0],
                "saved_jobs": conn.execute("SELECT COUNT(*) FROM saved_jobs").fetchone()[0],
                "saved_searches": conn.execute("SELECT COUNT(*) FROM saved_searches").fetchone()[0],
                "tracked_jobs": conn.execute("SELECT COUNT(*) FROM tracked_jobs").fetchone()[0],
                "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            }
        finally:
            conn.close()
