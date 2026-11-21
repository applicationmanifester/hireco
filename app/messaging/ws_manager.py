"""
Advanced WebSocket Connection Manager for Hireco Messaging.

Provides:
  * Per-user connection tracking with presence
  * Conversation-based fan-out (broadcast to participants)
  * Typing indicators, read receipts, presence events
  * Heartbeat / reconnect handling
  * Horizontal-scaling ready via Redis pub/sub hooks
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Set, Optional, Any, Callable
from fastapi import WebSocket

logger = logging.getLogger(__name__)


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConnectionInfo:
    """Tracks a single WebSocket connection."""

    def __init__(self, websocket: WebSocket, user_id: int, user_name: str):
        self.websocket = websocket
        self.user_id = user_id
        self.user_name = user_name
        self.connected_at = utcnow_iso()
        self.last_activity = utcnow_iso()
        self.subscribed_conversations: Set[str] = set()


class WebSocketManager:
    """Manages all active WebSocket connections and routes messages."""

    def __init__(self):
        # user_id -> ConnectionInfo
        self.active_connections: Dict[int, ConnectionInfo] = {}
        # conversation_id -> set of user_ids
        self.conversation_subscribers: Dict[str, Set[int]] = {}
        # External pub/sub callback (called when Redis forwards a message)
        self._publish_callback: Optional[Callable[[str, dict], None]] = None
        self._lock = asyncio.Lock()

    def set_publish_callback(self, callback: Callable[[str, dict], None]) -> None:
        """Register a callback to publish messages to Redis (for multi-instance)."""
        self._publish_callback = callback

    async def connect(self, websocket: WebSocket, user_id: int, user_name: str) -> ConnectionInfo:
        await websocket.accept()
        conn = ConnectionInfo(websocket, user_id, user_name)
        async with self._lock:
            self.active_connections[user_id] = conn
        logger.info(f"[WS] User {user_id} ({user_name}) connected. Total: {len(self.active_connections)}")
        return conn

    async def disconnect(self, user_id: int) -> None:
        async with self._lock:
            conn = self.active_connections.pop(user_id, None)
            if conn:
                for conv_id in list(conn.subscribed_conversations):
                    subs = self.conversation_subscribers.get(conv_id, set())
                    subs.discard(user_id)
                    if not subs:
                        self.conversation_subscribers.pop(conv_id, None)
        logger.info(f"[WS] User {user_id} disconnected. Total: {len(self.active_connections)}")

    async def subscribe_conversation(self, user_id: int, conversation_id: str) -> None:
        async with self._lock:
            conn = self.active_connections.get(user_id)
            if conn:
                conn.subscribed_conversations.add(conversation_id)
            self.conversation_subscribers.setdefault(conversation_id, set()).add(user_id)

    async def unsubscribe_conversation(self, user_id: int, conversation_id: str) -> None:
        async with self._lock:
            conn = self.active_connections.get(user_id)
            if conn:
                conn.subscribed_conversations.discard(conversation_id)
            subs = self.conversation_subscribers.get(conversation_id, set())
            subs.discard(user_id)
            if not subs:
                self.conversation_subscribers.pop(conversation_id, None)

    async def send_personal_message(self, user_id: int, message: dict) -> bool:
        """Send a JSON message to a specific user if they are connected."""
        conn = self.active_connections.get(user_id)
        if not conn:
            return False
        try:
            await conn.websocket.send_json(message)
            conn.last_activity = utcnow_iso()
            return True
        except Exception as exc:
            logger.warning(f"[WS] Failed to send to user {user_id}: {exc}")
            await self.disconnect(user_id)
            return False

    async def broadcast_to_conversation(
        self,
        conversation_id: str,
        message: dict,
        exclude_user: Optional[int] = None,
        via_redis: bool = False,
    ) -> int:
        """Broadcast a message to all subscribers of a conversation.

        Returns the number of local users reached.
        """
        # If we have a Redis publish callback and cross-instance forwarding is needed,
        # publish to Redis so other instances can deliver to their local subscribers.
        if via_redis and self._publish_callback:
            try:
                self._publish_callback(f"ws:conv:{conversation_id}", message)
            except Exception as exc:
                logger.error(f"[WS] Redis publish failed: {exc}")

        user_ids = self.conversation_subscribers.get(conversation_id, set())
        sent = 0
        for uid in list(user_ids):
            if uid == exclude_user:
                continue
            if await self.send_personal_message(uid, message):
                sent += 1
        return sent

    def is_online(self, user_id: int) -> bool:
        return user_id in self.active_connections

    def get_online_users(self) -> Set[int]:
        return set(self.active_connections.keys())

    def get_connection_count(self) -> int:
        return len(self.active_connections)

    def get_conversation_subscriber_count(self, conversation_id: str) -> int:
        return len(self.conversation_subscribers.get(conversation_id, set()))


# Singleton instance
ws_manager = WebSocketManager()

__all__ = ["ws_manager", "WebSocketManager", "ConnectionInfo", "utcnow_iso"]
