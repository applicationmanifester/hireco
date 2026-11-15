"""
Tests for job intelligence models.
"""
import pytest
import json
from datetime import datetime, timezone
from uuid import uuid4

from job_intelligence.models import (
    Job, Company, Location, Salary, CompensationPackage,
    JobSource, JobType, ExperienceLevel, RemotePolicy,
    CompanySize, FundingStage, Industry,
    ScrapingStatus, ProcessingStatus,
    JobEvent, CompanyEvent, MetricEvent,
    ScrapingJob, ScrapingRun,
    AIExtractionResult, AIClassificationResult, SkillTaxonomy,
    JobSearchFilters, JobSearchResult,
    PaginatedResponse, APIResponse, HealthCheck,
)


class TestLocation:
    """Tests for Location model."""

    def test_parse_simple_location(self):
        loc = Location.parse("San Francisco, CA, USA")
        assert loc.city == "San Francisco"
        assert loc.state == "CA"
        assert loc.country == "USA"

    def test_parse_remote_location(self):
        loc = Location.parse("Remote, USA")
        assert loc.remote is True
        assert loc.city == "Remote"

    def test_parse_hybrid_location(self):
        loc = Location.parse("Hybrid: New York, NY")
        assert loc.hybrid is True

    def test_display_name(self):
        loc = Location(city="San Francisco", state="CA", country="USA", remote=True)
        assert loc.display_name == "San Francisco, CA, USA, Remote"

    def test_to_coordinate(self):
        loc = Location(latitude=37.7749, longitude=-122.4194)
        coord = loc.to_coordinate()
        assert coord is not None
        assert coord.latitude == 37.7749
        assert coord.longitude == -122.4194

        loc_no_coords = Location(city="Test")
        assert loc_no_coords.to_coordinate() is None


class TestSalary:
    """Tests for Salary model."""

    def test_yearly_conversion(self):
        salary = Salary(min_amount=5000, max_amount=10000, period="monthly")
        assert salary.yearly_min == 60000
        assert salary.yearly_max == 120000

    def test_hourly_conversion(self):
        salary = Salary(min_amount=50, max_amount=100, period="hourly")
        assert salary.yearly_min == 104000  # 50 * 2080
        assert salary.yearly_max == 208000

    def test_formatted(self):
        salary = Salary(min_amount=100000, max_amount=150000, period="yearly")
        assert "$100,000 - $150,000 yearly" == salary.formatted

        salary_min_only = Salary(min_amount=100000, period="yearly")
        assert "$100,000+ yearly" == salary_min_only.formatted

        salary_max_only = Salary(max_amount=150000, period="yearly")
        assert "Up to $150,000 yearly" == salary_max_only.formatted

        salary_none = Salary()
        assert "Not specified" == salary_none.formatted


class TestJob:
    """Tests for Job model."""

    def test_create_minimal_job(self):
        job = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source=JobSource.GREENHOUSE,
            external_id="12345",
        )
        assert job.title == "Software Engineer"
        assert job.company == "Test Corp"
        assert job.source == JobSource.GREENHOUSE
        assert job.id is not None

    def test_job_fingerprint(self):
        job1 = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source=JobSource.GREENHOUSE,
            external_id="12345",
            location=Location(raw="San Francisco, CA"),
        )
        job2 = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source=JobSource.LEVER,
            external_id="67890",
            location=Location(raw="San Francisco, CA"),
        )
        # Same fingerprint despite different source/external_id
        assert job1.fingerprint == job2.fingerprint

    def test_job_to_dict(self):
        job = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source=JobSource.GREENHOUSE,
            external_id="12345",
            location=Location(city="SF", state="CA", country="USA"),
            job_type=JobType.FULL_TIME,
            experience_level=ExperienceLevel.SENIOR,
            salary=Salary(min_amount=150000, max_amount=200000),
            posted_date=datetime(2024, 1, 15, tzinfo=timezone.utc),
        )
        data = job.model_dump()
        assert data["title"] == "Software Engineer"
        assert data["source"] == "greenhouse"
        assert data["job_type"] == "full_time"
        assert data["experience_level"] == "senior"
        assert data["location"]["city"] == "SF"
        assert data["salary"]["min_amount"] == 150000

    def test_job_from_dict(self):
        data = {
            "id": "abc123",
            "external_id": "12345",
            "source": "greenhouse",
            "title": "Software Engineer",
            "company": "Test Corp",
            "company_domain": "test.com",
            "location": {"city": "SF", "state": "CA", "country": "USA", "remote": False},
            "job_type": "full_time",
            "experience_level": "senior",
            "salary": {"min_amount": 150000, "max_amount": 200000, "currency": "USD", "period": "yearly"},
            "posted_date": "2024-01-15T00:00:00+00:00",
            "scraped_date": "2024-01-16T10:00:00+00:00",
        }
        job = Job.model_validate(data)
        assert job.id == "abc123"
        assert job.source == JobSource.GREENHOUSE
        assert job.job_type == JobType.FULL_TIME
        assert job.experience_level == ExperienceLevel.SENIOR
        assert job.location.city == "SF"
        assert job.salary.min_amount == 150000


class TestCompany:
    """Tests for Company model."""

    def test_create_company(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            career_url="https://test.com/careers",
            ats_platform=JobSource.GREENHOUSE,
            ats_config={"board_token": "testcorp"},
        )
        assert company.name == "Test Corp"
        assert company.ats_platform == JobSource.GREENHOUSE
        assert company.ats_config["board_token"] == "testcorp"

    def test_company_fingerprint(self):
        company = Company(name="Test Corp", domain="test.com")
        assert company.fingerprint is not None
        assert len(company.fingerprint) == 16  # 16 hex chars = 64 bits


