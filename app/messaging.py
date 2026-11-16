"""
User Following & Direct 1-on-1 Messaging System for Hireco.
Enforces follow-acceptance permissions before messaging is unlocked.
"""
import os
import uuid
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, HTTPException, Depends, Header, Query, Request, status
from pydantic import BaseModel, Field

try:
    from jose import JWTError, jwt
    from app.auth import SECRET_KEY, ALGORITHM, get_user_by_email
except ImportError:
    SECRET_KEY = "hireco-secure-default-jwt-secret-key-39f82d1b7e4a90c582"
    ALGORITHM = "HS256"

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["network-messaging"])

_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "hireco.db",
)


@contextmanager
def _db_conn():
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_messaging_tables():
    """Initializes tables for following/connections, conversation summaries, and 1-on-1 messages."""
    with _db_conn() as conn:
        conn.executescript(
            """
CREATE TABLE IF NOT EXISTS user_follows (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_id     INTEGER NOT NULL,
    target_id        INTEGER NOT NULL,
    status           TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'accepted' | 'declined' | 'blocked'
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    FOREIGN KEY(requester_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(target_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(requester_id, target_id)
);

CREATE TABLE IF NOT EXISTS direct_conversations (
    id                TEXT PRIMARY KEY,
    user_a_id         INTEGER NOT NULL,
    user_b_id         INTEGER NOT NULL,
    last_message_text TEXT DEFAULT '',
    last_message_at   TEXT NOT NULL,
    unread_user_a     INTEGER NOT NULL DEFAULT 0,
    unread_user_b     INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    FOREIGN KEY(user_a_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(user_b_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(user_a_id, user_b_id)
);

CREATE TABLE IF NOT EXISTS direct_messages (
    id                TEXT PRIMARY KEY,
    conversation_id   TEXT NOT NULL,
    sender_id         INTEGER NOT NULL,
    receiver_id       INTEGER NOT NULL,
    content           TEXT NOT NULL,
    job_id_attachment TEXT DEFAULT '',
    is_read           INTEGER NOT NULL DEFAULT 0,
    read_at           TEXT DEFAULT '',
    created_at        TEXT NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES direct_conversations(id) ON DELETE CASCADE,
    FOREIGN KEY(sender_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(receiver_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_follows_lookup ON user_follows(requester_id, target_id, status);
CREATE INDEX IF NOT EXISTS idx_follows_target ON user_follows(target_id, status);
CREATE INDEX IF NOT EXISTS idx_conv_users ON direct_conversations(user_a_id, user_b_id);
CREATE INDEX IF NOT EXISTS idx_msg_conv_time ON direct_messages(conversation_id, created_at);
            """
        )
        conn.commit()
    logger.info("Hireco Network & Messaging tables initialized at %s", _DB_PATH)


# ---------------------------------------------------------------------------
# Auth Helper: Resolves authenticated user via Bearer JWT or X-User-Id header
# ---------------------------------------------------------------------------

def resolve_user(
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[int] = Header(None, alias="X-User-Id"),
) -> Dict[str, Any]:
    """
    Extracts the authenticated user.
    1. First tries Bearer JWT token if supplied.
    2. Falls back to X-User-Id (or query) for seamless frontend/demo usage.
    """
    with _db_conn() as conn:
        if authorization and authorization.startswith("Bearer "):
            token = authorization[7:].strip()
            try:
                payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
                email = payload.get("sub")
                if email:
                    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
                    if user:
                        return dict(user)
            except Exception as e:
                logger.debug("Bearer token decode failed: %s", e)

        if x_user_id:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (x_user_id,)).fetchone()
            if user:
                return dict(user)

        # Default fallback for demo / unauthenticated sessions: User ID 1 (e.g. Bhargav)
        demo_user = conn.execute("SELECT * FROM users ORDER BY id ASC LIMIT 1").fetchone()
        if demo_user:
            return dict(demo_user)

        # If database is completely empty of users, synthesize a temporary user ID
        return {
            "id": 1,
            "email": "demo@hireco.dev",
            "full_name": "Bhargav Gandhodhi Krishna",
            "headline": "Product Management · Software Engineer",
        }


def get_conversation_id(user_1: int, user_2: int) -> str:
    """Deterministic conversation identifier between two users."""
    u_min, u_max = sorted([int(user_1), int(user_2)])
    return f"dm_{u_min}_{u_max}"


