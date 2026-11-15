"""
Pytest configuration and fixtures for Job Intelligence tests.
"""
import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from job_intelligence.models import (
    Job, Company, Location, Salary, CompensationPackage,
    JobSource, JobType, ExperienceLevel, RemotePolicy,
    CompanySize, FundingStage, Industry,
    ScrapingJob, ScrapingRun,
)


# ============================================================================
# EVENT LOOP
# ============================================================================

@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


# ============================================================================
# MODEL FIXTURES
# ============================================================================

@pytest.fixture
def sample_location():
    return Location(
        raw="San Francisco, CA, USA",
        city="San Francisco",
        state="CA",
        country="USA",
        country_code="US",
        remote=False,
        hybrid=False,
        remote_policy=RemotePolicy.ONSITE,
    )


@pytest.fixture
def sample_salary():
    return Salary(
        min_amount=150000,
        max_amount=200000,
        currency="USD",
        period="yearly",
        raw="$150,000 - $200,000 yearly",
    )


@pytest.fixture
def sample_compensation():
    return CompensationPackage(
        base_salary=Salary(min_amount=150000, max_amount=200000, currency="USD", period="yearly"),
        equity=Salary(min_amount=50000, max_amount=100000, currency="USD", period="yearly"),
        bonus=Salary(min_amount=20000, max_amount=50000, currency="USD", period="yearly"),
        benefits=["Health insurance", "401k matching", "Flexible PTO"],
        perks=["Free meals", "Commuter benefits", "Home office stipend"],
    )


@pytest.fixture
def sample_company():
    return Company(
        id="comp-1",
        name="Test Corp",
        domain="test.com",
        career_url="https://test.com/careers",
        ats_platform="greenhouse",
        ats_config={"board_token": "testcorp"},
        industry=["fintech", "payments"],
        size=CompanySize.STARTUP_51_200,
        funding_stage=FundingStage.SERIES_B,
        tags=["remote-friendly", "developer-tools"],
        description="A test company for testing.",
        headquarters=Location(city="San Francisco", state="CA", country="USA"),
        active=True,
        scrape_priority=1,
        scrape_frequency_hours=24,
    )


@pytest.fixture
def sample_job(sample_company, sample_location, sample_salary):
    return Job(
        id="job-1",
        external_id="12345",
        source=JobSource.GREENHOUSE,
        source_url="https://boards.greenhouse.io/testcorp/jobs/12345",
        apply_url="https://boards.greenhouse.io/testcorp/jobs/12345",
        title="Senior Software Engineer",
        company=sample_company.name,
        company_domain=sample_company.domain,
        department="Engineering",
        team="Platform",
        description="Build scalable payment systems",
        description_html="<p>Build scalable payment systems</p>",
        requirements="5+ years Python/Go experience",
        responsibilities="Design and implement payment APIs",
        qualifications="BS/MS in CS or equivalent",
        benefits="Health, dental, vision, 401k matching",
        location=sample_location,
        job_type=JobType.FULL_TIME,
        experience_level=ExperienceLevel.SENIOR,
        remote_policy=RemotePolicy.ONSITE,
        salary=sample_salary,
        posted_date=datetime(2024, 1, 15, tzinfo=timezone.utc),
        updated_date=datetime(2024, 1, 15, tzinfo=timezone.utc),
        expires_date=datetime(2024, 7, 15, tzinfo=timezone.utc),
        scraped_date=datetime(2024, 1, 16, tzinfo=timezone.utc),
        tags=["engineering", "payments", "backend"],
        skills=["Python", "Go", "PostgreSQL", "Kafka"],
        technologies=["Kubernetes", "gRPC", "GraphQL", "AWS"],
        categories=["engineering", "payments", "distributed-systems"],
        keywords=["payments", "distributed systems", "microservices"],
        company_logo_url="https://test.com/logo.png",
        company_description="A test company.",
        company_size=CompanySize.STARTUP_51_200,
        company_industry=["fintech", "payments"],
        raw_data={"board_token": "testcorp", "job_id": "12345"},
    )