class TestJobSearchFilters:
    """Tests for JobSearchFilters model."""

    def test_defaults(self):
        filters = JobSearchFilters()
        assert filters.page == 1
        assert filters.page_size == 20
        assert filters.sort_by == "posted_date"
        assert filters.sort_order == "desc"
        assert filters.is_active is True

    def test_validation(self):
        with pytest.raises(ValueError):
            JobSearchFilters(page=0)
        with pytest.raises(ValueError):
            JobSearchFilters(page_size=101)


class TestSkillTaxonomy:
    """Tests for SkillTaxonomy model."""

    def test_default(self):
        taxonomy = SkillTaxonomy()
        assert taxonomy.version == "1.0"
        assert taxonomy.skills == {}
        assert taxonomy.categories == []


class TestJobEvent:
    """Tests for JobEvent model."""

    def test_creation(self):
        event = JobEvent(
            event_type="created",
            job_id="job-123",
            source="scraper",
        )
        assert event.event_type == "created"
        assert event.job_id == "job-123"
        assert event.source == "scraper"
        assert event.timestamp is not None


class TestMetricEvent:
    """Tests for MetricEvent model."""

    def test_creation(self):
        event = MetricEvent(
            metric_name="jobs_found",
            value=100,
            labels={"source": "greenhouse"},
            unit="count",
        )
        assert event.metric_name == "jobs_found"
        assert event.value == 100
        assert event.labels["source"] == "greenhouse"


class TestPaginatedResponse:
    """Tests for PaginatedResponse model."""

    def test_pagination(self):
        response = PaginatedResponse(
            items=["a", "b", "c"],
            total=100,
            page=2,
            page_size=20,
        )
        assert response.total_pages == 5
        assert response.has_next is True
        assert response.has_prev is True


class TestHealthCheck:
    """Tests for HealthCheck model."""

    def test_creation(self):
        check = HealthCheck(
            status="healthy",
            version="2.0.0",
            checks={"database": {"status": "healthy"}},
            uptime_seconds=3600.0,
        )
        assert check.status == "healthy"
        assert check.checks["database"]["status"] == "healthy"


class TestAPIResponse:
    """Tests for APIResponse model."""

    def test_success(self):
        response = APIResponse(success=True, data={"key": "value"}, message="OK")
        assert response.success is True
        assert response.data == {"key": "value"}

    def test_error(self):
        response = APIResponse(success=False, error="Not found", message="Error")
        assert response.success is False
        assert response.error == "Not found"


class TestEnums:
    """Tests for all enum values."""

    def test_job_source_values(self):
        assert JobSource.GREENHOUSE.value == "greenhouse"
        assert JobSource.LEVER.value == "lever"
        assert JobSource.WORKDAY.value == "workday"
        assert JobSource.UNKNOWN.value == "unknown"

    def test_job_type_values(self):
        assert JobType.FULL_TIME.value == "full_time"
        assert JobType.CONTRACT.value == "contract"
        assert JobType.INTERNSHIP.value == "internship"

    def test_experience_level_values(self):
        assert ExperienceLevel.SENIOR.value == "senior"
        assert ExperienceLevel.ENTRY.value == "entry"
        assert ExperienceLevel.PRINCIPAL.value == "principal"

    def test_remote_policy_values(self):
        assert RemotePolicy.REMOTE.value == "remote"
        assert RemotePolicy.HYBRID.value == "hybrid"
        assert RemotePolicy.ONSITE.value == "onsite"

    def test_company_size_values(self):
        assert CompanySize.STARTUP_1_10.value == "1-10"
        assert CompanySize.ENTERPRISE_10000_PLUS.value == "10000+"

    def test_funding_stage_values(self):
        assert FundingStage.SEED.value == "seed"
        assert FundingStage.SERIES_A.value == "series_a"
        assert FundingStage.IPO.value == "ipo"

    def test_industry_values(self):
        assert Industry.TECHNOLOGY.value == "technology"
        assert Industry.FINTECH.value == "fintech"
        assert Industry.AI_ML.value == "ai_ml"

    def test_scraping_status_values(self):
        assert ScrapingStatus.PENDING.value == "pending"
        assert ScrapingStatus.RUNNING.value == "running"
        assert ScrapingStatus.COMPLETED.value == "completed"
        assert ScrapingStatus.FAILED.value == "failed"

    def test_processing_status_values(self):
        assert ProcessingStatus.RAW.value == "raw"
        assert ProcessingStatus.ENRICHED.value == "enriched"
        assert ProcessingStatus.INDEXED.value == "indexed"


class TestModelSerialization:
    """Tests for model serialization/deserialization."""

    def test_job_json_roundtrip(self):
        job = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source=JobSource.GREENHOUSE,
            external_id="12345",
        )
        # Serialize to JSON
        json_str = job.model_dump_json()
        # Deserialize back
        job2 = Job.model_validate_json(json_str)
        assert job.title == job2.title
        assert job.source == job2.source

    def test_company_json_roundtrip(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            ats_platform=JobSource.GREENHOUSE,
        )
        json_str = company.model_dump_json()
        company2 = Company.model_validate_json(json_str)
        assert company.name == company2.name
        assert company.ats_platform == company2.ats_platform

    def test_location_json_roundtrip(self):
        loc = Location(
            city="San Francisco",
            state="CA",
            country="USA",
            remote=True,
        )
        json_str = loc.model_dump_json()
        loc2 = Location.model_validate_json(json_str)
        assert loc.city == loc2.city
        assert loc.remote == loc2.remote


if __name__ == "__main__":
    pytest.main([__file__, "-v"])