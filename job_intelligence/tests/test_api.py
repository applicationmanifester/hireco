"""
Tests for API endpoints.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from datetime import datetime, timezone

from job_intelligence.models import Job, Company, JobSource, JobType, ExperienceLevel, RemotePolicy
from job_intelligence.api.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def mock_job_repo():
    with patch('job_intelligence.api.main.get_job_repo') as mock:
        repo = AsyncMock()
        mock.return_value = repo
        yield repo


@pytest.fixture
def mock_company_repo():
    with patch('job_intelligence.api.main.get_company_repo') as mock:
        repo = AsyncMock()
        mock.return_value = repo
        yield repo


@pytest.fixture
def mock_scraping_repo():
    with patch('job_intelligence.api.main.get_scraping_repo') as mock:
        repo = AsyncMock()
        mock.return_value = repo
        yield repo


@pytest.fixture
def mock_orchestrator():
    with patch('job_intelligence.api.main.get_orchestrator_dep') as mock:
        orch = AsyncMock()
        mock.return_value = orch
        yield orch


class TestHealthEndpoint:
    """Tests for health check endpoint."""

    def test_health_check(self, client):
        with patch('job_intelligence.api.main.get_database') as mock_db:
            mock_db_instance = AsyncMock()
            mock_db_instance.health_check = AsyncMock(return_value={"status": "healthy"})
            mock_db.return_value = mock_db_instance
            
            response = client.get("/health")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] in ["healthy", "degraded", "unhealthy"]


class TestJobEndpoints:
    """Tests for job endpoints."""

    def test_search_jobs(self, client, mock_job_repo):
        mock_job_repo.search = AsyncMock(return_value=(
            [
                Job(
                    id="job-1",
                    external_id="123",
                    source=JobSource.GREENHOUSE,
                    title="Software Engineer",
                    company="Test Corp",
                    company_domain="test.com",
                    location={"city": "San Francisco", "state": "CA", "country": "USA"},
                    job_type=JobType.FULL_TIME,
                    experience_level=ExperienceLevel.SENIOR,
                    remote_policy="onsite",
                    salary={"min_amount": 150000, "max_amount": 200000, "currency": "USD", "period": "yearly"},
                    posted_date=datetime(2024, 1, 15, tzinfo=timezone.utc),
                    skills=["Python", "Go"],
                    tags=["engineering"],
                )
            ],
            1
        ))
        
        response = client.get("/api/v1/jobs?query=python&page=1&page_size=10")
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert data["total"] == 1

    def test_get_job(self, client, mock_job_repo):
        job = Job(
            id="job-1",
            external_id="123",
            source=JobSource.GREENHOUSE,
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            location={"city": "San Francisco", "state": "CA", "country": "USA"},
            job_type=JobType.FULL_TIME,
            experience_level=ExperienceLevel.SENIOR,
            remote_policy="onsite",
            salary={"min_amount": 150000, "max_amount": 200000, "currency": "USD", "period": "yearly"},
            posted_date=datetime(2024, 1, 15, tzinfo=timezone.utc),
        )
        mock_job_repo.get_by_id = AsyncMock(return_value=job)
        
        response = client.get("/api/v1/jobs/job-1")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "job-1"
        assert data["title"] == "Software Engineer"

    def test_get_job_not_found(self, client, mock_job_repo):
        mock_job_repo.get_by_id = AsyncMock(return_value=None)
        
        response = client.get("/api/v1/jobs/nonexistent")
        assert response.status_code == 404

    def test_get_job_by_fingerprint(self, client, mock_job_repo):
        job = Job(
            id="job-1",
            external_id="123",
            source=JobSource.GREENHOUSE,
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            fingerprint="abc123",
        )
        mock_job_repo.get_by_fingerprint = AsyncMock(return_value=job)
        
        response = client.get("/api/v1/jobs/fingerprint/abc123")
        assert response.status_code == 200
        data = response.json()
        assert data["fingerprint"] == "abc123"

    def test_get_job_stats(self, client, mock_job_repo):
        mock_job_repo.get_stats = AsyncMock(return_value={
            "total_jobs": 10000,
            "active_jobs": 8000,
            "by_source": {"greenhouse": 5000, "lever": 3000},
            "by_company": {"Stripe": 100, "Airbnb": 80},
            "by_job_type": {"full_time": 9000},
            "by_experience_level": {"senior": 3000},
            "by_remote_policy": {"remote": 2000, "onsite": 6000},
            "remote_jobs": 2000,
            "hybrid_jobs": 1000,
            "jobs_with_salary": 5000,
            "recent_jobs_7d": 500,
        })
        
        response = client.get("/api/v1/jobs/stats/summary")
        assert response.status_code == 200
        data = response.json()
        assert data["total_jobs"] == 10000

    def test_get_job_facets(self, client, mock_job_repo):
        mock_job_repo.get_facets = AsyncMock(return_value={
            "company": {"Stripe": 100, "Airbnb": 80},
            "city": {"San Francisco": 500, "New York": 300},
            "skills": {"Python": 2000, "Go": 1500},
        })
        
        response = client.get("/api/v1/jobs/stats/facets")
        assert response.status_code == 200
        data = response.json()
        assert "company" in data


class TestCompanyEndpoints:
    """Tests for company endpoints."""

    def test_list_companies(self, client, mock_company_repo):
        mock_company_repo.get_active_companies.return_value = [
            Company(
                id="comp-1",
                name="Test Corp",
                domain="test.com",
                career_url="https://test.com/careers",
                ats_platform="greenhouse",
                active=True,
            ),
            Company(
                id="comp-2",
                name="Another Corp",
                domain="another.com",
                career_url="https://another.com/jobs",
                ats_platform="lever",
                active=True,
            ),
        ]
        
        response = client.get("/api/v1/companies?page=1&page_size=10")
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert len(data["items"]) == 2

    def test_get_company(self, client, mock_company_repo):
        company = Company(
            id="comp-1",
            name="Test Corp",
            domain="test.com",
            career_url="https://test.com/careers",
            ats_platform="greenhouse",
            active=True,
        )
        mock_company_repo.get_by_id = AsyncMock(return_value=company)
        
        response = client.get("/api/v1/companies/comp-1")
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Test Corp"

    def test_get_company_by_domain(self, client, mock_company_repo):
        company = Company(
            id="comp-1",
            name="Test Corp",
            domain="test.com",
            career_url="https://test.com/careers",
            ats_platform="greenhouse",
        )
        mock_company_repo.get_by_domain = AsyncMock(return_value=company)
        
        response = client.get("/api/v1/companies/domain/test.com")
        assert response.status_code == 200
        data = response.json()
        assert data["domain"] == "test.com"

    def test_create_company(self, client, mock_company_repo):
        mock_company_repo.get_by_domain = AsyncMock(return_value=None)
        mock_company_repo.create = AsyncMock()
        
        response = client.post("/api/v1/companies", json={
            "name": "New Corp",
            "domain": "newcorp.com",
            "career_url": "https://newcorp.com/careers",
            "ats_platform": "greenhouse",
            "ats_config": {"board_token": "newcorp"},
            "industry": ["fintech"],
            "size": "201-500",
            "funding_stage": "series_b",
            "tags": ["remote-friendly"],
            "description": "A new fintech company",
        })
        
        assert response.status_code == 201

    def test_create_company_duplicate(self, client, mock_company_repo):
        mock_company_repo.get_by_domain = AsyncMock(return_value=Company(
            id="comp-1",
            name="Existing Corp",
            domain="existing.com",
        ))
        
        response = client.post("/api/v1/companies", json={
            "name": "New Corp",
            "domain": "existing.com",
        })
        
        assert response.status_code == 409

    def test_update_company(self, client, mock_company_repo):
        company = Company(
            id="comp-1",
            name="Test Corp",
            domain="test.com",
            active=True,
        )
        mock_company_repo.get_by_id = AsyncMock(return_value=company)
        mock_company_repo.update = AsyncMock(return_value=company)
        
        response = client.patch("/api/v1/companies/comp-1", json={
            "career_url": "https://test.com/new-careers",
            "description": "Updated description",
        })
        
        assert response.status_code == 200

    def test_delete_company(self, client, mock_company_repo):
        mock_company_repo.update = AsyncMock()
        
        response = client.delete("/api/v1/companies/comp-1")
        assert response.status_code == 204


class TestScrapingEndpoints:
    """Tests for scraping endpoints."""

    def test_create_scraping_run(self, client, mock_orchestrator):
        mock_orchestrator.run_full_scrape = AsyncMock()
        
        response = client.post("/api/v1/scraping/runs", json={
            "mode": "full",
            "company_limit": 100,
        })
        
        assert response.status_code == 200
        mock_orchestrator.run_full_scrape.assert_called_once_with(100)

    def test_create_incremental_run(self, client, mock_orchestrator):
        mock_orchestrator.run_incremental_scrape = AsyncMock()
        
        response = client.post("/api/v1/scraping/runs", json={
            "mode": "incremental",
        })
        
        assert response.status_code == 200
        mock_orchestrator.run_incremental_scrape.assert_called_once()

    def test_get_scraping_status(self, client, mock_orchestrator):
        mock_orchestrator.get_stats.return_value = {
            "runs_started": 10,
            "runs_completed": 9,
            "runs_failed": 1,
            "companies_processed": 500,
            "jobs_discovered": 10000,
            "jobs_new": 8000,
            "jobs_updated": 1500,
            "active_jobs": 3,
            "worker_id": "worker-abc123",
            "uptime_seconds": 3600.0,
        }
        
        response = client.get("/api/v1/scraping/status")
        assert response.status_code == 200
        data = response.json()
        assert data["companies_processed"] == 500


# Need to import datetime
from datetime import datetime