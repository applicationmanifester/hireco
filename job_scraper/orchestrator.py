"""
Scraper orchestrator - coordinates scraping across multiple companies.
"""
from typing import List, Optional, Dict, Any, AsyncGenerator, Callable
from dataclasses import dataclass, field
import asyncio
import aiohttp
import logging
from datetime import datetime
import json
from pathlib import Path

from ..config import ScraperConfig, get_config, KNOWN_CAREER_URLS, detect_ats_platform
from ..models import Company, Job, JobSource, ScrapingResult, Location
from .base import get_scraper_for_company, BaseScraper, ScraperContext

logger = logging.getLogger(__name__)


@dataclass
class OrchestratorStats:
    """Statistics for the scraping run."""
    companies_total: int = 0
    companies_success: int = 0
    companies_failed: int = 0
    jobs_found: int = 0
    jobs_new: int = 0
    jobs_updated: int = 0
    errors: List[str] = field(default_factory=list)
    start_time: datetime = field(default_factory=datetime.utcnow)
    end_time: Optional[datetime] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "companies_total": self.companies_total,
            "companies_success": self.companies_success,
            "companies_failed": self.companies_failed,
            "jobs_found": self.jobs_found,
            "jobs_new": self.jobs_new,
            "jobs_updated": self.jobs_updated,
            "errors": self.errors,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_seconds": (self.end_time - self.start_time).total_seconds() if self.end_time else None,
        }


