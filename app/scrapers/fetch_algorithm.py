'''Job Fetching Algorithm - Hireco.

Orchestration layer over individual scrapers:
circuit breakers per source, adaptive quality profiles,
TTL result cache, dedup, source-diverse interleave,
auto-categorization hook, multi-objective sort hook,
pagination and demo fallback.
'''

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from datetime import datetime
from datetime import timezone
from enum import Enum
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlparse

from ..category_filters import category_matches
from .aggregator import SCRAPERS as LIVE_SCRAPER_CLASSES
from .ethical_crawler import get_ethical_crawler, close_ethical_crawler
from .schema_jobs import extract_all_schema_jobs

try:
    from .demo import DemoScraper
    DEMO_AVAILABLE = True
except Exception:
    DemoScraper = None
    DEMO_AVAILABLE = False

try:
    from app.ranking import rank_jobs
except Exception:
    rank_jobs = None

try:
    from app.categorizer import categorize_jobs
except Exception:
    categorize_jobs = None

try:
    from app.sorter import sort_jobs
except Exception:
    sort_jobs = None

logger = logging.getLogger(__name__)

DEFAULT_CACHE_TTL = 1800
DEFAULT_MAX_WORKERS = 16
CIRCUIT_FAILURE_THRESHOLD = 3
CIRCUIT_RESET_TIMEOUT = 300

SOURCE_QUALITY_DEFAULTS = {
    'companies': 0.95,
    'linkedin': 0.90,
    'indeed': 0.85,
    'remoteok': 0.80,
    'remotive': 0.78,
    'weworkremotely': 0.77,
    'arbeitnow': 0.75,
    'himalayas': 0.73,
    'jobicy': 0.72,
    'hackernews': 0.70,
    'pythonorg': 0.68,
}
DEFAULT_SOURCE_QUALITY = 0.70

_WORD_RE = re.compile(r'[a-z0-9]+')
_STOPWORDS = {'a', 'an', 'the', 'and', 'or', 'for', 'in', 'at',
              'of', 'to', 'on', 'with', 'by', 'job', 'jobs',
              'hiring', 'opening', 'position', 'positions',
              'role', 'roles'}


class CircuitState(str, Enum):
    CLOSED = 'closed'
    OPEN = 'open'
    HALF_OPEN = 'half_open'


class CircuitBreaker:
    '''Blocks requests to a failing source until reset timeout.'''

    def __init__(self,
                 failure_threshold: int = CIRCUIT_FAILURE_THRESHOLD,
                 reset_timeout: float = CIRCUIT_RESET_TIMEOUT) -> None:
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = None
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
                elapsed = time.monotonic() - (self._opened_at or 0)
                if elapsed >= self.reset_timeout:
                    self._state = CircuitState.HALF_OPEN
                    return True
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if (self._state == CircuitState.HALF_OPEN
                    or self._failures >= self.failure_threshold):
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()


class SourceProfile:
    '''Adaptive per-source metrics updated after every fetch attempt.'''

    def __init__(self, name: str) -> None:
        self.name = name
        self.quality = SOURCE_QUALITY_DEFAULTS.get(name, DEFAULT_SOURCE_QUALITY)
        self.avg_latency = 2.5
        self.total_requests = 0
        self.total_jobs = 0
        self.consecutive_failures = 0
        self.breaker = CircuitBreaker()
        self.last_success_at = 0.0
        self._lock = threading.Lock()

    def record_success(self, latency: float, job_count: int) -> None:
        with self._lock:
            alpha = 0.3
            self.avg_latency = alpha * latency + (1 - alpha) * self.avg_latency
            self.total_requests += 1
            self.total_jobs += job_count
            self.consecutive_failures = 0
            self.last_success_at = time.monotonic()
        self.breaker.record_success()

    def record_failure(self) -> None:
        with self._lock:
            self.total_requests += 1
            self.consecutive_failures += 1
        self.breaker.record_failure()

    def score(self) -> float:
        latency_factor = 1.0 / (1.0 + self.avg_latency / 5.0)
        failure_factor = 1.0 / (1 + self.consecutive_failures)
        return self.quality * latency_factor * failure_factor

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            snap = {
                'quality': round(self.quality, 3),
                'avg_latency': round(self.avg_latency, 2),
                'total_requests': self.total_requests,
                'total_jobs': self.total_jobs,
                'consecutive_failures': self.consecutive_failures,
                'circuit': self.breaker.state.value,
            }
        snap['score'] = round(self.score(), 3)
        return snap


