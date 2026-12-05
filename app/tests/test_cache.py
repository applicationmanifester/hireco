"""Tests for the Redis cache layer (app/cache.py)."""

import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from app.cache import _get_client, get, set, delete


def test_cache_get_set_delete():
    """Test cache operations — skips if Redis is unavailable."""
    client = _get_client()
    if client is None:
        pytest.skip("Redis not available — cache operations skipped")

    async def _run():
        try:
            await client.ping()
        except Exception:
            pytest.skip("Redis not reachable — cache operations skipped")

        await set("test_key", {"value": 42}, ttl=60)
        val = await get("test_key")
        assert val == {"value": 42}
        await delete("test_key")
        val2 = await get("test_key")
        assert val2 is None

    asyncio.run(_run())