class JobScraperOrchestrator:
    """Main orchestrator for scraping jobs from multiple companies."""
    
    def __init__(self, config: Optional[ScraperConfig] = None):
        self.config = config or get_config()
        self.session: Optional[aiohttp.ClientSession] = None
        self.scrapers: Dict[JobSource, BaseScraper] = {}
        self.stats = OrchestratorStats()
        self._seen_fingerprints: set = set()
        self._job_callback: Optional[Callable[[Job], None]] = None
        self._result_callback: Optional[Callable[[ScrapingResult], None]] = None
    
    def set_job_callback(self, callback: Callable[[Job], None]):
        """Set callback for each job found (for real-time processing)."""
        self._job_callback = callback
    
    def set_result_callback(self, callback: Callable[[ScrapingResult], None]):
        """Set callback for each company result."""
        self._result_callback = callback
    
    async def __aenter__(self):
        await self.setup()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.teardown()
    
    async def setup(self):
        """Initialize HTTP session and scrapers."""
        connector = aiohttp.TCPConnector(
            limit=self.config.max_concurrent,
            limit_per_host=2,
            ttl_dns_cache=300,
        )
        
        timeout = aiohttp.ClientTimeout(total=self.config.request_timeout)
        
        self.session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={"User-Agent": self.config.user_agent},
        )
        
        # Initialize all scrapers
        from .greenhouse import GreenhouseScraper
        from .lever import LeverScraper
        from .workday import WorkdayScraper
        from .generic import GenericScraper
        
        scraper_classes = [
            GreenhouseScraper,
            LeverScraper,
            WorkdayScraper,
            GenericScraper,
        ]
        
        for scraper_class in scraper_classes:
            scraper = scraper_class(self.config)
            await scraper.setup(self.session)
            self.scrapers[scraper.source] = scraper
        
        logger.info(f"Initialized {len(self.scrapers)} scrapers")
    
    async def teardown(self):
        """Cleanup resources."""
        for scraper in self.scrapers.values():
            await scraper.teardown()
        
        if self.session:
            await self.session.close()
        
        self.stats.end_time = datetime.utcnow()
        logger.info(f"Scraping completed: {self.stats.to_dict()}")
    
    def load_companies(self, companies_data: List[Dict]) -> List[Company]:
        """Load companies from data."""
        companies = []
        for data in companies_data:
            company = Company(
                name=data.get("name", ""),
                domain=data.get("domain", ""),
                career_url=data.get("career_url", ""),
                ats_platform=JobSource(data.get("ats_platform", "unknown")),
                ats_config=data.get("ats_config", {}),
                logo_url=data.get("logo_url", ""),
                description=data.get("description", ""),
                size=data.get("size", ""),
                industry=data.get("industry", ""),
                tags=data.get("tags", []),
            )
            
            # Auto-detect career URL if not provided
            if not company.career_url and company.domain:
                company.career_url = KNOWN_CAREER_URLS.get(company.domain, "")
            
            companies.append(company)
        
        return companies
    
    async def scrape_companies(self, companies: List[Company]) -> List[ScrapingResult]:
        """Scrape jobs from multiple companies concurrently."""
        self.stats.companies_total = len(companies)
        
        # Create semaphore for concurrency control
        semaphore = asyncio.Semaphore(self.config.max_concurrent)
        
        # Create tasks
        tasks = [
            self._scrape_company(company, semaphore)
            for company in companies
        ]
        
        # Run with progress tracking
        results = []
        for coro in asyncio.as_completed(tasks):
            result = await coro
            results.append(result)
            
            if self._result_callback:
                self._result_callback(result)
        
        return results
    
    async def _scrape_company(self, company: Company, semaphore: asyncio.Semaphore) -> ScrapingResult:
        """Scrape a single company."""
        logger.info(f"Scraping {company.name} ({company.domain})")
        
        result = ScrapingResult(
            success=False,
            company=company,
        )
        
        try:
            # Detect ATS platform if unknown
            if company.ats_platform == JobSource.UNKNOWN and company.career_url:
                # Quick fetch to detect platform
                html = await self._fetch_sample(company.career_url)
                company.ats_platform = detect_ats_platform(company.career_url, html)
                logger.info(f"Detected ATS for {company.name}: {company.ats_platform.value}")
            
            # Get appropriate scraper
            scraper = get_scraper_for_company(company, self.config)
            
            # Validate scraper can handle this company
            if not await scraper.validate_company(company):
                logger.warning(f"Scraper {scraper.name} cannot handle {company.name}")
                result.errors.append(f"Scraper {scraper.name} cannot handle company")
                self.stats.companies_failed += 1
                return result
            
            # Create context
            context = ScraperContext(
                config=self.config,
                session=self.session,
                company=company,
                semaphore=semaphore,
                stats={},
            )
            
            # Scrape jobs
            jobs = []
            async for job in scraper.discover_jobs(context):
                # Deduplicate
                fingerprint = job.fingerprint()
                if fingerprint in self._seen_fingerprints:
                    continue
                self._seen_fingerprints.add(fingerprint)
                
                jobs.append(job)
                self.stats.jobs_found += 1
                
                if self._job_callback:
                    self._job_callback(job)
            
            result.jobs = jobs
            result.success = True
            result.stats = context.stats
            self.stats.companies_success += 1
            logger.info(f"Found {len(jobs)} jobs from {company.name}")
            
        except Exception as e:
            error_msg = f"Error scraping {company.name}: {e}"
            logger.error(error_msg)
            result.errors.append(error_msg)
            self.stats.errors.append(error_msg)
            self.stats.companies_failed += 1
        
        return result
    
    async def _fetch_sample(self, url: str) -> str:
        """Fetch a sample of HTML for platform detection."""
        try:
            async with self.session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    return text[:10000]  # First 10KB
        except:
            pass
        return ""
    
    def _create_context(self, company: Company) -> ScraperContext:
        """Create scraper context for testing."""
        import asyncio
        return ScraperContext(
            config=self.config,
            session=self.session,
            company=company,
            semaphore=asyncio.Semaphore(1),
            stats={},
        )
    
    def get_stats(self) -> Dict[str, Any]:
        """Get current statistics."""
        return self.stats.to_dict()
    
    async def save_results(self, results: List[ScrapingResult], output_dir: str = None):
        """Save results to JSON files."""
        output_dir = Path(output_dir or self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        
        # Save all jobs
        all_jobs = []
        for result in results:
            for job in result.jobs:
                all_jobs.append(job.to_dict())
        
        jobs_file = output_dir / f"jobs_{timestamp}.json"
        with open(jobs_file, "w") as f:
            json.dump(all_jobs, f, indent=2, ensure_ascii=False)
        
        # Save results summary
        summary_file = output_dir / f"summary_{timestamp}.json"
        with open(summary_file, "w") as f:
            json.dump({
                "stats": self.get_stats(),
                "results": [r.to_dict() for r in results],
            }, f, indent=2, ensure_ascii=False)
        
        logger.info(f"Saved {len(all_jobs)} jobs to {jobs_file}")
        return jobs_file, summary_file


async def run_scraper(
    companies: List[Dict],
    config: Optional[ScraperConfig] = None,
    job_callback: Optional[Callable[[Job], None]] = None,
    result_callback: Optional[Callable[[ScrapingResult], None]] = None,
) -> List[ScrapingResult]:
    """Convenience function to run the scraper."""
    orchestrator = JobScraperOrchestrator(config)
    
    if job_callback:
        orchestrator.set_job_callback(job_callback)
    if result_callback:
        orchestrator.set_result_callback(result_callback)
    
    async with orchestrator:
        company_objects = orchestrator.load_companies(companies)
        results = await orchestrator.scrape_companies(company_objects)
        await orchestrator.save_results(results)
    
    return results