class TTLCache:
    '''Small thread-safe TTL cache for fetch results.'''

    def __init__(self,
                 ttl: int = DEFAULT_CACHE_TTL,
                 max_entries: int = 200) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self._store: Dict[str, tuple] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def make_key(**kw: Any) -> str:
        fields = (
            kw.get('query', ''),
            kw.get('location', ''),
            kw.get('job_type', ''),
            kw.get('work_mode', ''),
            kw.get('category', ''),
            kw.get('sources', ''),
            kw.get('sort', ''),
            kw.get('page', ''),
            kw.get('per_page', ''),
        )
        raw = '|'.join(str(field) for field in fields)
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]

    def get(self, key: str):
        now = time.time()
        with self._lock:
            entry = self._store.get(key)
            if entry is not None:
                expires_at, value = entry
                if expires_at > now:
                    self.hits += 1
                    return value
                del self._store[key]
            self.misses += 1
            return None

    def set(self, key: str, value: Dict[str, Any]) -> None:
        now = time.time()
        with self._lock:
            if len(self._store) >= self.max_entries:
                oldest_key = min(self._store.items(),
                                 key=lambda item: item[1][0])[0]
                del self._store[oldest_key]
            self._store[key] = (now + self.ttl, value)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self.hits + self.misses
            return {
                'entries': len(self._store),
                'hits': self.hits,
                'misses': self.misses,
                'hit_rate': round(self.hits / total, 3) if total else 0.0,
                'ttl': self.ttl,
            }


class FetchResult:
    '''Result container for one engine.fetch() call.'''

    def __init__(self) -> None:
        self.jobs: List[Dict[str, Any]] = []
        self.total = 0
        self.page = 1
        self.per_page = 20
        self.pages = 0
        self.sources: Dict[str, int] = {}
        self.errors: Dict[str, str] = {}
        self.fetched_at = datetime.now(timezone.utc).isoformat()
        self.cache_hit = False
        self.fallback_used = False
        self.latency_ms = 0
        self.unique_jobs = 0
        self.duplicate_jobs = 0
        self.sources_queried: List[str] = []
        self.sources_succeeded: List[str] = []
        self.sources_failed: List[str] = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            'jobs': list(self.jobs),
            'total': self.total,
            'page': self.page,
            'per_page': self.per_page,
            'pages': self.pages,
            'sources': dict(self.sources),
            'errors': dict(self.errors),
            'fetched_at': self.fetched_at,
            'cache_hit': bool(self.cache_hit),
            'fallback_used': bool(self.fallback_used),
            'latency_ms': self.latency_ms,
            'unique_jobs': self.unique_jobs,
            'duplicate_jobs': self.duplicate_jobs,
            'sources_queried': list(self.sources_queried),
            'sources_succeeded': list(self.sources_succeeded),
            'sources_failed': list(self.sources_failed),
        }


def result_from_cache(cached_raw: Any) -> FetchResult:
    '''Rebuild a FetchResult from a cached to_dict() payload.'''
    result = FetchResult()
    if not isinstance(cached_raw, dict):
        return result
    for key, value in cached_raw.items():
        if hasattr(result, key):
            setattr(result, key, value)
    return result


def query_tokens(query: str) -> List[str]:
    return [token for token in _WORD_RE.findall((query or '').lower())
            if token not in _STOPWORDS]


def job_haystack(job: Dict[str, Any]) -> str:
    parts = [job.get('title', ''), job.get('company', ''),
             job.get('location', ''), job.get('description', ''),
             job.get('category', ''), job.get('job_type', ''),
             job.get('work_mode', '')]
    return ' '.join(str(part) for part in parts).lower()


