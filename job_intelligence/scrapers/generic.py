"""
Generic HTML scraper for unknown/custom career pages.
Uses browser automation with intelligent extraction.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import AsyncGenerator, Dict, List, Optional, Set, Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .base import BaseScraper, ScraperFactory
from ...config import ScrapingConfig, BrowserConfig, ProxyConfig, CaptchaConfig, RateLimitConfig, CAREER_PAGE_PATHS
from ...models import Job, Company, JobSource, Location, Salary, JobType, ExperienceLevel, RemotePolicy

logger = logging.getLogger(__name__)


class GenericScraper(BaseScraper):
    """Generic scraper that discovers and extracts jobs from any career page."""
    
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
        self.discovered_career_url: Optional[str] = None
        self.visited_urls: Set[str] = set()
        self.job_urls: Set[str] = set()
    
    @property
    def source(self) -> JobSource:
        return JobSource.CUSTOM
    
    @property
    def name(self) -> str:
        return "Generic"
    
    async def validate_company(self) -> bool:
        """Generic scraper handles any company as fallback."""
        return True
    
    async def discover_jobs(self) -> AsyncGenerator[Job, None]:
        """Discover jobs by crawling the career site."""
        # Find career page URL
        career_url = await self._find_career_page()
        if not career_url:
            logger.warning(f"No career page found for {self.company.name}")
            return
        
        self.discovered_career_url = career_url
        logger.info(f"Found career page for {self.company.name}: {career_url}")
        
        # Discover job listing pages
        job_urls = await self._discover_job_urls(career_url)
        logger.info(f"Discovered {len(job_urls)} job URLs for {self.company.name}")
        
        # Scrape each job
        semaphore = asyncio.Semaphore(self.scraping_config.max_concurrent_pages_per_company)
        
        async def scrape_with_semaphore(url: str) -> Optional[Job]:
            async with semaphore:
                return await self._scrape_job_page(url)
        
        tasks = [scrape_with_semaphore(url) for url in job_urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for result in results:
            if isinstance(result, Job):
                self.job_count += 1
                if self.job_count > self.scraping_config.max_jobs_per_company:
                    break
                yield result
            elif isinstance(result, Exception):
                logger.error(f"Job scraping failed: {result}")
                self.error_count += 1
    
    async def _find_career_page(self) -> Optional[str]:
        """Find the career page URL for a company."""
        # If already known, validate it
        if self.company.career_url:
            html = await self.fetch(self.company.career_url, use_browser=True)
            if html and self._looks_like_career_page(html):
                return self.company.career_url
        
        # Try known career page paths
        base_url = f"https://{self.company.domain}"
        if not base_url.startswith("http"):
            base_url = f"https://{base_url}"
        
        for path in CAREER_PAGE_PATHS:
            url = urljoin(base_url, path)
            html = await self.fetch(url, use_browser=True)
            if html and self._looks_like_career_page(html):
                return url
        
        # Try to find career link from homepage
        html = await self.fetch(base_url, use_browser=True)
        if html:
            career_link = self._find_career_link(html, base_url)
            if career_link:
                return career_link
        
        return None
    
    def _looks_like_career_page(self, html: str) -> bool:
        """Check if HTML looks like a career/jobs page."""
        html_lower = html.lower()
        career_indicators = [
            "career", "job", "position", "opening", "vacancy",
            "join us", "work with us", "hiring", "employment",
            "apply now", "job search", "open positions",
            "we're hiring", "we are hiring", "current openings",
        ]
        
        job_patterns = [
            r"class=\"job",
            r"id=\"job",
            r"data-automation-id=\"job",
            r"job-posting",
            r"job-listing",
            r"posting-title",
            r"job-card",
            r"search-result",
        ]
        
        score = 0
        for indicator in career_indicators:
            if indicator in html_lower:
                score += 1
        
        for pattern in job_patterns:
            if re.search(pattern, html_lower):
                score += 2
        
        return score >= 3
    
    def _find_career_link(self, html: str, base_url: str) -> Optional[str]:
        """Find career page link from homepage."""
        soup = BeautifulSoup(html, "html.parser")
        
        selectors = [
            "a[href*='/career']",
            "a[href*='/job']",
            "a[href*='/join']",
            "a[href*='/hiring']",
            "a[href*='/work-']",
            "footer a[href*='career']",
            "nav a[href*='career']",
            ".footer a[href*='career']",
            "a[href*='/careers']",
            "a[href*='/jobs']",
        ]
        
        for selector in selectors:
            for link in soup.select(selector):
                href = link.get("href")
                text = link.get_text(strip=True).lower()
                if href and any(kw in text for kw in ["career", "job", "join", "hiring", "work", "opportunit"]):
                    return urljoin(base_url, href)
        
        return None
    
    async def _discover_job_urls(self, career_url: str) -> List[str]:
        """Discover all job detail URLs from career site."""
        job_urls: Set[str] = set()
        visited: Set[str] = set()
        to_visit = [career_url]
        
        max_pages = self.scraping_config.max_pages_per_company
        max_depth = 3
        
        while to_visit and len(visited) < max_pages:
            url = to_visit.pop(0)
            if url in visited:
                continue
            visited.add(url)
            
            html = await self.fetch(url, use_browser=True)
            if not html:
                continue
            
            # Extract job links
            links = self._extract_job_links(html, url)
            for link in links:
                if self._is_job_detail_url(link):
                    job_urls.add(link)
                elif self._is_listing_page(link) and len(visited) < max_pages:
                    depth = link.count("/") - career_url.count("/")
                    if depth <= max_depth:
                        to_visit.append(link)
        
        return list(job_urls)[:self.scraping_config.max_jobs_per_company]
    
    def _extract_job_links(self, html: str, base_url: str) -> List[str]:
        """Extract job detail page URLs from a listing page."""
        soup = BeautifulSoup(html, "html.parser")
        links = []
        
        selectors = [
            "a[href*='/job/']",
            "a[href*='/jobs/']",
            "a[href*='/career/']",
            "a[href*='/position/']",
            "a[href*='/opening/']",
            "a[href*='/vacancy/']",
            "a[href*='/requisition/']",
            "[data-automation-id='jobTitle'] a",
            "[data-testid='job-title'] a",
            ".job-title a",
            ".posting-title a",
            ".position-title a",
            ".job-link a",
            ".job-card a",
            ".job-item a",
            ".search-result a",
            ".jobs-list a",
            ".careers-list a",
            "#jobs a",
            "#careers a",
        ]
        
        for selector in selectors:
            for a in soup.select(selector):
                href = a.get("href")
                if href:
                    links.append(urljoin(base_url, href))
        
        return list(set(links))
    
    def _is_job_detail_url(self, url: str) -> bool:
        """Check if URL looks like a job detail page."""
        url_lower = url.lower()
        
        exclude = [
            "/jobs$", "/jobs/$", "/careers$", "/careers/$",
            "/search", "/filter", "?page=", "&page=",
            "/page/", "sort=", "category=", "location=",
            "remote=", "department=", "team=",
        ]
        
        for pattern in exclude:
            if re.search(pattern, url_lower):
                return False
        
        include = [
            "/job/", "/jobs/", "/career/", "/position/",
            "/opening/", "/vacancy/", "/requisition/",
            "/job-", "/posting/", "/role/",
            "/job-detail", "/job-view", "/position-detail",
        ]
        
        for pattern in include:
            if pattern in url_lower:
                return True
        
        return False
    
    def _is_listing_page(self, url: str) -> bool:
        """Check if URL looks like a job listing/search page."""
        url_lower = url.lower()
        
        patterns = [
            "/jobs$", "/jobs/$", "/careers$", "/careers/$",
            "/search", "/filter", "?page=", "&page=",
            "/page/", "/jobs?", "/careers?",
        ]
        
        for pattern in patterns:
            if re.search(pattern, url_lower):
                return True
        
        return False
    
    async def _scrape_job_page(self, url: str) -> Optional[Job]:
        """Scrape a single job detail page."""
        html = await self.fetch(url, use_browser=True)
        if not html:
            return None
        
        return self._parse_job_page(html, url)
    
    def _parse_job_page(self, html: str, url: str) -> Optional[Job]:
        """Parse job detail page with multiple strategies."""
        soup = BeautifulSoup(html, "html.parser")
        
        # Strategy 1: JSON-LD
        job = self._try_json_ld(soup, url)
        if job:
            return job
        
        # Strategy 2: Microdata
        job = self._try_microdata(soup, url)
        if job:
            return job
        
        # Strategy 3: CSS selectors
        job = self._try_css_selectors(soup, url)
        if job:
            return job
        
        # Strategy 4: Heuristic
        return self._try_heuristic(soup, url)
    
    def _try_json_ld(self, soup: BeautifulSoup, url: str) -> Optional[Job]:
        """Extract from JSON-LD structured data."""
        scripts = soup.find_all("script", type="application/ld+json")
        
        for script in scripts:
            try:
                data = json.loads(script.string)
                if isinstance(data, list):
                    data = data[0]
                
                if data.get("@type") == "JobPosting":
                    return self._parse_json_ld_job(data, url)
            except:
                continue
        
        return None
    
    def _parse_json_ld_job(self, data: Dict, url: str) -> Job:
        """Parse JobPosting JSON-LD."""
        location_raw = ""
        if "jobLocation" in data:
            loc = data["jobLocation"]
            if isinstance(loc, dict):
                address = loc.get("address", {})
                parts = [
                    address.get("addressLocality", ""),
                    address.get("addressRegion", ""),
                    address.get("addressCountry", ""),
                ]
                location_raw = ", ".join(filter(None, parts))
        
        salary = Salary()
        if "baseSalary" in data:
            sal = data["baseSalary"]
            if isinstance(sal, dict) and "value" in sal:
                val = sal["value"]
                if isinstance(val, dict):
                    salary.min_amount = val.get("minValue")
                    salary.max_amount = val.get("maxValue")
                    salary.currency = val.get("currency", "USD")
                elif isinstance(val, (int, float)):
                    salary.min_amount = val
                    salary.max_amount = val
        
        return self._create_job(
            external_id=data.get("identifier", {}).get("value", url.split("/")[-1]),
            title=data.get("title", ""),
            source_url=url,
            apply_url=data.get("url", url),
            location=Location.parse(location_raw),
            description=data.get("description", ""),
            description_html=data.get("description", ""),
            job_type=self._map_job_type(data.get("employmentType", "")),
            experience_level=self._extract_experience_level(data.get("title", ""), data.get("description", "")),
            salary=salary,
            posted_date=self._parse_date(data.get("datePosted")),
            expires_date=self._parse_date(data.get("validThrough")),
            raw_data=data,
        )
    
    def _try_microdata(self, soup: BeautifulSoup, url: str) -> Optional[Job]:
        """Extract from microdata."""
        job_elem = soup.find(itemtype="http://schema.org/JobPosting")
        if not job_elem:
            return None
        
        def get_prop(elem, prop):
            el = elem.find(itemprop=prop)
            return el.get_text(strip=True) if el else ""
        
        title = get_prop(job_elem, "title")
        if not title:
            return None
        
        location_raw = get_prop(job_elem, "jobLocation")
        description = get_prop(job_elem, "description")
        
        return self._create_job(
            external_id=get_prop(job_elem, "identifier") or url.split("/")[-1],
            title=title,
            source_url=url,
            apply_url=get_prop(job_elem, "url") or url,
            location=Location.parse(location_raw),
            description=description,
            description_html=description,
            job_type=self._map_job_type(get_prop(job_elem, "employmentType")),
            experience_level=self._extract_experience_level(title, description),
            raw_data={"microdata": True},
        )
    
    def _try_css_selectors(self, soup: BeautifulSoup, url: str) -> Optional[Job]:
        """Try common CSS selector patterns."""
        title_selectors = [
            "h1.job-title", "h1.posting-title", "h1.position-title",
            "[data-automation-id='jobTitle']", "[data-testid='job-title']",
            ".job-header h1", ".posting-header h1", ".job-detail h1",
            "header h1", "main h1", ".content h1",
        ]
        
        title = ""
        for sel in title_selectors:
            elem = soup.select_one(sel)
            if elem:
                title = elem.get_text(strip=True)
                if title:
                    break
        
        if not title:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
        
        if not title or len(title) > 200:
            return None
        
        location_selectors = [
            "[data-automation-id='locations']", "[data-testid='job-location']",
            ".job-location", ".location", ".posting-location",
            ".job-meta .location", ".job-details .location",
            "[itemprop='jobLocation']", ".location-text",
        ]
        
        location_raw = ""
        for sel in location_selectors:
            elem = soup.select_one(sel)
            if elem:
                location_raw = elem.get_text(strip=True)
                if location_raw:
                    break
        
        desc_selectors = [
            "[data-automation-id='jobPostingDescription']", "[data-testid='job-description']",
            ".job-description", ".posting-description", ".job-posting-description",
            ".job-content", ".job-details", ".description",
            "[itemprop='description']", "#job-description",
        ]
        
        description = ""
        description_html = ""
        for sel in desc_selectors:
            elem = soup.select_one(sel)
            if elem:
                description = elem.get_text(strip=True)
                description_html = str(elem)
                if description:
                    break
        
        req_selectors = [
            ".requirements", ".qualifications", ".job-requirements",
            "[data-automation-id='requirements']", ".requirements-section",
        ]
        
        requirements = ""
        for sel in req_selectors:
            elem = soup.select_one(sel)
            if elem:
                requirements = elem.get_text(strip=True)
                break
        
        ben_selectors = [
            ".benefits", ".perks", ".job-benefits", ".benefits-section",
        ]
        
        benefits = ""
        for sel in ben_selectors:
            elem = soup.select_one(sel)
            if elem:
                benefits = elem.get_text(strip=True)
                break
        
        return self._create_job(
            external_id=url.split("/")[-1].split("?")[0],
            title=title,
            source_url=url,
            apply_url=url,
            location=Location.parse(location_raw),
            description=description,
            description_html=description_html,
            requirements=requirements,
            benefits=benefits,
            job_type=self._extract_job_type_from_page(soup),
            experience_level=self._extract_experience_level(title, description),
            raw_data={"method": "css_selectors"},
        )
    
    def _try_heuristic(self, soup: BeautifulSoup, url: str) -> Optional[Job]:
        """Heuristic extraction as last resort."""
        main = soup.find("main") or soup.find("article") or soup.find("div", class_=re.compile(r"content|main|job"))
        
        if not main:
            main = soup
        
        text = main.get_text(separator="\n", strip=True)
        
        heading = main.find(["h1", "h2"])
        title = heading.get_text(strip=True) if heading else ""
        
        if not title or len(title) > 200:
            return None
        
        return self._create_job(
            external_id=url.split("/")[-1].split("?")[0],
            title=title,
            source_url=url,
            apply_url=url,
            location=Location.parse(""),
            description=text[:5000],
            description_html=str(main)[:5000],
            raw_data={"method": "heuristic"},
        )
    
    def _extract_job_type_from_page(self, soup: BeautifulSoup) -> JobType:
        text = soup.get_text().lower()
        
        if any(kw in text for kw in ["full-time", "full time", "fulltime"]):
            return JobType.FULL_TIME
        elif any(kw in text for kw in ["part-time", "part time", "parttime"]):
            return JobType.PART_TIME
        elif any(kw in text for kw in ["contract", "contractor", "freelance"]):
            return JobType.CONTRACT
        elif "intern" in text:
            return JobType.INTERNSHIP
        elif any(kw in text for kw in ["temporary", "temp ", "seasonal"]):
            return JobType.TEMPORARY
        
        return JobType.UNKNOWN
    
    def _map_job_type(self, type_str: str) -> JobType:
        type_str = type_str.lower()
        if "full" in type_str:
            return JobType.FULL_TIME
        elif "part" in type_str:
            return JobType.PART_TIME
        elif "contract" in type_str:
            return JobType.CONTRACT
        elif "intern" in type_str:
            return JobType.INTERNSHIP
        elif "temporary" in type_str:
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
    
    def _parse_date(self, date_str: Optional[str]) -> Optional[datetime]:
        if not date_str:
            return None
        
        formats = [
            "%Y-%m-%d",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%B %d, %Y",
            "%b %d, %Y",
            "%d %B %Y",
            "%d %b %Y",
        ]
        
        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
            except:
                continue
        
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except:
            pass
        
        return None


# Register scraper
ScraperFactory.register(JobSource.CUSTOM, GenericScraper)
ScraperFactory.register(JobSource.UNKNOWN, GenericScraper)