'''
database.py — Hireco persistence layer.

Thread-safe SQLite storage for job postings, saved jobs,
saved searches and search history. Pure standard library
(sqlite3) — zero additional dependencies.

Design notes
------------
* WAL journal mode + busy_timeout   -> safe concurrent readers/writers.
* Thread-local connections          -> one connection per worker thread.
* ':memory:' special case           -> one shared connection guarded by an
  RLock (per-thread conns would silently create separate databases).
* schema_migrations                 -> versioned schema upgrades.
* user_id columns reference the auth layer's user ids WITHOUT a hard FK so
  this module stays additive and conflict-free with app/auth.py.
'''

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = os.path.join('data', 'hireco.db')
_BUSY_TIMEOUT_MS = 5000
_SCHEMA_VERSION = 1

_SCHEMA_STATEMENTS = [
    '''CREATE TABLE IF NOT EXISTS schema_migrations (
           version    INTEGER PRIMARY KEY,
           applied_at TEXT NOT NULL
       )''',
    '''CREATE TABLE IF NOT EXISTS job_postings (
           id              INTEGER PRIMARY KEY AUTOINCREMENT,
           uid             TEXT UNIQUE,
           source          TEXT NOT NULL DEFAULT '',
           title           TEXT NOT NULL DEFAULT '',
           company         TEXT NOT NULL DEFAULT '',
           location        TEXT NOT NULL DEFAULT '',
           url             TEXT NOT NULL DEFAULT '',
           description     TEXT NOT NULL DEFAULT '',
           category        TEXT NOT NULL DEFAULT 'other',
           job_type        TEXT NOT NULL DEFAULT '',
           work_mode       TEXT NOT NULL DEFAULT '',
           salary_min      REAL,
           salary_max      REAL,
           salary_currency TEXT NOT NULL DEFAULT 'INR',
           posted_at       TEXT,
           raw_json        TEXT NOT NULL DEFAULT '{}',
           created_at      TEXT NOT NULL,
           updated_at      TEXT NOT NULL
       )''',
    'CREATE INDEX IF NOT EXISTS idx_postings_source ON job_postings (source)',
    'CREATE INDEX IF NOT EXISTS idx_postings_category ON job_postings (category)',
    'CREATE INDEX IF NOT EXISTS idx_postings_posted_at ON job_postings (posted_at)',
    '''CREATE TABLE IF NOT EXISTS saved_jobs (
           id         INTEGER PRIMARY KEY AUTOINCREMENT,
           user_id    INTEGER NOT NULL DEFAULT 0,
           job_uid    TEXT NOT NULL,
           note       TEXT NOT NULL DEFAULT '',
           created_at TEXT NOT NULL,
           UNIQUE (user_id, job_uid)
       )''',
    'CREATE INDEX IF NOT EXISTS idx_saved_jobs_user ON saved_jobs (user_id)',
    '''CREATE TABLE IF NOT EXISTS saved_searches (
           id             INTEGER PRIMARY KEY AUTOINCREMENT,
           user_id        INTEGER NOT NULL DEFAULT 0,
           name           TEXT NOT NULL,
           query          TEXT NOT NULL DEFAULT '',
           location       TEXT NOT NULL DEFAULT '',
           category       TEXT NOT NULL DEFAULT '',
           job_type       TEXT NOT NULL DEFAULT '',
           work_mode      TEXT NOT NULL DEFAULT '',
           sort           TEXT NOT NULL DEFAULT 'smart',
           alert_enabled  INTEGER NOT NULL DEFAULT 1,
           last_run_at    TEXT,
           last_seen_uids TEXT NOT NULL DEFAULT '[]',
           created_at     TEXT NOT NULL,
           updated_at     TEXT NOT NULL
       )''',
    'CREATE INDEX IF NOT EXISTS idx_saved_searches_user ON saved_searches (user_id)',
    '''CREATE TABLE IF NOT EXISTS search_history (
           id           INTEGER PRIMARY KEY AUTOINCREMENT,
           user_id      INTEGER NOT NULL DEFAULT 0,
           query        TEXT NOT NULL DEFAULT '',
           location     TEXT NOT NULL DEFAULT '',
           category     TEXT NOT NULL DEFAULT '',
           result_count INTEGER NOT NULL DEFAULT 0,
           created_at   TEXT NOT NULL
       )''',
    'CREATE INDEX IF NOT EXISTS idx_history_user_created ON search_history (user_id)',
]


