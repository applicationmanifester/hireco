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


def _migrate(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Add columns/tables present in schema_sql but missing in an existing DB."""
    import re as _re
    fresh = sqlite3.connect(":memory:")
    try:
        fresh.executescript(schema_sql)
        fresh.commit()
    except Exception:
        fresh.close()
        return
    # tables
    existing_tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()}
    desired_tables = [r[0] for r in fresh.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()]
    for t in desired_tables:
        if t not in existing_tables:
            ddl = fresh.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)
            ).fetchone()
            if ddl and ddl[0]:
                try:
                    conn.execute(ddl[0])
                    conn.commit()
                except Exception:
                    pass
            continue
        desired_cols = {r[1]: r for r in fresh.execute(f"PRAGMA table_info({t})").fetchall()}
        try:
            ex_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()}
        except Exception:
            ex_cols = set()
        for col, info in desired_cols.items():
            if col in ex_cols:
                continue
            coltype = info[2] or "TEXT"
            notnull = " NOT NULL" if info[3] else ""
            default = ""
            if info[4] is not None:
                default = " DEFAULT " + str(info[4])
            try:
                conn.execute(f"ALTER TABLE {t} ADD COLUMN {col} {coltype}{notnull}{default}")
                conn.commit()
            except Exception:
                pass
    # indexes
    for (stmt,) in fresh.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
    ).fetchall():
        try:
            conn.execute(stmt)
            conn.commit()
        except Exception:
            pass
    fresh.close()


def init_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            schema_sql = """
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
    twitter_url      TEXT DEFAULT '',
    dribbble_url     TEXT DEFAULT '',
    behance_url      TEXT DEFAULT '',
    medium_url       TEXT DEFAULT '',
    stackoverflow_url TEXT DEFAULT '',
    portfolio_url    TEXT DEFAULT '',
    availability     TEXT DEFAULT 'open',  -- 'actively_looking', 'open', 'not_looking'
    salary_min       INTEGER DEFAULT 0,
    salary_max       INTEGER DEFAULT 0,
    salary_currency  TEXT DEFAULT 'INR',
    salary_equity    TEXT DEFAULT '',
    preferred_locations TEXT DEFAULT '',
    preferred_job_types TEXT DEFAULT '',
    preferred_work_modes TEXT DEFAULT '',
    is_active        INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL,
    last_login_at    TEXT DEFAULT '',
    updated_at       TEXT DEFAULT ''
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

-- User Experience
CREATE TABLE IF NOT EXISTS user_experience (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    company       TEXT NOT NULL,
    title         TEXT NOT NULL,
    location      TEXT DEFAULT '',
    description   TEXT DEFAULT '',
    start_date    TEXT NOT NULL,
    end_date      TEXT DEFAULT '',
    is_current    INTEGER NOT NULL DEFAULT 0,
    skills        TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT DEFAULT '',
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_user_experience_user ON user_experience(user_id);

-- User Education
CREATE TABLE IF NOT EXISTS user_education (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    institution   TEXT NOT NULL,
    degree        TEXT NOT NULL,
    field_of_study TEXT DEFAULT '',
    start_year    INTEGER,
    end_year      INTEGER,
    grade         TEXT DEFAULT '',
    description   TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT DEFAULT '',
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_user_education_user ON user_education(user_id);

-- User Certifications
CREATE TABLE IF NOT EXISTS user_certifications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    name          TEXT NOT NULL,
    issuer        TEXT NOT NULL,
    issue_date    TEXT NOT NULL,
    expiry_date   TEXT DEFAULT '',
    credential_id TEXT DEFAULT '',
    credential_url TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT DEFAULT '',
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_user_certifications_user ON user_certifications(user_id);

-- User Languages
CREATE TABLE IF NOT EXISTS user_languages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    language      TEXT NOT NULL,
    proficiency   TEXT NOT NULL DEFAULT 'conversational', -- 'native', 'fluent', 'conversational', 'basic'
    created_at    TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_user_languages_user ON user_languages(user_id);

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
    employer_id      INTEGER DEFAULT 0,  -- user who posted
    status           TEXT DEFAULT 'active', -- 'active', 'closed', 'archived', 'draft'
    expires_at       TEXT DEFAULT '',
    views            INTEGER DEFAULT 0,
    applies          INTEGER DEFAULT 0,
    created_at       TEXT NOT NULL,
    updated_at       TEXT DEFAULT '',
    -- Enhanced fields
    seniority_level  TEXT DEFAULT 'mid',         -- intern, entry, junior, mid, senior, lead, staff, principal, director, vp
    experience_min   INTEGER DEFAULT 0,          -- minimum years of experience
    experience_max   INTEGER DEFAULT 10,         -- maximum years of experience
    benefits         TEXT DEFAULT '',            -- comma-separated benefits
    application_deadline TEXT DEFAULT '',        -- ISO date string
    contact_person   TEXT DEFAULT '',            -- hiring contact person name
    application_instructions TEXT DEFAULT '',    -- how to apply instructions
    equal_opportunity_statement TEXT DEFAULT '',  -- EEO statement
    remote_policy    TEXT DEFAULT '',            -- remote work policy details
    relocation_assistance TEXT DEFAULT '',        -- relocation support info
    visa_sponsorship TEXT DEFAULT '',            -- visa sponsorship info
    screening_questions TEXT DEFAULT '',         -- JSON array of screening questions
    apply_count      INTEGER DEFAULT 0,          -- cached apply count
    last_applied_at  TEXT DEFAULT '',             -- last application timestamp
    -- Legal/compliance fields for Hireco-compliant aggregation
    source_type      TEXT DEFAULT 'scraped',     -- 'employer_direct', 'schema_org', 'scraped', 'ats_api'
    source_url       TEXT DEFAULT '',            -- original source URL for attribution
    consent_verified INTEGER DEFAULT 0,          -- 1 if employer explicitly consented to aggregation
    robots_txt_ok    INTEGER DEFAULT 0,          -- 1 if robots.txt allows crawling
    snippet_only     INTEGER DEFAULT 1,          -- 1 if only snippet shown (not full description)
    deep_link_only   INTEGER DEFAULT 1,          -- 1 if links directly to employer career page
    schema_json_ld   TEXT DEFAULT '',            -- raw Schema.org JSON-LD if available
    removed_at       TEXT DEFAULT '',            -- ISO date when employer requested removal
    removal_reason   TEXT DEFAULT ''             -- reason for removal,
);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_employer ON posted_jobs(employer_id);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_status ON posted_jobs(status);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_seniority ON posted_jobs(seniority_level);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_expires ON posted_jobs(expires_at);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_source_type ON posted_jobs(source_type);
CREATE INDEX IF NOT EXISTS idx_posted_jobs_consent ON posted_jobs(consent_verified);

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

-- Resume Versions
CREATE TABLE IF NOT EXISTS resumes (
    id              TEXT PRIMARY KEY,
    user_id         INTEGER NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1,
    filename        TEXT NOT NULL,
    file_type       TEXT NOT NULL,
    file_path       TEXT,
    extracted_text  TEXT,
    skills          TEXT,  -- JSON array
    suggested_role  TEXT,
    experience_years REAL DEFAULT 0,
    seniority       TEXT,
    skill_categories TEXT,  -- JSON
    is_primary      INTEGER NOT NULL DEFAULT 0,
    is_public       INTEGER NOT NULL DEFAULT 0,
    share_token     TEXT,
    share_expires   TEXT,
    view_count      INTEGER DEFAULT 0,
    download_count  INTEGER DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT DEFAULT '',
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_resumes_user ON resumes(user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_resumes_share_token ON resumes(share_token) WHERE share_token IS NOT NULL;

-- Job Applications (extended)
CREATE TABLE IF NOT EXISTS job_applications (
    id              TEXT PRIMARY KEY,
    job_uid         TEXT NOT NULL,
    job_title       TEXT NOT NULL,
    company         TEXT NOT NULL,
    candidate_id    INTEGER NOT NULL,
    resume_id       TEXT,
    cover_letter    TEXT,
    status          TEXT NOT NULL DEFAULT 'applied', -- 'applied', 'screening', 'interview', 'offer', 'hired', 'rejected', 'withdrawn'
    stage           TEXT DEFAULT 'applied',
    source          TEXT DEFAULT 'direct',
    notes           TEXT DEFAULT '',
    employer_rating INTEGER DEFAULT 0,
    employer_feedback TEXT DEFAULT '',
    applied_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    FOREIGN KEY(job_uid) REFERENCES posted_jobs(uid) ON DELETE CASCADE,
    FOREIGN KEY(candidate_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_applications_job ON job_applications(job_uid);
CREATE INDEX IF NOT EXISTS idx_applications_candidate ON job_applications(candidate_id);
CREATE INDEX IF NOT EXISTS idx_applications_status ON job_applications(status);

-- Interview Scheduling
CREATE TABLE IF NOT EXISTS interviews (
    id              TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL,
    type            TEXT NOT NULL DEFAULT 'video', -- 'phone', 'video', 'onsite', 'technical', 'behavioral'
    scheduled_at    TEXT NOT NULL,
    duration_min    INTEGER DEFAULT 60,
    timezone        TEXT DEFAULT 'UTC',
    meeting_link    TEXT DEFAULT '',
    location        TEXT DEFAULT '',
    interviewers    TEXT, -- JSON array of user_ids
    status          TEXT NOT NULL DEFAULT 'scheduled', -- 'scheduled', 'completed', 'cancelled', 'rescheduled', 'no_show'
    feedback        TEXT DEFAULT '',
    rating          INTEGER DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT DEFAULT '',
    FOREIGN KEY(application_id) REFERENCES job_applications(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_interviews_application ON interviews(application_id);
CREATE INDEX IF NOT EXISTS idx_interviews_scheduled ON interviews(scheduled_at);

-- Company/Employer Profiles
CREATE TABLE IF NOT EXISTS companies (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,
    slug            TEXT NOT NULL UNIQUE,
    description     TEXT DEFAULT '',
    logo_url        TEXT DEFAULT '',
    banner_url      TEXT DEFAULT '',
    website         TEXT DEFAULT '',
    linkedin        TEXT DEFAULT '',
    twitter         TEXT DEFAULT '',
    github          TEXT DEFAULT '',
    size            TEXT DEFAULT '', -- '1-10', '11-50', '51-200', '201-500', '501-1000', '1001-5000', '5000+'
    industry        TEXT DEFAULT '',
    founded_year    INTEGER,
    headquarters    TEXT DEFAULT '',
    benefits        TEXT DEFAULT '', -- JSON array
    culture         TEXT DEFAULT '', -- JSON array
    tech_stack      TEXT DEFAULT '', -- JSON array
    is_verified     INTEGER NOT NULL DEFAULT 0,
    is_published    INTEGER NOT NULL DEFAULT 0,
    owner_id        INTEGER, -- user who manages
    created_at      TEXT NOT NULL,
    updated_at      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_companies_owner ON companies(owner_id);

-- Company Members (team collaboration)
CREATE TABLE IF NOT EXISTS company_members (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id    INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    role          TEXT NOT NULL DEFAULT 'member', -- 'owner', 'admin', 'hiring_manager', 'recruiter', 'member'
    permissions   TEXT DEFAULT '', -- JSON
    joined_at     TEXT NOT NULL,
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE CASCADE,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(company_id, user_id)
);

-- Notifications
CREATE TABLE IF NOT EXISTS notifications (
    id            TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL,
    type          TEXT NOT NULL, -- 'follow', 'message', 'application', 'interview', 'job_match', 'alert', 'system'
    title         TEXT NOT NULL,
    message       TEXT NOT NULL,
    data          TEXT DEFAULT '', -- JSON
    is_read       INTEGER NOT NULL DEFAULT 0,
    read_at       TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_read ON notifications(user_id, is_read);

-- Message Attachments
CREATE TABLE IF NOT EXISTS message_attachments (
    id            TEXT PRIMARY KEY,
    message_id    TEXT NOT NULL,
    filename      TEXT NOT NULL,
    file_type     TEXT NOT NULL,
    file_size     INTEGER NOT NULL,
    file_path     TEXT NOT NULL,
    thumbnail     TEXT DEFAULT '',
    uploaded_by   INTEGER NOT NULL,
    created_at    TEXT NOT NULL,
    FOREIGN KEY(message_id) REFERENCES direct_messages(id) ON DELETE CASCADE,
    FOREIGN KEY(uploaded_by) REFERENCES users(id) ON DELETE CASCADE
);

-- Analytics Events
CREATE TABLE IF NOT EXISTS analytics_events (
    id            TEXT PRIMARY KEY,
    user_id       INTEGER,
    event_type    TEXT NOT NULL,
    event_data    TEXT DEFAULT '', -- JSON
    session_id    TEXT DEFAULT '',
    ip_address    TEXT DEFAULT '',
    user_agent    TEXT DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_user ON analytics_events(user_id);
CREATE INDEX IF NOT EXISTS idx_analytics_type ON analytics_events(event_type);
CREATE INDEX IF NOT EXISTS idx_analytics_created ON analytics_events(created_at);

-- Employer API Keys (for consensual job posting via API)
CREATE TABLE IF NOT EXISTS employer_api_keys (
    id              TEXT PRIMARY KEY,
    company_id      INTEGER,
    name            TEXT NOT NULL,
    key_hash        TEXT NOT NULL UNIQUE,
    key_prefix      TEXT NOT NULL, -- first 8 chars for display
    is_active       INTEGER NOT NULL DEFAULT 1,
    rate_limit      INTEGER DEFAULT 100, -- requests per hour
    created_at      TEXT NOT NULL,
    last_used_at    TEXT DEFAULT '',
    expires_at      TEXT DEFAULT '',
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_api_keys_company ON employer_api_keys(company_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON employer_api_keys(key_hash);

-- Employer Job Consent (explicit consent for aggregation)
CREATE TABLE IF NOT EXISTS employer_job_consent (
    id              TEXT PRIMARY KEY,
    company_id      INTEGER,
    company_name    TEXT NOT NULL,
    company_domain  TEXT NOT NULL, -- domain for verification (e.g., company.com)
    contact_email   TEXT NOT NULL,
    consent_type    TEXT NOT NULL DEFAULT 'explicit', -- 'explicit', 'implied', 'revoked'
    consent_date    TEXT NOT NULL,
    revoked_date    TEXT DEFAULT '',
    source_url      TEXT NOT NULL, -- careers page URL
    allowed_sources TEXT DEFAULT '', -- JSON array of allowed source types
    notes           TEXT DEFAULT '',
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_consent_domain ON employer_job_consent(company_domain);
CREATE INDEX IF NOT EXISTS idx_consent_email ON employer_job_consent(contact_email);

-- Employer Removal Requests (right to be forgotten / opt-out)
CREATE TABLE IF NOT EXISTS employer_removal_requests (
    id              TEXT PRIMARY KEY,
    company_id      INTEGER,
    company_name    TEXT NOT NULL,
    company_domain  TEXT NOT NULL,
    contact_email   TEXT NOT NULL,
    job_uid         TEXT DEFAULT '', -- specific job or empty for all
    request_type    TEXT NOT NULL, -- 'remove_job', 'remove_all', 'pause', 'resume'
    status          TEXT NOT NULL DEFAULT 'pending', -- 'pending', 'processed', 'rejected'
    reason          TEXT DEFAULT '',
    requested_at    TEXT NOT NULL,
    processed_at    TEXT DEFAULT '',
    processed_by    TEXT DEFAULT '',
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_removal_domain ON employer_removal_requests(company_domain);
CREATE INDEX IF NOT EXISTS idx_removal_status ON employer_removal_requests(status);
            """
            _migrate(conn, schema_sql)
            conn.executescript(schema_sql)
            conn.commit()
        finally:
            conn.close()
    logger.info("Hireco DB ready at %s", DB_PATH)


# Posted jobs

def _is_active_posted_job(row: Dict[str, Any]) -> bool:
    """Return True if a posted job is active and not past expires_at."""
    status = str(row.get("status") or "active").strip().lower()
    if status in ("closed", "archived", "draft", "paused", "inactive", "filled", "cancelled", "expired"):
        return False
    expires_at = str(row.get("expires_at") or "").strip()
    if expires_at:
        try:
            dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt < datetime.now(timezone.utc):
                return False
        except Exception:
            pass
    return True


def load_posted_jobs() -> List[Dict[str, Any]]:
    # Merge cloud and local rows; local data has the newest employer metadata.
    jobs_by_uid: Dict[str, Dict[str, Any]] = {}
    if _supabase_client:
        try:
            res = _supabase_client.table("posted_jobs").select("*").order("created_at", desc=True).execute()
            if res.data:
                for row in res.data:
                    if _is_active_posted_job(row) and row.get("uid"):
                        jobs_by_uid[row["uid"]] = {
                            k: (bool(v) if k in ("verified", "promoted") else v)
                            for k, v in row.items()
                        }
        except Exception as e:
            logger.warning("Supabase load_posted_jobs error (fallback to SQLite): %s", e)

    # Local rows override cloud copies and keep postings available if sync fails.
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM posted_jobs ORDER BY promoted DESC, created_at DESC").fetchall()
            for row in rows:
                item = dict(row)
                if _is_active_posted_job(item) and item.get("uid"):
                    jobs_by_uid[item["uid"]] = {
                        k: (bool(v) if k in ("verified", "promoted") else v)
                        for k, v in item.items()
                    }
        finally:
            conn.close()
    return sorted(jobs_by_uid.values(),
                  key=lambda item: (bool(item.get("promoted")), item.get("created_at") or ""),
                  reverse=True)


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
                "employer_id": job.get("employer_id", 0),
                "status": job.get("status", "active"),
                "expires_at": job.get("expires_at", ""),
                "company_size": job.get("company_size", ""),
                "company_industry": job.get("company_industry", ""),
                "company_logo": job.get("company_logo", ""),
                "verified": bool(job.get("verified", False)),
                "promoted": bool(job.get("promoted", False)),
                # Enhanced fields
                "seniority_level": job.get("seniority_level", "mid"),
                "experience_min": int(job.get("experience_min", 0)),
                "experience_max": int(job.get("experience_max", 10)),
                "benefits": job.get("benefits", ""),
                "application_deadline": job.get("application_deadline", ""),
                "contact_person": job.get("contact_person", ""),
                "application_instructions": job.get("application_instructions", ""),
                "equal_opportunity_statement": job.get("equal_opportunity_statement", ""),
                "remote_policy": job.get("remote_policy", ""),
                "relocation_assistance": job.get("relocation_assistance", ""),
                "visa_sponsorship": job.get("visa_sponsorship", ""),
                "screening_questions": job.get("screening_questions", ""),
                # Legal/compliance fields for Hireco-compliant aggregation
                "source_type": job.get("source_type", "employer_direct"),
                "source_url": job.get("source_url", ""),
                "consent_verified": bool(job.get("consent_verified", False)),
                "robots_txt_ok": bool(job.get("robots_txt_ok", False)),
                "snippet_only": bool(job.get("snippet_only", False)),
                "deep_link_only": bool(job.get("deep_link_only", False)),
                "schema_json_ld": job.get("schema_json_ld", ""),
            }
            _supabase_client.table("posted_jobs").upsert(payload, on_conflict="uid").execute()
            logger.info("Synced posted job to Supabase: %s (%s)", job.get("uid"), job.get("title"))
        except Exception as e:
            logger.warning("Supabase add_posted_job error (fallback to SQLite): %s", e)

        # 2. Always persist to local SQLite
    with _LOCK:
        conn = _connect()
        try:
            # Keep the SQLite record complete so employer listings survive reloads.
            columns = (
                "uid", "title", "company", "location", "job_type", "work_mode", "category",
                "salary", "description", "url", "source", "posted_date", "skills",
                "company_size", "company_industry", "company_logo", "verified", "promoted",
                "website", "contact_email", "employer_id", "status", "expires_at", "views",
                "applies", "created_at", "updated_at", "seniority_level", "experience_min",
                "experience_max", "benefits", "application_deadline", "contact_person",
                "application_instructions", "equal_opportunity_statement", "remote_policy",
                "relocation_assistance", "visa_sponsorship", "screening_questions", "source_type",
                "source_url", "consent_verified", "robots_txt_ok", "snippet_only", "deep_link_only",
                "schema_json_ld",
            )
            defaults = {
                "job_type": "full-time", "work_mode": "onsite", "category": "other",
                "url": "#", "source": "employer", "status": "active",
                "seniority_level": "mid", "experience_min": 0, "experience_max": 10,
                "source_type": "employer_direct", "snippet_only": 0, "deep_link_only": 0,
            }
            values = []
            for column in columns:
                value = job.get(column, defaults.get(column, ""))
                if column == "uid":
                    value = value or str(uuid.uuid4())
                elif column == "created_at":
                    value = job.get(column) or _utcnow()
                elif column in {"verified", "promoted", "consent_verified", "robots_txt_ok", "snippet_only", "deep_link_only"}:
                    value = int(bool(value))
                values.append(value)
            placeholders = ",".join("?" for _ in columns)
            conn.execute(
                f"INSERT OR REPLACE INTO posted_jobs ({','.join(columns)}) VALUES ({placeholders})",
                values,
            )
            conn.commit()
            return job
        finally:
            conn.close()


def set_posted_job_flag(uid: str, flag: str, value: bool) -> bool:
    # Whitelist allowed flags to prevent SQL injection
    allowed_flags = {"verified", "promoted"}
    if flag not in allowed_flags:
        raise ValueError(f"Invalid flag: {flag}. Allowed: {allowed_flags}")
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(f"UPDATE posted_jobs SET {flag} = ? WHERE uid = ?", (1 if value else 0, uid))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def update_posted_job(uid: str, updates: Dict[str, Any]) -> bool:
    """Update fields of a posted job. Whitelisted columns only."""
    allowed = {
        "title", "company", "location", "job_type", "work_mode", "category",
        "salary", "description", "url", "source", "posted_date", "skills",
        "website", "contact_email", "status", "expires_at", "seniority_level",
        "experience_min", "experience_max", "benefits", "application_deadline",
        "contact_person", "application_instructions", "equal_opportunity_statement",
        "remote_policy", "relocation_assistance", "visa_sponsorship",
        "screening_questions", "company_size", "company_industry", "company_logo",
        "verified", "promoted",
    }
    with _LOCK:
        conn = _connect()
        try:
            set_clauses = []
            params = []
            for k, v in updates.items():
                if k in allowed:
                    set_clauses.append(f"{k} = ?")
                    params.append(v)
            if not set_clauses:
                return False
            set_clauses.append("updated_at = ?")
            params.append(_utcnow())
            params.append(uid)
            sql = f"UPDATE posted_jobs SET {', '.join(set_clauses)} WHERE uid = ?"
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_posted_job(uid: str) -> bool:
    """Soft-delete a posted job by setting status to 'archived'."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE posted_jobs SET status = 'archived', updated_at = ? WHERE uid = ?",
                (_utcnow(), uid)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def get_posted_job(uid: str) -> Optional[Dict[str, Any]]:
    """Get a single posted job by uid."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM posted_jobs WHERE uid = ?", (uid,)).fetchone()
            if row:
                return dict(row)
            return None
        finally:
            conn.close()


# Employer API Key Management

def add_employer_api_key(company_id: int, name: str, key_hash: str, key_prefix: str,
                          rate_limit: int = 100, expires_at: Optional[str] = None) -> str:
    """Create a new API key for an employer."""
    import uuid
    api_key_id = str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT INTO employer_api_keys
               (id, company_id, name, key_hash, key_prefix, rate_limit, created_at, expires_at)
               VALUES (?,?,?,?,?,?,?,?)""",
                (api_key_id, company_id, name, key_hash, key_prefix, rate_limit, _utcnow(), expires_at))
            conn.commit()
            return api_key_id
        finally:
            conn.close()


def verify_api_key(key_hash: str) -> Optional[Dict[str, Any]]:
    """Verify an API key and return the associated key record."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("""SELECT * FROM employer_api_keys
               WHERE key_hash = ? AND is_active = 1""", (key_hash,)).fetchone()
            if row:
                return dict(row)
            return None
        finally:
            conn.close()


def update_api_key_last_used(key_hash: str) -> None:
    """Update the last_used_at timestamp for an API key."""
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE employer_api_keys SET last_used_at = ? WHERE key_hash = ?",
                        (_utcnow(), key_hash))
            conn.commit()
        finally:
            conn.close()


def revoke_api_key(key_hash: str) -> bool:
    """Revoke an API key."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("UPDATE employer_api_keys SET is_active = 0 WHERE key_hash = ?",
                              (key_hash,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# Employer Job Consent Management

def add_employer_consent(company_name: str, company_domain: str, contact_email: str,
                          consent_type: str, source_url: str,
                          allowed_sources: str = "", notes: str = "",
                          company_id: Optional[int] = None) -> str:
    """Record employer consent for job aggregation."""
    import uuid
    consent_id = str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT INTO employer_job_consent
               (id, company_id, company_name, company_domain, contact_email,
                consent_type, consent_date, source_url, allowed_sources, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (consent_id, company_id, company_name, company_domain, contact_email,
                 consent_type, _utcnow(), source_url, allowed_sources, notes))
            conn.commit()
            return consent_id
        finally:
            conn.close()


def get_employer_consent(company_domain: str) -> Optional[Dict[str, Any]]:
    """Get the latest consent record for a company domain."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("""SELECT * FROM employer_job_consent
               WHERE company_domain = ? AND consent_type = 'explicit'
               AND (revoked_date = '' OR revoked_date IS NULL)
               ORDER BY consent_date DESC LIMIT 1""", (company_domain,)).fetchone()
            if row:
                return dict(row)
            return None
        finally:
            conn.close()


def revoke_consent(company_domain: str) -> bool:
    """Revoke employer consent."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("""UPDATE employer_job_consent
               SET consent_type = 'revoked', revoked_date = ?
               WHERE company_domain = ? AND consent_type = 'explicit'""",
                (_utcnow(), company_domain))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# Employer Removal Request Management

def add_removal_request(company_name: str, company_domain: str, contact_email: str,
                         job_uid: str, request_type: str, reason: str = "") -> str:
    """Create a removal request (right to be forgotten / opt-out)."""
    import uuid
    request_id = str(uuid.uuid4())
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("""INSERT INTO employer_removal_requests
               (id, company_name, company_domain, contact_email, job_uid,
                request_type, requested_at)
               VALUES (?,?,?,?,?,?,?)""",
                (request_id, company_name, company_domain, contact_email,
                 job_uid, request_type, _utcnow(), reason))
            conn.commit()
            return request_id
        finally:
            conn.close()


def get_pending_removal_requests() -> List[Dict[str, Any]]:
    """Get all pending removal requests."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("""SELECT * FROM employer_removal_requests
               WHERE status = 'pending' ORDER BY requested_at DESC""").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def process_removal_request(request_id: str, status: str, processed_by: str) -> bool:
    """Process a removal request (approve/reject)."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("""UPDATE employer_removal_requests
               SET status = ?, processed_at = ?, processed_by = ?
               WHERE id = ? AND status = 'pending'""",
                (status, _utcnow(), processed_by, request_id))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def apply_removal_request(request_id: str) -> bool:
    """Apply an approved removal request - remove jobs from the database."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM employer_removal_requests WHERE id = ?",
                              (request_id,)).fetchone()
            if not row:
                return False
            
            row_dict = dict(row)
            job_uid = row_dict.get("job_uid", "")
            company_domain = row_dict.get("company_domain", "")
            request_type = row_dict.get("request_type", "")
            
            if request_type == "remove_all":
                # Remove all jobs from this domain
                conn.execute("""UPDATE posted_jobs
                   SET status = 'archived', updated_at = ?
                   WHERE source_url LIKE ? OR company LIKE ?""",
                    (_utcnow(), f"%{company_domain}%", f"%{company_domain}%"))
            elif request_type == "remove_job" and job_uid:
                conn.execute("""UPDATE posted_jobs
                   SET status = 'archived', updated_at = ?
                   WHERE uid = ?""", (_utcnow(), job_uid))
            elif request_type == "pause":
                conn.execute("""UPDATE posted_jobs
                   SET status = 'paused', updated_at = ?
                   WHERE source_url LIKE ? OR company LIKE ?""",
                    (_utcnow(), f"%{company_domain}%", f"%{company_domain}%"))
            elif request_type == "resume":
                conn.execute("""UPDATE posted_jobs
                   SET status = 'active', updated_at = ?
                   WHERE source_url LIKE ? OR company LIKE ?""",
                    (_utcnow(), f"%{company_domain}%", f"%{company_domain}%"))
            
            conn.commit()
            return True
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
                    provider=updates.get("provider", "hireco"), headline=updates.get("headline", ""),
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


# ============================================================
# Extended Profile CRUD
# ============================================================

def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    """Get full user profile with extended data."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return None
            user = dict(row)
            # Get experience
            exp_rows = conn.execute(
                "SELECT * FROM user_experience WHERE user_id = ? ORDER BY start_date DESC", (user_id,)
            ).fetchall()
            user["experience"] = [dict(r) for r in exp_rows]
            # Get education
            edu_rows = conn.execute(
                "SELECT * FROM user_education WHERE user_id = ? ORDER BY end_year DESC", (user_id,)
            ).fetchall()
            user["education"] = [dict(r) for r in edu_rows]
            # Get certifications
            cert_rows = conn.execute(
                "SELECT * FROM user_certifications WHERE user_id = ? ORDER BY issue_date DESC", (user_id,)
            ).fetchall()
            user["certifications"] = [dict(r) for r in cert_rows]
            # Get languages
            lang_rows = conn.execute(
                "SELECT * FROM user_languages WHERE user_id = ?", (user_id,)
            ).fetchall()
            user["languages"] = [dict(r) for r in lang_rows]
            return user
        finally:
            conn.close()


def update_user_extended_profile(user_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Update extended profile fields."""
    allowed = (
        "full_name", "headline", "skills", "location", "bio",
        "github_url", "linkedin_url", "twitter_url", "dribbble_url",
        "behance_url", "medium_url", "stackoverflow_url", "portfolio_url",
        "availability", "salary_min", "salary_max", "salary_currency",
        "salary_equity", "preferred_locations", "preferred_job_types",
        "preferred_work_modes", "avatar_url"
    )
    clean = {k: str(v).strip() for k, v in updates.items() if k in allowed}
    if not clean:
        return get_user_by_id(user_id)
    
    with _LOCK:
        conn = _connect()
        try:
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [user_id]
            conn.execute(f"UPDATE users SET {', '.join(set_clauses)}, updated_at = ? WHERE id = ?", values + [user_id])
            conn.commit()
        finally:
            conn.close()
    return get_user_by_id(user_id)


# Experience CRUD
def add_experience(user_id: int, exp: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO user_experience (user_id, company, title, location, description, start_date, end_date, is_current, skills, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, exp.get("company", ""), exp.get("title", ""), exp.get("location", ""),
                 exp.get("description", ""), exp.get("start_date", ""), exp.get("end_date", ""),
                 int(exp.get("is_current", False)), exp.get("skills", ""), now)
            )
            conn.commit()
            exp_id = cur.lastrowid
            return {"id": exp_id, **exp, "created_at": now}
        finally:
            conn.close()


def update_experience(exp_id: int, user_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            # Verify ownership
            row = conn.execute("SELECT id FROM user_experience WHERE id = ? AND user_id = ?", (exp_id, user_id)).fetchone()
            if not row:
                return None
            
            allowed = ("company", "title", "location", "description", "start_date", "end_date", "is_current", "skills")
            clean = {k: str(v).strip() for k, v in updates.items() if k in allowed}
            if not clean:
                return get_experience(exp_id)
            
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [exp_id]
            conn.execute(f"UPDATE user_experience SET {', '.join(set_clauses)}, updated_at = ? WHERE id = ?", values + [exp_id])
            conn.commit()
            return get_experience(exp_id)
        finally:
            conn.close()


def delete_experience(exp_id: int, user_id: int) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM user_experience WHERE id = ? AND user_id = ?", (exp_id, user_id))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def get_experience(exp_id: int) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM user_experience WHERE id = ?", (exp_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def get_user_experiences(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM user_experience WHERE user_id = ? ORDER BY start_date DESC", (user_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# Education CRUD
def add_education(user_id: int, edu: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO user_education (user_id, institution, degree, field_of_study, start_year, end_year, grade, description, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, edu.get("institution", ""), edu.get("degree", ""), edu.get("field_of_study", ""),
                 edu.get("start_year"), edu.get("end_year"), edu.get("grade", ""), edu.get("description", ""), now)
            )
            conn.commit()
            edu_id = cur.lastrowid
            return {"id": edu_id, **edu, "created_at": now}
        finally:
            conn.close()


def get_user_education(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM user_education WHERE user_id = ? ORDER BY end_year DESC", (user_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# Certification CRUD
def add_certification(user_id: int, cert: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO user_certifications (user_id, name, issuer, issue_date, expiry_date, credential_id, credential_url, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, cert.get("name", ""), cert.get("issuer", ""), cert.get("issue_date", ""),
                 cert.get("expiry_date", ""), cert.get("credential_id", ""), cert.get("credential_url", ""), now)
            )
            conn.commit()
            cert_id = cur.lastrowid
            return {"id": cert_id, **cert, "created_at": now}
        finally:
            conn.close()


def get_user_certifications(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM user_certifications WHERE user_id = ? ORDER BY issue_date DESC", (user_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# Language CRUD
def add_language(user_id: int, lang: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO user_languages (user_id, language, proficiency, created_at)
                   VALUES (?, ?, ?, ?)""",
                (user_id, lang.get("language", ""), lang.get("proficiency", "conversational"), now)
            )
            conn.commit()
            lang_id = cur.lastrowid
            return {"id": lang_id, **lang, "created_at": now}
        finally:
            conn.close()


def get_user_languages(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM user_languages WHERE user_id = ?", (user_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# ============================================================
# Resume CRUD
# ============================================================

def add_resume(resume: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            # If this is primary, unset others
            if resume.get("is_primary"):
                conn.execute("UPDATE resumes SET is_primary = 0 WHERE user_id = ?", (resume["user_id"],))
            
            import json
            skills_json = json.dumps(resume.get("skills", []))
            categories_json = json.dumps(resume.get("skill_categories", {}))
            
            conn.execute(
                """INSERT INTO resumes (id, user_id, version, filename, file_type, file_path, extracted_text, skills, suggested_role,
                   experience_years, seniority, skill_categories, is_primary, is_public, share_token, share_expires, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (resume.get("id"), resume["user_id"], resume.get("version", 1), resume.get("filename", ""),
                 resume.get("file_type", ""), resume.get("file_path", ""), resume.get("extracted_text", ""),
                 skills_json, resume.get("suggested_role", ""), resume.get("experience_years", 0),
                 resume.get("seniority", ""), categories_json, int(resume.get("is_primary", False)),
                 int(resume.get("is_public", False)), resume.get("share_token"), resume.get("share_expires"), now)
            )
            conn.commit()
            return resume
        finally:
            conn.close()


def get_resume(resume_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
            if row:
                resume = dict(row)
                import json
                resume["skills"] = json.loads(resume["skills"]) if resume["skills"] else []
                resume["skill_categories"] = json.loads(resume["skill_categories"]) if resume["skill_categories"] else {}
                return resume
            return None
        finally:
            conn.close()


def get_user_resumes(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM resumes WHERE user_id = ? ORDER BY is_primary DESC, created_at DESC", (user_id,)).fetchall()
            resumes = []
            import json
            for row in rows:
                r = dict(row)
                r["skills"] = json.loads(r["skills"]) if r["skills"] else []
                r["skill_categories"] = json.loads(r["skill_categories"]) if r["skill_categories"] else {}
                resumes.append(r)
            return resumes
        finally:
            conn.close()


def update_resume(resume_id: str, user_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT id FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone()
            if not row:
                return None
            
            allowed = ("filename", "extracted_text", "skills", "suggested_role", "experience_years",
                      "seniority", "skill_categories", "is_primary", "is_public", "share_token", "share_expires")
            clean = {}
            import json
            for k, v in updates.items():
                if k in allowed:
                    if k in ("skills", "skill_categories"):
                        clean[k] = json.dumps(v)
                    else:
                        clean[k] = v
            
            if not clean:
                return get_resume(resume_id)
            
            # Handle is_primary
            if clean.get("is_primary"):
                conn.execute("UPDATE resumes SET is_primary = 0 WHERE user_id = ?", (user_id,))
            
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [resume_id]
            conn.execute(f"UPDATE resumes SET {', '.join(set_clauses)}, updated_at = ? WHERE id = ?", values + [resume_id])
            conn.commit()
            return get_resume(resume_id)
        finally:
            conn.close()


def delete_resume(resume_id: str, user_id: int) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def increment_resume_view(resume_id: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE resumes SET view_count = view_count + 1 WHERE id = ?", (resume_id,))
            conn.commit()
            return True
        finally:
            conn.close()


def increment_resume_download(resume_id: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE resumes SET download_count = download_count + 1 WHERE id = ?", (resume_id,))
            conn.commit()
            return True
        finally:
            conn.close()


def get_resume_by_share_token(token: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM resumes WHERE share_token = ? AND (share_expires IS NULL OR share_expires > ?)",
                (token, _utcnow())
            ).fetchone()
            if row:
                resume = dict(row)
                import json
                resume["skills"] = json.loads(resume["skills"]) if resume["skills"] else []
                resume["skill_categories"] = json.loads(resume["skill_categories"]) if resume["skill_categories"] else {}
                return resume
            return None
        finally:
            conn.close()


# ============================================================
# Job Application CRUD
# ============================================================

def add_job_application(app: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO job_applications (id, job_uid, job_title, company, candidate_id, resume_id, cover_letter, status, stage, source, applied_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (app.get("id"), app.get("job_uid"), app.get("job_title"), app.get("company"),
                 app.get("candidate_id"), app.get("resume_id"), app.get("cover_letter", ""),
                 app.get("status", "applied"), app.get("stage", "applied"), app.get("source", "direct"),
                 now, now)
            )
            conn.commit()
            return app
        finally:
            conn.close()


def get_job_application(app_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM job_applications WHERE id = ?", (app_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def get_job_applications_by_job(job_uid: str) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM job_applications WHERE job_uid = ? ORDER BY applied_at DESC", (job_uid,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_job_applications_by_candidate(candidate_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM job_applications WHERE candidate_id = ? ORDER BY applied_at DESC", (candidate_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def update_job_application(app_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT id FROM job_applications WHERE id = ?", (app_id,)).fetchone()
            if not row:
                return None
            
            allowed = ("status", "stage", "notes", "employer_rating", "employer_feedback")
            clean = {k: str(v).strip() for k, v in updates.items() if k in allowed}
            if not clean:
                return get_job_application(app_id)
            
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [app_id]
            conn.execute(f"UPDATE job_applications SET {', '.join(set_clauses)}, updated_at = ? WHERE id = ?", values + [app_id])
            conn.commit()
            return get_job_application(app_id)
        finally:
            conn.close()


# ============================================================
# Interview CRUD
# ============================================================

def add_interview(interview: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            import json
            interviewers_json = json.dumps(interview.get("interviewers", []))
            
            conn.execute(
                """INSERT INTO interviews (id, application_id, type, scheduled_at, duration_min, timezone, meeting_link, location, interviewers, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (interview.get("id"), interview.get("application_id"), interview.get("type", "video"),
                 interview.get("scheduled_at"), interview.get("duration_min", 60),
                 interview.get("timezone", "UTC"), interview.get("meeting_link", ""),
                 interview.get("location", ""), interviewers_json, interview.get("status", "scheduled"), now)
            )
            conn.commit()
            return interview
        finally:
            conn.close()


def get_interviews_by_application(application_id: str) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM interviews WHERE application_id = ? ORDER BY scheduled_at", (application_id,)).fetchall()
            interviews = []
            import json
            for row in rows:
                i = dict(row)
                i["interviewers"] = json.loads(i["interviewers"]) if i["interviewers"] else []
                interviews.append(i)
            return interviews
        finally:
            conn.close()


def update_interview(interview_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT id FROM interviews WHERE id = ?", (interview_id,)).fetchone()
            if not row:
                return None
            
            allowed = ("type", "scheduled_at", "duration_min", "timezone", "meeting_link", "location", "interviewers", "status", "feedback", "rating")
            clean = {}
            import json
            for k, v in updates.items():
                if k in allowed:
                    if k == "interviewers":
                        clean[k] = json.dumps(v)
                    else:
                        clean[k] = v
            
            if not clean:
                return get_interview(interview_id)
            
            set_clauses = [f"{k} = ?" for k in clean.keys()]
            values = list(clean.values()) + [interview_id]
            conn.execute(f"UPDATE interviews SET {', '.join(set_clauses)}, updated_at = ? WHERE id = ?", values + [interview_id])
            conn.commit()
            
            # Fetch updated
            row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
            if row:
                i = dict(row)
                i["interviewers"] = json.loads(i["interviewers"]) if i["interviewers"] else []
                return i
            return None
        finally:
            conn.close()


def get_interview(interview_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
            if row:
                i = dict(row)
                import json
                i["interviewers"] = json.loads(i["interviewers"]) if i["interviewers"] else []
                return i
            return None
        finally:
            conn.close()


# ============================================================
# Company CRUD
# ============================================================

def add_company(company: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    import re
    # Generate slug from name
    slug = re.sub(r'[^a-z0-9]+', '-', company["name"].lower()).strip('-')
    # Ensure unique
    with _LOCK:
        conn = _connect()
        try:
            import json
            # Check if slug exists
            existing = conn.execute("SELECT id FROM companies WHERE slug = ?", (slug,)).fetchone()
            if existing:
                slug = f"{slug}-{uuid.uuid4().hex[:6]}"
            
            benefits_json = json.dumps(company.get("benefits", []))
            culture_json = json.dumps(company.get("culture", []))
            tech_stack_json = json.dumps(company.get("tech_stack", []))
            
            cur = conn.execute(
                """INSERT INTO companies (name, slug, description, logo_url, banner_url, website, linkedin, twitter, github,
                   size, industry, founded_year, headquarters, benefits, culture, tech_stack, is_verified, is_published, owner_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (company.get("name"), slug, company.get("description", ""), company.get("logo_url", ""),
                 company.get("banner_url", ""), company.get("website", ""), company.get("linkedin", ""),
                 company.get("twitter", ""), company.get("github", ""), company.get("size", ""),
                 company.get("industry", ""), company.get("founded_year"), company.get("headquarters", ""),
                 benefits_json, culture_json, tech_stack_json, int(company.get("is_verified", False)),
                 int(company.get("is_published", False)), company.get("owner_id"), now)
            )
            conn.commit()
            company["id"] = cur.lastrowid
            company["slug"] = slug
            return company
        finally:
            conn.close()


def get_company(company_id: int) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
            if row:
                company = dict(row)
                import json
                company["benefits"] = json.loads(company["benefits"]) if company["benefits"] else []
                company["culture"] = json.loads(company["culture"]) if company["culture"] else []
                company["tech_stack"] = json.loads(company["tech_stack"]) if company["tech_stack"] else []
                return company
            return None
        finally:
            conn.close()


def get_company_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
            if row:
                company = dict(row)
                import json
                company["benefits"] = json.loads(company["benefits"]) if company["benefits"] else []
                company["culture"] = json.loads(company["culture"]) if company["culture"] else []
                company["tech_stack"] = json.loads(company["tech_stack"]) if company["tech_stack"] else []
                return company
            return None
        finally:
            conn.close()


def get_user_companies(user_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM companies WHERE owner_id = ?", (user_id,)).fetchall()
            companies = []
            import json
            for row in rows:
                c = dict(row)
                c["benefits"] = json.loads(c["benefits"]) if c["benefits"] else []
                c["culture"] = json.loads(c["culture"]) if c["culture"] else []
                c["tech_stack"] = json.loads(c["tech_stack"]) if c["tech_stack"] else []
                companies.append(c)
            return companies
        finally:
            conn.close()


def add_company_member(company_id: int, user_id: int, role: str = "member") -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                """INSERT INTO company_members (company_id, user_id, role, joined_at)
                   VALUES (?, ?, ?, ?)""",
                (company_id, user_id, role, now)
            )
            conn.commit()
            return {"id": cur.lastrowid, "company_id": company_id, "user_id": user_id, "role": role, "joined_at": now}
        finally:
            conn.close()


def get_company_members(company_id: int) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                """SELECT cm.*, u.full_name, u.email, u.avatar_url, u.headline
                   FROM company_members cm
                   JOIN users u ON cm.user_id = u.id
                   WHERE cm.company_id = ?""", (company_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# ============================================================
# Notification CRUD
# ============================================================

def add_notification(notification: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            import json
            data_json = json.dumps(notification.get("data", {}))
            
            conn.execute(
                """INSERT INTO notifications (id, user_id, type, title, message, data, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (notification.get("id"), notification["user_id"], notification["type"],
                 notification["title"], notification["message"], data_json, now)
            )
            conn.commit()
            return notification
        finally:
            conn.close()


def get_user_notifications(user_id: int, unread_only: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            if unread_only:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? AND is_read = 0 ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit)
                ).fetchall()
            notifications = []
            import json
            for row in rows:
                n = dict(row)
                n["data"] = json.loads(n["data"]) if n["data"] else {}
                notifications.append(n)
            return notifications
        finally:
            conn.close()


def mark_notification_read(notification_id: str, user_id: int) -> bool:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE notifications SET is_read = 1, read_at = ? WHERE id = ? AND user_id = ?",
                (now, notification_id, user_id)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def mark_all_notifications_read(user_id: int) -> int:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE notifications SET is_read = 1, read_at = ? WHERE user_id = ? AND is_read = 0",
                (now, user_id)
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


# ============================================================
# Analytics
# ============================================================

def track_analytics_event(event: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            import json
            data_json = json.dumps(event.get("event_data", {}))
            
            conn.execute(
                """INSERT INTO analytics_events (id, user_id, event_type, event_data, session_id, ip_address, user_agent, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (event.get("id"), event.get("user_id"), event["event_type"],
                 data_json, event.get("session_id", ""), event.get("ip_address", ""),
                 event.get("user_agent", ""), now)
            )
            conn.commit()
            return event
        finally:
            conn.close()


# ============================================================
# Message Attachments
# ============================================================

def add_message_attachment(attachment: Dict[str, Any]) -> Dict[str, Any]:
    now = _utcnow()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO message_attachments (id, message_id, filename, file_type, file_size, file_path, thumbnail, uploaded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (attachment.get("id"), attachment["message_id"], attachment["filename"],
                 attachment["file_type"], attachment["file_size"], attachment["file_path"],
                 attachment.get("thumbnail", ""), attachment["uploaded_by"], now)
            )
            conn.commit()
            return attachment
        finally:
            conn.close()


def get_message_attachments(message_id: str) -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM message_attachments WHERE message_id = ?", (message_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_message_attachment(attachment_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM message_attachments WHERE id = ?", (attachment_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def delete_message_attachment(attachment_id: str, user_id: Optional[int] = None) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            if user_id is not None:
                cur = conn.execute("DELETE FROM message_attachments WHERE id = ? AND uploaded_by = ?", (attachment_id, user_id))
            else:
                cur = conn.execute("DELETE FROM message_attachments WHERE id = ?", (attachment_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def prune_old_user_resumes(user_id: int, max_keep: int = 2) -> List[Dict[str, Any]]:
    """
    Finds and deletes older resumes for a user exceeding max_keep (preserving primary resume).
    Returns list of deleted resume records so their physical files can be unlinked from storage.
    """
    deleted_records = []
    with _LOCK:
        conn = _connect()
        try:
            # Order non-primary resumes oldest first
            rows = conn.execute(
                "SELECT * FROM resumes WHERE user_id = ? ORDER BY is_primary DESC, created_at DESC",
                (user_id,)
            ).fetchall()
            all_resumes = [dict(r) for r in rows]
            if len(all_resumes) > max_keep:
                # Keep top `max_keep` (primary + latest), prune the rest
                to_delete = all_resumes[max_keep:]
                for item in to_delete:
                    conn.execute("DELETE FROM resumes WHERE id = ?", (item["id"],))
                    deleted_records.append(item)
                conn.commit()
        finally:
            conn.close()
    return deleted_records


def prune_stale_login_activity(retention_days: int = 30) -> int:
    """Purge login activity logs older than retention_days (both local SQLite and Supabase)."""
    local_count = 0
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "DELETE FROM login_activity WHERE logged_at < date('now', ?)",
                (f"-{retention_days} days",)
            )
            conn.commit()
            local_count = cur.rowcount
        except Exception as e:
            logger.warning("Error pruning local login_activity: %s", e)
        finally:
            conn.close()

    if _supabase_client:
        try:
            from datetime import datetime, timezone, timedelta
            cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
            _supabase_client.table("login_activity").delete().lt("logged_at", cutoff).execute()
        except Exception as e:
            logger.warning("Error pruning Supabase login_activity: %s", e)

    return local_count


def prune_expired_refresh_tokens() -> int:
    """Purge expired and revoked JWT refresh tokens to prevent auth table bloat."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "DELETE FROM refresh_tokens WHERE expires_at < datetime('now') OR revoked_at IS NOT NULL"
            )
            conn.commit()
            return cur.rowcount
        except Exception:
            # Table might not exist yet if only using raw SQLite schema
            return 0
        finally:
            conn.close()



