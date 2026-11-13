"""
Base scraper classes and interfaces.
"""
from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any, AsyncGenerator
from dataclasses import dataclass
import asyncio
import aiohttp
import logging
from urllib.parse import urljoin, urlparse
import time
from contextlib import asynccontextmanager

from ..config import ScraperConfig, ATS_PATTERNS, DEFAULT_HEADERS
from ..models import Job, Company, JobSource, ScrapingResult, Location, Salary

logger = logging.getLogger(__name__)


@dataclass
class ScraperContext:
    """Context passed to scrapers during execution."""
    config: ScraperConfig
    session: aiohttp.ClientSession
    company: Company
    semaphore: asyncio.Semaphore
    stats: Dict[str, Any]


class BaseScraper(ABC):
    """Abstract base class for all scrapers."""
    
    def __init__(self, config: ScraperConfig):
        self.config = config
        self.session: Optional[aiohttp.ClientSession] = None
    
    @property
    @abstractmethod
    def source(self) -> JobSource:
        """The job source this scraper handles."""
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name."""
        pass
    
    @abstractmethod
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover and yield jobs from the company's career page."""
        pass
    
    @abstractmethod
    async def validate_company(self, company: Company) -> bool:
        """Validate that this scraper can handle the company."""
        pass
    
    async def setup(self, session: aiohttp.ClientSession):
        """Setup the scraper with a session."""
        self.session = session
    
    async def teardown(self):
        """Cleanup resources."""
        pass
    
    def _create_job(self, company: Company, **kwargs) -> Job:
        """Helper to create a Job with company info pre-filled."""
        return Job(
            company=company.name,
            company_domain=company.domain,
            source=self.source,
            **kwargs
        )
    
    async def _fetch(self, context: ScraperContext, url: str, **kwargs) -> Optional[str]:
        """Fetch a URL with rate limiting and retries."""
        async with context.semaphore:
            await self._rate_limit()
            
            headers = {**DEFAULT_HEADERS, "User-Agent": self.config.user_agent, **kwargs.pop("headers", {})}
            
            for attempt in range(self.config.max_retries):
                try:
                    async with self.session.get(url, headers=headers, timeout=self.config.request_timeout, **kwargs) as resp:
                        if resp.status == 200:
                            return await resp.text()
                        elif resp.status == 404:
                            logger.warning(f"404 for {url}")
                            return None
                        elif resp.status == 429:
                            wait_time = self.config.retry_backoff ** (attempt + 1)
                            logger.warning(f"Rate limited on {url}, waiting {wait_time}s")
                            await asyncio.sleep(wait_time)
                            continue
                        else:
                            logger.warning(f"HTTP {resp.status} for {url}")
                except asyncio.TimeoutError:
                    logger.warning(f"Timeout fetching {url} (attempt {attempt + 1})")
                except Exception as e:
                    logger.warning(f"Error fetching {url}: {e} (attempt {attempt + 1})")
                
                if attempt < self.config.max_retries - 1:
                    await asyncio.sleep(self.config.retry_backoff ** attempt)
            
            return None
    
    async def _fetch_json(self, context: ScraperContext, url: str, **kwargs) -> Optional[Dict]:
        """Fetch and parse JSON."""
        text = await self._fetch(context, url, **kwargs)
        if text:
            try:
                import json
                return json.loads(text)
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse JSON from {url}: {e}")
        return None
    
    _last_request_time = 0
    
    async def _rate_limit(self):
        """Enforce rate limiting."""
        now = time.time()
        elapsed = now - self._last_request_time
        min_interval = 1.0 / self.config.requests_per_second
        if elapsed < min_interval:
            await asyncio.sleep(min_interval - elapsed)
        self._last_request_time = time.time()


