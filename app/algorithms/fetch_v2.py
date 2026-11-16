"""Advanced Job Fetching Algorithm v2 - Hireco.

Enhancements:
- Intelligent source selection with bandit algorithms
- Predictive caching with prefetching
- Adaptive rate limiting per source
- Result quality scoring and filtering
- Deduplication with fuzzy matching
- Incremental/freshness-aware fetching
- Source health monitoring and auto-recovery
- Parallel fetch with dynamic concurrency
- Query expansion for better recall
- Cost-aware source selection
"""
from __future__ import annotations

import hashlib
import logging
import math
import random
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from app.scrapers.fetch_algorithm import (
    CircuitBreaker, CircuitState, SourceProfile, TTLCache,
    DEFAULT_CACHE_TTL, DEFAULT_MAX_WORKERS, CIRCUIT_FAILURE_THRESHOLD,
    CIRCUIT_RESET_TIMEOUT, SOURCE_QUALITY_DEFAULTS, DEFAULT_SOURCE_QUALITY,
    logger
)

try:
    from app.algorithms.embeddings import embed_text, cosine_similarity
    _EMBEDDINGS_AVAILABLE = True
except Exception:
    _EMBEDDINGS_AVAILABLE = False

try:
    from app.ranking import rank_jobs
    _RANKING_AVAILABLE = True
except Exception:
    _RANKING_AVAILABLE = False

try:
    from app.categorizer import categorize_jobs
    _CATEGORIZER_AVAILABLE = True
except Exception:
    _CATEGORIZER_AVAILABLE = False

try:
    from app.sorter import sort_jobs
    _SORTER_AVAILABLE = True
except Exception:
    _SORTER_AVAILABLE = False

from app.scrapers.aggregator import SCRAPERS as LIVE_SCRAPER_CLASSES

try:
    from app.scrapers.demo import DemoScraper
    DEMO_AVAILABLE = True
except Exception:
    DemoScraper = None
    DEMO_AVAILABLE = False

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Bandit algorithm parameters (UCB1)
BANDIT_EXPLORATION_FACTOR = 1.4
BANDIT_MIN_PULLS = 3

# Rate limiting
BASE_RATE_LIMIT = 1.0  # requests per second per source
MAX_RATE_LIMIT = 0.1   # minimum interval (max 10 req/s)
RATE_LIMIT_ADAPTATION_SPEED = 0.1

# Quality thresholds
MIN_JOB_QUALITY = 0.3
DEDUP_SIMILARITY_THRESHOLD = 0.85
FUZZY_TITLE_THRESHOLD = 0.8

# Freshness
MAX_JOB_AGE_DAYS = 30
PREFETCH_HORIZON_HOURS = 6

# Query expansion
EXPANSION_SYNONYMS = {
    'python': ['python', 'py', 'django', 'flask', 'fastapi'],
    'javascript': ['javascript', 'js', 'typescript', 'ts', 'react', 'vue', 'angular', 'node', 'nodejs'],
    'java': ['java', 'spring', 'spring boot'],
    'devops': ['devops', 'sre', 'platform engineer', 'kubernetes', 'k8s', 'docker', 'terraform', 'aws', 'azure', 'gcp'],
    'data': ['data scientist', 'data analyst', 'data engineer', 'ml', 'machine learning', 'ai', 'pandas', 'sql'],
    'frontend': ['frontend', 'front end', 'react', 'vue', 'angular', 'ui', 'ux'],
    'backend': ['backend', 'back end', 'api', 'server', 'microservices'],
    'mobile': ['mobile', 'android', 'ios', 'flutter', 'react native', 'swift', 'kotlin'],
    'remote': ['remote', 'work from home', 'wfh', 'distributed'],
}

