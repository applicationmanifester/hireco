"""Tests for newly added and fixed Hireco features."""
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from app.main import app, JOB_CACHE, _JOB_CACHE_LOCK, get_filtered_jobs
import app.db as db

db.init_db()
client = TestClient(app)


def _csrf_headers():
    client.get("/")
    token = client.cookies.get("csrf_token", "")
    return {"X-CSRF-Token": token} if token else {}


def _seed_sample_jobs():
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    jobs = [
        {
            "uid": "feat-test-1",
            "title": "Senior Python Backend Engineer",
            "company": "AcmeTech",
            "location": "Bangalore, India",
            "work_mode": "remote",
            "job_type": "full-time",
            "category": "engineering",
            "source": "employer",
            "salary": "25 LPA",
            "skills": "Python, FastAPI, PostgreSQL",
            "description": "Build scalable backend APIs in Python and FastAPI.",
            "posted_date": today_iso,
            "url": "https://acmetech.io/careers/1",
        },
        {
            "uid": "feat-test-2",
            "title": "Junior Frontend Developer",
            "company": "BetaCorp",
            "location": "Remote",
            "work_mode": "remote",
            "job_type": "full-time",
            "category": "engineering",
            "source": "employer",
            "salary": "6 LPA",
            "skills": "React, TypeScript, CSS",
            "description": "Build UI components in React.",
            "posted_date": "2020-01-01",
            "url": "https://betacorp.io/careers/2",
        },
        {
            "uid": "feat-test-3",
            "title": "Staff Python Platform Engineer",
            "company": "GammaSystems",
            "location": "Remote",
            "work_mode": "remote",
            "job_type": "full-time",
            "category": "engineering",
            "source": "employer",
            "salary": "40 LPA",
            "skills": "Python, Kubernetes, FastAPI",
            "description": "Lead platform architecture.",
            "posted_date": today_iso,
            "url": "https://gammasystems.io/careers/3",
        },
    ]
    with _JOB_CACHE_LOCK:
        for j in jobs:
            JOB_CACHE[j["uid"]] = j
    return jobs


def test_tracker_crud_note_and_csv_export():
    headers = _csrf_headers()
    # Create tracked application via job_id alias
    res = client.post("/api/track-job", json={
        "title": "Feature Test Role",
        "company": "TestCo",
        "location": "Remote",
        "status": "applied",
        "note": "Initial note",
    }, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    track_id = data["tracking"]["track_id"]

    try:
        # Update status + note via /api/tracked/{id}
        upd = client.post(f"/api/tracked/{track_id}", json={
            "status": "interview",
            "note": "Technical round Friday",
        }, headers=headers)
        assert upd.status_code == 200
        assert upd.json()["tracking"]["status"] == "interview"
        assert upd.json()["tracking"]["note"] == "Technical round Friday"

        # Update via backward-compatible alias /api/update-tracker-status
        alias_upd = client.post("/api/update-tracker-status", json={
            "id": track_id,
            "status": "offer",
        }, headers=headers)
        assert alias_upd.status_code == 200
        assert alias_upd.json()["tracking"]["status"] == "offer"

        # Export CSV
        csv_res = client.get("/api/tracked/export")
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers.get("content-type", "")
        assert "Feature Test Role" in csv_res.text
    finally:
        # Clean up
        del_res = client.delete(f"/api/tracked/{track_id}", headers=headers)
        assert del_res.status_code == 200
        assert del_res.json()["success"] is True


def test_job_detail_related_jobs_and_cover_letter():
    _seed_sample_jobs()
    headers = _csrf_headers()
    res = client.get("/job/feat-test-1")
    assert res.status_code == 200
    html = res.text
    assert "Senior Python Backend Engineer" in html
    assert "Similar Opportunities" in html
    assert "Related jobs feature coming soon" not in html
    assert "Instant Cover Letter" in html
    assert "Staff Python Platform Engineer" in html

    cl_res = client.post("/api/generate-cover-letter", json={
        "job_title": "Senior Python Backend Engineer",
        "company": "AcmeTech",
        "skills": "Python, FastAPI",
        "candidate_name": "Alex",
    }, headers=headers)
    assert cl_res.status_code == 200
    assert "AcmeTech" in cl_res.json()["cover_letter"]


def test_min_salary_and_posted_within_filters():
    jobs = _seed_sample_jobs()
    from app.main import POSTED_JOBS
    POSTED_JOBS.extend(jobs)
    try:
        high_pay, _ = get_filtered_jobs(min_salary=20, query="Engineer")
        titles = {j["title"] for j in high_pay}
        assert "Senior Python Backend Engineer" in titles
        assert "Staff Python Platform Engineer" in titles
        assert "Junior Frontend Developer" not in titles

        recent, _ = get_filtered_jobs(posted_within=7, query="Engineer")
        recent_titles = {j["title"] for j in recent}
        assert "Senior Python Backend Engineer" in recent_titles
        assert "Junior Frontend Developer" not in recent_titles

        api_res = client.get("/api/jobs", params={"q": "Engineer", "min_salary": 20, "posted_within": 7})
        assert api_res.status_code == 200
        assert api_res.json()["success"] is True
    finally:
        for j in jobs:
            if j in POSTED_JOBS:
                POSTED_JOBS.remove(j)
