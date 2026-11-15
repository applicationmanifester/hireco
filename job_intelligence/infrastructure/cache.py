"""
Multi-tier caching layer with Redis, local memory, and cache warming.
"""
import asyncio
import json
import logging
import pickle
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Callable, TypeVar, Generic, Union
from dataclasses import dataclass
from functools import wraps

import redis.asyncio as redis
from redis.asyncio import Redis, ConnectionPool
from redis.exceptions import RedisError

from ..config import get_settings, RedisConfig
from ..models import Job, Company, JobSearchFilters, JobSearchResult

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass
class CacheStats:
    """Cache statistics."""
    hits: int = 0
    misses: int = 0
    sets: int = 0
    deletes: int = 0
    errors: int = 0
    
    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0


class LocalCache:
    """In-memory LRU cache with TTL support."""
    
    def __init__(self, max_size: int = 10000, default_ttl: int = 300):
        self.max_size = max_size
        self.default_ttl = default_ttl
        self._cache: Dict[str, tuple[Any, float]] = {}  # key -> (value, expiry)
        self._access_times: Dict[str, float] = {}
        self.stats = CacheStats()
        self._lock = asyncio.Lock()
    
    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            if key not in self._cache:
                self.stats.misses += 1
                return None
            
            value, expiry = self._cache[key]
            if time.time() > expiry:
                del self._cache[key]
                if key in self._access_times:
                    del self._access_times[key]
                self.stats.misses += 1
                return None
            
            self._access_times[key] = time.time()
            self.stats.hits += 1
            return value
    
    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        async with self._lock:
            # Evict if at max size
            if len(self._cache) >= self.max_size and key not in self._cache:
                await self._evict_lru()
            
            expiry = time.time() + (ttl or self.default_ttl)
            self._cache[key] = (value, expiry)
            self._access_times[key] = time.time()
            self.stats.sets += 1
            return True
    
    async def delete(self, key: str) -> bool:
        async with self._lock:
            if key in self._cache:
                del self._cache[key]
                if key in self._access_times:
                    del self._access_times[key]
                self.stats.deletes += 1
                return True
            return False
    
    async def clear(self):
        async with self._lock:
            self._cache.clear()
            self._access_times.clear()
    
    async def _evict_lru(self):
        """Evict least recently used item."""
        if not self._access_times:
            return
        lru_key = min(self._access_times, key=self._access_times.get)
        del self._cache[lru_key]
        del self._access_times[lru_key]
    
    async def get_stats(self) -> Dict[str, Any]:
        return {
            "size": len(self._cache),
            "max_size": self.max_size,
            "hits": self.stats.hits,
            "misses": self.stats.misses,
            "hit_rate": self.stats.hit_rate,
        }


