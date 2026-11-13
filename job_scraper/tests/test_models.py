"""
Tests for job scraper models.
"""
import pytest
from datetime import datetime

from job_scraper.models import (
    Job, Company, Location, Salary,
    JobSource, JobType, ExperienceLevel,
)


class TestLocation:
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


class TestJob:
    def test_create_job_minimal(self):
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
        assert job.external_id == "12345"
        assert job.id is not None  # Auto-generated
    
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
        assert job1.fingerprint() == job2.fingerprint()
        assert job1.is_duplicate(job2)
    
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
            posted_date=datetime(2024, 1, 15),
        )
        
        data = job.to_dict()
        
        assert data["title"] == "Software Engineer"
        assert data["source"] == "greenhouse"
        assert data["job_type"] == "full_time"
        assert data["experience_level"] == "senior"
        assert data["location"]["city"] == "SF"
        assert data["salary"]["min_amount"] == 150000
        assert data["posted_date"] == "2024-01-15T00:00:00"
    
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
            "posted_date": "2024-01-15T00:00:00",
            "scraped_date": "2024-01-16T10:00:00",
        }
        
        job = Job.from_dict(data)
        
        assert job.id == "abc123"
        assert job.source == JobSource.GREENHOUSE
        assert job.job_type == JobType.FULL_TIME
        assert job.experience_level == ExperienceLevel.SENIOR
        assert job.location.city == "SF"
        assert job.salary.min_amount == 150000


class TestCompany:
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
    
    def test_company_to_dict(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            ats_platform=JobSource.GREENHOUSE,
        )
        
        data = company.to_dict()
        
        assert data["name"] == "Test Corp"
        assert data["ats_platform"] == "greenhouse"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])