def passes_filters(job: Dict[str, Any], tokens: List[str],
                   location: str, job_type: str,
                   work_mode: str, category: str) -> bool:
    haystack = job_haystack(job)
    if tokens and not any(token in haystack for token in tokens):
        return False
    if location:
        loc_str = str(job.get('location', '')).lower()
        loc_req = location.lower().strip()
        matches_loc = loc_req in loc_str
        if not matches_loc:
            mode_str = str(job.get('work_mode', '')).lower()
            if loc_req == 'remote':
                matches_loc = mode_str == 'remote' or 'anywhere' in loc_str or 'worldwide' in loc_str
            elif loc_req in ('india', 'in'):
                matches_loc = any(c in loc_str for c in ('bangalore', 'bengaluru', 'hyderabad', 'pune', 'mumbai', 'delhi', 'noida', 'gurgaon', 'gurugram', 'chennai', 'india'))
            elif loc_req in ('united states', 'usa', 'us'):
                matches_loc = any(c in loc_str for c in ('united states', 'usa', ' us', 'san francisco', 'new york', 'austin', 'seattle', 'chicago', 'california', 'texas')) or loc_str.endswith('us')
            elif loc_req in ('united kingdom', 'uk'):
                matches_loc = any(c in loc_str for c in ('united kingdom', 'uk', 'london', 'manchester', 'england'))
            elif loc_req == 'germany':
                matches_loc = any(c in loc_str for c in ('berlin', 'munich', 'frankfurt', 'hamburg', 'germany'))
            elif loc_req == 'canada':
                matches_loc = any(c in loc_str for c in ('toronto', 'vancouver', 'montreal', 'ottawa', 'canada'))
            elif loc_req == 'europe':
                matches_loc = any(c in loc_str for c in ('europe', 'germany', 'uk', 'united kingdom', 'france', 'spain', 'netherlands', 'poland', 'portugal', 'berlin', 'london', 'lisbon'))
        if not matches_loc:
            return False
    if job_type and str(job.get('job_type', '')).lower() != job_type.lower():
        return False
    if work_mode and str(job.get('work_mode', '')).lower() != work_mode.lower():
        return False
    if category and not category_matches(job.get('category', ''), category, job.get('title', '')):
        return False
    return True


def dedupe_jobs(jobs: List[Dict[str, Any]]):
    '''Deduplicate by stable id then composite key.
    Returns a (unique_jobs, duplicate_count) tuple.'''
    seen_ids = set()
    seen_composite = set()
    unique: List[Dict[str, Any]] = []
    duplicates = 0
    for job in jobs:
        job_id = job.get('id')
        if not job_id:
            seed = '|'.join(str(job.get(field, '')) for field in
                            ('source', 'title', 'company', 'url'))
            job_id = hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]
            job['id'] = job_id
        title_key = str(job.get('title', '')).strip().lower()
        company_key = str(job.get('company', '')).strip().lower()
        location_key = str(job.get('location', '')).strip().lower()
        url_key = str(job.get('url', '')).strip().lower()
        if url_key and url_key != '#':
            composite = (title_key, company_key, url_key)
        else:
            composite = (title_key, company_key, location_key)
        if job_id in seen_ids or composite in seen_composite:
            duplicates += 1
            continue
        seen_ids.add(job_id)
        seen_composite.add(composite)
        unique.append(job)
    return unique, duplicates


