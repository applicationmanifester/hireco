"""
Unit tests for Hireco Follow Requests and Direct 1-on-1 Messaging System.
Verifies permission gate (messaging locked until follow request is accepted).
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.messaging import init_messaging_tables, _db_conn

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_db():
    # Ensure main tables are created first
    import app.db as db_module
    db_module.init_db()
    # Use the main DB connection to ensure tables exist
    from app.db import _connect as main_connect
    with main_connect() as conn:
        pass  # Just ensure connection works
    init_messaging_tables()
    with _db_conn() as conn:
        # Create two test users if not present
        conn.execute("INSERT OR IGNORE INTO users (id, email, password_hash, full_name, role, created_at) VALUES (101, 'alice@test.dev', 'hash', 'Alice Tester', 'jobseeker', '2026-01-01T00:00:00Z')")
        conn.execute("INSERT OR IGNORE INTO users (id, email, password_hash, full_name, role, created_at) VALUES (102, 'bob@test.dev', 'hash', 'Bob Manager', 'employer', '2026-01-01T00:00:00Z')")
        # Clean any prior test follow / message data
        conn.execute("DELETE FROM user_follows WHERE requester_id IN (101, 102) OR target_id IN (101, 102)")
        conn.execute("DELETE FROM direct_conversations WHERE id = 'dm_101_102'")
        conn.execute("DELETE FROM direct_messages WHERE sender_id IN (101, 102)")
        conn.commit()


def test_messaging_locked_before_follow_acceptance():
    # 1. Alice attempts to message Bob before connecting
    resp = client.post(
        "/api/messages/send",
        json={"receiver_id": 102, "content": "Hi Bob, can I join your team?"},
        headers={"X-User-Id": "101"},
    )
    assert resp.status_code == 403
    err_msg = resp.json().get("detail") or resp.json().get("error") or ""
    assert "Direct messaging is locked" in err_msg


def test_follow_lifecycle_and_messaging_unlocked():
    # 1. Alice sends follow request to Bob
    follow_resp = client.post("/api/network/follow/102", headers={"X-User-Id": "101"})
    assert follow_resp.status_code == 200
    assert follow_resp.json()["status"] == "pending"

    # Status check for Alice
    status_resp = client.get("/api/network/status/102", headers={"X-User-Id": "101"})
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "pending"
    assert status_resp.json()["can_message"] is False

    # Messaging still locked
    msg_blocked = client.post(
        "/api/messages/send",
        json={"receiver_id": 102, "content": "Trying again..."},
        headers={"X-User-Id": "101"},
    )
    assert msg_blocked.status_code == 403

    # 2. Bob checks pending requests
    pending_resp = client.get("/api/network/requests/pending", headers={"X-User-Id": "102"})
    assert pending_resp.status_code == 200
    pending_list = pending_resp.json()
    assert len(pending_list) == 1
    req_id = pending_list[0]["request_id"]
    assert pending_list[0]["user_id"] == 101

    # 3. Bob accepts follow request
    accept_resp = client.post(f"/api/network/requests/{req_id}/accept", headers={"X-User-Id": "102"})
    assert accept_resp.status_code == 200
    assert accept_resp.json()["status"] == "accepted"

    # 4. Now Alice checks status: messaging is UNLOCKED
    status_now = client.get("/api/network/status/102", headers={"X-User-Id": "101"})
    assert status_now.json()["status"] == "accepted"
    assert status_now.json()["can_message"] is True

    # 5. Alice sends direct message to Bob -> SUCCEEDS!
    send_resp = client.post(
        "/api/messages/send",
        json={"receiver_id": 102, "content": "Hello Bob! Thanks for accepting my follow."},
        headers={"X-User-Id": "101"},
    )
    assert send_resp.status_code == 201
    msg_data = send_resp.json()
    assert msg_data["content"] == "Hello Bob! Thanks for accepting my follow."

    # 6. Bob reads chat history
    history_resp = client.get("/api/messages/101", headers={"X-User-Id": "102"})
    assert history_resp.status_code == 200
    hist = history_resp.json()
    assert len(hist["messages"]) == 1
    assert hist["messages"][0]["content"] == "Hello Bob! Thanks for accepting my follow."

    # 7. Bob replies to Alice
    reply_resp = client.post(
        "/api/messages/send",
        json={"receiver_id": 101, "content": "Great to connect with you Alice!"},
        headers={"X-User-Id": "102"},
    )
    assert reply_resp.status_code == 201

    # 8. Unfollowing locks chat again
    unfollow_resp = client.delete("/api/network/unfollow/102", headers={"X-User-Id": "101"})
    assert unfollow_resp.status_code == 200

    # Message attempt after unfollow is locked
    blocked_again = client.post(
        "/api/messages/send",
        json={"receiver_id": 102, "content": "Are you still there?"},
        headers={"X-User-Id": "101"},
    )
    assert blocked_again.status_code == 403
