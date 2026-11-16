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
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hireco.db")
DB_PATH = os.environ.get("HIRECO_DB_PATH", _DEFAULT_PATH)
_LOCK = threading.Lock()

# ---------------------------------------------------------------------------
# Supabase Integration (PostgreSQL cloud database)
# ---------------------------------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY") or os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

_supabase_client = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        from supabase import create_client, Client
        _supabase_client: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
        logger.info("Connected to Supabase PostgreSQL at: %s", SUPABASE_URL)
    except Exception as e:
        logger.warning("Could not initialize Supabase client: %s", e)


def get_supabase_client():
    """Return the active Supabase client instance if configured, else None."""
    return _supabase_client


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
    password_hash    TEXT NOT NULL DEFAULT '',
    full_name        TEXT DEFAULT '',
    role             TEXT NOT NULL DEFAULT 'jobseeker',
    avatar_url       TEXT DEFAULT '',
    provider         TEXT DEFAULT 'email',
    headline         TEXT DEFAULT '',
    skills           TEXT DEFAULT '',
    location         TEXT DEFAULT '',
    bio              TEXT DEFAULT '',
    github_url       TEXT DEFAULT '',
    linkedin_url     TEXT DEFAULT '',
    is_active        INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL,
    last_login_at    TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS login_activity (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          TEXT DEFAULT '',
    email            TEXT NOT NULL,
    login_type       TEXT NOT NULL DEFAULT 'user',
    ip_address       TEXT DEFAULT '',
    user_agent       TEXT DEFAULT '',
    logged_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_activity_email ON login_activity(email);
CREATE INDEX IF NOT EXISTS idx_login_activity_time ON login_activity(logged_at);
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
            for col_def in (
                "avatar_url TEXT DEFAULT ''",
                "provider TEXT DEFAULT 'email'",
                "last_login_at TEXT DEFAULT ''",
                "headline TEXT DEFAULT ''",
                "skills TEXT DEFAULT ''",
                "location TEXT DEFAULT ''",
                "bio TEXT DEFAULT ''",
                "github_url TEXT DEFAULT ''",
                "linkedin_url TEXT DEFAULT ''",
            ):
                try:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {col_def}")
                except Exception:
                    pass
            conn.commit()
        finally:
            conn.close()
    logger.info("Hireco DB ready at %s", DB_PATH)


# Posted jobs

def load_posted_jobs() -> List[Dict[str, Any]]:
    # 1. Try fetching from Supabase if configured
    if _supabase_client:
        try:
            res = _supabase_client.table("posted_jobs").select("*").order("created_at", desc=True).execute()
            if res.data:
                return [
                    {k: (bool(v) if k in ("verified", "promoted") else v) for k, v in row.items()}
                    for row in res.data
                ]
        except Exception as e:
            logger.warning("Supabase load_posted_jobs error (fallback to SQLite): %s", e)

    # 2. Fallback to local SQLite
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM posted_jobs ORDER BY promoted DESC, created_at DESC").fetchall()
            return [{k: (bool(v) if k in ("verified", "promoted") else v) for k, v in dict(r).items()} for r in rows]
        finally:
            conn.close()


def add_posted_job(job: Dict[str, Any]) -> Dict[str, Any]:
    # 1. Sync to Supabase if configured
    if _supabase_client:
        try:
            payload = {
                "uid": job.get("uid"),
                "title": job.get("title", ""),
                "company": job.get("company", ""),
                "location": job.get("location", ""),
                "job_type": job.get("job_type", "full-time"),
                "work_mode": job.get("work_mode", "onsite"),
                "category": job.get("category", "other"),
                "salary": job.get("salary", ""),
                "description": job.get("description", ""),
                "url": job.get("url", "#"),
                "source": job.get("source", "employer"),
                "posted_date": job.get("posted_date", ""),
                "skills": job.get("skills", ""),
                "website": job.get("website", ""),
                "contact_email": job.get("contact_email", ""),
                "verified": bool(job.get("verified", False)),
                "promoted": bool(job.get("promoted", False)),
            }
            _supabase_client.table("posted_jobs").upsert(payload, on_conflict="uid").execute()
            logger.info("Synced posted job to Supabase: %s (%s)", job.get("uid"), job.get("title"))
        except Exception as e:
            logger.warning("Supabase add_posted_job error (fallback to SQLite): %s", e)

    # 2. Always persist to local SQLite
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
                "login_activity": conn.execute("SELECT COUNT(*) FROM login_activity").fetchone()[0],
            }
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Login Activity Tracking & User Management (Supabase + SQLite Dual Sync)
# ---------------------------------------------------------------------------