def interleave_by_source(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    '''Round-robin across sources so no single board dominates page one.'''
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for job in jobs:
        buckets.setdefault(str(job.get('source', '')), []).append(job)
    interleaved: List[Dict[str, Any]] = []
    while any(buckets.values()):
        for bucket in buckets.values():
            if bucket:
                interleaved.append(bucket.pop(0))
    return interleaved


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobFetchEngine:
    '''Orchestrates fetching jobs from all configured sources.'''

    def __init__(self,
                 cache_ttl: int = DEFAULT_CACHE_TTL,
                 max_workers: int = DEFAULT_MAX_WORKERS) -> None:
        self.cache_ttl = cache_ttl
        self.max_workers = max(1, max_workers)
        self.cache = TTLCache(ttl=cache_ttl)
        self.profiles: Dict[str, SourceProfile] = {}
        self._registry: Dict[str, Any] = {}
        for name, scraper in LIVE_SCRAPER_CLASSES.items():
            self._registry[name] = scraper
            self.profiles[name] = SourceProfile(name)
        if DEMO_AVAILABLE:
            self._registry['demo'] = DemoScraper
            self.profiles['demo'] = SourceProfile('demo')
        self._lock = threading.Lock()

    def select_sources(self, sources):
        '''Resolve requested sources; demo only joins when explicit.'''
        if not sources:
            return [name for name in self._registry if name != 'demo']
        selected = []
        for name in sources:
            key = str(name).strip().lower()
            if key in self._registry and key not in selected:
                selected.append(key)
        return selected

    def run_source(self, name: str, query: str, location: str,
                   job_type: str, work_mode: str, category: str,
                   limit: int):
        '''Run one source; returns a (jobs, error_or_None) tuple.'''
        profile = self.profiles.get(name)
        if profile is None:
            with self._lock:
                profile = self.profiles.get(name)
                if profile is None:
                    profile = SourceProfile(name)
                    self.profiles[name] = profile
        if not profile.breaker.allow():
            return [], 'circuit open'
        scraper = self._registry.get(name)
        if scraper is None:
            return [], 'no scraper registered'
        started = time.monotonic()
        try:
            target = scraper() if isinstance(scraper, type) else scraper
            try:
                jobs = target.search(query or '', location or '',
                                     job_type or '', work_mode or '',
                                     category or '', limit)
            except TypeError:
                jobs = target.search(query or '', location or '')
            jobs = jobs or []
            profile.record_success(time.monotonic() - started, len(jobs))
            return jobs, None
        except Exception as exc:
            profile.record_failure()
            logger.warning('source %s failed: %s', name, exc)
            return [], type(exc).__name__ + ': ' + str(exc)

    def fetch(self, query: str = '', location: str = '',
              job_type: str = '', work_mode: str = '',
              category: str = '', limit: int = 60,
              page: int = 1, per_page: int = 20,
              sources=None, sort: str = 'smart',
              auto_categorize: bool = True,
              use_cache: bool = True,
              return_all: bool = False) -> FetchResult:
        '''Full pipeline: fan-out, dedupe, filter, enrich, rank, sort.'''
        started = time.monotonic()
        page = max(1, int(page or 1))
        per_page = max(1, int(per_page or 20))
        needed = page * per_page * 2 + 20
        raw_limit = max(30, int(limit or needed), needed)

        cache_key = TTLCache.make_key(
            query=query or '', location=location or '',
            job_type=job_type or '', work_mode=work_mode or '',
            category=category or '',
            sources=','.join(sorted(sources)) if sources else '',
            sort=sort or '', page=page, per_page=per_page)

        if use_cache:
            cached_raw = self.cache.get(cache_key)
            if cached_raw is not None:
                result = result_from_cache(cached_raw)
                result.cache_hit = True
                result.latency_ms = int((time.monotonic() - started) * 1000)
                return result

        result = FetchResult()
        result.page = page
        result.per_page = per_page
        selected = self.select_sources(sources)
        result.sources_queried = list(selected)

        jobs_all: List[Dict[str, Any]] = []
        succeeded: List[str] = []
        failed: List[str] = []
        if selected:
            worker_count = min(self.max_workers, len(selected))
            with ThreadPoolExecutor(max_workers=worker_count) as pool:
                futures = {
                    pool.submit(self.run_source, name, query or '',
                                location or '', job_type or '',
                                work_mode or '', category or '',
                                raw_limit): name
                    for name in selected
                }
                for future in as_completed(futures):
                    name = futures[future]
                    try:
                        jobs_part, error = future.result()
                    except Exception as exc:
                        jobs_part = []
                        error = type(exc).__name__ + ': ' + str(exc)
                    if error:
                        result.errors[name] = error
                        failed.append(name)
                    else:
                        succeeded.append(name)
                        jobs_all.extend(jobs_part)

        result.sources_succeeded = succeeded
        result.sources_failed = failed

        unique_jobs, duplicate_count = dedupe_jobs(jobs_all)
        if not unique_jobs and DEMO_AVAILABLE and 'demo' not in succeeded:
            demo_jobs, demo_error = self.run_source(
                'demo', query or '', location or '', job_type or '',
                work_mode or '', category or '', raw_limit)
            if demo_jobs and not demo_error:
                unique_jobs, duplicate_count = dedupe_jobs(demo_jobs)
                result.fallback_used = True

        tokens = query_tokens(query or '')
        filtered = [job for job in unique_jobs
                    if passes_filters(job, tokens, location or '',
                                      job_type or '', work_mode or '',
                                      category or '')]

        if auto_categorize and categorize_jobs is not None:
            try:
                filtered = categorize_jobs(filtered)
            except Exception:
                logger.exception('auto-categorization failed')

        if rank_jobs is not None:
            try:
                ranked = rank_jobs(filtered)
            except TypeError:
                try:
                    ranked = rank_jobs(filtered, query=query or '')
                except Exception:
                    ranked = None
            except Exception:
                ranked = None
            if ranked is not None:
                filtered = ranked

        filtered = interleave_by_source(filtered)

        if sort_jobs is not None:
            try:
                filtered = sort_jobs(filtered, mode=sort or 'smart',
                                     query=query or '')
            except Exception:
                logger.exception('multi-objective sort failed')

        result.unique_jobs = len(unique_jobs)
        result.duplicate_jobs = duplicate_count
        result.total = len(filtered)
        result.sources = dict(Counter(
            str(job.get('source', '')) for job in filtered))
        if return_all:
            # Return the full filtered pool (no pagination slice) so callers
            # such as the ingest loop can store every job, not just one page.
            result.jobs = filtered
            result.per_page = len(filtered)
            result.pages = 1
        else:
            result.pages = math.ceil(result.total / per_page) if per_page else 0
            start_index = (page - 1) * per_page
            result.jobs = filtered[start_index:start_index + per_page]
        result.latency_ms = int((time.monotonic() - started) * 1000)

        # Cache only non-empty results: a transient all-sources failure must
        # not be served from cache for the full TTL.
        if result.total > 0:
            try:
                self.cache.set(cache_key, result.to_dict())
            except Exception:
                logger.exception('cache set failed')
        return result

    async def fetch_ethical(self, url: str,
                            query: str = '',
                            location: str = '',
                            job_type: str = '',
                            work_mode: str = '',
                            category: str = '',
                            source: str = 'schema_org',
                            auto_categorize: bool = True) -> FetchResult:
        """
        Fetch jobs ethically from a single URL using robots.txt compliance
        and Schema.org JSON-LD parsing.

        This method:
        1. Checks robots.txt before fetching
        2. Respects crawl delays
        3. Extracts structured data from Schema.org JobPosting markup
        4. Returns jobs with proper attribution and consent tracking

        Args:
            url: The career page URL to fetch
            query: Search query (passed through for categorization)
            location: Location filter
            job_type: Job type filter
            work_mode: Work mode filter
            category: Category filter
            source: Source name for attribution
            auto_categorize: Whether to auto-categorize jobs

        Returns:
            FetchResult with ethically sourced jobs
        """
        started = time.monotonic()
        result = FetchResult()
        result.page = 1
        result.per_page = 1
        result.sources_queried = [url]
        selected = [url]
        result.sources_queried = selected

        crawler = get_ethical_crawler()

        try:
            # Check if we can fetch this URL
            if not crawler.may_fetch(url):
                result.errors[url] = 'robots.txt disallows crawling'
                result.sources_failed = [url]
                return result

            # Wait for crawl delay if needed
            wait_time = crawler.should_wait(url)
            if wait_time > 0:
                import asyncio
                await asyncio.sleep(wait_time)

            # Fetch the page
            fetch_result = await crawler.fetch(url)
            if fetch_result is None:
                result.errors[url] = 'Failed to fetch URL'
                result.sources_failed = [url]
                return result

            status_code, html, headers = fetch_result

            # Record successful access
            crawler.record_access(url)

            # Determine source type based on URL and existing profiles
            source_type = 'schema_org'
            if any(domain in url.lower() for domain in ['greenhouse.io', 'lever.co', 'workday.com', 'ashbyhq.com', 'smartrecruiters.com']):
                source_type = 'ats_api'

            # Check consent for this domain
            domain = urlparse(url).netloc
            consent = None
            try:
                from app.db import get_employer_consent
                consent = get_employer_consent(domain)
            except Exception:
                pass

            consent_verified = consent is not None
            robots_txt_ok = True  # We already checked may_fetch()

            # Parse Schema.org JSON-LD
            jobs_all = extract_all_schema_jobs(html, url)

            # If no structured data found, try to extract basic info from HTML
            if not jobs_all:
                # Try to extract basic info from meta tags and headings
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html, 'html.parser')
                title = soup.find('title')
                title_text = title.get_text().strip() if title else ''

                # Look for job-like headings
                job_headings = soup.find_all(['h1', 'h2', 'h3'],
                                             string=re.compile(r'(engineer|developer|designer|manager|analyst|specialist)', re.I))

                for heading in job_headings[:10]:  # Limit to 10 per page
                    job = {
                        'title': heading.get_text().strip(),
                        'company': '',
                        'location': '',
                        'job_type': job_type or '',
                        'work_mode': work_mode or '',
                        'category': category or 'other',
                        'salary': '',
                        'description': '',
                        'url': url,
                        'source': source_type,
                        'source_url': url,
                        'posted_date': '',
                        'seniority_level': '',
                        'experience_min': 0,
                        'experience_max': 10,
                        'benefits': '',
                        'application_deadline': '',
                        'contact_person': '',
                        'application_instructions': '',
                        'equal_opportunity_statement': '',
                        'remote_policy': '',
                        'relocation_assistance': '',
                        'visa_sponsorship': '',
                        'screening_questions': '',
                        'skills': '',
                        'company_size': '',
                        'company_industry': '',
                        'company_logo': '',
                        'consent_verified': consent_verified,
                        'robots_txt_ok': True,
                        'snippet_only': True,
                        'deep_link_only': True,
                        'schema_json_ld': '',
                    }
                    jobs_all.append(job)

            # Deduplicate and filter
            unique_jobs, duplicate_count = dedupe_jobs(jobs_all)

            # Filter by query/location/category if specified
            tokens = query_tokens(query or '')
            filtered = []
            for job in unique_jobs:
                if passes_filters(job, tokens, location or '', job_type or '',
                                  work_mode or '', category or ''):
                    filtered.append(job)

            # Auto-categorize
            if auto_categorize and categorize_jobs is not None:
                try:
                    filtered = categorize_jobs(filtered)
                except Exception:
                    logger.exception('auto-categorization failed')

            # Rank
            if rank_jobs is not None:
                try:
                    filtered = rank_jobs(filtered, query=query or '')
                except Exception:
                    try:
                        filtered = rank_jobs(filtered)
                    except Exception:
                        pass

            result.sources_succeeded = [url]
            result.sources_failed = []
            result.unique_jobs = len(unique_jobs)
            result.duplicate_jobs = duplicate_count
            result.total = len(filtered)
            result.sources = dict(Counter(
                str(job.get('source', '')) for job in filtered))
            result.jobs = filtered
            result.latency_ms = int((time.monotonic() - started) * 1000)

            # Set consent info on jobs
            for job in result.jobs:
                job['consent_verified'] = consent_verified
                job['robots_txt_ok'] = True
                job['snippet_only'] = True
                job['deep_link_only'] = True

            # Cache the result
            if result.total > 0:
                try:
                    cache_key = self.cache.make_key(
                        url=url,
                        query=query or '', location=location or '',
                        job_type=job_type or '', work_mode=work_mode or '',
                        category=category or '',
                        sources='ethical:' + url,
                        sort='', page=1, per_page=1)
                    self.cache.set(cache_key, result.to_dict())
                except Exception:
                    logger.exception('cache set failed')

            return result

        except Exception as exc:
            logger.exception(f'Ethical fetch failed for {url}: {exc}')
            result.errors[url] = str(exc)
            result.sources_failed = [url]
            return result

    def stats(self) -> Dict[str, Any]:
        '''Cache stats plus per-source profile snapshots.'''
        return {
            'cache': self.cache.stats(),
            'sources': {name: profile.snapshot()
                        for name, profile in self.profiles.items()},
        }


_ENGINE_SINGLETON: Optional[JobFetchEngine] = None
_ENGINE_LOCK = threading.Lock()


def get_engine() -> JobFetchEngine:
    '''Process-wide singleton engine accessor.'''
    global _ENGINE_SINGLETON
    if _ENGINE_SINGLETON is None:
        with _ENGINE_LOCK:
            if _ENGINE_SINGLETON is None:
                _ENGINE_SINGLETON = JobFetchEngine()
    return _ENGINE_SINGLETON


def fetch_jobs(**kwargs) -> Dict[str, Any]:
    '''Convenience wrapper returning the fetch result as a plain dict.'''
    return get_engine().fetch(**kwargs).to_dict()


__all__ = ['JobFetchEngine', 'FetchResult', 'TTLCache', 'CircuitBreaker',
           'SourceProfile', 'get_engine', 'fetch_jobs']
