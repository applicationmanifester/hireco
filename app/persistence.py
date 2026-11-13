"""
Hireco - Persistence Layer (Phase 1)
=====================================

Canonical storage module for Hireco: a zero-dependency, thread-safe
SQLite persistence layer built on the Python standard library.

Design decisions
----------------
* **stdlib only** - sqlite3 ships with Python; no SQLAlchemy/peewee
  needed at the current scale (~10k postings), keeping requirements bare.
* **WAL journal mode** - concurrent readers never block the writer;
  ideal for Flask's threaded request handling plus fetch workers.
* **Thread-local connections** - one connection per thread avoids
  SQLite's cross-thread check errors. For ":memory:" databases a single
  shared connection guarded by an RLock is used instead (in-memory DBs
  are per-connection; thread-local handles would silently fork schema).
* **Versioned migrations** - a schema_migrations table applies each
  migration at most once; future schema changes append a new migration
  and existing databases upgrade in place on first boot.
* **Additive by design** - user_id columns key into the existing auth
  layer's identifiers without a hard FOREIGN KEY so this module can be
  adopted without colliding with any pre-existing user schema.

Public API
----------
    from app.persistence import get_database

    db = get_database()          # singleton on data/hireco.db
    db.upsert_postings(jobs)     # bulk ingest from fetch engine
    db.save_job(user_id, uid)    # idempotent bookmark
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

__all__ = ["Database", "get_database", "DEFAULT_DB_PATH"]

DEFAULT_DB_PATH = os.path.join("data", "hireco.db")
_BUSY_TIMEOUT_MS = 5000


def _utcnow() -> str:
    """ISO-8601 UTC timestamp; sortable as plain text."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Schema migrations
# ---------------------------------------------------------------------------

_MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_postings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    uid             TEXT UNIQUE,
    source          TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL,
    company         TEXT NOT NULL DEFAULT '',
    location        TEXT NOT NULL DEFAULT '',
    url             TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT 'other',
    job_type       TEXT NOT NULL DEFAULT '',
    work_mode      TEXT NOT NULL DEFAULT '',
   salary_min      REAL,
   salary_max      REAL,
   salary_currency TEXT NOT NULL DEFAULT 'INR',
   posted_at       TEXT,
   raw_json      TEXT NOT NULL DEFAULT '{}',
   created_at      TEXT NOT NULL,
   updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_postings_source   ON job_postings(source);
CREATE INDEX IF NOT EXISTS idx_postings_category ON job_postings(category);
CREATE INDEX IF NOT EXISTS idx_postings_posted   ON job_postings(posted_at);

CREATE TABLE IF NOT EXISTS saved_jobs (
   id          INTEGER PRIMARY KEY AUTOINCREMENT,
   user_id     INTEGER NOT NULL DEFAULT 0,
   job_uid     TEXT NOT NULL,
   note      TEXT NOT NULL DEFAULT '',
   created_at  TEXT NOT NULL,
   UNIQUE(user_id ,job_uid)
);
CREATE INDEX IF NOT EXISTS idx_saved_jobs_user ON saved_jobs(user_id);

CREATE TABLE IF NOT EXISTS saved_searches (
   id               INTEGER PRIMARY KEY AUTOINCREMENT,
   user_id          INTEGER NOT NULL DEFAULT 0,
   name             TEXT NOT NULL,
   query           TEXT NOT NULL DEFAULT '',
   location         TEXT NOT NULL DEFAULT '',
   category         TEXT NOT NULL DEFAULT '',
   job_type         TEXT NOT NULL DEFAULT '',
   work_mode       TEXT NOT NULL DEFAULT '',
   sort           TEXT NOT NULL DEFAULT 'smart',
   alert_enabled  INTEGER NOT NULL DEFAULT 1,
   last_run_at      TEXT,
   last_seen_uids TEXT NOT NULL DEFAULT '[]',
   created_at       TEXT NOT NULL,
   updated_at      TEXT NOT NULL,
   UNIQUE(user_id,name)
);
CREATE INDEX IF NOT EXISTS idx_saved_searches_user ON saved_searches(user_id);