def check_is_messaging_unlocked(conn: sqlite3.Connection, user_1: int, user_2: int) -> bool:
    """
    Permission check: messaging is unlocked IF:
    - User 1 follows User 2 and status is 'accepted', OR
    - User 2 follows User 1 and status is 'accepted'
    """
    row = conn.execute(
        """
        SELECT id FROM user_follows
        WHERE ((requester_id = ? AND target_id = ?) OR (requester_id = ? AND target_id = ?))
          AND status = 'accepted'
        LIMIT 1
        """,
        (user_1, user_2, user_2, user_1),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Pydantic Request / Response Models
# ---------------------------------------------------------------------------

class SendMessagePayload(BaseModel):
    receiver_id: int = Field(..., description="Target user ID to receive the message")
    content: str = Field(..., min_length=1, max_length=2000, description="Message text")
    job_id_attachment: Optional[str] = Field(None, description="Optional attached job ID")


# ---------------------------------------------------------------------------
# Network & Follow Endpoints
# ---------------------------------------------------------------------------

@router.post("/network/follow/{target_user_id}")
def send_follow_request(
    target_user_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Initiates a follow request to target user. Sets status to 'pending'."""
    requester_id = user["id"]
    if requester_id == target_user_id:
        raise HTTPException(status_code=400, detail="You cannot follow yourself.")

    now = datetime.now(timezone.utc).isoformat()
    with _db_conn() as conn:
        # Check target user exists
        target = conn.execute("SELECT id, full_name, email FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if not target:
            # Check if there are other users or allow following id
            pass

        # Check existing follow relationship
        existing = conn.execute(
            "SELECT * FROM user_follows WHERE requester_id = ? AND target_id = ?",
            (requester_id, target_user_id),
        ).fetchone()

        if existing:
            status = existing["status"]
            if status == "accepted":
                return {"message": "Already following user", "status": "accepted"}
            if status == "pending":
                return {"message": "Follow request already pending", "status": "pending"}
            # If declined or unlinked, update back to pending
            conn.execute(
                "UPDATE user_follows SET status = 'pending', updated_at = ? WHERE id = ?",
                (now, existing["id"]),
            )
            conn.commit()
            return {"message": "Follow request sent", "status": "pending"}

        conn.execute(
            """
            INSERT INTO user_follows (requester_id, target_id, status, created_at, updated_at)
            VALUES (?, ?, 'pending', ?, ?)
            """,
            (requester_id, target_user_id, now, now),
        )
        conn.commit()

    return {"message": "Follow request sent successfully", "status": "pending"}


@router.post("/network/requests/{request_id}/accept")
def accept_follow_request(
    request_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Accepts an incoming follow request. Unlocks direct 1-on-1 messaging!"""
    current_user_id = user["id"]
    now = datetime.now(timezone.utc).isoformat()

    with _db_conn() as conn:
        req = conn.execute(
            "SELECT * FROM user_follows WHERE id = ? AND target_id = ?",
            (request_id, current_user_id),
        ).fetchone()

        if not req:
            raise HTTPException(status_code=404, detail="Follow request not found or not addressed to you.")

        conn.execute(
            "UPDATE user_follows SET status = 'accepted', updated_at = ? WHERE id = ?",
            (now, request_id),
        )
        conn.commit()

    return {"message": "Follow request accepted. Messaging is now unlocked!", "status": "accepted"}


@router.post("/network/requests/{request_id}/decline")
def decline_follow_request(
    request_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Declines an incoming follow request."""
    current_user_id = user["id"]
    now = datetime.now(timezone.utc).isoformat()

    with _db_conn() as conn:
        req = conn.execute(
            "SELECT * FROM user_follows WHERE id = ? AND target_id = ?",
            (request_id, current_user_id),
        ).fetchone()

        if not req:
            raise HTTPException(status_code=404, detail="Follow request not found.")

        conn.execute(
            "UPDATE user_follows SET status = 'declined', updated_at = ? WHERE id = ?",
            (now, request_id),
        )
        conn.commit()

    return {"message": "Follow request declined.", "status": "declined"}


@router.delete("/network/unfollow/{target_user_id}")
def unfollow_user(
    target_user_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Removes a follow/connection. Automatically re-locks messaging."""
    current_user_id = user["id"]
    with _db_conn() as conn:
        conn.execute(
            "DELETE FROM user_follows WHERE (requester_id = ? AND target_id = ?) OR (requester_id = ? AND target_id = ?)",
            (current_user_id, target_user_id, target_user_id, current_user_id),
        )
        conn.commit()

    return {"message": "Connection removed. Messaging locked.", "status": "none"}


@router.get("/network/status/{target_user_id}")
def get_relationship_status(
    target_user_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """
    Returns current relationship state between current user and target user:
    'none' | 'pending' (outgoing) | 'incoming_pending' | 'accepted'
    """
    current_user_id = user["id"]
    if current_user_id == target_user_id:
        return {"status": "self", "can_message": False}

    with _db_conn() as conn:
        # Check outgoing
        out = conn.execute(
            "SELECT id, status FROM user_follows WHERE requester_id = ? AND target_id = ?",
            (current_user_id, target_user_id),
        ).fetchone()

        # Check incoming
        inc = conn.execute(
            "SELECT id, status FROM user_follows WHERE requester_id = ? AND target_id = ?",
            (target_user_id, current_user_id),
        ).fetchone()

        if (out and out["status"] == "accepted") or (inc and inc["status"] == "accepted"):
            return {"status": "accepted", "can_message": True}

        if out and out["status"] == "pending":
            return {"status": "pending", "can_message": False}

        if inc and inc["status"] == "pending":
            return {"status": "incoming_pending", "request_id": inc["id"], "can_message": False}

    return {"status": "none", "can_message": False}


@router.get("/network/requests/pending")
def list_pending_requests(
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Lists pending incoming follow requests with requester profile card info."""
    current_user_id = user["id"]
    with _db_conn() as conn:
        rows = conn.execute(
            """
            SELECT f.id as request_id, f.created_at,
                   u.id as user_id, u.email, u.full_name, u.headline, u.avatar_url, u.skills
            FROM user_follows f
            JOIN users u ON f.requester_id = u.id
            WHERE f.target_id = ? AND f.status = 'pending'
            ORDER BY f.created_at DESC
            """,
            (current_user_id,),
        ).fetchall()

        return [dict(r) for r in rows]


@router.get("/network/connections")
def list_accepted_connections(
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Lists all accepted connections (users you can directly message)."""
    current_user_id = user["id"]
    with _db_conn() as conn:
        rows = conn.execute(
            """
            SELECT u.id as user_id, u.email, u.full_name, u.headline, u.avatar_url
            FROM users u
            WHERE u.id IN (
                SELECT target_id FROM user_follows WHERE requester_id = ? AND status = 'accepted'
                UNION
                SELECT requester_id FROM user_follows WHERE target_id = ? AND status = 'accepted'
            )
            ORDER BY u.full_name ASC
            """,
            (current_user_id, current_user_id),
        ).fetchall()

        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Direct Messaging Endpoints (Guarded by check_is_messaging_unlocked)
# ---------------------------------------------------------------------------

@router.get("/messages/conversations")
def list_conversations(
    user: Dict[str, Any] = Depends(resolve_user),
):
    """Lists all direct conversation threads for the current user."""
    current_user_id = user["id"]
    with _db_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.*,
                   CASE WHEN c.user_a_id = ? THEN u_b.id ELSE u_a.id END as partner_id,
                   CASE WHEN c.user_a_id = ? THEN u_b.full_name ELSE u_a.full_name END as partner_name,
                   CASE WHEN c.user_a_id = ? THEN u_b.headline ELSE u_a.headline END as partner_headline,
                   CASE WHEN c.user_a_id = ? THEN u_b.avatar_url ELSE u_a.avatar_url END as partner_avatar,
                   CASE WHEN c.user_a_id = ? THEN c.unread_user_a ELSE c.unread_user_b END as unread_count
            FROM direct_conversations c
            JOIN users u_a ON c.user_a_id = u_a.id
            JOIN users u_b ON c.user_b_id = u_b.id
            WHERE c.user_a_id = ? OR c.user_b_id = ?
            ORDER BY c.last_message_at DESC
            """,
            (
                current_user_id, current_user_id, current_user_id, current_user_id, current_user_id,
                current_user_id, current_user_id,
            ),
        ).fetchall()

        return [dict(r) for r in rows]


@router.get("/messages/{target_user_id}")
def get_chat_history(
    target_user_id: int,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """
    Loads 1-on-1 chat history between current user and target user.
    Enforces that an accepted follow connection exists.
    """
    current_user_id = user["id"]
    with _db_conn() as conn:
        # 1. PERMISSION GATE
        is_unlocked = check_is_messaging_unlocked(conn, current_user_id, target_user_id)
        if not is_unlocked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Direct messaging requires an accepted follow request between users.",
            )

        conv_id = get_conversation_id(current_user_id, target_user_id)

        # 2. Mark incoming messages as read
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE direct_messages SET is_read = 1, read_at = ? WHERE conversation_id = ? AND receiver_id = ? AND is_read = 0",
            (now, conv_id, current_user_id),
        )

        # Reset unread counter on conversation
        if current_user_id < target_user_id:
            conn.execute("UPDATE direct_conversations SET unread_user_a = 0 WHERE id = ?", (conv_id,))
        else:
            conn.execute("UPDATE direct_conversations SET unread_user_b = 0 WHERE id = ?", (conv_id,))
        conn.commit()

        # 3. Fetch messages
        messages = conn.execute(
            "SELECT * FROM direct_messages WHERE conversation_id = ? ORDER BY created_at ASC LIMIT 100",
            (conv_id,),
        ).fetchall()

        # Fetch partner info
        partner = conn.execute(
            "SELECT id, full_name, headline, avatar_url, email FROM users WHERE id = ?",
            (target_user_id,),
        ).fetchone()

        return {
            "conversation_id": conv_id,
            "partner": dict(partner) if partner else {"id": target_user_id, "full_name": f"User {target_user_id}"},
            "messages": [dict(m) for m in messages],
        }


@router.post("/messages/send", status_code=status.HTTP_201_CREATED)
def send_direct_message(
    payload: SendMessagePayload,
    user: Dict[str, Any] = Depends(resolve_user),
):
    """
    Sends a direct 1-on-1 message.
    Strictly verifies follow acceptance before inserting.
    """
    current_user_id = user["id"]
    receiver_id = payload.receiver_id

    if current_user_id == receiver_id:
        raise HTTPException(status_code=400, detail="Cannot message yourself.")

    with _db_conn() as conn:
        # 1. STRICT PERMISSION GATE
        is_unlocked = check_is_messaging_unlocked(conn, current_user_id, receiver_id)
        if not is_unlocked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Direct messaging is locked. You can only message connections with an accepted follow status.",
            )

        now = datetime.now(timezone.utc).isoformat()
        conv_id = get_conversation_id(current_user_id, receiver_id)
        msg_id = str(uuid.uuid4())

        u_min, u_max = sorted([current_user_id, receiver_id])

        # 2. Upsert Conversation Summary
        conv = conn.execute("SELECT id FROM direct_conversations WHERE id = ?", (conv_id,)).fetchone()
        if not conv:
            conn.execute(
                """
                INSERT INTO direct_conversations
                (id, user_a_id, user_b_id, last_message_text, last_message_at, unread_user_a, unread_user_b, created_at)
                VALUES (?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (conv_id, u_min, u_max, payload.content[:100], now, now),
            )

        # 3. Insert Message
        conn.execute(
            """
            INSERT INTO direct_messages
            (id, conversation_id, sender_id, receiver_id, content, job_id_attachment, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (msg_id, conv_id, current_user_id, receiver_id, payload.content, payload.job_id_attachment or "", now),
        )

        # 4. Increment unread count for receiver and update last message
        if receiver_id == u_min:
            conn.execute(
                "UPDATE direct_conversations SET last_message_text = ?, last_message_at = ?, unread_user_a = unread_user_a + 1 WHERE id = ?",
                (payload.content[:100], now, conv_id),
            )
        else:
            conn.execute(
                "UPDATE direct_conversations SET last_message_text = ?, last_message_at = ?, unread_user_b = unread_user_b + 1 WHERE id = ?",
                (payload.content[:100], now, conv_id),
            )

        conn.commit()

        return {
            "id": msg_id,
            "conversation_id": conv_id,
            "sender_id": current_user_id,
            "receiver_id": receiver_id,
            "content": payload.content,
            "job_id_attachment": payload.job_id_attachment,
            "created_at": now,
        }
