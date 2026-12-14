"""Hireco offline test-suite — no network access required.

Run:  py -m pytest tests/test_hireco.py -v
"""
import importlib
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.db as db  # noqa: E402
import app.alerts as alerts  # noqa: E402
import app.main as main_module  # noqa: E402
import app.scrapers.aggregator as aggregator  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def fresh_db(monkeypatch, tmp_path):
    db_file = tmp_path / f"test_{uuid.uuid4().hex[:8]}.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    # Force SQLite fallback by clearing Supabase env vars
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    # Also clear any cached client on the module where it's defined
    monkeypatch.setattr(db, "_supabase_client", None)
    db.init_db()
    return db_file


def canned_job(**overrides):
    job = {
        "id": f"test-{uuid.uuid4().hex[:12]}",
        "title": "Senior Software Engineer",
        "company": "Acme Corp",
        "location": "Bangalore",
        "job_type": "full-time",
        "work_mode": "hybrid",
        "category": "engineering",
        "salary": "₹8–15 LPA",
        "description": "Build things with Python.",
        "skills": "Python, FastAPI, SQL",
        "url": "https://example.com/job/123",
        "source": "remotive",
        "posted_date": "01 Nov 2026",
    }
    job.update(overrides)
    return job


# ---------------------------------------------------------------------------
# Location matcher (country, market, and city aliases)
# ---------------------------------------------------------------------------

def test_location_matches():
    fn = main_module._location_matches
    assert fn("", "Bangalore") is True
    assert fn("India", "Bengaluru, Karnataka") is True
    assert fn("India", "Delhi, India") is True
    assert fn("Bangalore", "Bengaluru, India") is True
    assert fn("Bangalore", "Mumbai, India") is False
    assert fn("Remote", "Remote (Global)") is True
    assert fn("United States", "San Francisco, CA") is True
    assert fn("Switzerland", "Zürich, Switzerland") is True
    assert fn("UAE", "Dubai") is True
    assert fn("Eurozone", "Paris, France") is True
    assert fn("Eurozone", "London, UK") is False
    assert fn("Remote", "New York", "onsite") is False
    assert fn("Remote", "Worldwide", "remote") is True


# ---------------------------------------------------------------------------
# Job dict normalisation
# ---------------------------------------------------------------------------

def test_build_job_dict_badges_and_flags():
    job = main_module._build_job_dict({
        "title": "DevOps Engineer", "company": "Nova", "location": "Remote",
        "work_mode": "remote", "job_type": "contract", "category": "engineering",
        "verified": True, "promoted": 1,
    })
    assert job["title"] == "DevOps Engineer"
    assert job["verified"] is True
    assert job["promoted"] is True
    assert job["mode_badge"]
    assert job["cat_icon"] == "fa-code"
    assert job["url"] == "#"  # default


# ---------------------------------------------------------------------------
# DB layer
# ---------------------------------------------------------------------------

