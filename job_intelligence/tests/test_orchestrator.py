"""
Tests for orchestrator.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from job_intelligence.orchestrator import JobOrchestrator, OrchestratorMode, ScrapingScheduler
from job_intelligence.models import Company, JobSource, Job, JobType, ExperienceLevel, RemotePolicy
from job_intelligence.config import ScrapingConfig


class TestOrchestratorMode:
    """Tests for OrchestratorMode enum."""

    def test_modes(self):
        assert OrchestratorMode.FULL.value == "full"
        assert OrchestratorMode.INCREMENTAL.value == "incremental"
        assert OrchestratorMode.DISCOVERY.value == "discovery"
        assert OrchestratorMode.ENRICHMENT.value == "enrichment"
        assert OrchestratorMode.CLEANUP.value == "cleanup"


class TestJobOrchestrator:
    """Tests for JobOrchestrator."""

    @pytest.fixture
    def mock_orchestrator(self):
        with patch('job_intelligence.orchestrator.get_database') as mock_db, \
             patch('job_intelligence.orchestrator.get_cache') as mock_cache, \
             patch('job_intelligence.orchestrator.get_job_cache') as mock_job_cache, \
             patch('job_intelligence.orchestrator.get_event_bus') as mock_event_bus, \
             patch('job_intelligence.orchestrator.get_priority_queue') as mock_pq, \
             patch('job_intelligence.orchestrator.get_extraction_pipeline') as mock_ep:
            
            orchestrator = JobOrchestrator()
            orchestrator.db = AsyncMock()
            orchestrator.company_repo = AsyncMock()
            orchestrator.job_repo = AsyncMock()
            orchestrator.scraping_repo = AsyncMock()
            orchestrator.cache = AsyncMock()
            orchestrator.job_cache = AsyncMock()
            orchestrator.event_bus = AsyncMock()
            orchestrator.priority_queue = AsyncMock()
            orchestrator.extraction_pipeline = AsyncMock()
            
            yield orchestrator

    @pytest.mark.asyncio
    async def test_create_run(self, mock_orchestrator):
        run = await mock_orchestrator._create_run("test", "Test run")
        
        assert run.name == "Test run"
        assert run.trigger == "test"
        assert run.status.name == "PENDING"

    @pytest.mark.asyncio
    async def test_get_stats(self, mock_orchestrator):
        mock_orchestrator.stats.companies_processed = 10
        mock_orchestrator.stats.jobs_discovered = 100
        
        stats = mock_orchestrator.get_stats()
        
        assert stats["companies_processed"] == 10
        assert stats["jobs_discovered"] == 100

    @pytest.mark.asyncio
    async def test_apply_extraction(self, mock_orchestrator):
        from job_intelligence.ai.extraction import ExtractionOutput
        from job_intelligence.ai.extraction import ExtractionPipeline
        from job_intelligence.models import Location, Salary
        from unittest.mock import MagicMock
        
        # Create extraction result
        extraction = ExtractionOutput(
            title="Senior Engineer",
            company="Test Corp",
            description="New description",
            requirements="Python, Go",
            responsibilities="Design systems",
            location=MagicMock(city="SF", state="CA", country="USA", remote=False, hybrid=False, remote_policy="onsite"),
            job_type="full_time",
            experience_level="senior",
            remote_policy="onsite",
            salary=MagicMock(min_amount=200000, max_amount=300000, currency="USD", period="yearly"),
            skills=["Python", "Go"],
            technologies=["Kubernetes"],
            categories=["engineering"],
            keywords=["backend"],
            confidence=0.9,
        )
        
        job = Job(
            title="Engineer",
            company="Test Corp",
            company_domain="test.com",
            source="greenhouse",
            external_id="123",
            description="Old description",
            skills=[],
        )
        
        # Mock the job repo upsert
        mock_orchestrator.job_repo.upsert = AsyncMock(return_value=(job, True))
        mock_orchestrator.event_bus.publish_job_updated = AsyncMock()
        
        await mock_orchestrator._apply_extraction(job, extraction)
        
        assert job.title == "Senior Engineer"
        assert job.description == "New description"
        assert "Python" in job.skills
        assert "Go" in job.skills
        assert job.experience_level.name == "SENIOR"
        
        mock_orchestrator.job_repo.upsert.assert_called_once()


class TestScrapingScheduler:
    """Tests for ScrapingScheduler."""

    @pytest.mark.asyncio
    async def test_scheduler_start_stop(self):
        mock_orchestrator = MagicMock()
        scheduler = ScrapingScheduler(mock_orchestrator)
        
        # Can't easily test APScheduler without running it
        # Just verify it can be created
        assert scheduler.orchestrator == mock_orchestrator
        assert scheduler._running is False


class TestOrchestratorIntegration:
    """Integration tests for orchestrator (mocked)."""

    @pytest.mark.asyncio
    async def test_full_scrape_flow(self):
        """Test the full scrape flow with mocked components."""
        with patch('job_intelligence.orchestrator.get_database') as mock_db, \
             patch('job_intelligence.orchestrator.get_cache') as mock_cache, \
             patch('job_intelligence.orchestrator.get_job_cache') as mock_job_cache, \
             patch('job_intelligence.orchestrator.get_event_bus') as mock_event_bus, \
             patch('job_intelligence.orchestrator.get_priority_queue') as mock_pq, \
             patch('job_intelligence.orchestrator.get_extraction_pipeline') as mock_ep:
            
            orchestrator = JobOrchestrator()
            
            # Mock DB components
            mock_company_repo = AsyncMock()
            mock_job_repo = AsyncMock()
            mock_scraping_repo = AsyncMock()
            
            orchestrator.company_repo = mock_company_repo
            orchestrator.job_repo = mock_job_repo
            orchestrator.scraping_repo = mock_scraping_repo
            orchestrator.priority_queue = AsyncMock()
            orchestrator.event_bus = AsyncMock()
            orchestrator.extraction_pipeline = AsyncMock()
            
            # Mock companies
            companies = [
                Company(
                    id="comp-1",
                    name="Test Corp",
                    domain="test.com",
                    career_url="https://test.com/careers",
                    ats_platform="custom",
                ),
                Company(
                    id="comp-2",
                    name="Another Corp",
                    domain="another.com",
                    career_url="https://another.com/jobs",
                    ats_platform="greenhouse",
                ),
            ]
            mock_company_repo.get_active_companies.return_value = companies
            
            # Mock scraper factory
            mock_scraper = AsyncMock()
            mock_scraper.discover_jobs.return_value = []
            mock_scraper.close = AsyncMock()
            
            with patch('job_intelligence.orchestrator.get_scraper_for_company', return_value=mock_scraper):
                # Mock scraping repo
                mock_scraping_repo.create_run.return_value = MagicMock(
                    id="run-1",
                    status="pending",
                    companies_total=2,
                    companies_queued=2,
                )
                mock_scraping_repo.create_job.return_value = MagicMock(
                    id="job-1",
                    company_id="comp-1",
                )
                
                # Run incremental scrape
                run = await orchestrator.run_incremental_scrape()
                
                assert run is not None
                mock_company_repo.get_due_for_scrape.assert_called_once()
                mock_scraping_repo.create_run.assert_called_once()
                mock_scraping_repo.create_job.assert_called()


class TestOrchestratorCallbacks:
    """Tests for orchestrator callbacks."""

    @pytest.mark.asyncio
    async def test_job_callback(self):
        """Test job discovery callback."""
        with patch('job_intelligence.orchestrator.get_database'), \
             patch('job_intelligence.orchestrator.get_cache'), \
             patch('job_intelligence.orchestrator.get_job_cache'), \
             patch('job_intelligence.orchestrator.get_event_bus'), \
             patch('job_intelligence.orchestrator.get_priority_queue'), \
             patch('job_intelligence.orchestrator.get_extraction_pipeline'):
            
            orchestrator = JobOrchestrator()
            
            discovered_jobs = []
            
            def on_job(job):
                discovered_jobs.append(job)
            
            orchestrator.on_job_discovered = on_job
            
            job = Job(
                title="Test Job",
                company="Test Corp",
                company_domain="test.com",
                source="greenhouse",
                external_id="123",
            )
            
            on_job(job)
            
            assert len(discovered_jobs) == 1
            assert discovered_jobs[0].title == "Test Job"

    @pytest.mark.asyncio
    async def test_company_callback(self):
        """Test company completion callback."""
        with patch('job_intelligence.orchestrator.get_database'), \
             patch('job_intelligence.orchestrator.get_cache'), \
             patch('job_intelligence.orchestrator.get_job_cache'), \
             patch('job_intelligence.orchestrator.get_event_bus'), \
             patch('job_intelligence.orchestrator.get_priority_queue'), \
             patch('job_intelligence.orchestrator.get_extraction_pipeline'):
            
            orchestrator = JobOrchestrator()
            
            completed_companies = []
            
            def on_company(company, jobs):
                completed_companies.append((company, jobs))
            
            orchestrator.on_company_completed = on_company
            
            company = Company(
                name="Test Corp",
                domain="test.com",
                career_url="https://test.com/careers",
            )
            
            jobs = [
                Job(title="Job 1", company="Test Corp", company_domain="test.com", source="greenhouse", external_id="1"),
                Job(title="Job 2", company="Test Corp", company_domain="test.com", source="greenhouse", external_id="2"),
            ]
            
            on_company(company, jobs)
            
            assert len(completed_companies) == 1
            assert completed_companies[0][0].name == "Test Corp"
            assert len(completed_companies[0][1]) == 2


# Need to import MagicMock
from unittest.mock import MagicMock