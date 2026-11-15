"""
Job scraping orchestrator with distributed execution, priority queues, and monitoring.
"""
import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Callable, AsyncGenerator, Set
from collections import defaultdict
from enum import Enum

from ..config import get_settings, ScrapingConfig
from ..models import (
    Job, Company, ScrapingJob, ScrapingRun, JobSource,
    ScrapingStatus, ProcessingStatus, JobEvent
)
from ..infrastructure.database import get_database, DatabaseManager, CompanyRepository, JobRepository, ScrapingRepository
from ..infrastructure.cache import get_cache, get_job_cache
from ..infrastructure.queue import get_event_bus, get_priority_queue
from ..ai.extraction import get_extraction_pipeline
from ..scrapers import get_scraper_for_company, ScraperFactory

logger = logging.getLogger(__name__)


class OrchestratorMode(str, Enum):
    FULL = "full"
    INCREMENTAL = "incremental"
    DISCOVERY = "discovery"
    ENRICHMENT = "enrichment"
    CLEANUP = "cleanup"


@dataclass
class OrchestratorStats:
    """Orchestrator statistics."""
    runs_started: int = 0
    runs_completed: int = 0
    runs_failed: int = 0
    companies_processed: int = 0
    jobs_discovered: int = 0
    jobs_new: int = 0
    jobs_updated: int = 0
    jobs_failed: int = 0
    errors: List[str] = field(default_factory=list)
    start_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_run: Optional[datetime] = None