def record_login(
    email: str,
    login_type: str = "user",
    user_id: str = "",
    ip_address: str = "",
    user_agent: str = ""
) -> Dict[str, Any]:
    """Record a user or guest login event in Supabase and SQLite audit log."""
    now = _utcnow()
    record = {
        "email": email or "guest@hireco.internal",
        "login_type": login_type,
        "user_id": str(user_id or ""),
        "ip_address": ip_address or "",
        "user_agent": (user_agent or "")[:250],
        "logged_at": now,
    }

    # 1. Supabase Cloud Sync
    if _supabase_client:
        try:
            _supabase_client.table("login_activity").insert(record).execute()
        except Exception as e:
            logger.warning("Supabase record_login failed: %s", e)

    # 2. SQLite local fallback & persistence
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO login_activity (user_id, email, login_type, ip_address, user_agent, logged_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (record["user_id"], record["email"], record["login_type"], record["ip_address"], record["user_agent"], record["logged_at"]),
            )
            conn.commit()
            record["id"] = cur.lastrowid
        finally:
            conn.close()

    logger.info("Recorded login event: %s (%s) from %s", record["email"], login_type, ip_address)
    return record


def list_login_activity(limit: int = 50) -> List[Dict[str, Any]]:
    """Return recent user and guest login activity from Supabase (or SQLite fallback)."""
    if _supabase_client:
        try:
            res = _supabase_client.table("login_activity").select("*").order("logged_at", desc=True).limit(limit).execute()
            if res.data:
                return res.data
        except Exception as e:
            logger.warning("Supabase list_login_activity failed: %s", e)

    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM login_activity ORDER BY logged_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def upsert_user(
    email: str,
    full_name: str = "",
    password_hash: str = "",
    role: str = "jobseeker",
    avatar_url: str = "",
    provider: str = "email",
    headline: str = "",
    skills: str = "",
    location: str = "",
    bio: str = "",
    github_url: str = "",
    linkedin_url: str = ""
) -> Dict[str, Any]:
    """Create or update a user profile in Supabase and SQLite. Preserves custom profile fields on re-signin."""
    now = _utcnow()
    existing = get_user(email)

    if existing:
        user_data = dict(existing)
        user_data["last_login_at"] = now
        user_data["provider"] = provider or user_data.get("provider", "email")
        if full_name and not user_data.get("full_name"):
            user_data["full_name"] = full_name
        if avatar_url and not user_data.get("avatar_url"):
            user_data["avatar_url"] = avatar_url
        if headline and not user_data.get("headline"):
            user_data["headline"] = headline
        if skills and not user_data.get("skills"):
            user_data["skills"] = skills
        if location and not user_data.get("location"):
            user_data["location"] = location
        if bio and not user_data.get("bio"):
            user_data["bio"] = bio
        if github_url and not user_data.get("github_url"):
            user_data["github_url"] = github_url
        if linkedin_url and not user_data.get("linkedin_url"):
            user_data["linkedin_url"] = linkedin_url
    else:
        user_data = {
            "email": email,
            "full_name": full_name,
            "role": role,
            "avatar_url": avatar_url,
            "provider": provider,
            "headline": headline,
            "skills": skills,
            "location": location,
            "bio": bio,
            "github_url": github_url,
            "linkedin_url": linkedin_url,
            "created_at": now,
            "last_login_at": now,
            "is_active": True,
        }

    # 1. Supabase Cloud Sync
    if _supabase_client:
        try:
            sync_payload = {
                "email": user_data["email"],
                "full_name": user_data.get("full_name", ""),
                "role": user_data.get("role", "jobseeker"),
                "avatar_url": user_data.get("avatar_url", ""),
                "provider": user_data.get("provider", "email"),
                "last_login_at": now,
                "is_active": True,
            }
            res = _supabase_client.table("users").upsert(sync_payload, on_conflict="email").execute()
            if res.data:
                for k, v in res.data[0].items():
                    if v is not None:
                        user_data[k] = v
        except Exception as e:
            logger.warning("Supabase upsert_user failed: %s", e)

    # 2. SQLite local sync
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT id, headline, skills, location, bio, github_url, linkedin_url FROM users WHERE email = ?", (email,)).fetchone()
            if row:
                user_id = row[0]
                user_data["id"] = user_id
                # Retain existing customized attributes
                if row[1]: user_data["headline"] = row[1]
                if row[2]: user_data["skills"] = row[2]
                if row[3]: user_data["location"] = row[3]
                if row[4]: user_data["bio"] = row[4]
                if row[5]: user_data["github_url"] = row[5]
                if row[6]: user_data["linkedin_url"] = row[6]

                conn.execute(
                    """UPDATE users SET provider = ?, last_login_at = ?
                       WHERE email = ?""",
                    (provider, now, email),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO users (email, password_hash, full_name, role, avatar_url, provider, headline, skills, location, bio, github_url, linkedin_url, is_active, created_at, last_login_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                    (email, password_hash, full_name, role, avatar_url, provider,
                     user_data.get("headline", ""), user_data.get("skills", ""), user_data.get("location", ""),
                     user_data.get("bio", ""), user_data.get("github_url", ""), user_data.get("linkedin_url", ""),
                     now, now),
                )
                user_id = cur.lastrowid
                user_data["id"] = user_id
            conn.commit()
        finally:
            conn.close()

    return user_data


def update_user_profile(email: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Update editable profile fields for a user."""
    allowed = ("full_name", "headline", "skills", "location", "bio", "github_url", "linkedin_url", "avatar_url")
    clean = {k: str(v).strip() for k, v in updates.items() if k in allowed}
    if not clean:
        return get_user(email)

    # 1. First ensure user exists in SQLite
    existing = get_user(email)
    if not existing:
        upsert_user(email, updates.get("password", ""), updates.get("full_name", email.split("@")[0]),
                    provider=updates.get("provider", "google"), headline=updates.get("headline", ""),
                    skills=updates.get("skills", ""), location=updates.get("location", ""),
                    bio=updates.get("bio", ""), github_url=updates.get("github_url", ""),
                    linkedin_url=updates.get("linkedin_url", ""))

    # 2. Supabase update (only update standard columns existing in Supabase schema)
    if _supabase_client:
        try:
            sb_clean = {k: v for k, v in clean.items() if k in ("full_name", "avatar_url")}
            if sb_clean:
                _supabase_client.table("users").update(sb_clean).eq("email", email).execute()
        except Exception as e:
            logger.warning("Supabase update_user_profile error: %s", e)

    # 3. SQLite local update (all extended profile attributes)
    with _LOCK:
        conn = _connect()
        try:
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [email]
            conn.execute(f"UPDATE users SET {', '.join(set_clauses)} WHERE email = ?", values)
            conn.commit()
        finally:
            conn.close()

    return get_user(email)


def get_user(email: str) -> Optional[Dict[str, Any]]:
    """Retrieve user by email from SQLite and merge with Supabase data."""
    sqlite_user: Optional[Dict[str, Any]] = None
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if row:
                sqlite_user = dict(row)
        finally:
            conn.close()

    if _supabase_client:
        try:
            res = _supabase_client.table("users").select("*").eq("email", email).limit(1).execute()
            if res.data:
                sb_data = res.data[0]
                if sqlite_user:
                    # Merge Supabase standard info with SQLite extended profile
                    # attributes, but keep the LOCAL SQLite id authoritative —
                    # the messaging / follow tables reference it.
                    sb_clean = {k: v for k, v in sb_data.items() if v and k != "id"}
                    return {**sqlite_user, **sb_clean}
                return sb_data
        except Exception:
            pass

    return sqlite_user

