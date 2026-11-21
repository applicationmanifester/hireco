"""
Advanced Rate Limiting for Hireco.

Redis-backed sliding window rate limiter with per-endpoint and per-user limits.
Supports both middleware and dependency-based rate limiting.
"""
from __future__ import annotations

import time
import logging
from typing import Optional, List, Dict, Any
from dataclasses import dataclass
from fastapi import Request, HTTPException, status
from starlette.middleware.base import BaseHTTPMiddleware

try:
    import redis.asyncio as redis
    _REDIS_AVAILABLE = True
except Exception:
    _REDIS_AVAILABLE = False

logger = logging.getLogger(__name__)

_redis_client: Optional[redis.Redis] = None
_redis_checked: bool = False


async def _get_redis() -> Optional[redis.Redis]:
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    if not _REDIS_AVAILABLE:
        logger.debug("Redis not available; rate limiting degraded to allow-all.")
        return None
    try:
        from app.config import settings
        _redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
        await _redis_client.ping()
    except Exception as exc:
        logger.warning(f"Redis unavailable for rate limiting: {exc}")
        _redis_client = None
    return _redis_client


class RateLimiter:
    """Sliding window rate limiter using Redis sorted sets."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds

    async def is_allowed(self, key: str) -> tuple[bool, Optional[int]]:
        """Returns (allowed, retry_after_seconds)."""
        r = await _get_redis()
        if r is None:
            # No Redis: allow all (degraded mode)
            return True, None

        now = time.time()
        window_start = now - self.window_seconds
        pipe = r.pipeline()
        pipe.zremrangebyscore(key, 0, window_start)
        pipe.zcard(key)
        pipe.zadd(key, {str(now): now})
        pipe.expire(key, self.window_seconds + 1)
        results = await pipe.execute()
        current_count = results[1]

        if current_count >= self.max_requests:
            # Calculate retry after
            ttl = await r.ttl(key)
            retry_after = ttl if ttl and ttl > 0 else self.window_seconds
            return False, retry_after

        return True, None


@dataclass
class RateLimitRule:
    """Configuration for a rate limit rule."""
    path_prefix: str
    max_requests: int
    window_seconds: int
    scope: str = "ip"  # "ip", "user", "endpoint"
    methods: Optional[List[str]] = None


# Default rate limit rules
DEFAULT_RULES: List[RateLimitRule] = [
    # Auth endpoints - strict
    RateLimitRule(path_prefix="/api/auth/", max_requests=10, window_seconds=60, scope="ip"),
    RateLimitRule(path_prefix="/api/auth/login", max_requests=5, window_seconds=300, scope="ip", methods=["POST"]),
    RateLimitRule(path_prefix="/api/auth/register", max_requests=3, window_seconds=300, scope="ip", methods=["POST"]),
    
    # API endpoints - moderate
    RateLimitRule(path_prefix="/api/", max_requests=100, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/jobs", max_requests=60, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/search/", max_requests=60, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/resume/", max_requests=30, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/employer/", max_requests=100, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/network/", max_requests=60, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/messages/", max_requests=30, window_seconds=60, scope="user"),
    RateLimitRule(path_prefix="/api/notifications/", max_requests=60, window_seconds=60, scope="user"),
    
    # Admin - stricter
    RateLimitRule(path_prefix="/api/admin/", max_requests=30, window_seconds=60, scope="user"),
    
    # Scraping - very strict
    RateLimitRule(path_prefix="/api/ingest/", max_requests=5, window_seconds=60, scope="ip"),
    RateLimitRule(path_prefix="/api/scrape/", max_requests=5, window_seconds=60, scope="ip"),
]


# Pre-configured limiters (for dependency injection)
AUTH_LIMITER = RateLimiter(max_requests=10, window_seconds=60)      # 10 req/min
MESSAGING_LIMITER = RateLimiter(max_requests=30, window_seconds=60)  # 30 req/min
SEARCH_LIMITER = RateLimiter(max_requests=60, window_seconds=60)     # 60 req/min
SCRAPE_LIMITER = RateLimiter(max_requests=5, window_seconds=60)      # 5 req/min


class RateLimitMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware for global rate limiting based on rules."""
    
    def __init__(self, app, rules: Optional[List[RateLimitRule]] = None, redis_url: Optional[str] = None, header_prefix: str = "X-RateLimit"):
        super().__init__(app)
        self.rules = rules or DEFAULT_RULES
        self.header_prefix = header_prefix
        self._limiters: Dict[str, RateLimiter] = {}
        
        # Initialize limiters for each unique rule
        for rule in self.rules:
            key = f"{rule.path_prefix}:{rule.max_requests}:{rule.window_seconds}"
            if key not in self._limiters:
                self._limiters[key] = RateLimiter(rule.max_requests, rule.window_seconds)
    
    def _match_rule(self, request: Request) -> Optional[RateLimitRule]:
        """Find the most specific matching rule for the request."""
        path = request.url.path
        method = request.method
        
        # Find all matching rules
        matches = []
        for rule in self.rules:
            if path.startswith(rule.path_prefix):
                if rule.methods is None or method in rule.methods:
                    matches.append(rule)
        
        if not matches:
            return None
        
        # Return the most specific (longest path prefix)
        return max(matches, key=lambda r: len(r.path_prefix))
    
    def _get_identifier(self, request: Request, scope: str) -> str:
        """Get identifier based on scope."""
        client_ip = request.client.host if request.client else "unknown"
        
        if scope == "user":
            user_id = request.headers.get("X-User-Id", client_ip)
            return f"user:{user_id}"
        elif scope == "endpoint":
            return f"endpoint:{request.url.path}:{client_ip}"
        else:  # "ip"
            return f"ip:{client_ip}"
    
    async def dispatch(self, request: Request, call_next):
        # Skip non-API paths
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        
        rule = self._match_rule(request)
        if rule is None:
            return await call_next(request)
        
        limiter_key = f"{rule.path_prefix}:{rule.max_requests}:{rule.window_seconds}"
        limiter = self._limiters[limiter_key]
        identifier = self._get_identifier(request, rule.scope)
        key = f"rl:{identifier}:{request.url.path}"
        
        allowed, retry_after = await limiter.is_allowed(key)
        
        if not allowed:
            # Rate limited - return 429 response directly (not raise)
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Please slow down."},
                headers={"Retry-After": str(retry_after or rule.window_seconds)},
            )
        
        # Add rate limit headers to successful response
        response = await call_next(request)
        response.headers[f"{self.header_prefix}-Limit"] = str(rule.max_requests)
        response.headers[f"{self.header_prefix}-Remaining"] = "0"
        response.headers[f"{self.header_prefix}-Reset"] = str(int(time.time()) + rule.window_seconds)
        return response


async def rate_limit_middleware(
    request: Request,
    limiter: RateLimiter,
    key_prefix: str = "rl",
):
    """Dependency for rate limiting endpoints."""
    client_ip = request.client.host if request.client else "unknown"
    # Try to get user ID from headers for per-user limiting
    user_id = request.headers.get("X-User-Id", client_ip)
    key = f"{key_prefix}:{user_id}:{client_ip}"

    allowed, retry_after = await limiter.is_allowed(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please slow down.",
            headers={"Retry-After": str(retry_after or 60)},
        )
