"""Redis-backed caching layer for Hireco.

Provides a simple async/sync cache decorator and helper functions
to cache expensive job search results, ranking scores, and scraper
responses. Falls back gracefully when Redis is unavailable.
"""

from __future__ import annotations

import json
import logging
import os
import time
from functools import wraps
from typing import Any, Callable, Optional

logger = logging.getLogger("hireco.cache")

# Lazy Redis import so the module imports cleanly without redis installed
try:
    import redis.asyncio as aioredis

    _REDIS_AVAILABLE = True
except ImportError:  # pragma: no cover - redis optional in dev
    aioredis = None  # type: ignore[assignment]
    _REDIS_AVAILABLE = False

_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
_DEFAULT_TTL = int(os.getenv("CACHE_DEFAULT_TTL", "300"))  # 5 minutes

_client: Optional[Any] = None


def _get_client() -> Optional[Any]:
    """Return a Redis client (singleton) or None if Redis is unavailable."""
    global _client
    if not _REDIS_AVAILABLE:
        return None
    if _client is None:
        try:
            _client = aioredis.from_url(_REDIS_URL, decode_responses=True)
        except Exception as exc:  # pragma: no cover - Redis may be down
            logger.warning("Redis unavailable, caching disabled: %s", exc)
            _client = None
    return _client


async def get(key: str) -> Optional[Any]:
    """Get a cached value by key."""
    client = _get_client()
    if client is None:
        return None
    try:
        raw = await client.get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Cache get failed for %s: %s", key, exc)
        return None


async def set(key: str, value: Any, ttl: int = _DEFAULT_TTL) -> bool:
    """Set a cached value with TTL in seconds."""
    client = _get_client()
    if client is None:
        return False
    try:
        await client.set(key, json.dumps(value), ex=ttl)
        return True
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Cache set failed for %s: %s", key, exc)
        return False


async def delete(key: str) -> bool:
    """Delete a cached key."""
    client = _get_client()
    if client is None:
        return False
    try:
        await client.delete(key)
        return True
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Cache delete failed for %s: %s", key, exc)
        return False


async def clear_pattern(pattern: str) -> int:
    """Delete all keys matching a pattern. Returns count of deleted keys."""
    client = _get_client()
    if client is None:
        return 0
    try:
        keys = await client.keys(pattern)
        if keys:
            return await client.delete(*keys)
        return 0
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Cache clear_pattern failed for %s: %s", pattern, exc)
        return 0


def cached(ttl: int = _DEFAULT_TTL, key_prefix: str = "cache"):
    """Decorator to cache an async function's return value in Redis.

    Cache key = f"{key_prefix}:{func_name}:{args_hash}:{kwargs_hash}"
    Falls back to calling the function if Redis is unavailable.
    """

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Build a deterministic cache key from args/kwargs
            key_parts = [key_prefix, func.__name__]
            for a in args:
                key_parts.append(str(a))
            for k, v in sorted(kwargs.items()):
                key_parts.append(f"{k}={v}")
            cache_key = ":".join(key_parts)

            cached_val = await get(cache_key)
            if cached_val is not None:
                return cached_val

            result = await func(*args, **kwargs)
            await set(cache_key, result, ttl=ttl)
            return result

        return wrapper

    return decorator


async def warm_cache() -> None:
    """Pre-warm commonly accessed cache entries (called on startup)."""
    # Placeholder for future cache warming logic
    logger.info("Cache warm-up skipped (no entries configured)")
