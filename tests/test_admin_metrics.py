"""
Unit tests for Hireco Admin Telemetry, Metrics, and User Moderation endpoints.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.admin import init_admin_tables

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_admin():
    init_admin_tables()


def test_telemetry_event_ingestion():
    resp = client.post(
        "/api/telemetry/event",
        json={
            "event_type": "apply_click",
            "job_id": "nk-0cb9ab090589",
            "company": "Razorpay",
            "source": "naukri",
            "session_id": "test_session_123",
            "query": "python backend",
            "location": "Bangalore"
        }
    )
    assert resp.status_code == 202
    assert resp.json()["status"] == "recorded"


def test_admin_metrics_overview():
    resp = client.get("/api/admin/metrics/overview", headers={"X-User-Id": "1"})
    assert resp.status_code == 200
    data = resp.json()
    assert "dau" in data
    assert "mau" in data
    assert "total_searches" in data
    assert "total_applies" in data
    assert "two_factor_adoption_pct" in data
    assert data["total_active_jobs"] >= 18000


def test_admin_metrics_timeseries():
    resp = client.get("/api/admin/metrics/timeseries?days=7", headers={"X-User-Id": "1"})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 7
    assert "date" in data[0]
    assert "total_searches" in data[0]


def test_admin_search_insights():
    # Seed a search event so the intelligence table is non-empty on a cold DB.
    client.post("/api/telemetry/event", json={
        "event_type": "search", "session_id": "test_session_123",
        "query": "python backend", "location": "Bangalore", "results_count": 7
    })
    resp = client.get("/api/admin/metrics/search-insights?limit=5", headers={"X-User-Id": "1"})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    assert "query_text" in data[0]
    assert "times_searched" in data[0]


def test_admin_providers_breakdown():
    resp = client.get("/api/admin/metrics/providers", headers={"X-User-Id": "1"})
    assert resp.status_code == 200
    providers = resp.json()
    assert len(providers) >= 15
    sources = [p["source"] for p in providers]
    assert "Greenhouse ATS" in sources
    assert "Naukri India" in sources
    assert "Indeed" in sources


def test_admin_users_list_and_role_management():
    # Ensure at least one user exists so the list is non-empty on a cold DB.
    client.post("/api/auth/register", json={
        "email": "admin_metrics_user@example.com", "password": "Passw0rd!", "full_name": "Admin Metrics User"
    })
    # 1. Fetch user list
    resp = client.get("/api/admin/users?limit=10", headers={"X-User-Id": "1"})
    assert resp.status_code == 200
    result = resp.json()
    assert "users" in result
    assert result["total"] >= 1

    first_user = result["users"][0]
    uid = first_user["id"]

    # 2. Update role to recruiter
    role_resp = client.post(
        f"/api/admin/users/{uid}/role",
        json={"role": "recruiter"},
        headers={"X-User-Id": "1"}
    )
    assert role_resp.status_code == 200
    assert "role updated" in role_resp.json()["message"]

    # 3. Toggle status
    toggle_resp = client.post(f"/api/admin/users/{uid}/toggle-status", headers={"X-User-Id": "1"})
    assert toggle_resp.status_code == 200
    assert "status changed" in toggle_resp.json()["message"]