def test_posted_jobs_roundtrip(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    job = main_module._build_job_dict({"title": "QA Engineer", "company": "Beta", "location": "Pune"})
    job["contact_email"] = "hr@beta.test"
    db.add_posted_job(job)
    loaded = db.load_posted_jobs()
    assert len(loaded) == 1
    assert loaded[0]["title"] == "QA Engineer"
    assert loaded[0]["verified"] is False and loaded[0]["promoted"] is False
    # flag toggle + ordering
    assert db.set_posted_job_flag(job["uid"], "verified", True) is True
    assert db.set_posted_job_flag(job["uid"], "promoted", True) is True
    assert db.load_posted_jobs()[0]["verified"] is True


def test_saved_jobs_roundtrip(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    job = canned_job(uid="fixed-uid-1")
    db.add_saved_job(job)
    db.add_saved_job(job)  # duplicate must be ignored
    saved = db.load_saved_jobs()
    assert len(saved) == 1
    assert db.remove_saved_job(job["uid"]) is True
    assert db.load_saved_jobs() == []


def test_alerts_roundtrip_and_counts(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    alert = db.add_alert({"name": "Backend BL", "query": "backend", "location": "Bangalore"})
    alerts_list = db.list_alerts()
    assert len(alerts_list) == 1 and alerts_list[0]["active"] == 1
    db.mark_alert_run(alert["id"], 7, "")
    after = db.list_alerts()[0]
    assert after["last_result_count"] == 7 and after["last_run_at"]
    assert db.delete_alert(alert["id"]) is True
    assert db.list_alerts() == []
    assert db.counts()["saved_searches"] == 0


def test_tracking_roundtrip(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    job = canned_job(title="SRE @ Gamma")
    entry = db.track_job(job, status="applied", note="referred by Priya")
    assert entry["status"] == "applied"
    tracked = db.list_tracked()
    assert len(tracked) == 1 and tracked[0]["note"] == "referred by Priya"
    updated = db.update_tracked(entry["track_id"], status="interview")
    assert updated["status"] == "interview"
    assert [t["status"] for t in db.list_tracked("interview")] == ["interview"]
    assert db.untrack_job(entry["track_id"]) is True
    assert db.list_tracked() == []


def test_tracking_rejects_bad_status(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    entry = db.track_job(canned_job(), status="nonsense")
    assert entry["status"] == "applied"  # coerced


# ---------------------------------------------------------------------------
# Alert digest building (offline)
# ---------------------------------------------------------------------------

def test_alert_digest_includes_jobs():
    alert = {"name": "Backend BL", "query": "backend", "email": "a@b.c"}
    jobs = [canned_job(), canned_job(title="Platform Engineer")]
    subject, body = alerts.build_digest(alert, jobs)
    assert "2 jobs" in subject
    assert "Senior Software Engineer" in body and "Platform Engineer" in body
    assert "https://example.com/job/123" in body


def test_run_alert_offline(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    jobs = [canned_job(), canned_job(title="Data Engineer")]
    monkeypatch.setattr(alerts, "run_all", lambda **kwargs: (jobs, len(jobs)))
    alert = db.add_alert({"name": "Offline", "query": "engineer"})
    result = alerts.run_alert(db.list_alerts()[0], send=False)
    assert result["matched"] == 2
    assert db.list_alerts()[0]["last_result_count"] == 2


# ---------------------------------------------------------------------------
# API smoke tests (scrapers stubbed; TestClient runs lifespan with tmp DB)
# ---------------------------------------------------------------------------

# Disable background ingest loop globally for all tests
@pytest.fixture(autouse=True)
def disable_ingest(monkeypatch):
    monkeypatch.setattr("app.ingest.start_ingest_loop", lambda: None)
    monkeypatch.setattr("app.ingest.ingest_once", lambda: {"ok": True, "fetched": 0, "new_stored": 0})

@pytest.fixture()
def client(monkeypatch, tmp_path):
    fresh_db(monkeypatch, tmp_path)
    canned = [canned_job(), canned_job(title="Platform Engineer", company="Nova", url="https://example.com/p/1")]
    monkeypatch.setattr(main_module, "run_all_jobs",
                        lambda **kwargs: (list(canned), len(canned)))
    # /api/jobs fetches through the fetch_algorithm engine — stub it too so
    # the suite stays offline (engine would otherwise hit live sources).
    monkeypatch.setattr(main_module, "fetch_jobs",
                        lambda **kwargs: {"jobs": list(canned), "total": len(canned),
                                          "pages": 1, "errors": {}})
    # Make search_stored return our canned jobs so home page and API work predictably
    canned_stored = [
        {**j, "id": j.get("id") or j.get("uid"), "posted_date": j.get("posted_date", "")}
        for j in canned
    ]
    monkeypatch.setattr("app.ingest.search_stored", lambda **kwargs: canned_stored)
    monkeypatch.setattr(main_module, "search_stored", lambda **kwargs: canned_stored)
    from fastapi.testclient import TestClient
    with TestClient(main_module.app) as c:
        yield c


def test_home_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Senior Software Engineer" in r.text


def test_api_jobs_shape(client):
    r = client.get("/api/jobs?limit=10")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert body["jobs"][0]["title"]
    assert body["jobs"][0]["uid"]


def test_posted_saved_track_flow(client):
    r = client.post("/api/post-job", json={
        "title": "Backend Engineer", "company": "Zeta", "location": "Pune",
        "job_type": "full-time", "work_mode": "onsite", "category": "engineering",
        "contact_email": "hr@zeta.test",
    })
    assert r.status_code == 200 and r.json()["success"] is True
    uid = r.json()["job"]["uid"]

    r = client.post("/api/save-job", json={"job_id": uid})
    assert r.json()["success"] is True
    r = client.get("/api/saved-jobs")
    assert any(j.get("uid") == uid for j in r.json()["jobs"])

    r = client.post("/api/track-job", json={"uid": uid, "status": "interview"})
    assert r.json()["success"] is True
    r = client.get("/api/tracked")
    tracked = r.json()["tracked"]
    assert len(tracked) == 1 and tracked[0]["status"] == "interview"
    tracker_id = tracked[0]["id"]
    r = client.post(f"/api/tracked/{tracker_id}", json={"status": "offer"})
    assert r.json()["tracking"]["status"] == "offer"
    r = client.delete(f"/api/tracked/{tracker_id}")
    assert r.json()["success"] is True


def test_guest_cannot_post_job(client):
    r = client.post("/api/post-job", json={
        "title": "Unauthorized Role",
        "company": "Spam Corp",
        "location": "Remote",
        "is_guest": True,
        "contact_email": "guest_12345@hireco.internal"
    })
    assert r.status_code == 403
    assert "guest" in r.json()["message"].lower()


def test_alerts_crud(client):
    r = client.post("/api/alerts", json={"name": "Backend", "query": "python"})
    assert r.json()["success"] is True
    alert_id = r.json()["alert"]["id"]
    r = client.get("/api/alerts")
    assert any(a["id"] == alert_id for a in r.json()["alerts"])
    r = client.post(f"/api/alerts/{alert_id}/run")
    assert r.json()["success"] is True
    r = client.delete(f"/api/alerts/{alert_id}")
    assert r.json()["success"] is True


def test_admin_requires_token(client, monkeypatch):
    monkeypatch.delenv("HIRECO_ADMIN_TOKEN", raising=False)
    r = client.post("/api/admin/posts/some-uid/verify")
    assert r.status_code == 403


def test_pages_render(client):
    for path in ("/tracker", "/alerts", "/salaries", "/post-job", "/companies", "/health"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"
