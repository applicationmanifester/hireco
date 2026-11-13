"""
Generic scraper for unknown/custom career pages.
"""
from typing import List, Optional, Dict, Any, AsyncGenerator, Set
from urllib.parse import urlparse, urljoin
import re
import asyncio

from ..base import HTMLScraper, ScraperContext
from ...models import Job, Company, JobSource, Location, Salary
from ...config import CAREER_PAGE_PATHS, DEFAULT_HEADERS


class GenericScraper(HTMLScraper):
    """Generic scraper that attempts to discover jobs from any career page."""
    
    @property
    def source(self) -> JobSource:
        return JobSource.CUSTOM
    
    @property
    def name(self) -> str:
        return "Generic"
    
    async def validate_company(self, company: Company) -> bool:
        """Generic scraper handles any company as fallback."""
        return True
    
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover jobs by crawling the career site."""
        company = context.company
        
        # Find career page URL
        career_url = await self._find_career_page(context, company)
        if not career_url:
            return
        
        # Update company with discovered career URL
        if career_url != company.career_url:
            company.career_url = career_url
        
        # Discover job listing pages
        job_urls = await self._discover_job_urls(context, career_url)
        
        # Scrape each job
        for job_url in job_urls:
            job = await self._scrape_job_page(context, job_url, company)
            if job:
                yield job
    
    async def _find_career_page(self, context: ScraperContext, company: Company) -> Optional[str]:
        """Find the career page URL for a company."""
        # If already known, use it
        if company.career_url:
            # Validate it's accessible
            html = await self._fetch(context, company.career_url)
            if html and self._looks_like_career_page(html):
                return company.career_url
        
        # Try known career page paths
        base_url = f"https://{company.domain}"
        if not base_url.startswith("http"):
            base_url = f"https://{base_url}"
        
        for path in CAREER_PAGE_PATHS:
            url = urljoin(base_url, path)
            html = await self._fetch(context, url)
            if html and self._looks_like_career_page(html):
                return url
        
        # Try to find career link from homepage
        html = await self._fetch(context, base_url)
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
        ]
        
        # Check for job listing patterns
        job_patterns = [
            r"class=\"job",
            r"id=\"job",
            r"data-automation-id=\"job",
            r"job-posting",
            r"job-listing",
            r"posting-title",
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
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Common career link selectors
        selectors = [
            "a[href*='/career']",
            "a[href*='/job']",
            "a[href*='/join']",
            "a[href*='/hiring']",
            "a[href*='/work-']",
            "footer a[href*='career']",
            "nav a[href*='career']",
            ".footer a[href*='career']",
        ]
        
        for selector in selectors:
            for link in soup.select(selector):
                href = link.get("href")
                text = link.get_text(strip=True).lower()
                if href and any(kw in text for kw in ["career", "job", "join", "hiring", "work"]):
                    return urljoin(base_url, href)
        
        return None
    
    async def _discover_job_urls(self, context: ScraperContext, career_url: str) -> List[str]:
        """Discover all job detail URLs from career site."""
        job_urls: Set[str] = set()
        visited: Set[str] = set()
        to_visit = [career_url]
        
        max_pages = 50  # Limit crawling
        max_depth = 3
        
        while to_visit and len(visited) < max_pages:
            url = to_visit.pop(0)
            if url in visited:
                continue
            visited.add(url)
            
            html = await self._fetch(context, url)
            if not html:
                continue
            
            # Extract job links from this page
            links = self._extract_job_links(html, url)
            for link in links:
                if self._is_job_detail_url(link):
                    job_urls.add(link)
                elif self._is_listing_page(link) and len(visited) < max_pages:
                    # Check depth
                    depth = link.count("/") - career_url.count("/")
                    if depth <= max_depth:
                        to_visit.append(link)
        
        return list(job_urls)[:500]  # Limit total jobs
    
    def _is_job_detail_url(self, url: str) -> bool:
        """Check if URL looks like a job detail page."""
        url_lower = url.lower()
        job_patterns = [
            r"/job/",
            r"/jobs/",
            r"/position/",
            r"/career/",
            r"/opening/",
            r"/vacancy/",
            r"/posting/",
            r"/requisition/",
            r"/job-detail",
            r"/job-view",
        ]
        
        # Exclude listing pages
        exclude_patterns = [
            r"/jobs$",
            r"/jobs/$",
            r"/careers$",
            r"/careers/$",
            r"/search",
            r"/filter",
            r"\?page=",
            r"&page=",
        ]
        
        for pattern in exclude_patterns:
            if re.search(pattern, url_lower):
                return False
        
        for pattern in job_patterns:
            if re.search(pattern, url_lower):
                return True
        
        return False
    
    def _is_listing_page(self, url: str) -> bool:
        """Check if URL looks like a job listing/search page."""
        url_lower = url.lower()
        listing_patterns = [
            r"/jobs$",
            r"/jobs/$",
            r"/careers$",
            r"/careers/$",
            r"/search",
            r"/filter",
            r"\?page=",
            r"&page=",
            r"/page/\d+",
            r"/jobs\?",
            r"/careers\?",
        ]
        
        for pattern in listing_patterns:
            if re.search(pattern, url_lower):
                return True
        
        return False
    
    async def _scrape_job_page(self, context: ScraperContext, url: str, company: Company) -> Optional[Job]:
        """Scrape a single job detail page."""
        html = await self._fetch(context, url)
        if not html:
            return None
        
        return self._parse_job_page(html, url, company)
    
    def _parse_job_page(self, html: str, url: str, company: Company) -> Optional[Job]:
        """Parse job detail page with multiple selector strategies."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Strategy 1: Structured data (JSON-LD)
        job = self._try_json_ld(soup, url, company)
        if job:
            return job
        
        # Strategy 2: Microdata
        job = self._try_microdata(soup, url, company)
        if job:
            return job
        
        # Strategy 3: Common CSS selectors
        job = self._try_css_selectors(soup, url, company)
        if job:
            return job
        
        # Strategy 4: Heuristic extraction
        return self._try_heuristic(soup, url, company)
    
    def _try_json_ld(self, soup: "BeautifulSoup", url: str, company: Company) -> Optional[Job]:
        """Try to extract job from JSON-LD structured data."""
        import json
        scripts = soup.find_all("script", type="application/ld+json")
        
        for script in scripts:
            try:
                data = json.loads(script.string)
                if isinstance(data, list):
                    data = data[0]
                
                if data.get("@type") == "JobPosting":
                    return self._parse_json_ld_job(data, url, company)
            except:
                continue
        
        return None
    
    def _parse_json_ld_job(self, data: Dict, url: str, company: Company) -> Job:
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
            company,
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
    
    def _try_microdata(self, soup: "BeautifulSoup", url: str, company: Company) -> Optional[Job]:
        """Try to extract job from microdata."""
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
            company,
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
    
    def _try_css_selectors(self, soup: "BeautifulSoup", url: str, company: Company) -> Optional[Job]:
        """Try common CSS selector patterns."""
        # Title selectors (in priority order)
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
            # Fallback: first h1
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
        
        if not title:
            return None
        
        # Location selectors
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
        
        # Description selectors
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
        
        # Requirements (often in separate section)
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
        
        # Benefits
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
            company,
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
    
    def _try_heuristic(self, soup: "BeautifulSoup", url: str, company: Company) -> Optional[Job]:
        """Heuristic extraction as last resort."""
        # Find the main content area
        main = soup.find("main") or soup.find("article") or soup.find("div", class_=re.compile(r"content|main|job"))
        
        if not main:
            main = soup
        
        # Get all text
        text = main.get_text(separator="\n", strip=True)
        
        # Try to find title (first heading)
        heading = main.find(["h1", "h2"])
        title = heading.get_text(strip=True) if heading else ""
        
        if not title or len(title) > 200:
            return None
        
        # Very basic extraction
        return self._create_job(
            company,
            external_id=url.split("/")[-1].split("?")[0],
            title=title,
            source_url=url,
            apply_url=url,
            location=Location.parse(""),
            description=text[:5000],
            description_html=str(main)[:5000],
            raw_data={"method": "heuristic"},
        )
    
    def _extract_job_type_from_page(self, soup: "BeautifulSoup") -> str:
        """Extract job type from page."""
        text = soup.get_text().lower()
        
        if any(kw in text for kw in ["full-time", "full time", "fulltime"]):
            return "full_time"
        elif any(kw in text for kw in ["part-time", "part time", "parttime"]):
            return "part_time"
        elif any(kw in text for kw in ["contract", "contractor", "freelance"]):
            return "contract"
        elif "intern" in text:
            return "internship"
        elif any(kw in text for kw in ["temporary", "temp ", "seasonal"]):
            return "temporary"
        
        return "unknown"
    
    def _map_job_type(self, type_str: str) -> str:
        """Map schema.org employment type."""
        type_str = type_str.lower()
        if "full" in type_str:
            return "full_time"
        elif "part" in type_str:
            return "part_time"
        elif "contract" in type_str:
            return "contract"
        elif "intern" in type_str:
            return "internship"
        elif "temporary" in type_str:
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
    
    def _parse_date(self, date_str: Optional[str]) -> Optional[str]:
        """Parse various date formats."""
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
                from datetime import datetime
                return datetime.strptime(date_str, fmt).isoformat()
            except:
                continue
        
        # Try ISO format
        try:
            from datetime import datetime
            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).isoformat()
        except:
            pass
        
        return None


import re
from bs4 import BeautifulSoup