class JobOrchestrator:
    """Main orchestrator for job scraping operations."""
    
    def __init__(
        self,
        config: Optional[ScrapingConfig] = None,
        mode: OrchestratorMode = OrchestratorMode.FULL,
    ):
        self.config = config or get_settings().scraping
        self.mode = mode
        
        # Components (initialized lazily)
        self.db: Optional[DatabaseManager] = None
        self.company_repo: Optional[CompanyRepository] = None
        self.job_repo: Optional[JobRepository] = None
        self.scraping_repo: Optional[ScrapingRepository] = None
        self.cache = None
        self.job_cache = None
        self.event_bus = None
        self.priority_queue = None
        self.extraction_pipeline = None
        
        # State
        self.stats = OrchestratorStats()
        self.active_jobs: Dict[str, ScrapingJob] = {}
        self.worker_id = f"worker-{uuid.uuid4().hex[:8]}"
        self._running = False
        self._shutdown = False
        
        # Callbacks
        self.on_job_discovered: Optional[Callable[[Job], Any]] = None
        self.on_job_processed: Optional[Callable[[Job], Any]] = None
        self.on_company_completed: Optional[Callable[[Company, List[Job]], Any]] = None
        self.on_run_completed: Optional[Callable[[ScrapingRun], Any]] = None
    
    async def initialize(self):
        """Initialize all components."""
        self.db = await get_database()
        self.company_repo = CompanyRepository(self.db)
        self.job_repo = JobRepository(self.db)
        self.scraping_repo = ScrapingRepository(self.db)
        self.cache = await get_cache()
        self.job_cache = await get_job_cache()
        self.event_bus = await get_event_bus()
        self.priority_queue = await get_priority_queue()
        self.extraction_pipeline = await get_extraction_pipeline()
        
        logger.info(f"Orchestrator initialized (worker: {self.worker_id})")
    
    async def close(self):
        """Close all connections."""
        self._shutdown = True
        logger.info("Orchestrator closed")
    
    async def run_full_scrape(self, company_limit: Optional[int] = None) -> ScrapingRun:
        """Run a full scrape of all active companies."""
        run = await self._create_run("full", f"Full scrape - {datetime.now(timezone.utc).isoformat()}")
        
        try:
            # Get companies to scrape
            companies = await self.company_repo.get_active_companies()
            
            if company_limit:
                companies = companies[:company_limit]
            
            await self.scraping_repo.update_run_status(
                run.id, ScrapingStatus.RUNNING,
                companies_total=len(companies),
                companies_queued=len(companies),
            )
            
            # Create scraping jobs
            scraping_jobs = []
            for company in companies:
                job = ScrapingJob(
                    company_id=company.id,
                    company_name=company.name,
                    company_domain=company.domain,
                    career_url=company.career_url or "",
                    ats_platform=company.ats_platform,
                    priority=company.scrape_priority,
                    scheduled_at=datetime.now(timezone.utc),
                )
                created_job = await self.scraping_repo.create_job(job)
                scraping_jobs.append(created_job)
                
                # Add to priority queue
                await self.priority_queue.push(
                    created_job.id,
                    company.scrape_priority,
                    {"company_id": company.id, "run_id": run.id}
                )
            
            # Process jobs
            await self._process_job_queue(run, scraping_jobs)
            
            # Complete run
            await self._complete_run(run)
            
        except Exception as e:
            logger.error(f"Full scrape failed: {e}")
            await self.scraping_repo.update_run_status(
                run.id, ScrapingStatus.FAILED,
                errors=[str(e)]
            )
            self.stats.runs_failed += 1
        
        return run
    
    async def run_incremental_scrape(self) -> ScrapingRun:
        """Run incremental scrape for companies due for update."""
        run = await self._create_run("incremental", "Incremental scrape")
        
        try:
            companies = await self.company_repo.get_due_for_scrape(limit=100)
            
            await self.scraping_repo.update_run_status(
                run.id, ScrapingStatus.RUNNING,
                companies_total=len(companies),
                companies_queued=len(companies),
            )
            
            scraping_jobs = []
            for company in companies:
                job = ScrapingJob(
                    company_id=company.id,
                    company_name=company.name,
                    company_domain=company.domain,
                    career_url=company.career_url or "",
                    ats_platform=company.ats_platform,
                    priority=company.scrape_priority,
                )
                created_job = await self.scraping_repo.create_job(job)
                scraping_jobs.append(created_job)
                
                await self.priority_queue.push(
                    created_job.id,
                    company.scrape_priority,
                    {"company_id": company.id, "run_id": run.id}
                )
            
            await self._process_job_queue(run, scraping_jobs)
            await self._complete_run(run)
            
        except Exception as e:
            logger.error(f"Incremental scrape failed: {e}")
            await self.scraping_repo.update_run_status(
                run.id, ScrapingStatus.FAILED,
                errors=[str(e)]
            )
        
        return run
    
    async def run_discovery(self, domains: List[str]) -> ScrapingRun:
        """Run company discovery for new domains."""
        run = await self._create_run("discovery", f"Discovery for {len(domains)} domains")
        
        # This would discover new companies and their career pages
        # Implementation depends on discovery strategy
        
        await self._complete_run(run)
        return run
    
    async def run_enrichment(self, job_limit: int = 1000) -> ScrapingRun:
        """Run AI enrichment for jobs missing enrichment."""
        run = await self._create_run("enrichment", f"Enrichment for up to {job_limit} jobs")
        
        # Get jobs needing enrichment
        # This would query for jobs with processing_status != ENRICHED
        
        await self._complete_run(run)
        return run
    
    async def _create_run(self, trigger: str, name: str) -> ScrapingRun:
        """Create a new scraping run."""
        run = ScrapingRun(
            name=name,
            trigger=trigger,
            config={
                "mode": self.mode.value,
                "max_concurrent": self.config.max_concurrent_companies,
                "max_jobs_per_company": self.config.max_jobs_per_company,
            }
        )
        return await self.scraping_repo.create_run(run)
    
    async def _process_job_queue(self, run: ScrapingRun, initial_jobs: List[ScrapingJob]):
        """Process scraping jobs from priority queue."""
        # Track job statuses
        job_map = {job.id: job for job in initial_jobs}
        
        # Start workers
        num_workers = min(self.config.max_concurrent_companies, len(initial_jobs))
        worker_tasks = [
            asyncio.create_task(self._worker(f"{self.worker_id}-{i}", run.id))
            for i in range(num_workers)
        ]
        
        # Monitor progress
        while True:
            # Check if all jobs done
            pending = await self.priority_queue.size()
            if pending == 0 and len(self.active_jobs) == 0:
                break
            
            # Update run progress
            completed = sum(1 for j in job_map.values() 
                          if j.status in (ScrapingStatus.COMPLETED, ScrapingStatus.FAILED, ScrapingStatus.PARTIAL))
            failed = sum(1 for j in job_map.values() if j.status == ScrapingStatus.FAILED)
            jobs_found = sum(j.jobs_found for j in job_map.values())
            jobs_new = sum(j.jobs_new for j in job_map.values())
            jobs_updated = sum(j.jobs_updated for j in job_map.values())
            
            await self.scraping_repo.update_run_status(
                run.id,
                companies_completed=completed,
                companies_failed=failed,
                jobs_found=jobs_found,
                jobs_new=jobs_new,
                jobs_updated=jobs_updated,
            )
            
            await asyncio.sleep(5)
        
        # Wait for workers
        await asyncio.gather(*worker_tasks, return_exceptions=True)
    
    async def _worker(self, worker_id: str, run_id: str):
        """Worker that processes scraping jobs."""
        while not self._shutdown:
            # Get next job from queue
            entries = await self.priority_queue.pop(1)
            if not entries:
                await asyncio.sleep(2)
                continue
            
            entry = entries[0]
            job_id = entry["job_id"]
            job_data = entry["data"]
            
            # Get job from DB
            job = await self.scraping_repo.get_job(job_id)
            if not job:
                continue
            
            # Update status
            job.worker_id = worker_id
            job.worker_hostname = worker_id
            await self.scraping_repo.update_job_status(job_id, ScrapingStatus.RUNNING)
            self.active_jobs[job_id] = job
            
            try:
                await self._process_company_job(job, run_id)
            except Exception as e:
                logger.error(f"Worker {worker_id} error processing job {job_id}: {e}")
                await self.scraping_repo.update_job_status(
                    job_id, ScrapingStatus.FAILED,
                    errors=[str(e)]
                )
            finally:
                self.active_jobs.pop(job_id, None)
    
    async def _process_company_job(self, job: ScrapingJob, run_id: str):
        """Process a single company scraping job."""
        company = await self.company_repo.get_by_id(job.company_id)
        if not company:
            await self.scraping_repo.update_job_status(
                job.id, ScrapingStatus.FAILED,
                errors=["Company not found"]
            )
            return
        
        logger.info(f"Processing {company.name} ({company.domain})")
        
        # Create scraper
        settings = get_settings()
        scraper = await get_scraper_for_company(
            company,
            settings.scraping,
            settings.browser,
            settings.proxy,
            settings.captcha,
            settings.rate_limit,
        )
        
        try:
            jobs_found = 0
            jobs_new = 0
            jobs_updated = 0
            errors = []
            
            async for scraped_job in scraper.discover_jobs():
                jobs_found += 1
                
                # Check for duplicates
                existing = await self.job_repo.get_by_fingerprint(scraped_job.fingerprint())
                if existing:
                    # Check if content changed
                    if existing.content_hash != scraped_job.content_hash:
                        scraped_job.id = existing.id
                        scraped_job.updated_date = datetime.now(timezone.utc)
                        await self.job_repo.upsert(scraped_job)
                        jobs_updated += 1
                        
                        # Publish update event
                        await self.event_bus.publish_job_updated(scraped_job, existing, ["content"])
                else:
                    # New job
                    scraped_job, is_new = await self.job_repo.upsert(scraped_job)
                    if is_new:
                        jobs_new += 1
                        
                        # Publish creation event
                        await self.event_bus.publish_job_created(scraped_job)
                
                # Callback
                if self.on_job_discovered:
                    await self.on_job_discovered(scraped_job)
                
                # AI extraction if enabled
                if get_settings().features.ai_extraction:
                    try:
                        extraction = await self.extraction_pipeline.extract_job(scraped_job)
                        # Update job with extracted data
                        await self._apply_extraction(scraped_job, extraction)
                    except Exception as e:
                        logger.warning(f"AI extraction failed for {scraped_job.id}: {e}")
            
            # Update job stats
            await self.scraping_repo.update_job_status(
                job.id, ScrapingStatus.COMPLETED,
                jobs_found=jobs_found,
                jobs_new=jobs_new,
                jobs_updated=jobs_updated,
                errors=errors,
                stats={"duration": 0},  # Would calculate actual duration
            )
            
            # Update company
            await self.company_repo.update_scrape_status(
                company.id, ScrapingStatus.COMPLETED
            )
            
            # Callback
            if self.on_company_completed:
                # Get jobs for this company
                company_jobs, _ = await self.job_repo.search(
                    {"company_domain": company.domain}, page=1, page_size=jobs_found
                )
                await self.on_company_completed(company, company_jobs)
            
            # Update stats
            self.stats.companies_processed += 1
            self.stats.jobs_discovered += jobs_found
            self.stats.jobs_new += jobs_new
            self.stats.jobs_updated += jobs_updated
            
        except Exception as e:
            logger.error(f"Scraping failed for {company.name}: {e}")
            await self.scraping_repo.update_job_status(
                job.id, ScrapingStatus.FAILED,
                errors=[str(e)]
            )
            await self.company_repo.update_scrape_status(
                company.id, ScrapingStatus.FAILED, str(e)
            )
            self.stats.errors.append(f"{company.name}: {e}")
        finally:
            await scraper.close()
    
    async def _apply_extraction(self, job: Job, extraction):
        """Apply AI extraction results to job."""
        # Update fields that were extracted with higher confidence
        if extraction.confidence > 0.7:
            if extraction.title and not job.title:
                job.title = extraction.title
            if extraction.description and not job.description:
                job.description = extraction.description
            if extraction.requirements and not job.requirements:
                job.requirements = extraction.requirements
            if extraction.responsibilities and not job.responsibilities:
                job.responsibilities = extraction.responsibilities
            if extraction.benefits and not job.benefits:
                job.benefits = extraction.benefits
            if extraction.skills:
                job.skills = list(set(job.skills + extraction.skills))
            if extraction.technologies:
                job.technologies = list(set(job.technologies + extraction.technologies))
            if extraction.categories:
                job.categories = list(set(job.categories + extraction.categories))
            if extraction.keywords:
                job.keywords = list(set(job.keywords + extraction.keywords))
            
            # Location
            if extraction.location:
                job.location = extraction.location
                job.remote_policy = extraction.remote_policy
            
            # Job type and experience
            if extraction.job_type != JobType.UNKNOWN:
                job.job_type = extraction.job_type
            if extraction.experience_level != ExperienceLevel.UNKNOWN:
                job.experience_level = extraction.experience_level
            
            # Salary
            if extraction.salary.min_amount or extraction.salary.max_amount:
                job.salary = extraction.salary
            
            job.enriched_at = datetime.now(timezone.utc)
            job.processing_status = ProcessingStatus.ENRICHED
            
            await self.job_repo.upsert(job)
    
    async def _complete_run(self, run: ScrapingRun):
        """Complete a scraping run."""
        run.completed_at = datetime.now(timezone.utc)
        run.duration_seconds = (run.completed_at - run.started_at).total_seconds() if run.started_at else 0
        
        if run.companies_total > 0:
            run.success_rate = run.companies_completed / run.companies_total
        
        if run.companies_completed > 0:
            run.avg_jobs_per_company = run.jobs_found / run.companies_completed
        
        await self.scraping_repo.update_run_status(
            run.id, ScrapingStatus.COMPLETED,
            companies_completed=run.companies_completed,
            companies_failed=run.companies_failed,
            jobs_found=run.jobs_found,
            jobs_new=run.jobs_new,
            jobs_updated=run.jobs_updated,
        )
        
        if self.on_run_completed:
            await self.on_run_completed(run)
        
        self.stats.runs_completed += 1
        self.stats.last_run = run.completed_at
    
    def get_stats(self) -> Dict[str, Any]:
        return {
            "runs_started": self.stats.runs_started,
            "runs_completed": self.stats.runs_completed,
            "runs_failed": self.stats.runs_failed,
            "companies_processed": self.stats.companies_processed,
            "jobs_discovered": self.stats.jobs_discovered,
            "jobs_new": self.stats.jobs_new,
            "jobs_updated": self.stats.jobs_updated,
            "jobs_failed": self.stats.jobs_failed,
            "active_jobs": len(self.active_jobs),
            "worker_id": self.worker_id,
            "uptime_seconds": (datetime.now(timezone.utc) - self.stats.start_time).total_seconds(),
        }


