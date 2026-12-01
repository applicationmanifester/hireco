"""Tests for job genuinity filtering, URL deduplication, and ingestion quality."""
from datetime import datetime, timezone
import sqlite3
import tempfile
import os

from app import ingest
from app.main import get_filtered_jobs, POSTED_JOBS


def test_filter_genuine_jobs_rejects_scam_demo_and_bad_urls():
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    jobs = [
        {
            "id": "g1",
            "title": "Senior Python Engineer",
            "company": "Stripe",
            "location": "Remote",
            "description": "Build distributed payment infrastructure using Python, Go, and PostgreSQL.",
            "url": "https://stripe.com/jobs/123",
            "source": "companies",
            "posted_date": today_iso,
        },
        {
            "id": "bad-demo",
            "title": "Demo Role",
            "company": "DemoCorp",
            "description": "Demo listing",
            "url": "https://stripe.com/jobs/demo",
            "source": "demo",
            "posted_date": today_iso,
        },
        {
            "id": "bad-url",
            "title": "Placeholder URL Role",
            "company": "Acme",
            "description": "Legit description that is long enough to pass length check.",
            "url": "https://example.com/jobs/1",
            "source": "indeed",
            "posted_date": today_iso,
        },
        {
            "id": "bad-scam",
            "title": "Work from home $500 per day data entry no experience",
            "company": "Confidential",
            "description": "Send resume to gmail and pay registration fee via WhatsApp 9876543210.",
            "url": "https://bit.ly/scamjob",
            "source": "indeed",
            "posted_date": today_iso,
        },
    ]

    genuine, stats = ingest.filter_genuine_jobs(jobs)
    assert [j["id"] for j in genuine] == ["g1"]
    assert genuine[0]["_trust_score"] > 50.0
    assert stats["rejected_demo"] == 1
    assert stats["rejected_url"] == 2  # example.com + bit.ly


def test_upsert_jobs_deduplicates_by_url_and_cleanup(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_ingest.db")
    monkeypatch.setattr(ingest, "_db", None)
    monkeypatch.setattr(ingest, "_db_path", lambda: db_file)
    monkeypatch.setattr(ingest, "_last_schema_path", None)

    count1 = ingest.upsert_jobs([
        {
            "id": "id-1",
            "title": "Backend Engineer",
            "company": "",
            "location": "Remote",
            "description": "Build APIs.",
            "url": "https://acme.io/careers/backend-1",
            "source": "ats",
        },
        {
            "id": "id-2",
            "title": "Backend Engineer",
            "company": "Acme Corp",
            "location": "Remote",
            "description": "Build scalable APIs.",
            "url": "https://acme.io/careers/backend-1",
            "source": "companies",
        },
    ])
    # Second job shares the same URL so it refreshes/backfills rather than inserting a duplicate
    assert count1 == 1
    assert ingest.stored_count() == 1

    conn = sqlite3.connect(db_file)
    row = conn.execute("SELECT company FROM ingested_jobs WHERE id = 'id-1'").fetchone()
    conn.close()
    assert row[0] == "Acme Corp"


def test_get_filtered_jobs_excludes_demo_and_bad_urls():
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sample = [
        {
            "uid": "gen-check-ok",
            "title": "Platform Engineer",
            "company": "RealCo",
            "location": "Remote",
            "work_mode": "remote",
            "job_type": "full-time",
            "category": "engineering",
            "source": "companies",
            "url": "https://realco.com/careers/platform",
            "posted_date": today_iso,
        },
        {
            "uid": "gen-check-demo",
            "title": "Platform Engineer",
            "company": "FakeCo",
            "location": "Remote",
            "work_mode": "remote",
            "job_type": "full-time",
            "category": "engineering",
            "source": "demo",
            "url": "https://realco.com/careers/demo",
            "posted_date": today_iso,
        },
    ]
    POSTED_JOBS.extend(sample)
    try:
        jobs, _ = get_filtered_jobs(query="Platform Engineer", genuine_only=True)
        uids = {j["uid"] for j in jobs}
        assert "gen-check-ok" in uids
        assert "gen-check-demo" not in uids
    finally:
        for s in sample:
            if s in POSTED_JOBS:
                POSTED_JOBS.remove(s)


def test_validity_rejects_stale_d_b_y_dates_and_expired_jobs():
    from datetime import timedelta
    from app.algorithms.job_validity import check_job_validity

    old_date = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%d %b %Y")
    stale_job = {
        "id": "stale-1",
        "title": "Senior Backend Engineer",
        "company": "Stripe",
        "location": "Remote",
        "description": "Build scalable distributed payment APIs and services using Python and Go.",
        "url": "https://stripe.com/jobs/999",
        "posted_date": old_date,
    }
    res = check_job_validity(stale_job)
    assert not res.is_applicable
    assert any("days old" in issue for issue in res.blocking_issues)

    past_exp = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    expired_job = {**stale_job, "id": "exp-1", "posted_date": datetime.now(timezone.utc).strftime("%d %b %Y"), "expires_at": past_exp}
    res_exp = check_job_validity(expired_job)
    assert not res_exp.is_applicable
    assert any("expired" in issue.lower() for issue in res_exp.blocking_issues)


def test_expire_stale_jobs_deactivates_old_and_expired(tmp_path, monkeypatch):
    from datetime import timedelta
    db_file = str(tmp_path / "test_expire.db")
    monkeypatch.setattr(ingest, "_db", None)
    monkeypatch.setattr(ingest, "_db_path", lambda: db_file)
    monkeypatch.setattr(ingest, "_last_schema_path", None)

    ingest.upsert_jobs([
        {
            "id": "fresh-1",
            "title": "Fresh Engineer",
            "company": "Acme",
            "location": "Remote",
            "description": "Build great systems.",
            "url": "https://acme.io/jobs/fresh-1",
            "source": "ats",
        },
        {
            "id": "old-1",
            "title": "Old Engineer",
            "company": "Acme",
            "location": "Remote",
            "description": "Old role.",
            "url": "https://acme.io/jobs/old-1",
            "source": "ats",
        },
        {
            "id": "exp-1",
            "title": "Expired Engineer",
            "company": "Acme",
            "location": "Remote",
            "description": "Expired role.",
            "url": "https://acme.io/jobs/exp-1",
            "source": "ats",
            "expires_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"),
        },
    ])
    assert ingest.stored_count() == 3

    # Backdate old-1 last_seen to 30 days ago
    old_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE ingested_jobs SET last_seen = ? WHERE id = 'old-1'", (old_ts,))
    conn.commit()
    conn.close()

    stats = ingest.expire_stale_jobs(ttl_days=21)
    assert stats["expired"] == 2
    assert ingest.stored_count() == 1
    results = ingest.search_stored()
    assert [r["id"] for r in results] == ["fresh-1"]