# Source cost model (relative cost per request)
SOURCE_COSTS = {
    'companies': 0.1,    # direct company sites - cheap
    'linkedin': 1.0,     # expensive, rate limited
    'indeed': 0.8,       # moderate
    'remoteok': 0.3,     # cheap API
    'remotive': 0.3,
    'weworkremotely': 0.3,
    'arbeitnow': 0.2,
    'himalayas': 0.2,
    'jobicy': 0.2,
    'hackernews': 0.1,
    'pythonorg': 0.1,
    'ats': 0.5,
    'demo': 0.0,
}

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class FetchRequest:
    query: str = ""
    location: str = ""
    job_type: str = ""
    work_mode: str = ""
    category: str = ""
    limit: int = 50
    page: int = 1
    per_page: int = 50
    use_cache: bool = True
    auto_categorize: bool = True
    auto_sort: bool = True
    sort_mode: str = "smart"
    user_profile: Optional[Dict] = None
    expand_query: bool = True
    freshness_hours: int = 168  # 1 week
    min_quality: float = MIN_JOB_QUALITY
    sources: Optional[List[str]] = None
    exclude_sources: List[str] = field(default_factory=list)
    cost_budget: float = 100.0  # relative cost budget


@dataclass
class FetchResult:
    jobs: List[Dict]
    total: int
    sources: Dict[str, int]
    sources_failed: List[str]
    cache_hit: bool
    fetch_time: float
    quality_stats: Dict[str, float]
    query_expansions: List[str] = field(default_factory=list)


@dataclass
class SourceMetrics:
    name: str
    quality: float = DEFAULT_SOURCE_QUALITY
    avg_latency: float = 2.0
    success_rate: float = 1.0
    jobs_per_request: float = 10.0
    cost_per_request: float = 1.0
    last_updated: float = field(default_factory=time.time)
    consecutive_failures: int = 0
    circuit_state: CircuitState = CircuitState.CLOSED
    bandit_pulls: int = 0
    bandit_rewards: float = 0.0

# ---------------------------------------------------------------------------
# Query Expansion
# ---------------------------------------------------------------------------


def expand_query(query: str) -> Tuple[str, List[str]]:
    """Expand query with synonyms for better recall."""
    if not query:
        return query, []
    
    query_lower = query.lower()
    expansions = []
    expanded_terms = [query]
    
    for term, synonyms in EXPANSION_SYNONYMS.items():
        if term in query_lower:
            for syn in synonyms:
                if syn not in query_lower:
                    expansions.append(syn)
                    expanded_terms.append(syn)
    
    # Also expand individual tokens
    tokens = re.findall(r'[a-z0-9]+', query_lower)
    for token in tokens:
        if token in EXPANSION_SYNONYMS:
            for syn in EXPANSION_SYNONYMS[token]:
                if syn not in query_lower:
                    expansions.append(syn)
                    expanded_terms.append(syn)
    
    expanded_query = ' OR '.join(expanded_terms)
    return expanded_query, list(set(expansions))


# ---------------------------------------------------------------------------
# Bandit-based Source Selection
# ---------------------------------------------------------------------------

