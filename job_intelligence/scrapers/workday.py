"""
Workday GraphQL scraper with full feature support.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import AsyncGenerator, Dict, List, Optional, Any
from urllib.parse import urljoin, urlparse

from .base import BaseScraper, ScraperFactory
from ...config import ScrapingConfig, BrowserConfig, ProxyConfig, CaptchaConfig, RateLimitConfig
from ...models import Job, Company, JobSource, Location, Salary, JobType, ExperienceLevel, RemotePolicy

logger = logging.getLogger(__name__)


class WorkdayScraper(BaseScraper):
    """Workday career site scraper using GraphQL API."""
    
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
        self.site_info: Optional[Dict[str, str]] = None
        self.graphql_url: Optional[str] = None
    
    @property
    def source(self) -> JobSource:
        return JobSource.WORKDAY
    
    @property
    def name(self) -> str:
        return "Workday"
    
    async def validate_company(self) -> bool:
        """Validate company uses Workday."""
        if self.company.ats_platform == JobSource.WORKDAY:
            return True
        
        if self.company.career_url:
            return await self._detect_from_url(self.company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Workday from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        workday_domains = [
            "myworkdayjobs.com",
            "wd1.myworkdayjobs.com",
            "wd3.myworkdayjobs.com",
            "wd5.myworkdayjobs.com",
        ]
        
        for d in workday_domains:
            if d in domain:
                return True
        
        # Check path
        if "workday" in url.lower() and "jobs" in url.lower():
            return True
        
        return False
    
    def _extract_site_info(self) -> Optional[Dict[str, str]]:
        """Extract Workday site information from career URL."""
        if not self.company.career_url:
            return None
        
        # Pattern: https://{tenant}.wd1.myworkdayjobs.com/{locale}/{site}
        patterns = [
            r"([^.]+)\.wd\d*\.myworkdayjobs\.com/([^/]+)/([^/?#]+)",
            r"myworkdayjobs\.com/([^/]+)/([^/]+)/([^/?#]+)",
        ]
        
        for pattern in patterns:
            match = re.search(pattern, self.company.career_url)
            if match:
                groups = match.groups()
                if len(groups) >= 3:
                    return {
                        "tenant": groups[0],
                        "locale": groups[1],
                        "site": groups[2],
                    }
                elif len(groups) == 2:
                    return {
                        "tenant": groups[0],
                        "locale": "en-US",
                        "site": groups[1],
                    }
        
        # Try config
        if self.company.ats_config.get("tenant") and self.company.ats_config.get("site"):
            return {
                "tenant": self.company.ats_config["tenant"],
                "site": self.company.ats_config["site"],
                "locale": self.company.ats_config.get("locale", "en-US"),
            }
        
        return None
    
    def _build_graphql_url(self) -> Optional[str]:
        """Build GraphQL endpoint URL."""
        if not self.site_info:
            return None
        
        tenant = self.site_info["tenant"]
        site = self.site_info["site"]
        locale = self.site_info.get("locale", "en-US")
        
        return f"https://{tenant}.wd1.myworkdayjobs.com/wday/cxs/{tenant}/{site}/{locale}"
    
    async def discover_jobs(self) -> AsyncGenerator[Job, None]:
        """Discover jobs via Workday GraphQL API."""
        self.site_info = self._extract_site_info()
        if not self.site_info:
            # Try HTML fallback
            async for job in self._discover_via_html():
                yield job
            return
        
        self.graphql_url = self._build_graphql_url()
        if not self.graphql_url:
            async for job in self._discover_via_html():
                yield job
            return
        
        logger.info(f"Fetching jobs from Workday GraphQL: {self.graphql_url}")
        
        # Initial query
        query = self._build_job_query(0, 20)
        
        try:
            data = await self._post_graphql(query)
            if not data:
                async for job in self._discover_via_html():
                    yield job
                return
            
            job_postings = data.get("jobPostings", [])
            total_count = data.get("total", len(job_postings))
            
            logger.info(f"Found {total_count} total jobs from Workday for {self.company.name}")
            
            # Process first page
            for posting in job_postings:
                job = self._parse_job(posting)
                if job:
                    self.job_count += 1
                    if self.job_count > self.scraping_config.max_jobs_per_company:
                        return
                    yield job
            
            # Paginate
            limit = 20
            for offset in range(limit, total_count, limit):
                if self.job_count >= self.scraping_config.max_jobs_per_company:
                    break
                
                await self.rate_limiter.acquire(self.company.domain)
                
                query = self._build_job_query(offset, limit)
                data = await self._post_graphql(query)
                if not data:
                    break
                
                for posting in data.get("jobPostings", []):
                    job = self._parse_job(posting)
                    if job:
                        self.job_count += 1
                        if self.job_count > self.scraping_config.max_jobs_per_company:
                            return
                        yield job
                        
        except Exception as e:
            logger.error(f"Workday GraphQL error: {e}")
            async for job in self._discover_via_html():
                yield job
    
    def _build_job_query(self, offset: int, limit: int) -> Dict:
        """Build GraphQL query for job search."""
        return {
            "operationName": "searchJobs",
            "variables": {
                "limit": limit,
                "offset": offset,
                "searchText": "",
                "appliedFacets": {},
            },
            "query": """
                query searchJobs($limit: Int, $offset: Int, $searchText: String, $appliedFacets: [FacetFilter]) {
                    jobPostings(limit: $limit, offset: $offset, searchText: $searchText, appliedFacets: $appliedFacets) {
                        jobPostings {
                            id
                            title
                            externalPath
                            locationsText
                            postedOn
                            bulletFields
                            jobDescription
                            jobReqId
                            workerType
                            jobProfile {
                                name
                            }
                        }
                        total
                    }
                }
            """
        }
    
    async def _post_graphql(self, query: Dict) -> Optional[Dict]:
        """POST GraphQL query."""
        if not self.graphql_url:
            return None
        
        for attempt in range(self.scraping_config.max_retries):
            try:
                headers = {
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": self.fingerprint.get("user_agent", ""),
                    "Referer": self.company.career_url,
                }
                
                content = await self.fetch(
                    self.graphql_url,
                    method="POST",
                    headers=headers,
                    data=json.dumps(query),
                    use_curl=True,
                )
                
                if content:
                    return json.loads(content)
                    
            except Exception as e:
                logger.warning(f"GraphQL attempt {attempt + 1} failed: {e}")
                
                if attempt < self.scraping_config.max_retries - 1:
                    await asyncio.sleep(self.scraping_config.retry_backoff_base ** attempt)
        
        return None
    
    def _parse_job(self, posting: Dict) -> Optional[Job]:
        """Parse Workday job posting."""
        try:
            external_id = posting.get("id", "") or posting.get("jobReqId", "")
            title = posting.get("title", "")
            
            if not external_id or not title:
                return None
            
            # Location
            locations_text = posting.get("locationsText", "")
            location = Location.parse(locations_text)
            
            # Job type
            worker_type = posting.get("workerType", "").lower()
            job_type = self._map_worker_type(worker_type)
            
            # Description
            description = posting.get("jobDescription", "")
            
            # Posted date
            posted_on = posting.get("postedOn", "")
            posted_date = self._parse_date(posted_on)
            
            # Apply URL
            external_path = posting.get("externalPath", "")
            if external_path:
                base_url = self.graphql_url.replace("/wday/cxs/", "/").split("/wday/")[0]
                apply_url = urljoin(base_url, external_path)
            else:
                apply_url = ""
            
            # Experience level
            experience_level = self._extract_experience_level(title, description)
            
            # Department
            job_profile = posting.get("jobProfile", {})
            department = job_profile.get("name", "") if job_profile else ""
            
            # Requirements from bullets
            bullets = posting.get("bulletFields", [])
            requirements = "\n".join(bullets) if bullets else ""
            
            job = self._create_job(
                external_id=external_id,
                title=title,
                source_url=apply_url,
                apply_url=apply_url,
                location=location,
                department=department,
                job_type=job_type,
                experience_level=experience_level,
                description=description,
                description_html=description,
                requirements=requirements,
                posted_date=posted_date,
                updated_date=posted_date,
                tags=bullets,
                raw_data=posting,
            )
            
            return job
            
        except Exception as e:
            logger.error(f"Error parsing Workday job: {e}")
            self.error_count += 1
            return None
    
    def _map_worker_type(self, worker_type: str) -> JobType:
        if "full" in worker_type:
            return JobType.FULL_TIME
        elif "part" in worker_type:
            return JobType.PART_TIME
        elif "contract" in worker_type or "contingent" in worker_type:
            return JobType.CONTRACT
        elif "intern" in worker_type:
            return JobType.INTERNSHIP
        elif "temporary" in worker_type or "temp" in worker_type:
            return JobType.TEMPORARY
        return JobType.UNKNOWN
    
    def _extract_experience_level(self, title: str, description: str) -> ExperienceLevel:
        title_lower = title.lower()
        desc_lower = description.lower()
        
        if any(kw in title_lower for kw in ["principal", "staff", "distinguished", "fellow"]):
            return ExperienceLevel.PRINCIPAL
        elif any(kw in title_lower for kw in ["lead", "architect", "manager", "director", "head of", "vp", "vice president", "chief"]):
            return ExperienceLevel.LEAD
        elif "senior" in title_lower or "sr." in title_lower:
            return ExperienceLevel.SENIOR
        elif any(kw in title_lower for kw in ["junior", "jr.", "entry", "graduate", "intern", "apprentice"]):
            return ExperienceLevel.JUNIOR
        elif any(kw in title_lower for kw in ["associate", "analyst", "coordinator", "specialist"]):
            return ExperienceLevel.ENTRY
        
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
    
    def _parse_date(self, date_str: str) -> Optional[datetime]:
        if not date_str:
            return None
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except:
            return None
    
    async def _discover_via_html(self) -> AsyncGenerator[Job, None]:
        """Fallback HTML scraping for Workday."""
        if not self.company.career_url:
            return
        
        html = await self.fetch(self.company.career_url, use_browser=True)
        if not html:
            return
        
        # Workday loads jobs via JS, so this is limited
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Try to find job links
        job_links = soup.select(
            "a[href*='/job/'], a[href*='/jobs/'], [data-automation-id='jobTitle'] a"
        )
        
        for link in job_links[:50]:  # Limit for fallback
            href = link.get("href")
            if href:
                job_url = urljoin(self.company.career_url, href)
                job_html = await self.fetch(job_url, use_browser=True)
                if job_html:
                    job = self._parse_job_html(job_html, job_url)
                    if job:
                        self.job_count += 1
                        if self.job_count > self.scraping_config.max_jobs_per_company:
                            return
                        yield job
    
    def _parse_job_html(self, html: str, url: str) -> Optional[Job]:
        """Parse job from HTML page."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        title = self._extract_text(soup, [
            "[data-automation-id='jobTitle']",
            "h1",
            ".job-title",
        ])
        
        if not title:
            return None
        
        location_raw = self._extract_text(soup, [
            "[data-automation-id='locations']",
            ".locations",
            ".job-location",
        ])
        
        description = self._extract_html(soup, [
            "[data-automation-id='jobPostingDescription']",
            ".job-description",
            ".job-posting-description",
        ])
        
        return self._create_job(
            external_id=url.split("/")[-1],
            title=title,
            source_url=url,
            apply_url=url,
            location=Location.parse(location_raw),
            description=description or "",
            description_html=description or "",
            raw_data={"html": html[:5000]},
        )
    
    def _extract_text(self, soup: "BeautifulSoup", selectors: List[str]) -> str:
        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                text = elem.get_text(strip=True)
                if text:
                    return text
        return ""
    
    def _extract_html(self, soup: "BeautifulSoup", selectors: List[str]) -> str:
        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                return str(elem)
        return ""


# Register scraper
ScraperFactory.register(JobSource.WORKDAY, WorkdayScraper)