class APIScraper(BaseScraper):
    """Base class for scrapers that use official APIs."""
    
    @property
    def api_base_url(self) -> str:
        """Base URL for the API."""
        return ""
    
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover jobs via API."""
        api_url = self._build_api_url(context.company)
        if not api_url:
            return
        
        data = await self._fetch_json(context, api_url)
        if not data:
            return
        
        jobs = self._parse_api_response(data, context.company)
        for job in jobs:
            yield job
    
    @abstractmethod
    def _build_api_url(self, company: Company) -> Optional[str]:
        """Build the API URL for a company."""
        pass
    
    @abstractmethod
    def _parse_api_response(self, data: Dict, company: Company) -> List[Job]:
        """Parse API response into Job objects."""
        pass


class HTMLScraper(BaseScraper):
    """Base class for scrapers that parse HTML pages."""
    
    @abstractmethod
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover jobs by parsing HTML."""
        pass
    
    async def _fetch_page(self, context: ScraperContext, url: str) -> Optional[str]:
        """Fetch a page, handling pagination."""
        return await self._fetch(context, url)
    
    def _extract_job_links(self, html: str, base_url: str) -> List[str]:
        """Extract job detail page URLs from a listing page."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        links = []
        
        # Try common patterns
        for selector in [
            "a[href*='/job/']",
            "a[href*='/jobs/']",
            "a[href*='/careers/']",
            "a[href*='/position/']",
            ".job-title a",
            ".posting-title a",
            "[data-automation-id='jobTitle'] a",
            ".job-link",
        ]:
            for a in soup.select(selector):
                href = a.get("href")
                if href:
                    links.append(urljoin(base_url, href))
        
        return list(set(links))  # Deduplicate
    
    def _parse_job_page(self, html: str, url: str, company: Company) -> Optional[Job]:
        """Parse a single job detail page."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Extract basic info
        title = self._extract_text(soup, [
            "h1", ".job-title", ".posting-title", "[data-automation-id='jobTitle']",
            ".position-title", ".job-header h1"
        ])
        
        if not title:
            return None
        
        location_raw = self._extract_text(soup, [
            ".location", ".job-location", "[data-automation-id='locations']",
            ".posting-categories .location", ".job-meta .location"
        ])
        
        description = self._extract_html(soup, [
            ".description", ".job-description", "[data-automation-id='jobPostingDescription']",
            ".posting-description", ".job-content", ".job-details"
        ])
        
        return self._create_job(
            company,
            title=title,
            source_url=url,
            apply_url=url,
            location=Location.parse(location_raw),
            description=description or "",
            description_html=description or "",
            raw_data={"html": html[:5000]}  # Store snippet for debugging
        )
    
    def _extract_text(self, soup: "BeautifulSoup", selectors: List[str]) -> str:
        """Extract text using multiple fallback selectors."""
        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                text = elem.get_text(strip=True)
                if text:
                    return text
        return ""
    
    def _extract_html(self, soup: "BeautifulSoup", selectors: List[str]) -> str:
        """Extract HTML using multiple fallback selectors."""
        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                return str(elem)
        return ""


class BrowserScraper(BaseScraper):
    """Base class for scrapers that need browser automation."""
    
    def __init__(self, config: ScraperConfig):
        super().__init__(config)
        self.browser = None
    
    async def setup(self, session: aiohttp.ClientSession):
        await super().setup(session)
        if self.config.use_browser:
            await self._init_browser()
    
    @abstractmethod
    async def _init_browser(self):
        """Initialize browser (Playwright, Selenium, etc.)."""
        pass
    
    @abstractmethod
    async def _scrape_with_browser(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Scrape using browser automation."""
        pass
    
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        if self.config.use_browser and self.browser:
            async for job in self._scrape_with_browser(context):
                yield job
        else:
            # Fallback to HTTP scraping
            async for job in self._scrape_http_fallback(context):
                yield job
    
    async def _scrape_http_fallback(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """HTTP fallback when browser not available."""
        pass
    
    async def teardown(self):
        if self.browser:
            await self._close_browser()
        await super().teardown()
    
    @abstractmethod
    async def _close_browser(self):
        """Close browser."""
        pass


def detect_ats_platform(url: str, html: str = "") -> JobSource:
    """Detect ATS platform from URL or HTML content."""
    url_lower = url.lower()
    
    # Check domain patterns
    for source_name, config in ATS_PATTERNS.items():
        for domain in config["domains"]:
            if domain in url_lower:
                return JobSource(source_name.upper())
    
    # Check HTML for clues
    html_lower = html.lower()
    if "greenhouse.io" in html_lower or "grnh.se" in html_lower:
        return JobSource.GREENHOUSE
    if "lever.co" in html_lower:
        return JobSource.LEVER
    if "myworkdayjobs.com" in html_lower:
        return JobSource.WORKDAY
    if "icims.com" in html_lower:
        return JobSource.ICIMs
    if "smartrecruiters.com" in html_lower:
        return JobSource.SMARTRECRUITERS
    if "bamboohr.com" in html_lower:
        return JobSource.BAMBOOHR
    if "jobvite.com" in html_lower:
        return JobSource.JOBVITE
    if "taleo.net" in html_lower:
        return JobSource.TALEO
    if "eightfold.ai" in html_lower:
        return JobSource.EIGHTFOLD
    if "phenompeople.com" in html_lower:
        return JobSource.PHENOM
    
    return JobSource.UNKNOWN


def get_scraper_for_company(company: Company, config: ScraperConfig) -> BaseScraper:
    """Factory function to get the appropriate scraper for a company."""
    from .greenhouse import GreenhouseScraper
    from .lever import LeverScraper
    from .workday import WorkdayScraper
    from .generic import GenericScraper
    
    scrapers = {
        JobSource.GREENHOUSE: GreenhouseScraper(config),
        JobSource.LEVER: LeverScraper(config),
        JobSource.WORKDAY: WorkdayScraper(config),
        JobSource.ICIMs: GenericScraper(config),
        JobSource.SMARTRECRUITERS: GenericScraper(config),
        JobSource.BAMBOOHR: GenericScraper(config),
        JobSource.JOBVITE: GenericScraper(config),
        JobSource.TALEO: GenericScraper(config),
        JobSource.EIGHTFOLD: GenericScraper(config),
        JobSource.PHENOM: GenericScraper(config),
        JobSource.CUSTOM: GenericScraper(config),
        JobSource.UNKNOWN: GenericScraper(config),
    }
    
    return scrapers.get(company.ats_platform, GenericScraper(config))