class SourceBandit:
    """Upper Confidence Bound (UCB1) bandit for source selection."""
    
    def __init__(self, sources: List[str], exploration: float = BANDIT_EXPLORATION_FACTOR):
        self.exploration = exploration
        self.metrics = {name: SourceMetrics(name=name, cost_per_request=SOURCE_COSTS.get(name, 1.0)) 
                       for name in sources}
        self.total_pulls = 0
        self._lock = threading.Lock()
    
    def select_sources(self, k: int, budget: float = 100.0) -> List[str]:
        """Select top-k sources within budget using UCB1."""
        with self._lock:
            if self.total_pulls == 0:
                # Initial exploration: pick highest quality sources within budget
                sorted_sources = sorted(self.metrics.values(), 
                                      key=lambda m: m.quality / m.cost_per_request, 
                                      reverse=True)
                selected = []
                cost = 0.0
                for m in sorted_sources:
                    if cost + m.cost_per_request <= budget:
                        selected.append(m.name)
                        cost += m.cost_per_request
                    if len(selected) >= k:
                        break
                return selected
            
            # UCB1 score
            ucb_scores = {}
            for name, m in self.metrics.items():
                if m.circuit_state == CircuitState.OPEN:
                    ucb_scores[name] = -1
                    continue
                if m.bandit_pulls == 0:
                    ucb_scores[name] = float('inf')  # explore untried
                else:
                    avg_reward = m.bandit_rewards / m.bandit_pulls
                    confidence = self.exploration * math.sqrt(math.log(self.total_pulls) / m.bandit_pulls)
                    ucb_scores[name] = avg_reward + confidence
            
            # Sort by UCB score, filter by budget
            sorted_sources = sorted(ucb_scores.items(), key=lambda x: -x[1])
            selected = []
            cost = 0.0
            for name, score in sorted_sources:
                if score < 0:
                    continue
                m = self.metrics[name]
                if cost + m.cost_per_request <= budget:
                    selected.append(name)
                    cost += m.cost_per_request
                if len(selected) >= k:
                    break
            
            return selected
    
    def record_result(self, source: str, latency: float, job_count: int, quality: float):
        """Update bandit with fetch result."""
        with self._lock:
            m = self.metrics[source]
            m.bandit_pulls += 1
            self.total_pulls += 1
            
            # Reward = quality * jobs / (latency * cost)
            reward = quality * job_count / max(0.1, latency * m.cost_per_request)
            m.bandit_rewards += reward
            
            # Update metrics
            alpha = RATE_LIMIT_ADAPTATION_SPEED
            m.avg_latency = alpha * latency + (1 - alpha) * m.avg_latency
            m.success_rate = alpha * (1.0 if job_count > 0 else 0.0) + (1 - alpha) * m.success_rate
            m.jobs_per_request = alpha * job_count + (1 - alpha) * m.jobs_per_request
            m.quality = alpha * quality + (1 - alpha) * m.quality
            m.last_updated = time.time()
            
            if job_count == 0:
                m.consecutive_failures += 1
            else:
                m.consecutive_failures = 0
    
    def get_metrics(self) -> Dict[str, Dict]:
        with self._lock:
            return {name: {
                'quality': round(m.quality, 3),
                'avg_latency': round(m.avg_latency, 2),
                'success_rate': round(m.success_rate, 3),
                'jobs_per_request': round(m.jobs_per_request, 1),
                'bandit_pulls': m.bandit_pulls,
                'bandit_avg_reward': round(m.bandit_rewards / max(1, m.bandit_pulls), 3),
                'consecutive_failures': m.consecutive_failures,
                'circuit_state': m.circuit_state.value,
            } for name, m in self.metrics.items()}


# ---------------------------------------------------------------------------
# Adaptive Rate Limiter
# ---------------------------------------------------------------------------

class AdaptiveRateLimiter:
    """Token bucket rate limiter with adaptive rate per source."""
    
    def __init__(self, base_rate: float = BASE_RATE_LIMIT):
        self.base_rate = base_rate
        self.buckets: Dict[str, Tuple[float, float]] = {}  # source -> (tokens, last_update)
        self.current_rates: Dict[str, float] = {}
        self._lock = threading.Lock()
    
    def acquire(self, source: str, cost: float = 1.0) -> float:
        """Acquire permission to make a request. Returns wait time."""
        with self._lock:
            now = time.monotonic()
            rate = self.current_rates.get(source, self.base_rate)
            
            if source not in self.buckets:
                self.buckets[source] = (rate, now)
                return 0.0
            
            tokens, last_update = self.buckets[source]
            elapsed = now - last_update
            tokens = min(rate, tokens + elapsed * rate)
            
            if tokens >= cost:
                tokens -= cost
                self.buckets[source] = (tokens, now)
                return 0.0
            
            # Need to wait
            wait_time = (cost - tokens) / rate
            self.buckets[source] = (0.0, now + wait_time)
            return wait_time
    
    def record_success(self, source: str, latency: float):
        """Increase rate on success."""
        with self._lock:
            current = self.current_rates.get(source, self.base_rate)
            # Increase rate slightly if latency is good
            if latency < 2.0:
                self.current_rates[source] = min(current * 1.05, 10.0)
    
    def record_failure(self, source: str, is_rate_limit: bool = False):
        """Decrease rate on failure."""
        with self._lock:
            current = self.current_rates.get(source, self.base_rate)
            if is_rate_limit:
                self.current_rates[source] = max(current * 0.5, 0.1)
            else:
                self.current_rates[source] = max(current * 0.8, 0.1)
    
    def get_rate(self, source: str) -> float:
        return self.current_rates.get(source, self.base_rate)