@pytest.fixture
def sample_scraping_job(sample_company):
    return ScrapingJob(
        company_id=sample_company.id,
        company_name=sample_company.name,
        company_domain=sample_company.domain,
        career_url=sample_company.career_url,
        ats_platform="greenhouse",
        status="pending",
        priority=1,
    )


@pytest.fixture
def sample_scraping_run():
    return ScrapingRun(
        name="Test Run",
        trigger="manual",
        companies_total=10,
        companies_queued=10,
    )


# ============================================================================
# MOCK FIXTURES
# ============================================================================

@pytest.fixture
def mock_database():
    """Mock database connection."""
    db = MagicMock()
    db.health_check = AsyncMock(return_value={"status": "healthy"})
    db.connect = AsyncMock()
    db.disconnect = AsyncMock()
    db.execute_raw = AsyncMock()
    db.fetch_raw = AsyncMock(return_value=[])
    db.fetch_one_raw = AsyncMock(return_value=None)
    db.create_tables = AsyncMock()
    db.drop_tables = AsyncMock()
    return db


@pytest.fixture
def mock_company_repo():
    """Mock company repository."""
    repo = AsyncMock()
    repo.create = AsyncMock()
    repo.get_by_id = AsyncMock(return_value=None)
    repo.get_by_domain = AsyncMock(return_value=None)
    repo.get_by_fingerprint = AsyncMock(return_value=None)
    repo.update = AsyncMock()
    repo.delete = AsyncMock()
    repo.list = AsyncMock(return_value=[])
    repo.count = AsyncMock(return_value=0)
    repo.get_active_companies = AsyncMock(return_value=[])
    repo.get_due_for_scrape = AsyncMock(return_value=[])
    repo.search = AsyncMock(return_value=[])
    repo.update_scrape_status = AsyncMock()
    return repo


@pytest.fixture
def mock_job_repo():
    """Mock job repository."""
    repo = AsyncMock()
    repo.create = AsyncMock()
    repo.get_by_id = AsyncMock(return_value=None)
    repo.get_by_fingerprint = AsyncMock(return_value=None)
    repo.get_by_content_hash = AsyncMock(return_value=None)
    repo.get_by_source_external = AsyncMock(return_value=None)
    repo.upsert = AsyncMock(return_value=(None, True))
    repo.update = AsyncMock()
    repo.delete = AsyncMock()
    repo.search = AsyncMock(return_value=([], 0))
    repo.count = AsyncMock(return_value=0)
    repo.get_stats = AsyncMock(return_value={})
    repo.get_facets = AsyncMock(return_value={})
    return repo


@pytest.fixture
def mock_scraping_repo():
    """Mock scraping repository."""
    repo = AsyncMock()
    repo.create_job = AsyncMock()
    repo.create_run = AsyncMock()
    repo.update_job_status = AsyncMock()
    repo.update_run_status = AsyncMock()
    repo.get_pending_jobs = AsyncMock(return_value=[])
    return repo


@pytest.fixture
def mock_cache():
    """Mock cache."""
    cache = AsyncMock()
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock(return_value=True)
    cache.delete = AsyncMock(return_value=True)
    cache.clear = AsyncMock()
    return cache


@pytest.fixture
def mock_job_cache():
    """Mock job cache."""
    cache = AsyncMock()
    cache.get_job = AsyncMock(return_value=None)
    cache.set_job = AsyncMock(return_value=True)
    cache.invalidate_job = AsyncMock()
    cache.get_search = AsyncMock(return_value=None)
    cache.set_search = AsyncMock(return_value=True)
    cache.invalidate_search = AsyncMock()
    cache.get_company = AsyncMock(return_value=None)
    cache.set_company = AsyncMock(return_value=True)
    cache.invalidate_company = AsyncMock()
    return cache