class RedisCache:
    """Redis distributed cache with connection pooling."""
    
    def __init__(self, config: RedisConfig, prefix: str = "ji:"):
        self.config = config
        self.prefix = prefix
        self.pool: Optional[ConnectionPool] = None
        self.client: Optional[Redis] = None
        self.stats = CacheStats()
    
    async def connect(self):
        """Initialize Redis connection pool."""
        self.pool = ConnectionPool.from_url(
            self.config.url,
            max_connections=self.config.max_connections,
            socket_timeout=self.config.socket_timeout,
            socket_connect_timeout=self.config.socket_connect_timeout,
            decode_responses=self.config.decode_responses,
        )
        self.client = redis.Redis(connection_pool=self.pool)
        logger.info(f"Redis cache connected: {self.config.host}:{self.config.port}")
    
    async def disconnect(self):
        """Close Redis connections."""
        if self.client:
            await self.client.close()
        if self.pool:
            await self.pool.disconnect()
        logger.info("Redis cache disconnected")
    
    def _key(self, key: str) -> str:
        return f"{self.prefix}{key}"
    
    async def get(self, key: str) -> Optional[Any]:
        try:
            data = await self.client.get(self._key(key))
            if data is None:
                self.stats.misses += 1
                return None
            self.stats.hits += 1
            return json.loads(data)
        except RedisError as e:
            logger.error(f"Redis get error: {e}")
            self.stats.errors += 1
            self.stats.misses += 1
            return None
        except json.JSONDecodeError:
            self.stats.misses += 1
            return None
    
    async def get_raw(self, key: str) -> Optional[bytes]:
        try:
            data = await self.client.get(self._key(key))
            if data is None:
                self.stats.misses += 1
                return None
            self.stats.hits += 1
            return data
        except RedisError as e:
            logger.error(f"Redis get_raw error: {e}")
            self.stats.errors += 1
            self.stats.misses += 1
            return None
    
    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        try:
            data = json.dumps(value, default=str)
            await self.client.setex(self._key(key), ttl or 3600, data)
            self.stats.sets += 1
            return True
        except RedisError as e:
            logger.error(f"Redis set error: {e}")
            self.stats.errors += 1
            return False
    
    async def set_raw(self, key: str, value: bytes, ttl: Optional[int] = None) -> bool:
        try:
            await self.client.setex(self._key(key), ttl or 3600, value)
            self.stats.sets += 1
            return True
        except RedisError as e:
            logger.error(f"Redis set_raw error: {e}")
            self.stats.errors += 1
            return False
    
    async def delete(self, key: str) -> bool:
        try:
            result = await self.client.delete(self._key(key))
            self.stats.deletes += 1
            return result > 0
        except RedisError as e:
            logger.error(f"Redis delete error: {e}")
            self.stats.errors += 1
            return False
    
    async def delete_pattern(self, pattern: str) -> int:
        try:
            keys = []
            async for key in self.client.scan_iter(match=self._key(pattern)):
                keys.append(key)
            if keys:
                result = await self.client.delete(*keys)
                self.stats.deletes += result
                return result
            return 0
        except RedisError as e:
            logger.error(f"Redis delete_pattern error: {e}")
            self.stats.errors += 1
            return 0
    
    async def exists(self, key: str) -> bool:
        try:
            return await self.client.exists(self._key(key)) > 0
        except RedisError:
            return False
    
    async def expire(self, key: str, ttl: int) -> bool:
        try:
            return await self.client.expire(self._key(key), ttl)
        except RedisError:
            return False
    
    async def ttl(self, key: str) -> int:
        try:
            return await self.client.ttl(self._key(key))
        except RedisError:
            return -1
    
    async def increment(self, key: str, amount: int = 1) -> int:
        try:
            return await self.client.incrby(self._key(key), amount)
        except RedisError as e:
            logger.error(f"Redis increment error: {e}")
            self.stats.errors += 1
            return 0
    
    async def get_json(self, key: str) -> Optional[Dict]:
        return await self.get(key)
    
    async def set_json(self, key: str, value: Dict, ttl: Optional[int] = None) -> bool:
        return await self.set(key, value, ttl)
    
    async def get_list(self, key: str, start: int = 0, end: int = -1) -> List[Any]:
        try:
            data = await self.client.lrange(self._key(key), start, end)
            self.stats.hits += 1
            return [json.loads(item) for item in data]
        except RedisError as e:
            logger.error(f"Redis get_list error: {e}")
            self.stats.errors += 1
            return []
    
    async def set_list(self, key: str, values: List[Any], ttl: Optional[int] = None) -> bool:
        try:
            pipe = self.client.pipeline()
            pipe.delete(self._key(key))
            if values:
                pipe.rpush(self._key(key), *[json.dumps(v, default=str) for v in values])
                if ttl:
                    pipe.expire(self._key(key), ttl)
            await pipe.execute()
            self.stats.sets += 1
            return True
        except RedisError as e:
            logger.error(f"Redis set_list error: {e}")
            self.stats.errors += 1
            return False
    
    async def push_list(self, key: str, *values: Any) -> int:
        try:
            return await self.client.rpush(self._key(key), *[json.dumps(v, default=str) for v in values])
        except RedisError as e:
            logger.error(f"Redis push_list error: {e}")
            self.stats.errors += 1
            return 0
    
    async def pop_list(self, key: str) -> Optional[Any]:
        try:
            data = await self.client.lpop(self._key(key))
            if data is None:
                return None
            self.stats.hits += 1
            return json.loads(data)
        except RedisError as e:
            logger.error(f"Redis pop_list error: {e}")
            self.stats.errors += 1
            return None
    
    async def get_set(self, key: str) -> set:
        try:
            data = await self.client.smembers(self._key(key))
            self.stats.hits += 1
            return set(data)
        except RedisError as e:
            logger.error(f"Redis get_set error: {e}")
            self.stats.errors += 1
            return set()
    
    async def add_to_set(self, key: str, *values: Any) -> int:
        try:
            return await self.client.sadd(self._key(key), *[json.dumps(v, default=str) for v in values])
        except RedisError as e:
            logger.error(f"Redis add_to_set error: {e}")
            self.stats.errors += 1
            return 0
    
    async def remove_from_set(self, key: str, *values: Any) -> int:
        try:
            return await self.client.srem(self._key(key), *[json.dumps(v, default=str) for v in values])
        except RedisError as e:
            logger.error(f"Redis remove_from_set error: {e}")
            self.stats.errors += 1
            return 0
    
    async def get_hash(self, key: str) -> Dict[str, Any]:
        try:
            data = await self.client.hgetall(self._key(key))
            self.stats.hits += 1
            return {k: json.loads(v) for k, v in data.items()}
        except RedisError as e:
            logger.error(f"Redis get_hash error: {e}")
            self.stats.errors += 1
            return {}
    
    async def set_hash(self, key: str, mapping: Dict[str, Any], ttl: Optional[int] = None) -> bool:
        try:
            pipe = self.client.pipeline()
            pipe.delete(self._key(key))
            if mapping:
                pipe.hset(self._key(key), mapping={k: json.dumps(v, default=str) for k, v in mapping.items()})
                if ttl:
                    pipe.expire(self._key(key), ttl)
            await pipe.execute()
            self.stats.sets += 1
            return True
        except RedisError as e:
            logger.error(f"Redis set_hash error: {e}")
            self.stats.errors += 1
            return False
    
    async def health_check(self) -> Dict[str, Any]:
        try:
            start = time.time()
            await self.client.ping()
            latency = (time.time() - start) * 1000
            return {"status": "healthy", "latency_ms": latency}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
    
    async def get_stats(self) -> Dict[str, Any]:
        try:
            info = await self.client.info("memory")
            return {
                "hits": self.stats.hits,
                "misses": self.stats.misses,
                "hit_rate": self.stats.hit_rate,
                "sets": self.stats.sets,
                "deletes": self.stats.deletes,
                "errors": self.stats.errors,
                "memory_used": info.get("used_memory_human", "unknown"),
                "connected_clients": info.get("connected_clients", 0),
            }
        except Exception as e:
            return {"error": str(e)}


