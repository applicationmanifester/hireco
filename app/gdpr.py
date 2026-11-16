"""
GDPR / Privacy controls for Hireco.
"""
import os
import logging
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from fastapi import APIRouter
from fastapi.responses import JSONResponse

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/gdpr", tags=["gdpr"])

_DB_PATH_GDPR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "hireco.db",
)
EXPORT_DIR = "exports"
os.makedirs(EXPORT_DIR, exist_ok=True)


@contextmanager
def _db_conn_gdpr():
    conn = sqlite3.connect(_DB_PATH_GDPR)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_gdpr_tables():
    with _db_conn_gdpr() as conn:
        conn.executescript(
            """
CREATE TABLE IF NOT EXISTS data_export_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    status TEXT DEFAULT 'pending',
    download_url TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_deletion_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    status TEXT DEFAULT 'pending',
    scheduled_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consent_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT NULL,
    consent_type TEXT NOT NULL DEFAULT '',
    granted INTEGER DEFAULT 0
);
"""
        )
        conn.commit()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@router.post("/export/{user_id}")
async def request_export(user_id: int):
    with _db_conn_gdpr() as conn:
        conn.execute(
            "INSERT INTO data_export_requests (user_id, status, created_at) VALUES (?, ?, ?)",
            (user_id, "pending", _utcnow()),
        )
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()

        data = {"user_id": user_id, "exported_at": _utcnow()}
        for table in ["users", "saved_jobs", "tracked_jobs", "company_reviews"]:
            try:
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
                data[table] = [dict(r) for r in rows]
            except Exception:
                pass

        fpath = os.path.join(EXPORT_DIR, f"export_{user_id}_{rid}.json")
        with open(fpath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        furl = f"/exports/{fpath}"
        conn.execute(
            "UPDATE data_export_requests SET status='completed', download_url=? WHERE id=?",
            (furl, rid),
        )
        conn.commit()

        return {"status": "completed", "download_url": furl}