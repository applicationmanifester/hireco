"""
Redis pub/sub bridge for scaling WebSocket messaging across multiple server instances.

When multiple Hireco instances run behind a load balancer, each instance
maintains its own WebSocket connections. Redis pub/sub forwards messages
published on one instance to all other instances so that subscribers
receive messages regardless of which server their WebSocket is connected to.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Callable, Any, Optional
import redis.asyncio as redis

logger = logging.getLogger(__name__)


class RedisPubSub:
    """Async Redis pub/sub client for WebSocket message fan-out."""

    def __init__(self, url: str = "redis://localhost:6379/0"):
        self.url = url
        self._redis: Optional[redis.Redis] = None
        self._pubsub: Optional[redis.client.PubSub] = None
        self._listener_task: Optional[asyncio.Task] = None
        self._handlers: dict[str, list[Callable[[dict], Any]]] = {}
        self._connected = False

    async def connect(self) -> None:
        if self._connected:
            return
        try:
            self._redis = redis.Redis.from_url(self.url, decode_responses=True)
            await self._redis.ping()
            self._pubsub = self._redis.pubsub()
            self._listener_task = asyncio.create_task(self._listen())
            self._connected = True
            logger.info("[Redis] Pub/sub connected and listening")
        except Exception as exc:
            logger.warning(f"[Redis] Pub/sub unavailable (continuing in single-instance mode): {exc}")
            self._connected = False

    async def disconnect(self) -> None:
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
        if self._pubsub:
            try:
                await self._pubsub.aclose()
            except Exception:
                pass
        if self._redis:
            try:
                await self._redis.aclose()
            except Exception:
                pass
        self._connected = False
        logger.info("[Redis] Pub/sub disconnected")

    async def publish(self, channel: str, message: dict) -> None:
        """Publish a JSON message to a Redis channel."""
        if not self._connected or not self._redis:
            return
        try:
            await self._redis.publish(channel, json.dumps(message, default=str))
        except Exception as exc:
            logger.error(f"[Redis] Publish failed on {channel}: {exc}")

    async def subscribe(self, channel: str, handler: Callable[[dict], Any]) -> None:
        """Subscribe to a Redis channel with a handler coroutine."""
        if not self._connected or not self._redis or not self._pubsub:
            return
        self._handlers.setdefault(channel, []).append(handler)
        try:
            await self._pubsub.subscribe(channel)
            logger.info(f"[Redis] Subscribed to {channel}")
        except Exception as exc:
            logger.error(f"[Redis] Subscribe failed on {channel}: {exc}")

    async def _listen(self) -> None:
        """Internal loop: read Redis messages and dispatch to handlers."""
        if not self._pubsub:
            return
        while True:
            try:
                message = await self._pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=1.0
                )
                if message and message.get("type") == "message":
                    channel = message["channel"]
                    data = json.loads(message["data"])
                    for handler in self._handlers.get(channel, []):
                        try:
                            if asyncio.iscoroutinefunction(handler):
                                await handler(data)
                            else:
                                handler(data)
                        except Exception as exc:
                            logger.error(f"[Redis] Handler error for {channel}: {exc}")
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(f"[Redis] Listener error: {exc}")
                await asyncio.sleep(1)


# Singleton instance
redis_pubsub = RedisPubSub()

__all__ = ["redis_pubsub", "RedisPubSub"]