class MultiTierCache:
    """Multi-tier cache: Local (L1) -> Redis (L2)"""
    
    def __init__(
        self,
        local_cache: LocalCache,
        redis_cache: RedisCache,
        local_ttl: int = 60,
        redis_ttl: int = 3600,
    ):
        self.local = local_cache
        self.redis = redis_cache
        self.local_ttl = local_ttl
        self.redis_ttl = redis_ttl
    
    async def get(self, key: str) -> Optional[Any]:
        # Try L1 (local)
        value = await self.local.get(key)
        if value is not None:
            return value
        
        # Try L2 (Redis)
        value = await self.redis.get(key)
        if value is not None:
            # Populate L1
            await self.local.set(key, value, self.local_ttl)
            return value
        
        return None
    
    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        # Set in both tiers
        local_ok = await self.local.set(key, value, min(ttl or self.redis_ttl, self.local_ttl))
        redis_ok = await self.redis.set(key, value, ttl or self.redis_ttl)
        return local_ok and redis_ok
    
    async def delete(self, key: str) -> bool:
        local_ok = await self.local.delete(key)
        redis_ok = await self.redis.delete(key)
        return local_ok or redis_ok
    
    async def clear_local(self):
        await self.local.clear()


# ============================================================================
# CACHE DECORATORS
# ============================================================================