# ============================================================================
# SCHEDULER
# ============================================================================

class ScrapingScheduler:
    """Scheduler for automated scraping runs."""
    
    def __init__(self, orchestrator: JobOrchestrator):
        self.orchestrator = orchestrator
        self.scheduler = None
        self._running = False
    
    async def start(self):
        """Start the scheduler."""
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.triggers.cron import CronTrigger
        
        settings = get_settings()
        
        self.scheduler = AsyncIOScheduler(timezone=settings.scheduler.timezone)
        
        # Full scrape
        self.scheduler.add_job(
            self._run_full,
            CronTrigger.from_crontab(settings.scheduler.full_scrape_cron),
            id="full_scrape",
            replace_existing=True,
        )
        
        # Incremental scrape
        self.scheduler.add_job(
            self._run_incremental,
            CronTrigger.from_crontab(settings.scheduler.incremental_scrape_cron),
            id="incremental_scrape",
            replace_existing=True,
        )
        
        # Discovery
        self.scheduler.add_job(
            self._run_discovery,
            CronTrigger.from_crontab(settings.scheduler.discovery_cron),
            id="discovery",
            replace_existing=True,
        )
        
        # Enrichment
        self.scheduler.add_job(
            self._run_enrichment,
            CronTrigger.from_crontab(settings.scheduler.enrichment_cron),
            id="enrichment",
            replace_existing=True,
        )
        
        # Cleanup
        self.scheduler.add_job(
            self._run_cleanup,
            CronTrigger.from_crontab(settings.scheduler.cleanup_cron),
            id="cleanup",
            replace_existing=True,
        )
        
        self.scheduler.start()
        self._running = True
        logger.info("Scraping scheduler started")
    
    async def stop(self):
        """Stop the scheduler."""
        if self.scheduler:
            self.scheduler.shutdown()
            self._running = False
            logger.info("Scraping scheduler stopped")
    
    async def _run_full(self):
        logger.info("Starting scheduled full scrape")
        try:
            await self.orchestrator.run_full_scrape()
        except Exception as e:
            logger.error(f"Scheduled full scrape failed: {e}")
    
    async def _run_incremental(self):
        logger.info("Starting scheduled incremental scrape")
        try:
            await self.orchestrator.run_incremental_scrape()
        except Exception as e:
            logger.error(f"Scheduled incremental scrape failed: {e}")
    
    async def _run_discovery(self):
        logger.info("Starting scheduled discovery")
        try:
            # Would discover new companies
            pass
        except Exception as e:
            logger.error(f"Scheduled discovery failed: {e}")
    
    async def _run_enrichment(self):
        logger.info("Starting scheduled enrichment")
        try:
            await self.orchestrator.run_enrichment()
        except Exception as e:
            logger.error(f"Scheduled enrichment failed: {e}")
    
    async def _run_cleanup(self):
        logger.info("Starting scheduled cleanup")
        try:
            # Clean up old data, expired jobs, etc.
            pass
        except Exception as e:
            logger.error(f"Scheduled cleanup failed: {e}")


# ============================================================================
# GLOBAL INSTANCE
# ============================================================================

_orchestrator: Optional[JobOrchestrator] = None
_scheduler: Optional[ScrapingScheduler] = None


async def get_orchestrator(
    config: Optional[ScrapingConfig] = None,
    mode: OrchestratorMode = OrchestratorMode.FULL,
) -> JobOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = JobOrchestrator(config, mode)
        await _orchestrator.initialize()
    return _orchestrator


async def get_scheduler() -> ScrapingScheduler:
    global _scheduler
    if _scheduler is None:
        orchestrator = await get_orchestrator()
        _scheduler = ScrapingScheduler(orchestrator)
        await _scheduler.start()
    return _scheduler


async def close_orchestrator():
    global _orchestrator, _scheduler
    if _scheduler:
        await _scheduler.stop()
    if _orchestrator:
        await _orchestrator.close()
    _orchestrator = None
    _scheduler = None