"""
Greenhouse.io API scraper with full feature support.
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


class GreenhouseScraper(BaseScraper):
    """Greenhouse.io job board scraper using official API."""
    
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
        self.board_token: Optional[str] = None
        self.api_base = "https://boards-api.greenhouse.io/v1/boards"
    
    @property
    def source(self) -> JobSource:
        return JobSource.GREENHOUSE
    
    @property
    def name(self) -> str:
        return "Greenhouse"
    
    async def validate_company(self) -> bool:
        """Validate company uses Greenhouse."""
        if self.company.ats_platform == JobSource.GREENHOUSE:
            return True
        
        # Try to detect from career URL
        if self.company.career_url:
            return await self._detect_from_url(self.company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Greenhouse from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        greenhouse_domains = [
            "boards.greenhouse.io",
            "grnh.se",
            "greenhouse.io",
        ]
        
        for d in greenhouse_domains:
            if d in domain:
                return True
        
        # Check path patterns
        path = parsed.path.lower()
        if "/jobs" in path and any(d in domain for d in ["greenhouse", "grnh"]):
            return True
        
        return False
    
    def _extract_board_token(self) -> Optional[str]:
        """Extract board token from company config or career URL."""
        # From config
        if self.company.ats_config.get("board_token"):
            return self.company.ats_config["board_token"]
        
        # From career URL
        if self.company.career_url:
            patterns = [
                r"boards\.greenhouse\.io/([^/?#]+)",
                r"([^.]+)\.grnh\.se",
                r"greenhouse\.io/embed/job_board\?for=([^&]+)",
            ]
            
            for pattern in patterns:
                match = re.search(pattern, self.company.career_url)
                if match:
                    return match.group(1)
        
        # Try company name as token
        return self.company.name.lower().replace(" ", "").replace(".", "").replace(",", "")
    
    async def discover_jobs(self) -> AsyncGenerator[Job, None]:
        """Discover jobs via Greenhouse API."""
        self.board_token = self._extract_board_token()
        if not self.board_token:
            logger.warning(f"No board token for {self.company.name}")
            return
        
        api_url = f"{self.api_base}/{self.board_token}/jobs"
        logger.info(f"Fetching jobs from Greenhouse: {api_url}")
        
        # Fetch all jobs (Greenhouse returns all in one call)
        data = await self._fetch_json(api_url)
        if not data:
            return
        
        jobs_data = data.get("jobs", [])
        logger.info(f"Found {len(jobs_data)} jobs from Greenhouse for {self.company.name}")
        
        for job_data in jobs_data:
            job = self._parse_job(job_data)
            if job:
                self.job_count += 1
                if self.job_count > self.scraping_config.max_jobs_per_company:
                    break
                yield job
    
    async def _fetch_json(self, url: str) -> Optional[Dict]:
        """Fetch and parse JSON with retries."""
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
        """Parse Greenhouse job data."""
        try:
            external_id = str(job_data.get("id", ""))
            title = job_data.get("title", "")
            
            if not external_id or not title:
                return None
            
            # Location
            location_data = job_data.get("location", {})
            location_raw = location_data.get("name", "") if location_data else ""
            location = Location.parse(location_raw)
            
            # Check for remote
            if job_data.get("metadata"):
                for meta in job_data["metadata"]:
                    if meta.get("name", "").lower() == "remote" and meta.get("value"):
                        location.remote = True
                        location.remote_policy = "remote"
                        if location_raw:
                            location.raw = f"{location_raw} (Remote)"
                        else:
                            location.raw = "Remote"
            
            # Department
            departments = job_data.get("departments", [])
            department = departments[0].get("name", "") if departments else ""
            
            # Job type
            job_type_str = job_data.get("employment_type", "").lower()
            job_type = self._map_job_type(job_type_str)
            
            # Experience level
            experience_level = self._extract_experience_level(title, job_data)
            
            # Salary
            salary = self._extract_salary(job_data)
            
            # Dates
            posted_date = self._parse_date(job_data.get("updated_at"))
            updated_date = self._parse_date(job_data.get("updated_at"))
            
            # URLs
            apply_url = job_data.get("absolute_url", "")
            source_url = apply_url
            
            # Tags
            tags = [d.get("name", "") for d in departments if d.get("name")]
            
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
                description=job_data.get("content", ""),
                description_html=job_data.get("content", ""),
                posted_date=posted_date,
                updated_date=updated_date,
                tags=tags,
                raw_data=job_data,
            )
            
            return job
            
        except Exception as e:
            logger.error(f"Error parsing Greenhouse job: {e}")
            self.error_count += 1
            return None
    
    def _map_job_type(self, type_str: str) -> JobType:
        type_str = type_str.lower()
        if "full" in type_str:
            return JobType.FULL_TIME
        elif "part" in type_str:
            return JobType.PART_TIME
        elif "contract" in type_str or "freelance" in type_str:
            return JobType.CONTRACT
        elif "intern" in type_str:
            return JobType.INTERNSHIP
        elif "temporary" in type_str or "temp" in type_str:
            return JobType.TEMPORARY
        return JobType.UNKNOWN
    
    def _extract_experience_level(self, title: str, job_data: Dict) -> ExperienceLevel:
        title_lower = title.lower()
        
        # Check metadata
        for meta in job_data.get("metadata", []):
            if meta.get("name", "").lower() in ["level", "experience", "seniority"]:
                value = meta.get("value", "").lower()
                if value:
                    return self._normalize_level(value)
        
        # Check title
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
        
        return ExperienceLevel.MID
    
    def _normalize_level(self, level: str) -> ExperienceLevel:
        level = level.lower()
        if "principal" in level or "staff" in level:
            return ExperienceLevel.PRINCIPAL
        elif "lead" in level or "architect" in level:
            return ExperienceLevel.LEAD
        elif "senior" in level:
            return ExperienceLevel.SENIOR
        elif "mid" in level or "intermediate" in level:
            return ExperienceLevel.MID
        elif "junior" in level or "entry" in level:
            return ExperienceLevel.JUNIOR
        elif "exec" in level or "director" in level or "vp" in level:
            return ExperienceLevel.EXECUTIVE
        return ExperienceLevel.UNKNOWN
    
    def _extract_salary(self, job_data: Dict) -> Salary:
        salary = Salary()
        
        for meta in job_data.get("metadata", []):
            name = meta.get("name", "").lower()
            value = meta.get("value", "")
            
            if any(kw in name for kw in ["salary", "compensation", "pay"]):
                salary.raw = value
                # Parse range
                import re
                matches = re.findall(r"[\$€£]?\s*(\d+(?:,\d{3})*(?:\.\d+)?)", value)
                if len(matches) >= 2:
                    salary.min_amount = float(matches[0].replace(",", ""))
                    salary.max_amount = float(matches[1].replace(",", ""))
                    salary.currency = "USD"
                elif len(matches) == 1:
                    salary.min_amount = float(matches[0].replace(",", ""))
                    salary.max_amount = float(matches[0].replace(",", ""))
        
        return salary
    
    def _parse_date(self, date_str: Optional[str]) -> Optional[datetime]:
        if not date_str:
            return None
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except:
            return None


# Register scraper
ScraperFactory.register(JobSource.GREENHOUSE, GreenhouseScraper)