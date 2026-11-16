import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_api_jobs_track_parameter():
    # 1. Tech track
    res_tech = client.get("/api/jobs?track=tech&limit=10")
    assert res_tech.status_code == 200
    data_tech = res_tech.json()
    assert data_tech["success"] is True
    assert "jobs" in data_tech
    for j in data_tech["jobs"]:
        assert j.get("track") != "non-tech"

    # 2. Non-Tech track
    res_non_tech = client.get("/api/jobs?track=non-tech&limit=10")
    assert res_non_tech.status_code == 200
    data_non_tech = res_non_tech.json()
    assert data_non_tech["success"] is True
    assert "jobs" in data_non_tech
    non_tech_cats = {'sales-gtm', 'marketing-growth', 'hr-talent', 'finance-accounting', 'operations-bizops', 'customer-success', 'legal-compliance', 'sales', 'marketing', 'hr', 'finance', 'operations'}
    for j in data_non_tech["jobs"]:
        assert j.get("track") == "non-tech" or j.get("category") in non_tech_cats
