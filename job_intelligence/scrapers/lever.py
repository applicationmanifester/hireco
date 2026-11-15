"""
Lever.co API scraper with full feature support.
"""
import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import AsyncGenerator, Dict, List, Optional, Any
from urllib.parse import urlparse

from .base import BaseScraper, ScraperFactory
from ...config import ScrapingConfig, BrowserConfig, ProxyConfig, CaptchaConfig, RateLimitConfig
from ...models import Job, Company, JobSource, Location, Salary, JobType, ExperienceLevel

logger = logging.getLogger(__name__)


class LeverScraper(BaseScraper):
    """Lever.co job board scraper using official API."""
    
    def __init__(
        self,
        company: Company,
        scraping_config: ScrapingConfig,
        browser_config: BrowserConfig,
        proxy_config: ProxyConfig,
        captcha_config: CaptchaConfig,
        rate_limit_config: RateLimitConfig,
    ):
        super().__init__(
            company, scraping_config, browser_config,
            proxy_config, captcha_config, rate_limit_config
        )
        self.company_slug: Optional[str] = None
        self.api_base = "https://api.lever.co/v0/postings"
    
    @property
    def source(self) -> JobSource:
        return JobSource.LEVER
    
    @property
    def name(self) -> str:
        return "Lever"
    
    async def validate_company(self) -> bool:
        """Validate company uses Lever."""
        if self.company.ats_platform == JobSource.LEVER:
            return True
        
        if self.company.career_url:
            return await self._detect_from_url(self.company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Lever from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        if "lever.co" in domain:
            return True
        
        # Check path
        if "jobs.lever.co" in url:
            return True
        
        return False
    
    def _extract_company_slug(self) -> Optional[str]:
        """Extract company slug from config or career URL."""
        # From config
        if self.company.ats_config.get("company_slug"):
            return self.company.ats_config["company_slug"]
        
        # From career URL
        if self.company.career_url:
            patterns = [
                r"jobs\.lever\.co/([^/?#]+)",
                r"([^.]+)\.lever\.co",
                r"lever\.co/([^/?#]+)",
            ]
            
            for pattern in patterns:
                match = re.search(pattern, self.company.career_url)
                if match:
                    return match.group(1)
        
        # Try company name
        return self.company.name.lower().replace(" ", "-").replace(".", "").replace(",", "")
    
    async def discover_jobs(self) -> AsyncGenerator[Job, None]:
        """Discover jobs via Lever API."""
        self.company_slug = self._extract_company_slug()
        if not self.company_slug:
            logger.warning(f"No company slug for {self.company.name}")
            return
        
        api_url = f"{self.api_base}/{self.company_slug}?mode=json"
        logger.info(f"Fetching jobs from Lever: {api_url}")
        
        data = await self._fetch_json(api_url)
        if not data:
            return
        
        # Lever returns list directly or wrapped
        if isinstance(data, list):
            postings = data
        else:
            postings = data.get("postings", data.get("data", []))
        
        logger.info(f"Found {len(postings)} jobs from Lever for {self.company.name}")
        
        for job_data in postings:
            job = self._parse_job(job_data)
            if job:
                self.job_count += 1
                if self.job_count > self.scraping_config.max_jobs_per_company:
                    break
                yield job
    
    async def _fetch_json(self, url: str) -> Optional[Any]:
        """Fetch and parse JSON."""
        for attempt in range(self.scraping_config.max_retries):
            content = await self.fetch(url, use_curl=True)
            if content:
                try:
                    import json
                    return json.loads(content)
                except json.JSONDecodeError as e:
                    logger.error(f"JSON parse error for {url}: {e}")
            
            if attempt < self.scraping_config.max_retries - 1:
                await asyncio.sleep(self.scraping_config.retry_backoff_base ** attempt)
        
        return None
    
    def _parse_job(self, job_data: Dict) -> Optional[Job]:
        """Parse Lever job data."""
        try:
            external_id = job_data.get("id", "")
            title = job_data.get("text", "")
            
            if not external_id or not title:
                return None
            
            # Location
            location_raw = ""
            categories = job_data.get("categories", {})
            if categories.get("location"):
                location_raw = categories["location"]
            elif categories.get("team"):
                location_raw = categories["team"]
            
            location = Location.parse(location_raw)
            
            # Check for remote
            commitment = categories.get("commitment", "").lower()
            if "remote" in commitment:
                location.remote = True
            
            # Also check description
            description = job_data.get("description", "")
            if description and any(kw in description.lower() for kw in ["remote", "work from home", "distributed team"]):
                location.remote = True
            
            # Department/Team
            department = categories.get("team", "") or categories.get("department", "")
            
            # Job type
            job_type = self._map_job_type(categories.get("commitment", ""))
            
            # Experience level
            experience_level = self._extract_experience_level(title, description)
            
            # Salary (rarely in Lever)
            salary = Salary()
            
            # Dates
            posted_date = self._parse_date(job_data.get("createdAt"))
            updated_date = self._parse_date(job_data.get("updatedAt"))
            
            # URLs
            apply_url = job_data.get("applyUrl") or job_data.get("hostedUrl", "")
            source_url = apply_url
            
            # Tags
            tags = []
            if categories.get("team"):
                tags.append(categories["team"])
            if categories.get("department"):
                tags.append(categories["department"])
            
            job = self._create_job(
                external_id=external_id,
                title=title,
                source_url=source_url,
                apply_url=apply_url,
                location=location,
                department=department,
                job_type=job_type,
                experience_level=experience_level,
                salary=salary,
                description=description,
                description_html=job_data.get("descriptionHtml", ""),
                posted_date=posted_date,
                updated_date=updated_date,
                tags=tags,
                raw_data=job_data,
            )
            
            return job
            
        except Exception as e:
            logger.error(f"Error parsing Lever job: {e}")
            self.error_count += 1
            return None
    
    def _map_job_type(self, commitment: str) -> JobType:
        commitment = commitment.lower()
        if "full" in commitment:
            return JobType.FULL_TIME
        elif "part" in commitment:
            return JobType.PART_TIME
        elif "contract" in commitment or "freelance" in commitment:
            return JobType.CONTRACT
        elif "intern" in commitment:
            return JobType.INTERNSHIP
        elif "temporary" in commitment or "temp" in commitment:
            return JobType.TEMPORARY
        return JobType.UNKNOWN
    
    def _extract_experience_level(self, title: str, description: str) -> ExperienceLevel:
        title_lower = title.lower()
        desc_lower = description.lower()
        
        if any(kw in title_lower for kw in ["principal", "staff", "distinguished"]):
            return ExperienceLevel.PRINCIPAL
        elif any(kw in title_lower for kw in ["lead", "architect", "manager", "director", "head of", "vp", "vice president"]):
            return ExperienceLevel.LEAD
        elif "senior" in title_lower or "sr." in title_lower:
            return ExperienceLevel.SENIOR
        elif any(kw in title_lower for kw in ["junior", "jr.", "entry", "graduate", "intern"]):
            return ExperienceLevel.JUNIOR
        elif any(kw in title_lower for kw in ["associate", "analyst", "coordinator"]):
            return ExperienceLevel.ENTRY
        
        # Check description for years
        if "years of experience" in desc_lower:
            import re
            matches = re.findall(r"(\d+)\+?\s*years?", desc_lower)
            if matches:
                years = max(int(m) for m in matches)
                if years >= 10:
                    return ExperienceLevel.PRINCIPAL
                elif years >= 7:
                    return ExperienceLevel.LEAD
                elif years >= 5:
                    return ExperienceLevel.SENIOR
                elif years >= 2:
                    return ExperienceLevel.MID
                else:
                    return ExperienceLevel.JUNIOR
        
        return ExperienceLevel.MID
    
    def _parse_date(self, timestamp: Optional[int]) -> Optional[datetime]:
        if not timestamp:
            return None
        try:
            # Lever uses milliseconds
            return datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc)
        except:
            return None


# Register scraper
ScraperFactory.register(JobSource.LEVER, LeverScraper)