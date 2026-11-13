"""
Job Fetching Algorithm — Hireco
================================

Production-grade orchestration layer on top of the individual scrapers.

"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
import hashlib
import json
import logging
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from datetime import datetime
from datetime import timezone

from .aggregator import SCRAPERS as LIVE_SCRAPER_CLASSES
from .base import BaseScraper

try:
    from .demo import DemoScraper
    DEMO_AVAILABLE = True
except Exception:
    DemoScraper = None
    DEMO_AVAILABLE = False

from app.ranking import rank_jobs

logger = logging.getLogger(__name__)

DEFAULT_CACHE_TTL = 1800
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_BASE = 1.0
DEFAULT_TIMEOUT_PER_SOURCE = 25.0
DEFAULT_MAX_WORKERS = 8
CIRCUIT_FAILURE_THRESHOLD = 3
CIRCUIT_RESET_TIMEOUT = 300
RATE_LIMIT_PER_SOURCE = 1.0
RATE_LIMIT_BURST = 2

class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Stops sending requests to a source that keeps failing.

    CLOSED   -> requests allowed; failures increment counter.
    OPEN     -> requests rejected immediately for CIRCUIT_RESET_TIMEOUT.
    HALF_OPEN -> single probe request allowed to test recovery.
    """

    def __init__(self, failure_threshold: int = CIRCUIT_FAILURE_THRESHOLD,
                 reset_timeout: float = CIRCUIT_RESET_TIMEOUT) -> None:
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

    @property
    def state(self) -> CircuitState:
        with self._lock:
            return self._state

    def allow(self) -> bool:
        with self._lock:
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.OPEN:
                if time.monotonic() - (self._opened_at or 0) >= self.reset_timeout:
                    self._state = CircuitState.HALF_OPEN
                    return True
                return False
            # HALF_OPEN — allow exactly one probe.
            return True

    def record_success(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()
                return
            if self._failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()


class TokenBucket:
    """Simple refilling token bucket used to pace requests to one source."""

    def __init__(self, rate: float = RATE_LIMIT_PER_SOURCE,
                 burst: int = RATE_LIMIT_BURST) -> None:
        self.rate = rate
        self.burst = burst
        self._tokens = float(burst)
        self._updated = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Block until one token can be consumed."""
        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._updated
                self._tokens = min(self.burst,
                                   self._tokens + elapsed * self.rate)
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                needed = 1.0 - self._tokens
                wait = needed / self.rate if self.rate > 0 else 1.0
            time.sleep(min(wait, 1.0))


@dataclass
class FetchResult:
    jobs: List[Dict[str, Any]] = field(default_factory=list)
    total: int = 0
    page: int = 1
    per_page: int = 20
    pages: int = 0
    sources: Dict[str, int] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)
    fetched_at: str = ""
    cache_hit: bool = False
    fallback_used: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "jobs": self.jobs,
            "total": self.total,
            "page": self.page,
            "per_page": self.per_page,
            "pages": self.pages,
            "sources": dict(self.sources),
            "errors": dict(self.errors),
            "fetched_at": self.fetched_at,
            "cache_hit": bool(self.cache_hit),
            "fallback_used": bool(self.fallback_used),
        }


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Filtering helpers
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "for", "in", "at", "of", "to",
    "on", "with", "by", "is", "are", "as", "be", "my", "your", "me",
    "job", "jobs", "hiring", "opening", "openings", "vacancy", "vacancies",
    "position", "positions", "role", "roles", "wanted", "apply", "near",
})


def _query_tokens(query: str) -> List[str]:
    return [t for t in _WORD_RE.findall((query or "").lower())
            if t not in _STOPWORDS]


def _job_haystack(job: Dict[str, Any]) -> str:
    parts = [
        job.get("title", ""),
        job.get("company", ""),
        job.get("location", ""),
        job.get("description", ""),
        job.get("category", ""),
        job.get("job_type", ""),
        job.get("work_mode", ""),
    ]
    return " ".join(str(p) for p in parts).lower()


def _passes_filters(job: Dict[str, Any], query_tokens: List[str], location: str,
                    job_type: str, work_mode: str, category: str) -> bool:
    haystack = _job_haystack(job)

    if query_tokens:
        if not any(tok in haystack for tok in query_tokens):
            return False

    if location:
        loc_l = str(job.get("location", "")).lower()
        if location.lower() not in loc_l:
            return False

    if job_type and str(job.get("job_type", "")).lower() != job_type.lower():
        return False

    if work_mode and str(job.get("work_mode", "")).lower() != work_mode.lower():
        return False

    if category and str(job.get("category", "")).lower() != category.lower():
        return False

    return True


def _dedupe(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    unique: List[Dict[str, Any]] = []
    for j in jobs:
        jid = j.get("id") or hashlib.sha256(
            f"{j.get('source')}|{j.get('title')}|{j.get('company')}|{j.get('url')}".encode()
        ).hexdigest()[:16]
        if jid in seen:
            continue
        seen.add(jid)
        j["id"] = jid
        unique.append(j)
    return unique
\\\\# ---------------------------------------------------------------------------\\\\# Engine\\\\# ---------------------------------------------------------------------------\\\\\\\\class JobFetchEngine:\\\\    """Orchestrates fetching jobs from all configured sources.\\\\    Production-grade orchestration layer with retries + exponential backoff + jitter,\\\\    per-source circuit breakers + token-bucket rate limiting,\\\\    TTL cache , stable-id deduplication , multi-criteria filtering ,\\\\    relevance ranking via app.ranking , pagination ,\\\\    and graceful demo fallback .\\\\    """\\\\\\\\    def __init__(\\\\self ,\\\\cache_ttl : int =␣DEFAULT_CACHE_TTL ,\aaaabbbb