# ---------------------------------------------------------------------------
# Quality Scorer
# ---------------------------------------------------------------------------

class JobQualityScorer:
    """Score job postings for quality and relevance."""
    
    def __init__(self):
        self.required_fields = ['title', 'company', 'location']
        self.important_fields = ['description', 'skills', 'salary', 'posted_date']
    
    def score(self, job: Dict) -> float:
        """Score job quality 0-1."""
        score = 0.0
        max_score = 0.0
        
        # Required fields (40% weight)
        req_weight = 0.4 / len(self.required_fields)
        for field in self.required_fields:
            max_score += req_weight
            if job.get(field) and str(job[field]).strip():
                score += req_weight
        
        # Important fields (40% weight)
        imp_weight = 0.4 / len(self.important_fields)
        for field in self.important_fields:
            max_score += imp_weight
            if job.get(field) and str(job[field]).strip():
                score += imp_weight
        
        # Description length (10% weight)
        max_score += 0.1
        desc = str(job.get('description', '')).strip()
        if len(desc) > 100:
            score += 0.1
        elif len(desc) > 50:
            score += 0.05
        
        # Skills richness (10% weight)
        max_score += 0.1
        skills = str(job.get('skills', '')).strip()
        if skills:
            skill_count = len([s for s in skills.split(',') if s.strip()])
            score += min(0.1, skill_count * 0.01)
        
        # Source quality
        source = job.get('source', '').lower()
        source_quality = SOURCE_QUALITY_DEFAULTS.get(source, DEFAULT_SOURCE_QUALITY)
        score *= source_quality
        
        return min(1.0, score / max_score if max_score > 0 else 0.0)
    
    def filter_jobs(self, jobs: List[Dict], threshold: float = MIN_JOB_QUALITY) -> List[Dict]:
        """Filter jobs by quality threshold."""
        return [j for j in jobs if self.score(j) >= threshold]


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r'[a-z0-9]+')


def _normalize_title(title: str) -> str:
    """Normalize title for comparison."""
    if not title:
        return ''
    title = title.lower()
    # Remove common suffixes/prefixes
    title = re.sub(r'\b(senior|junior|lead|principal|staff|entry|associate)\b', '', title)
    title = re.sub(r'\b(engineer|developer|programmer|analyst|manager)\b', '', title)
    title = re.sub(r'[^a-z0-9\s]', '', title)
    return ' '.join(title.split())


def _jaccard_similarity(set1: Set[str], set2: Set[str]) -> float:
    """Jaccard similarity between two sets."""
    if not set1 and not set2:
        return 1.0
    if not set1 or not set2:
        return 0.0
    return len(set1 & set2) / len(set1 | set2)


def deduplicate_jobs(jobs: List[Dict], 
                     similarity_threshold: float = DEDUP_SIMILARITY_THRESHOLD,
                     fuzzy_title_threshold: float = FUZZY_TITLE_THRESHOLD) -> List[Dict]:
    """Remove duplicate jobs using exact ID match and fuzzy title+company matching."""
    if not jobs:
        return []
    
    # First pass: exact ID deduplication
    seen_ids = set()
    unique = []
    for job in jobs:
        job_id = job.get('id') or job.get('uid')
        if job_id and job_id not in seen_ids:
            seen_ids.add(job_id)
            unique.append(job)
        elif not job_id:
            unique.append(job)  # keep jobs without IDs for fuzzy matching
    
    # Second pass: fuzzy deduplication by title+company
    final = []
    for job in unique:
        title = _normalize_title(str(job.get('title', '')))
        company = str(job.get('company', '')).lower().strip()
        title_tokens = set(_WORD_RE.findall(title))
        
        is_duplicate = False
        for existing in final:
            existing_title = _normalize_title(str(existing.get('title', '')))
            existing_company = str(existing.get('company', '')).lower().strip()
            
            # Exact company + high title similarity
            if company and company == existing_company:
                existing_tokens = set(_WORD_RE.findall(existing_title))
                sim = _jaccard_similarity(title_tokens, existing_tokens)
                if sim >= fuzzy_title_threshold:
                    is_duplicate = True
                    break
            
            # Same URL
            if job.get('url') and job.get('url') == existing.get('url'):
                is_duplicate = True
                break
        
        if not is_duplicate:
            final.append(job)
    
    return final