def cached(
    cache: MultiTierCache,
    key_prefix: str = "",
    ttl: int = 3600,
    key_builder: Callable[..., str] = None,
):
    """Decorator for caching function results."""
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            # Build cache key
            if key_builder:
                cache_key = key_builder(*args, **kwargs)
            else:
                # Default key from function name and args
                import inspect
                sig = inspect.signature(func)
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                key_parts = [func.__module__, func.__qualname__]
                for k, v in bound.arguments.items():
                    key_parts.append(f"{k}={v}")
                cache_key = key_prefix + ":" + ":".join(key_parts)
            
            # Try cache
            cached_value = await cache.get(cache_key)
            if cached_value is not None:
                return cached_value
            
            # Execute function
            result = await func(*args, **kwargs)
            
            # Store in cache
            await cache.set(cache_key, result, ttl)
            
            return result
        return wrapper
    return decorator


def invalidate_cache(cache: MultiTierCache, key_prefix: str = ""):
    """Decorator for invalidating cache after function execution."""
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            result = await func(*args, **kwargs)
            # Invalidate related keys
            pattern = f"{key_prefix}:*"
            await cache.redis.delete_pattern(pattern)
            return result
        return wrapper
    return decorator


# ============================================================================
# SPECIALIZED CACHES
# ============================================================================

class JobCache:
    """Specialized cache for jobs."""
    
    def __init__(self, cache: MultiTierCache):
        self.cache = cache
        self.prefix = "job:"
        self.search_prefix = "search:"
        self.company_prefix = "company:"
    
    async def get_job(self, job_id: str) -> Optional[Job]:
        return await self.cache.get(f"{self.prefix}{job_id}")
    
    async def set_job(self, job: Job, ttl: int = 3600) -> bool:
        return await self.cache.set(f"{self.prefix}{job.id}", job.model_dump(), ttl)
    
    async def get_job_by_fingerprint(self, fingerprint: str) -> Optional[Job]:
        return await self.cache.get(f"{self.prefix}fp:{fingerprint}")
    
    async def set_job_by_fingerprint(self, job: Job, ttl: int = 3600) -> bool:
        return await self.cache.set(f"{self.prefix}fp:{job.fingerprint}", job.model_dump(), ttl)
    
    async def invalidate_job(self, job_id: str, fingerprint: str = None):
        await self.cache.delete(f"{self.prefix}{job_id}")
        if fingerprint:
            await self.cache.delete(f"{self.prefix}fp:{fingerprint}")
    
    async def get_search(self, filters: JobSearchFilters, page: int) -> Optional[JobSearchResult]:
        key = self._search_key(filters, page)
        return await self.cache.get(key)
    
    async def set_search(self, filters: JobSearchFilters, page: int, result: JobSearchResult, ttl: int = 300) -> bool:
        key = self._search_key(filters, page)
        return await self.cache.set(key, result.model_dump(), ttl)
    
    async def invalidate_search(self, company_domain: str = None):
        if company_domain:
            await self.cache.redis.delete_pattern(f"{self.search_prefix}*{company_domain}*")
        else:
            await self.cache.redis.delete_pattern(f"{self.search_prefix}*")
    
    def _search_key(self, filters: JobSearchFilters, page: int) -> str:
        import hashlib
        filter_str = filters.model_dump_json(sort_keys=True)
        hash_key = hashlib.sha256(filter_str.encode()).hexdigest()[:16]
        return f"{self.search_prefix}{hash_key}:{page}"
    
    async def get_company(self, domain: str) -> Optional[Company]:
        return await self.cache.get(f"{self.company_prefix}{domain}")
    
    async def set_company(self, company: Company, ttl: int = 7200) -> bool:
        return await self.cache.set(f"{self.company_prefix}{company.domain}", company.model_dump(), ttl)
    
    async def invalidate_company(self, domain: str):
        await self.cache.delete(f"{self.company_prefix}{domain}")