@pytest.fixture
def mock_event_bus():
    """Mock event bus."""
    bus = AsyncMock()
    bus.publish_job_event = AsyncMock(return_value=True)
    bus.publish_company_event = AsyncMock(return_value=True)
    bus.publish_metric = AsyncMock(return_value=True)
    bus.publish_job_created = AsyncMock(return_value=True)
    bus.publish_job_updated = AsyncMock(return_value=True)
    bus.publish_job_deleted = AsyncMock(return_value=True)
    bus.subscribe_job_events = AsyncMock()
    bus.subscribe_company_events = AsyncMock()
    bus.start = AsyncMock()
    bus.stop = AsyncMock()
    return bus


@pytest.fixture
def mock_priority_queue():
    """Mock priority queue."""
    pq = AsyncMock()
    pq.push = AsyncMock(return_value=True)
    pq.pop = AsyncMock(return_value=[])
    pq.peek = AsyncMock(return_value=[])
    pq.remove = AsyncMock(return_value=True)
    pq.size = AsyncMock(return_value=0)
    pq.update_priority = AsyncMock(return_value=True)
    return pq


@pytest.fixture
def mock_extraction_pipeline():
    """Mock extraction pipeline."""
    pipeline = AsyncMock()
    pipeline.extract_job = AsyncMock()
    pipeline.classify_job = AsyncMock()
    pipeline.enrich_job = AsyncMock()
    pipeline.process_batch = AsyncMock(return_value=[])
    return pipeline


# ============================================================================
# ASYNC MOCK HELPERS
# ============================================================================

@pytest.fixture
def async_mock():
    """Create an async mock."""
    return AsyncMock()


# ============================================================================
# TEST DATA FACTORIES
# ============================================================================

class JobFactory:
    """Factory for creating test jobs."""
    
    @staticmethod
    def create(
        title: str = "Software Engineer",
        company: str = "Test Corp",
        domain: str = "test.com",
        source: str = "greenhouse",
        **kwargs
    ) -> Job:
        defaults = {
            "id": "job-1",
            "external_id": "12345",
            "source": source,
            "title": title,
            "company": company,
            "company_domain": domain,
            "description": "Test description",
            "location": {"city": "San Francisco", "state": "CA", "country": "USA"},
            "job_type": "full_time",
            "experience_level": "mid",
            "remote_policy": "onsite",
            "salary": {"min_amount": 100000, "max_amount": 150000, "currency": "USD", "period": "yearly"},
            "posted_date": datetime(2024, 1, 15, tzinfo=timezone.utc),
            "skills": ["Python", "Go"],
            "tags": ["engineering"],
        }
        defaults.update(kwargs)
        return Job(**defaults)


class CompanyFactory:
    """Factory for creating test companies."""
    
    @staticmethod
    def create(
        name: str = "Test Corp",
        domain: str = "test.com",
        ats_platform: str = "greenhouse",
        **kwargs
    ) -> Company:
        defaults = {
            "id": "comp-1",
            "name": name,
            "domain": domain,
            "career_url": f"https://{domain}/careers",
            "ats_platform": ats_platform,
            "industry": ["technology"],
            "size": "201-500",
            "funding_stage": "series_b",
            "tags": ["remote-friendly"],
            "description": "A test company.",
            "active": True,
        }
        defaults.update(kwargs)
        return Company(**defaults)


# ============================================================================
# PYTEST CONFIGURATION
# ============================================================================

def pytest_configure(config):
    """Configure pytest with custom markers."""
    config.addinivalue_line("markers", "slow: marks tests as slow")
    config.addinivalue_line("markers", "integration: marks tests as integration tests")
    config.addinivalue_line("markers", "unit: marks tests as unit tests")
    config.addinivalue_line("markers", "ai: marks tests requiring AI API keys")


def pytest_collection_modifyitems(config, items):
    """Modify test collection to add markers."""
    for item in items:
        # Mark tests in test_ai.py as ai
        if "test_ai" in str(item.fspath):
            item.add_marker(pytest.mark.ai)
        # Mark tests in integration folder as integration
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.integration)


# ============================================================================
# CLEANUP
# ============================================================================

@pytest.fixture(autouse=True)
async def cleanup_mocks():
    """Cleanup mocks after each test."""
    yield
    # Any cleanup code would go here