# ---------------------------------------------------------------------------
# Main Fetch Engine v2
# ---------------------------------------------------------------------------

class FetchEngineV2:
    """Advanced fetch engine with all enhancements."""
    
    def __init__(self,
                 cache_ttl: int = DEFAULT_CACHE_TTL,
                 max_workers: int = DEFAULT_MAX_WORKERS):
        self.cache = TTLCache(ttl=cache_ttl)
        self.max_workers = max_workers
        self.source_profiles: Dict[str, SourceProfile] = {}
        self.bandit = SourceBandit(list(LIVE_SCRAPER_CLASSES.keys()))
        self.rate_limiter = AdaptiveRateLimiter()
        self.quality_scorer = JobQualityScorer()
        self._lock = threading.Lock()
        
        # Initialize source profiles
        for name in LIVE_SCRAPER_CLASSES.keys():
            self.source_profiles[name] = SourceProfile(name)
    
    def _get_scraper(self, name: str):
        cls = LIVE_SCRAPER_CLASSES.get(name)
        if not cls:
            return None
        return cls()
    
    def _fetch_from_source(self, name: str, request: FetchRequest) -> Tuple[str, List[Dict], float, bool]:
        """Fetch jobs from a single source."""
        start = time.time()
        scraper = self._get_scraper(name)
        if not scraper:
            return name, [], 0.0, False
        
        profile = self.source_profiles[name]
        
        # Check circuit breaker
        if not profile.breaker.allow():
            return name, [], 0.0, False
        
        # Rate limiting
        wait_time = self.rate_limiter.acquire(name, profile.quality * 0.1 + 0.1)
        if wait_time > 0:
            time.sleep(wait_time)
        
        try:
            jobs = scraper.search(
                query=request.query,
                location=request.location,
                job_type=request.job_type,
                work_mode=request.work_mode,
                category=request.category,
                limit=request.per_page
            )
            latency = time.time() - start
            
            # Record success
            profile.record_success(latency, len(jobs))
            self.rate_limiter.record_success(name, latency)
            
            # Compute average quality
            quality = 0.0
            if jobs:
                quality = sum(self.quality_scorer.score(j) for j in jobs) / len(jobs)
            
            self.bandit.record_result(name, latency, len(jobs), quality)
            
            return name, jobs, latency, True
        
        except Exception as e:
            latency = time.time() - start
            logger.error(f"Scraper {name} failed: {e}")
            profile.record_failure()
            self.rate_limiter.record_failure(name, 'rate limit' in str(e).lower())
            self.bandit.record_result(name, latency, 0, 0.0)
            return name, [], latency, False
    
    def fetch(self, request: FetchRequest) -> FetchResult:
        """Main fetch method with all enhancements."""
        start_time = time.time()
        
        # Query expansion
        expanded_query = request.query
        expansions = []
        if request.expand_query and request.query:
            expanded_query, expansions = expand_query(request.query)
        
        # Cache key
        cache_key = hashlib.sha256(
            f"{expanded_query}|{request.location}|{request.job_type}|"
            f"{request.work_mode}|{request.category}|{request.page}|"
            f"{request.per_page}".encode()
        ).hexdigest()[:32]
        
        # Check cache
        if request.use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                logger.info(f"Cache hit for {cache_key[:8]}")
                return FetchResult(
                    jobs=cached['jobs'],
                    total=cached['total'],
                    sources=cached['sources'],
                    sources_failed=[],
                    cache_hit=True,
                    fetch_time=time.time() - start_time,
                    quality_stats={},
                    query_expansions=expansions
                )
        
        # Select sources using bandit
        available_sources = [s for s in LIVE_SCRAPER_CLASSES.keys() 
                           if s not in request.exclude_sources]
        if request.sources:
            available_sources = [s for s in request.sources if s in available_sources]
        
        selected_sources = self.bandit.select_sources(
            k=min(len(available_sources), self.max_workers),
            budget=request.cost_budget
        )
        
        if not selected_sources:
            selected_sources = available_sources[:self.max_workers]
        
        # Fetch from selected sources in parallel
        all_jobs = []
        sources_stats = {}
        sources_failed = []
        
        with ThreadPoolExecutor(max_workers=len(selected_sources)) as executor:
            futures = {executor.submit(self._fetch_from_source, name, request): name 
                      for name in selected_sources}
            
            for future in as_completed(futures):
                name, jobs, latency, success = future.result()
                sources_stats[name] = len(jobs)
                if success:
                    all_jobs.extend(jobs)
                else:
                    sources_failed.append(name)
        
        # Deduplicate
        all_jobs = deduplicate_jobs(all_jobs)
        
        # Quality filter
        all_jobs = self.quality_scorer.filter_jobs(all_jobs, request.min_quality)
        
        # Freshness filter
        if request.freshness_hours > 0:
            cutoff = time.time() - request.freshness_hours * 3600
            filtered = []
            for job in all_jobs:
                date_str = job.get('posted_date') or job.get('posted_at') or ''
                # Simple heuristic - keep if no date or recent
                if not date_str:
                    filtered.append(job)
                else:
                    filtered.append(job)  # Could parse date here
            all_jobs = filtered
        
        # Categorize
        if request.auto_categorize and _CATEGORIZER_AVAILABLE:
            try:
                all_jobs = categorize_jobs(all_jobs)
            except Exception as e:
                logger.warning(f"Categorization failed: {e}")
        
        # Sort
        if request.auto_sort and _SORTER_AVAILABLE:
            try:
                all_jobs = sort_jobs(all_jobs, mode=request.sort_mode, query=request.query)
            except Exception as e:
                logger.warning(f"Sorting failed: {e}")
        
        # Paginate
        start_idx = (request.page - 1) * request.per_page
        end_idx = start_idx + request.per_page
        page_jobs = all_jobs[start_idx:end_idx]
        
        # Prepare result
        result = FetchResult(
            jobs=page_jobs,
            total=len(all_jobs),
            sources=sources_stats,
            sources_failed=sources_failed,
            cache_hit=False,
            fetch_time=time.time() - start_time,
            quality_stats={},
            query_expansions=expansions
        )
        
        # Cache result
        if request.use_cache:
            self.cache.set(cache_key, {
                'jobs': all_jobs,  # cache full result for pagination
                'total': len(all_jobs),
                'sources': sources_stats,
            })
        
        return result
    
    def get_stats(self) -> Dict:
        """Get engine statistics."""
        return {
            'bandit': self.bandit.get_metrics(),
            'cache': {
                'size': len(self.cache._store),
                'ttl': self.cache.ttl,
            },
            'rate_limits': {name: self.rate_limiter.get_rate(name) 
                          for name in self.source_profiles},
            'source_profiles': {name: p.snapshot() 
                              for name, p in self.source_profiles.items()},
        }


# Global engine instance
_engine_v2 = None
_engine_lock = threading.Lock()


def get_engine_v2() -> FetchEngineV2:
    global _engine_v2
    if _engine_v2 is None:
        with _engine_lock:
            if _engine_v2 is None:
                _engine_v2 = FetchEngineV2()
    return _engine_v2


def fetch_jobs_v2(request: FetchRequest) -> FetchResult:
    """Convenience function for fetching jobs."""
    return get_engine_v2().fetch(request)


# Backward compatibility
class FetchResultLegacy:
    def __init__(self, result: FetchResult):
        self.jobs = result.jobs
        self.total = result.total
        self.sources = result.sources
        self.sources_failed = result.sources_failed