class RateLimitCache:
    """Redis-based rate limiter with token bucket."""
    
    def __init__(self, redis_cache: RedisCache):
        self.redis = redis_cache
        self.prefix = "ratelimit:"
    
    async def check_rate_limit(
        self,
        key: str,
        limit: int,
        window: int,
        tokens: int = 1
    ) -> tuple[bool, Dict[str, Any]]:
        """
        Check rate limit using sliding window log.
        Returns (allowed, info_dict)
        """
        now = time.time()
        redis_key = f"{self.prefix}{key}"
        
        # Clean old entries
        await self.redis.client.zremrangebyscore(redis_key, 0, now - window)
        
        # Get current count
        current = await self.redis.client.zcard(redis_key)
        
        if current + tokens <= limit:
            # Add new entries
            for i in range(tokens):
                await self.redis.client.zadd(redis_key, {f"{now}:{i}": now})
            await self.redis.client.expire(redis_key, window)
            
            return True, {
                "allowed": True,
                "remaining": limit - current - tokens,
                "limit": limit,
                "reset_at": now + window,
            }
        else:
            # Get oldest entry to calculate retry-after
            oldest = await self.redis.client.zrange(redis_key, 0, 0, withscores=True)
            retry_after = 0
            if oldest:
                retry_after = int(oldest[0][1] + window - now) + 1
            
            return False, {
                "allowed": False,
                "remaining": 0,
                "limit": limit,
                "retry_after": retry_after,
                "reset_at": now + window,
            }
    
    async def get_current_usage(self, key: str, window: int) -> int:
        now = time.time()
        redis_key = f"{self.prefix}{key}"
        await self.redis.client.zremrangebyscore(redis_key, 0, now - window)
        return await self.redis.client.zcard(redis_key)


# ============================================================================
# GLOBAL INSTANCES
# ============================================================================

_local_cache: Optional[LocalCache] = None
_redis_cache: Optional[RedisCache] = None
_multi_tier_cache: Optional[MultiTierCache] = None
_job_cache: Optional[JobCache] = None
_rate_limit_cache: Optional[RateLimitCache] = None


async def get_local_cache() -> LocalCache:
    global _local_cache
    if _local_cache is None:
        settings = get_settings()
        _local_cache = LocalCache(max_size=10000, default_ttl=60)
    return _local_cache


async def get_redis_cache() -> RedisCache:
    global _redis_cache
    if _redis_cache is None:
        settings = get_settings()
        _redis_cache = RedisCache(settings.storage.redis, prefix=settings.storage.cache_prefix)
        await _redis_cache.connect()
    return _redis_cache


async def get_cache() -> MultiTierCache:
    global _multi_tier_cache
    if _multi_tier_cache is None:
        local = await get_local_cache()
        redis_cache = await get_redis_cache()
        settings = get_settings()
        _multi_tier_cache = MultiTierCache(
            local, redis_cache,
            local_ttl=60,
            redis_ttl=settings.storage.cache_ttl,
        )
    return _multi_tier_cache


async def get_job_cache() -> JobCache:
    global _job_cache
    if _job_cache is None:
        cache = await get_cache()
        _job_cache = JobCache(cache)
    return _job_cache


async def get_rate_limit_cache() -> RateLimitCache:
    global _rate_limit_cache
    if _rate_limit_cache is None:
        redis_cache = await get_redis_cache()
        _rate_limit_cache = RateLimitCache(redis_cache)
    return _rate_limit_cache


async def close_caches():
    global _local_cache, _redis_cache, _multi_tier_cache, _job_cache, _rate_limit_cache
    if _redis_cache:
        await _redis_cache.disconnect()
    _local_cache = None
    _redis_cache = None
    _multi_tier_cache = None
    _job_cache = None
    _rate_limit_cache = None