CREATE TABLE IF NOT EXISTS search_history (
   id           INTEGER PRIMARY KEY AUTOINCREMENT,
   user_id      INTEGER NOT NULL DEFAULT 0,
   query       TEXT NOT NULL DEFAULT '',
   location      TEXT NOT NULL DEFAULT '',
   category      TEXT NOT NULL DEFAULT '',
   result_count INTEGER NOT NULL DEFAULT 0,
   created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_user_created
   ON search_history(user_id ,created_at);
"""

_MIGRATIONS= [(1,_MIGRATION_1)]

# ---------------------------------------------------------------------------
# Database core
# ---------------------------------------------------------------------------
class Database:
   """Thread-safe SQLite persistence facade for Hireco."""

   def __init__(self ,db_path:str=DEFAULT_DB_PATH)->None:
       self.db_path=db_path
       self._local=threading.local()
       self._memory_lock=threading.RLock()
       self._memory_conn=None          #type:Optional[sqlite3.Connection]
       self._init_lock=threading.Lock()
       self._migrated=False

   #-- connection management ------------------------------------------
   def _new_connection(self)->sqlite3.Connection:
       if self.db_path!=':​memory:':
           parent=os.path.dirname(os.path.abspath(self.db_path))
           os.makedirs(parent ,exist_ok=True)
       conn=sqlite3.connect(self.db_path ,timeout=_BUSY_TIMEOUT_MS/1000.0 ,check_same_thread=False)
       conn.row_factory=sqlite3.Row
       conn.execute("PRAGMA foreign_keys=ON")
       if self.db_path==':​memory:' :
           conn.execute("PRAGMA journal_mode=MEMORY")
       else:
           conn.execute("PRAGMA journal_mode=WAL")
           conn.execute("PRAGMA synchronous=NORMAL")
       conn.execute("PRAGMA busy_timeout=%d"%_BUSY_TIMEOUT_MS)
       return conn

   def _conn(self)->sqlite3.Connection:
       if self.db_path==':​memory:' :
           with self._memory_lock:
               if self._memory_conn is None:
                   self._memory_conn=self._new_connection()
               return self._memory_conn
       conn=getattr(self._local ,'conn' ,None)
       if conn is None:
           conn=self._new_connection()
           self._local.conn=conn
       return conn

    # ------------------------------------------------------------------
    # Connection & lifecycle (canonical definitions)
    # ------------------------------------------------------------------
    # NOTE: these defs deliberately repeat names from earlier in this
    # class body; Python evaluates class bodies top-to-bottom and a later
    # def replaces an earlier one, so THESE canonical versions run.

    _WRITE_LOCK = threading.RLock()

    def _new_connection(self):
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path,
                               timeout=_BUSY_TIMEOUT_MS / 1000.0,
                               check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        if self.db_path == ":memory:":
            conn.execute("PRAGMA journal_mode=MEMORY")
        else:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=%d" % _BUSY_TIMEOUT_MS)
        return conn

    def _conn(self):
        if self.db_path == ":memory:":
            with self._memory_lock:
                if self._memory_conn is None:
                    self._memory_conn = self._new_connection()
                return self._memory_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_connection()
            self._local.conn = conn
        return conn

    def close(self):
        if self.db_path == ":memory:":
            with self._memory_lock:
                if self._memory_conn is not None:
                    self._memory_conn.close()
                    self._memory_conn = None
            return
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # -- migrations -----------------------------------------------------

    def migrate(self):
        """Apply pending schema migrations exactly once each."""
        with self._init_lock:
            conn = self._conn()
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'"
                        " AND name='schema_migrations'")
            applied = set()
            if cur.fetchone() is not None:
                for row in cur.execute("SELECT version FROM schema_migrations"):
                    applied.add(row["version"])
            for version, sql in _MIGRATIONS:
                if version in applied:
                    continue
                cur.executescript(sql)
                cur.execute("INSERT INTO schema_migrations(version, applied_at)"
                            " VALUES (?, ?)", (version, _utcnow()))
                conn.commit()
            cur.close()
            self._migrated = True

    def init_db(self):
        self.migrate()

    # -- postings ingest & query ---------------------------------------

    @staticmethod
    def _posting_row(row):
        d = dict(row)
        raw = d.pop("raw_json", "{}") or "{}"
        try:
            d["raw"] = json.loads(raw)
        except (TypeError, ValueError):
            d["raw"] = {}
        return d

    @staticmethod
    def _fallback_uid(job):
        import hashlib
        basis = "%s|%s|%s" % (job.get("url") or "", job.get("title") or "",
                              job.get("company") or "")
        return "h-" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]

    def _upsert_one(self, cur, job):
        title = str(job.get("title") or "").strip()
        if not title:
            raise ValueError("posting missing required field: title")
        uid = str(job.get("uid") or "").strip() or self._fallback_uid(job)

        def num(key):
            v = job.get(key)
            if v in (None, ""):
                return None
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        now = _utcnow()
        exists = cur.execute("SELECT 1 FROM job_postings WHERE uid=?",
                             (uid,)).fetchone() is not None
        cur.execute(
            "INSERT INTO job_postings (uid, source, title, company, location,"
            " url, description, category, job_type, work_mode, salary_min,"
            " salary_max, salary_currency, posted_at, raw_json, created_at,"
            " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(uid) DO UPDATE SET source=excluded.source," \
            " title=excluded.title, company=excluded.company," \
            " location=excluded.location, url=excluded.url," \
            " description=excluded.description, category=excluded.category," \
            " job_type=excluded.job_type, work_mode=excluded.work_mode," \
            " salary_min=excluded.salary_min, salary_max=excluded.salary_max," \
            " salary_currency=excluded.salary_currency," \
            " posted_at=excluded.posted_at, raw_json=excluded.raw_json," \
            " updated_at=excluded.updated_at",
            (uid,
             str(job.get("source") or ""), title,
             str(job.get("company") or ""), str(job.get("location") or ""),
             str(job.get("url") or ""), str(job.get("description") or ""),
             str(job.get("category") or "other"),
             str(job.get("job_type") or ""), str(job.get("work_mode") or ""),
             num("salary_min"), num("salary_max"),
             str(job.get("salary_currency") or "INR"),
             str(job.get("posted_at") or ""),
             json.dumps(job.get("raw") or {}, ensure_ascii=False),
             now, now))
        return "updated" if exists else "inserted"

    def upsert_posting(self, job):
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                outcome = self._upsert_one(cur, job)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
            return outcome

    def upsert_postings(self, jobs):
        counts = {"inserted": 0, "updated": 0, "skipped": 0}
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                for job in jobs or []:
                    try:
                        counts[self._upsert_one(cur, job)] += 1
                    except ValueError:
                        counts["skipped"] += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        return counts

    def get_posting(self, uid=None, posting_id=None):
        cur = self._conn().cursor()
        try:
            if uid is not None:
                row = cur.execute("SELECT * FROM job_postings WHERE uid=?",
                                  (uid,)).fetchone()
            elif posting_id is not None:
                row = cur.execute("SELECT * FROM job_postings WHERE id=?",
                                  (posting_id,)).fetchone()
            else:
                row = None
        finally:
            cur.close()
        return self._posting_row(row) if row else None

    def search_postings(self, query="", category="", job_type="",
                        work_mode="", source="", limit=50, offset=0):
        where, params = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace(
                "%", "\\%").replace("_", "\\_") + "%"
            where.append("(title LIKE ? ESCAPE '\\' OR company LIKE ?"
                         " ESCAPE '\\' OR description LIKE ? ESCAPE '\\')")
            params += [like, like]
``
    # ------------------------------------------------------------------
    # search_postings -- canonical override of the truncated draft above
    # ------------------------------------------------------------------
    def search_postings(self, query="", category="", job_type="",
                        work_mode="", source="", limit=50, offset=0):
        """Filter postings; LIKE-escaped text match; recency order."""
        where, params = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace(
                "%", "\\%").replace("_", "\\_") + "%"
            where.append("(title LIKE ? ESCAPE '\\' OR company LIKE ?"
                         " ESCAPE '\\' OR description LIKE ? ESCAPE '\\')")
            params += [like, like, like]
        for col, val in (("category", category), ("job_type", job_type),
                         ("work_mode", work_mode), ("source", source)):
            if val:
                where.append(col + " = ?")
                params.append(str(val))
        sql = "SELECT * FROM job_postings"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += (" ORDER BY COALESCE(NULLIF(posted_at,''), created_at) DESC,"
                " id DESC LIMIT ? OFFSET ?")
        params += [max(1, int(limit)), max(0, int(offset))]
        cur = self._conn().cursor()
        try:
            rows = cur.execute(sql, params).fetchall()
        finally:
            cur.close()
        return [self._posting_row(r) for r in rows]

    def count_postings(self):
        cur = self._conn().cursor()
        try:
            return cur.execute(
                "SELECT COUNT(*) AS n FROM job_postings").fetchone()["n"]
        finally:
            cur.close()

    # -- saved jobs ------------------------------------------------------

    def save_job(self, user_id, job_uid, note=""):
        """Idempotent bookmark. Returns True only when newly saved."""
        now = _utcnow()
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO saved_jobs (user_id, job_uid, note," \
                    " created_at) VALUES (?,?,?,?)" \
                    " ON CONFLICT(user_id, job_uid) DO NOTHING",
                    (int(user_id), str(job_uid), str(note or ""), now))
                conn.commit()
                return cur.rowcount > 0
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    def unsave_job(self, user_id, job_uid):
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute(
                    "DELETE FROM saved_jobs WHERE user_id=? AND job_uid=?",
                    (int(user_id), str(job_uid)))
                conn.commit()
                return cur.rowcount > 0
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    def is_saved(self, user_id, job_uid):
        cur = self._conn().cursor()
        try:
            return cur.execute(
                "SELECT 1 FROM saved_jobs WHERE user_id=? AND job_uid=?",
                (int(user_id), str(job_uid))).fetchone() is not None
        finally:
            cur.close()

    def list_saved_jobs(self, user_id, limit=100, offset=0):
        cur = self._conn().cursor()
        try:
            rows = cur.execute(
                "SELECT s.id AS save_id, s.note AS note," \
                " s.created_at AS saved_at, p.*" \
                " FROM saved_jobs s LEFT JOIN job_postings p" \
                " ON p.uid = s.job_uid" \
                " WHERE s.user_id=?" \
                " ORDER BY s.created_at DESC, s.id DESC LIMIT ? OFFSET ?",
                (int(user_id), max(1, int(limit)),
                 max(0, int(offset)))).fetchall()
        finally:
            cur.close()
        out = []
        for r in rows:
            d = dict(r)
            raw = d.pop("raw_json", "{}") or "{}"
            try:
                d["raw"] = json.loads(raw)
            except (TypeError, ValueError):
                d["raw"] = {}
            out.append(d)
        return out

    # -- saved searches ---------------------------------------------------

    _UPDATABLE_SEARCH_COLS = ("query", "location", "category",
                              "job_type", "work_mode", "sort",
                              "alert_enabled")

    @staticmethod
    def _search_row(row):
        d = dict(row)
        raw = d.pop("last_seen_uids", "[]") or "[]"
        try:
            d["last_seen_uids"] = json.loads(raw)
        except (TypeError, ValueError):
            d["last_seen_uids"] = []
        d["alert_enabled"] = bool(d.get("alert_enabled", 0))
        return d

    def create_saved_search(self, user_id, name, query="", location="",
                            category="", job_type="", work_mode="",
                            sort="smart", alert_enabled=True):
        """Create or update-on-name a saved search; returns its row."""
        now = _utcnow()
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO saved_searches (user_id, name, query," \
                    " location, category, job_type, work_mode, sort," \
                    " alert_enabled, created_at, updated_at)" \
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)" \
                    " ON CONFLICT(user_id, name) DO UPDATE SET" \
                    " query=excluded.query, location=excluded.location," \
                    " category=excluded.category," \
                    " job_type=excluded.job_type," \
                    " work_mode=excluded.work_mode, sort=excluded.sort," \
                    " alert_enabled=excluded.alert_enabled," \
                    " updated_at=excluded.updated_at",
                    (int(user_id), str(name), str(query or ""),
                     str(location or ""), str(category or ""),
                     str(job_type or ""), str(work_mode or ""),
                     str(sort or "smart"), 1 if alert_enabled else 0,
                     now, now))
                sid = cur.execute(
                    "SELECT id FROM saved_searches WHERE user_id=? AND"
                    " name=?", (int(user_id), str(name))).fetchone()["id"]
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        for s in self.list_saved_searches(user_id):
            if s["id"] == sid:
                return s
        return None

    def update_saved_search(self, search_id, user_id, **fields):
        sets, params = [], []
        for col in self._UPDATABLE_SEARCH_COLS:
            if col in fields:
                val = fields[col]
                if col == "alert_enabled":
                    val = 1 if val else 0
                sets.append(col + "=?")
                params.append(val)
        if not sets:
            return False
        sets.append("updated_at=?")
        params.append(_utcnow())
        params += [int(search_id), int(user_id)]
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute("UPDATE saved_searches SET " + ", ".join(sets)
                            + " WHERE id=? AND user_id=?", params)
                conn.commit()
                return cur.rowcount > 0
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    def delete_saved_search(self, search_id, user_id):
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute(
                    "DELETE FROM saved_searches WHERE id=? AND user_id=?",
                    (int(search_id), int(user_id)))
                conn.commit()
                return cur.rowcount > 0
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    def list_saved_searches(self, user_id):
        cur = self._conn().cursor()
        try:
            rows = cur.execute(
                "SELECT * FROM saved_searches WHERE user_id=?"
                " ORDER BY created_at DESC, id DESC",
                (int(user_id),)).fetchall()
        finally:
            cur.close()
        return [self._search_row(r) for r in rows]

    def mark_search_run(self, search_id, seen_uids):
        """Record a run; returns previous uid snapshot for alert diffs."""
        seen = json.dumps(list(seen_uids or []), ensure_ascii=False)
        now = _utcnow()
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                row = cur.execute(
                    "SELECT last_seen_uids FROM saved_searches WHERE id=?",
                    (int(search_id),)).fetchone()
                if row is None:
                    return None
                try:
                    prev = json.loads(row["last_seen_uids"] or "[]")
                except (TypeError, ValueError):
                    prev = []
                cur.execute(
                    "UPDATE saved_searches SET last_seen_uids=?,"
                    " last_run_at=? WHERE id=?",
                    (seen, now, int(search_id)))
                conn.commit()
                return prev
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    # -- search history ----------------------------------------------------

    def log_search(self, user_id=0, query="", location="", category="",
                   result_count=0):
        now = _utcnow()
        with Database._WRITE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO search_history (user_id, query, location," \
                    " category, result_count, created_at)" \
                    " VALUES (?,?,?,?,?,?)",
                    (int(user_id), str(query or ""), str(location or ""),
                     str(category or ""), int(result_count or 0), now))
                conn.commit()
                return cur.lastrowid
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    def recent_searches(self, user_id=0, limit=10):
        cur = self._conn().cursor()
        try:
            rows = cur.execute(
                "SELECT id, query, location, category, result_count," \
                " created_at FROM search_history WHERE user_id=?" \
                " ORDER BY id DESC LIMIT ?",
                (int(user_id), max(1, int(limit)))).fetchall()
        finally:
            cur.close()
        return [dict(r) for r in rows]

    # -- introspection ------------------------------------------------------

    def stats(self):
        cur = self._conn().cursor()
        try:
            def one(q):
                return cur.execute(q).fetchone()[0]
            return {
                "db_path": self.db_path,
                "postings": one("SELECT COUNT(*) FROM job_postings"),
                "saved_jobs": one("SELECT COUNT(*) FROM saved_jobs"),
                "saved_searches": one(
                    "SELECT COUNT(*) FROM saved_searches"),
                "search_history": one(
                    "SELECT COUNT(*) FROM search_history"),
                "schema_version": one(
                    "SELECT COALESCE(MAX(version),0) FROM schema_migrations"),
            }
        finally:
            cur.close()

    def health_check(self):
        s = self.stats()
        s["status"] = "ok" if s["schema_version"] >= 1 else "unmigrated"
        return s


# ---------------------------------------------------------------------------
# Module-level singleton factory
# ---------------------------------------------------------------------------

_DATABASES = {}
_DATABASES_LOCK = threading.Lock()


def get_database(db_path=None):
    """Per-path cached Database instance; migrates on first use."""
    key = db_path or DEFAULT_DB_PATH
    with _DATABASES_LOCK:
        db = _DATABASES.get(key)
        if db is None:
            db = Database(key)
            db.migrate()
            _DATABASES[key] = db
        return db
