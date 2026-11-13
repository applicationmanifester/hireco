"""
Workday scraper (GraphQL-based).
"""
from typing import List, Optional, Dict, Any, AsyncGenerator
from urllib.parse import urlparse, urljoin
import re
import json

from ..base import BaseScraper, ScraperContext
from ...models import Job, Company, JobSource, Location, Salary
from ...config import ATS_PATTERNS


class WorkdayScraper(BaseScraper):
    """Scraper for Workday career sites."""
    
    @property
    def source(self) -> JobSource:
        return JobSource.WORKDAY
    
    @property
    def name(self) -> str:
        return "Workday"
    
    async def validate_company(self, company: Company) -> bool:
        """Check if company uses Workday."""
        if company.ats_platform == JobSource.WORKDAY:
            return True
        
        if company.career_url:
            return await self._detect_from_url(company.career_url)
        
        return False
    
    async def _detect_from_url(self, url: str) -> bool:
        """Detect Workday from URL patterns."""
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        if any(d in domain for d in ATS_PATTERNS["workday"]["domains"]):
            return True
        
        # Check for Workday patterns in URL
        workday_patterns = [
            r"myworkdayjobs\.com",
            r"wd\d+\.myworkdayjobs\.com",
            r"/jobs/.*workday",
        ]
        
        for pattern in workday_patterns:
            if re.search(pattern, url, re.IGNORECASE):
                return True
        
        return False
    
    def _extract_site_info(self, company: Company) -> Optional[Dict[str, str]]:
        """Extract Workday site information from career URL."""
        if not company.career_url:
            return None
        
        # Pattern: https://{company}.wd1.myworkdayjobs.com/en-US/{site_name}
        patterns = [
            r"([^.]+)\.wd\d*\.myworkdayjobs\.com/([^/]+)",
            r"myworkdayjobs\.com/([^/]+)/([^/]+)",
        ]
        
        for pattern in patterns:
            match = re.search(pattern, company.career_url)
            if match:
                return {
                    "tenant": match.group(1),
                    "site": match.group(2),
                    "locale": "en-US",  # Default
                }
        
        # Try to extract from config
        if company.ats_config.get("tenant") and company.ats_config.get("site"):
            return {
                "tenant": company.ats_config["tenant"],
                "site": company.ats_config["site"],
                "locale": company.ats_config.get("locale", "en-US"),
            }
        
        return None
    
    def _build_graphql_url(self, company: Company) -> Optional[str]:
        """Build Workday GraphQL endpoint URL."""
        site_info = self._extract_site_info(company)
        if not site_info:
            return None
        
        tenant = site_info["tenant"]
        site = site_info["site"]
        locale = site_info["locale"]
        
        return f"https://{tenant}.wd1.myworkdayjobs.com/wday/cxs/{tenant}/{site}/{locale}"
    
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover jobs via Workday GraphQL API."""
        graphql_url = self._build_graphql_url(context.company)
        if not graphql_url:
            # Try HTML fallback
            async for job in self._discover_via_html(context):
                yield job
            return
        
        # Initial query to get total count and first page
        query = self._build_job_query(0, 20)
        
        try:
            data = await self._post_graphql(context, graphql_url, query)
            if not data:
                return
            
            job_postings = data.get("jobPostings", [])
            total_count = data.get("total", len(job_postings))
            
            # Process first page
            for posting in job_postings:
                job = self._parse_job(posting, context.company, graphql_url)
                if job:
                    yield job
            
            # Paginate if more results
            limit = 20
            for offset in range(limit, total_count, limit):
                await self._rate_limit()
                query = self._build_job_query(offset, limit)
                data = await self._post_graphql(context, graphql_url, query)
                if not data:
                    break
                
                for posting in data.get("jobPostings", []):
                    job = self._parse_job(posting, context.company, graphql_url)
                    if job:
                        yield job
                        
        except Exception as e:
            print(f"Workday GraphQL error: {e}")
            # Fallback to HTML
            async for job in self._discover_via_html(context):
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
    
    async def _post_graphql(self, context: ScraperContext, url: str, query: Dict) -> Optional[Dict]:
        """POST GraphQL query."""
        async with context.semaphore:
            await self._rate_limit()
            
            headers = {
                **DEFAULT_HEADERS,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": self.config.user_agent,
            }
            
            for attempt in range(self.config.max_retries):
                try:
                    async with self.session.post(url, json=query, headers=headers, timeout=self.config.request_timeout) as resp:
                        if resp.status == 200:
                            return await resp.json()
                        elif resp.status == 429:
                            wait_time = self.config.retry_backoff ** (attempt + 1)
                            await asyncio.sleep(wait_time)
                            continue
                        else:
                            text = await resp.text()
                            print(f"Workday GraphQL HTTP {resp.status}: {text[:200]}")
                except Exception as e:
                    print(f"Workday GraphQL error (attempt {attempt + 1}): {e}")
                
                if attempt < self.config.max_retries - 1:
                    await asyncio.sleep(self.config.retry_backoff ** attempt)
            
            return None
    
    def _parse_job(self, posting: Dict, company: Company, graphql_url: str) -> Optional[Job]:
        """Parse a single job from Workday GraphQL response."""
        try:
            external_id = posting.get("id", "") or posting.get("jobReqId", "")
            title = posting.get("title", "")
            
            if not external_id or not title:
                return None
            
            # Location
            locations_text = posting.get("locationsText", "")
            location = Location.parse(locations_text)
            
            # Job type from workerType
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
                # Extract base URL from graphql_url
                base_url = graphql_url.replace("/wday/cxs/", "/").split("/wday/")[0]
                apply_url = urljoin(base_url, external_path)
            else:
                apply_url = ""
            
            # Experience level
            experience_level = self._extract_experience_level(title, description)
            
            # Department from jobProfile
            job_profile = posting.get("jobProfile", {})
            department = job_profile.get("name", "") if job_profile else ""
            
            # Bullet fields often contain requirements
            bullets = posting.get("bulletFields", [])
            requirements = "\n".join(bullets) if bullets else ""
            
            job = self._create_job(
                company,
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
            print(f"Error parsing Workday job: {e}")
            return None
    
    def _map_worker_type(self, worker_type: str) -> str:
        """Map Workday worker type to our job type."""
        if "full" in worker_type:
            return "full_time"
        elif "part" in worker_type:
            return "part_time"
        elif "contract" in worker_type or "contingent" in worker_type:
            return "contract"
        elif "intern" in worker_type:
            return "internship"
        elif "temporary" in worker_type or "temp" in worker_type:
            return "temporary"
        return "unknown"
    
    def _extract_experience_level(self, title: str, description: str) -> str:
        """Extract experience level."""
        title_lower = title.lower()
        desc_lower = description.lower()
        
        if any(kw in title_lower for kw in ["principal", "staff", "distinguished", "fellow"]):
            return "principal"
        elif any(kw in title_lower for kw in ["lead", "architect", "manager", "director", "head of", "vp", "vice president", "chief"]):
            return "lead"
        elif "senior" in title_lower or "sr." in title_lower:
            return "senior"
        elif any(kw in title_lower for kw in ["junior", "jr.", "entry", "graduate", "intern", "apprentice"]):
            return "junior"
        elif any(kw in title_lower for kw in ["associate", "analyst", "coordinator", "specialist"]):
            return "entry"
        
        # Check description
        if "years of experience" in desc_lower:
            import re
            matches = re.findall(r"(\d+)\+?\s*years?", desc_lower)
            if matches:
                years = max(int(m) for m in matches)
                if years >= 10:
                    return "principal"
                elif years >= 7:
                    return "lead"
                elif years >= 5:
                    return "senior"
                elif years >= 2:
                    return "mid"
                else:
                    return "junior"
        
        return "mid"
    
    def _parse_date(self, date_str: str) -> Optional[str]:
        """Parse Workday date format."""
        if not date_str:
            return None
        try:
            from datetime import datetime
            # Workday uses format like "2024-01-15T00:00:00.000Z"
            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).isoformat()
        except:
            return None
    
    async def _discover_via_html(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Fallback HTML scraping for Workday."""
        if not context.company.career_url:
            return
        
        html = await self._fetch(context, context.company.career_url)
        if not html:
            return
        
        # Workday loads jobs via JS, so HTML scraping is limited
        # This would need browser automation for full support
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Try to find job links
        job_links = soup.select("a[href*='/job/'], a[href*='/jobs/'], [data-automation-id='jobTitle'] a")
        
        for link in job_links[:20]:  # Limit for fallback
            href = link.get("href")
            if href:
                job_url = urljoin(context.company.career_url, href)
                job_html = await self._fetch(context, job_url)
                if job_html:
                    job = self._parse_job_html(job_html, job_url, context.company)
                    if job:
                        yield job
    
    def _parse_job_html(self, html: str, url: str, company: Company) -> Optional[Job]:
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
            company,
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


# Import DEFAULT_HEADERS
from ...config import DEFAULT_HEADERS
import asyncio
from bs4 import BeautifulSoup
from typing import List