def utc_now_iso() -> str:
    '''UTC timestamp in compact ISO-8601 format.'''
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _to_float(value: Any) -> Optional[float]:
    if value in (None, ''):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Database:
    '''Thread-safe SQLite-backed persistence for Hireco.'''

    _SEARCH_FILTERS = ('query', 'location', 'category',
                       'job_type', 'work_mode', 'sort')

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._local = threading.local()
        self._memory_lock = threading.RLock()
        self._memory_conn: Optional[sqlite3.Connection] = None
        self._is_memory = db_path == ':memory:'
        if not self._is_memory:
            parent = os.path.dirname(os.path.abspath(db_path))
            os.makedirs(parent, exist_ok=True)
        self._apply_schema()

    # ------------------------------------------------ connection management

    @contextmanager
    def _lock(self):
        '''Serialize access only where a single shared connection exists.'''
        if self._is_memory:
            with self._memory_lock:
                yield
        else:
            yield

    def _new_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path,
                               timeout=_BUSY_TIMEOUT_MS / 1000.0)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=%d' % _BUSY_TIMEOUT_MS)
        return conn

    def _get_conn(self) -> sqlite3.Connection:
        if self._is_memory:
            with self._memory_lock:
                if self._memory_conn is None:
                    self._memory_conn = self._new_conn()
                return self._memory_conn
        conn = getattr(self._local, 'conn', None)
        if conn is None:
            conn = self._new_conn()
            self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self):
        '''Atomic unit of work: commit on success, rollback on error.'''
        with self._lock():
            conn = self._get_conn()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _apply_schema(self) -> None:
        with self.transaction() as conn:
            # Ensure the migrations table exists BEFORE probing the version.
            conn.execute(_SCHEMA_STATEMENTS[0])
            row = conn.execute(
                'SELECT MAX(version) AS v FROM schema_migrations').fetchone()
            current_version = row['v'] if row and row['v'] is not None else 0
            if current_version >= _SCHEMA_VERSION:
                return
            for statement in _SCHEMA_STATEMENTS[1:]:
                conn.execute(statement)
            conn.execute(
                'INSERT INTO schema_migrations (version, applied_at) '
                'VALUES (?, ?)', (_SCHEMA_VERSION, utc_now_iso()))

    # -------------------------------------------------------- job postings

    def _upsert_one(self, conn: sqlite3.Connection,
                    job: Dict[str, Any]) -> str:
        '''Insert or update one posting by uid.

        Returns "inserted" or "updated" so callers can count outcomes.
        Missing uids are derived deterministically from source+url+title.
        '''
        if not isinstance(job, dict):
            raise TypeError('job must be a dict')
        source_v = str(job.get('source') or '')
        title_v = str(job.get('title') or '')
        url_v = str(job.get('url') or '')
        uid_v = str(job.get('uid') or job.get('id') or '').strip()
        if not uid_v:
            digest = hashlib.sha256(
                '|'.join([source_v, url_v, title_v]).encode('utf-8'))
            uid_v = 'auto-' + digest.hexdigest()[:16]
        now = utc_now_iso()
        raw_obj = job.get('raw') if isinstance(job.get('raw'), dict) else job
        payload = json.dumps(raw_obj or {}, default=str)
        values = (
            uid_v,
            source_v,
            title_v,
            str(job.get('company') or ''),
            str(job.get('location') or ''),
            url_v,
            str(job.get('description') or ''),
            str(job.get('category') or 'other'),
            str(job.get('job_type') or ''),
            str(job.get('work_mode') or ''),
            _to_float(job.get('salary_min')),
            _to_float(job.get('salary_max')),
            str(job.get('salary_currency') or 'INR'),
            (job.get('posted_at') and str(job.get('posted_at'))) or None,
            payload,
        )
        existing = conn.execute(
            'SELECT id FROM job_postings WHERE uid = ?',
            (uid_v,)).fetchone()
        if existing is None:
            conn.execute(
                '''INSERT INTO job_postings (
                       uid, source, title, company, location, url,
                       description, category, job_type, work_mode,
                       salary_min, salary_max, salary_currency,
                       posted_at, raw_json,
                       created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                           ?)''',
                values + ())
``