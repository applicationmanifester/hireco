"""
Playwright-based browser scraper for JavaScript-heavy career sites.
Handles dropdowns, filters, infinite scroll, modals, and anti-bot measures.
"""
import asyncio
import random
from typing import List, Optional, Dict, Any, AsyncGenerator, Set
from urllib.parse import urljoin, urlparse
from dataclasses import dataclass

from playwright.async_api import async_playwright, Browser, BrowserContext, Page, ElementHandle

from ..base import BaseScraper, ScraperContext
from ...models import Job, Company, JobSource, Location, Salary
from ...config import ScraperConfig, DEFAULT_HEADERS


@dataclass
class DropdownHandler:
    """Handles dropdown interactions on career pages."""
    page: Page
    config: ScraperConfig
    
    async def expand_all_dropdowns(self) -> int:
        """Find and expand all dropdown/select elements on the page."""
        expanded = 0
        
        # Common dropdown patterns
        dropdown_selectors = [
            # Native selects
            "select",
            "[role='combobox']",
            "[role='listbox']",
            # Custom dropdowns
            ".dropdown-toggle",
            ".select-toggle",
            "[data-toggle='dropdown']",
            ".filter-dropdown",
            ".location-filter",
            ".department-filter",
            ".job-type-filter",
            "[aria-haspopup='listbox']",
            "[aria-haspopup='menu']",
            # Workday
            "[data-automation-id='promptOption']",
            "[data-automation-id='searchLocation']",
            # Greenhouse
            ".filter-select",
            # Lever
            ".posting-filters select",
            # Generic
            ".filter select",
            ".search-filters select",
        ]
        
        for selector in dropdown_selectors:
            try:
                elements = await self.page.query_selector_all(selector)
                for elem in elements:
                    if await self._is_visible(elem):
                        await self._safe_click(elem)
                        await asyncio.sleep(0.3)
                        expanded += 1
            except Exception as e:
                print(f"Dropdown selector {selector} error: {e}")
        
        return expanded
    
    async def select_dropdown_option(self, selector: str, option_text: str) -> bool:
        """Select an option from a dropdown by visible text."""
        try:
            # Try native select first
            select = await self.page.query_selector(selector)
            if select and await select.evaluate("el => el.tagName === 'SELECT'"):
                await select.select_option(label=option_text)
                return True
            
            # Custom dropdown - click then find option
            await self._safe_click(select)
            await asyncio.sleep(0.5)
            
            # Find option in dropdown menu
            option_selectors = [
                f"[role='option']:has-text('{option_text}')",
                f"li:has-text('{option_text}')",
                f".dropdown-item:has-text('{option_text}')",
                f"[data-value='{option_text}']",
            ]
            
            for opt_sel in option_selectors:
                option = await self.page.query_selector(opt_sel)
                if option and await self._is_visible(option):
                    await self._safe_click(option)
                    return True
            
        except Exception as e:
            print(f"Failed to select {option_text} from {selector}: {e}")
        
        return False
    
    async def _is_visible(self, elem: ElementHandle) -> bool:
        """Check if element is visible."""
        try:
            return await elem.is_visible()
        except:
            return False
    
    async def _safe_click(self, elem: ElementHandle):
        """Safely click an element with retry."""
        try:
            await elem.scroll_into_view_if_needed()
            await asyncio.sleep(0.2)
            await elem.click(timeout=5000)
        except Exception as e:
            print(f"Click failed: {e}")


class BrowserScraper(BaseScraper):
    """Playwright-based scraper for dynamic career pages."""
    
    def __init__(self, config: ScraperConfig):
        super().__init__(config)
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
    
    @property
    def source(self) -> JobSource:
        return JobSource.CUSTOM
    
    @property
    def name(self) -> str:
        return "Playwright Browser"
    
    async def _init_browser(self):
        """Initialize Playwright browser with anti-detection."""
        self.playwright = await async_playwright().start()
        
        # Browser launch args for stealth
        args = self.config.browser_args or []
        args.extend([
            f"--window-size={self.config.browser_viewport_width},{self.config.browser_viewport_height}",
            "--start-maximized",
        ])
        
        self.browser = await self.playwright.chromium.launch(
            headless=self.config.headless,
            args=args,
        )
        
        # Create context with realistic settings
        self.context = await self.browser.new_context(
            viewport={
                "width": self.config.browser_viewport_width,
                "height": self.config.browser_viewport_height,
            },
            locale=self.config.browser_locale,
            timezone_id=self.config.browser_timezone,
            user_agent=self.config.browser_user_agent or None,
            # Anti-detection
            bypass_csp=True,
            ignore_https_errors=True,
            java_script_enabled=True,
        )
        
        # Add stealth scripts
        await self.context.add_init_script("""
            // Remove webdriver property
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
            
            // Mock permissions
            const originalQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (parameters) => (
                parameters.name === 'notifications' ?
                    Promise.resolve({ state: Notification.permission }) :
                    originalQuery(parameters)
            );
            
            // Mock chrome
            window.chrome = {
                runtime: {},
                loadTimes: function() {},
                csi: function() {},
                app: {}
            };
        """)
    
    async def _close_browser(self):
        """Close browser and playwright."""
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
    
    async def validate_company(self, company: Company) -> bool:
        """Browser scraper can handle any company as fallback."""
        return True
    
    async def discover_jobs(self, context: ScraperContext) -> AsyncGenerator[Job, None]:
        """Discover jobs using browser automation."""
        if not self.browser:
            await self._init_browser()
        
        company = context.company
        page = await self.context.new_page()
        
        try:
            # Set up request interception for API calls
            api_calls = []
            
            async def handle_request(request):
                if any(x in request.url for x in ['/api/', '/graphql', '/jobs', '/search']):
                    api_calls.append({
                        "url": request.url,
                        "method": request.method,
                        "headers": dict(request.headers),
                    })
            
            page.on("request", handle_request)
            
            # Navigate to career page
            career_url = company.career_url or f"https://{company.domain}/careers"
            print(f"  🌐 Navigating to {career_url}")
            
            await page.goto(career_url, wait_until="domcontentloaded", timeout=self.config.browser_timeout * 1000)
            
            # Wait for network idle
            if self.config.wait_for_network_idle:
                await page.wait_for_load_state("networkidle", timeout=30000)
            
            await asyncio.sleep(self.config.wait_after_navigation)
            
            # Handle cookies/modals
            if self.config.auto_handle_cookies:
                await self._handle_cookie_banner(page)
            if self.config.auto_handle_modals:
                await self._handle_modals(page)
            
            # Expand dropdowns/filters
            if self.config.click_dropdowns:
                handler = DropdownHandler(page, self.config)
                expanded = await handler.expand_all_dropdowns()
                print(f"  📂 Expanded {expanded} dropdowns")
            
            # Scroll to load all jobs (infinite scroll)
            if self.config.scroll_to_load:
                await self._scroll_to_load_all(page)
            
            # Try to find and click "Load More" buttons
            await self._click_load_more(page)
            
            # Extract job links
            job_urls = await self._extract_job_urls(page, career_url)
            print(f"  🔗 Found {len(job_urls)} job URLs")
            
            # Scrape each job
            for i, job_url in enumerate(job_urls):
                if i >= 200:  # Limit per company
                    break
                
                job = await self._scrape_job_page(page, job_url, company)
                if job:
                    yield job
                
                # Small delay between jobs
                await asyncio.sleep(0.5)
                
        finally:
            await page.close()
    
    async def _handle_cookie_banner(self, page: Page):
        """Handle cookie consent banners."""
        cookie_selectors = [
            "#onetrust-accept-btn-handler",
            ".cookie-accept",
            "[aria-label='Accept cookies']",
            "button:has-text('Accept')",
            "button:has-text('Accept All')",
            "button:has-text('I Agree')",
            ".cc-btn.cc-allow",
            "#cookie-consent .accept",
        ]
        
        for selector in cookie_selectors:
            try:
                btn = await page.query_selector(selector)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(0.5)
                    break
            except:
                continue
    
    async def _handle_modals(self, page: Page):
        """Handle common modals (newsletter, location, etc.)."""
        modal_selectors = [
            "[role='dialog'] button:has-text('Close')",
            "[role='dialog'] button:has-text('Skip')",
            "[role='dialog'] button:has-text('No thanks')",
            ".modal-close",
            ".popup-close",
            "[aria-label='Close']",
        ]
        
        for selector in modal_selectors:
            try:
                btn = await page.query_selector(selector)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(0.3)
            except:
                continue
    
    async def _scroll_to_load_all(self, page: Page):
        """Scroll page to trigger infinite scroll loading."""
        last_height = 0
        same_height_count = 0
        max_scrolls = 50
        
        for _ in range(max_scrolls):
            # Scroll down
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(1.5)
            
            # Check if new content loaded
            new_height = await page.evaluate("document.body.scrollHeight")
            if new_height == last_height:
                same_height_count += 1
                if same_height_count >= 3:
                    break
            else:
                same_height_count = 0
            
            last_height = new_height
            
            # Also try scrolling up a bit to trigger lazy load
            await page.evaluate("window.scrollBy(0, -100)")
            await asyncio.sleep(0.5)
    
    async def _click_load_more(self, page: Page):
        """Click 'Load More' / 'Show More' buttons until none left."""
        load_more_selectors = [
            "button:has-text('Load more')",
            "button:has-text('Load More')",
            "button:has-text('Show more')",
            "button:has-text('Show More')",
            "button:has-text('View more')",
            "button:has-text('View More')",
            "[data-automation-id='loadMoreJobs']",
            ".load-more-btn",
            ".show-more-jobs",
            "a:has-text('Load more')",
        ]
        
        clicked = 0
        max_clicks = 20
        
        for _ in range(max_clicks):
            found = False
            for selector in load_more_selectors:
                try:
                    btn = await page.query_selector(selector)
                    if btn and await btn.is_visible():
                        await btn.scroll_into_view_if_needed()
                        await asyncio.sleep(0.3)
                        await btn.click()
                        await asyncio.sleep(2)
                        clicked += 1
                        found = True
                        break
                except:
                    continue
            
            if not found:
                break
        
        if clicked > 0:
            print(f"  🔄 Clicked 'Load More' {clicked} times")
    
    async def _extract_job_urls(self, page: Page, base_url: str) -> List[str]:
        """Extract all job detail URLs from the page."""
        urls: Set[str] = set()
        
        # Comprehensive selectors for job links
        job_link_selectors = [
            # Generic
            "a[href*='/job/']",
            "a[href*='/jobs/']",
            "a[href*='/career/']",
            "a[href*='/position/']",
            "a[href*='/opening/']",
            "a[href*='/vacancy/']",
            "a[href*='/requisition/']",
            # Data attributes
            "[data-automation-id='jobTitle'] a",
            "[data-testid='job-title'] a",
            "[data-job-id] a",
            # Class-based
            ".job-title a",
            ".posting-title a",
            ".position-title a",
            ".job-link a",
            ".job-card a",
            ".job-item a",
            ".search-result a",
            # Workday
            "[data-automation-id='jobPostingItem'] a",
            # Greenhouse
            ".job-post a",
            # Lever
            ".posting a",
            # Generic containers
            ".jobs-list a",
            ".careers-list a",
            "#jobs a",
            "#careers a",
        ]
        
        for selector in job_link_selectors:
            try:
                links = await page.query_selector_all(selector)
                for link in links:
                    href = await link.get_attribute("href")
                    if href:
                        full_url = urljoin(base_url, href)
                        # Filter out non-job URLs
                        if self._is_job_url(full_url):
                            urls.add(full_url)
            except Exception as e:
                print(f"Selector {selector} error: {e}")
        
        return list(urls)
    
    def _is_job_url(self, url: str) -> bool:
        """Check if URL looks like a job detail page."""
        url_lower = url.lower()
        
        # Must contain job-related path
        job_patterns = [
            "/job/", "/jobs/", "/career/", "/position/",
            "/opening/", "/vacancy/", "/requisition/",
            "/job-", "/posting/", "/role/"
        ]
        
        # Exclude listing/filter pages
        exclude_patterns = [
            "/jobs$", "/jobs/$", "/careers$", "/careers/$",
            "/search", "/filter", "?page=", "&page=",
            "/page/", "sort=", "category=", "location=",
            "remote=", "department=", "team="
        ]
        
        for pattern in exclude_patterns:
            if pattern in url_lower:
                return False
        
        for pattern in job_patterns:
            if pattern in url_lower:
                return True
        
        return False
    
    async def _scrape_job_page(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Scrape a single job detail page."""
        try:
            # Navigate to job page
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_load_state("networkidle", timeout=15000)
            await asyncio.sleep(1)
            
            # Handle any modals on job page
            await self._handle_modals(page)
            
            # Extract job data
            job_data = await self._extract_job_data(page, url, company)
            return job_data
            
        except Exception as e:
            print(f"  ❌ Failed to scrape {url}: {e}")
            return None
    
    async def _extract_job_data(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Extract job data from page using multiple strategies."""
        
        # Strategy 1: JSON-LD structured data
        job = await self._try_json_ld(page, url, company)
        if job:
            return job
        
        # Strategy 2: Meta tags
        job = await self._try_meta_tags(page, url, company)
        if job:
            return job
        
        # Strategy 3: CSS selectors (most common)
        job = await self._try_css_selectors(page, url, company)
        if job:
            return job
        
        # Strategy 4: Text extraction fallback
        return await self._try_text_fallback(page, url, company)
    
    async def _try_json_ld(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Extract from JSON-LD structured data."""
        try:
            scripts = await page.query_selector_all("script[type='application/ld+json']")
            for script in scripts:
                content = await script.inner_text()
                import json
                data = json.loads(content)
                if isinstance(data, list):
                    data = data[0]
                if data.get("@type") == "JobPosting":
                    return self._parse_json_ld_job(data, url, company)
        except:
            pass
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
    
    async def _try_meta_tags(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Extract from meta tags."""
        try:
            title = await page.get_attribute("meta[property='og:title']", "content") or \
                    await page.get_attribute("meta[name='twitter:title']", "content") or \
                    await page.title()
            
            if not title or "career" in title.lower() or "jobs" in title.lower():
                return None
            
            description = await page.get_attribute("meta[property='og:description']", "content") or \
                         await page.get_attribute("meta[name='description']", "content") or ""
            
            return self._create_job(
                company,
                external_id=url.split("/")[-1],
                title=title,
                source_url=url,
                apply_url=url,
                description=description,
                description_html=description,
                raw_data={"method": "meta_tags"},
            )
        except:
            return None
    
    async def _try_css_selectors(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Extract using CSS selectors."""
        selectors = {
            "title": [
                "[data-automation-id='jobTitle']",
                "[data-testid='job-title']",
                "h1.job-title",
                "h1.posting-title",
                "h1.position-title",
                ".job-header h1",
                ".posting-header h1",
                "header h1",
                "main h1",
                "h1",
            ],
            "location": [
                "[data-automation-id='locations']",
                "[data-testid='job-location']",
                ".job-location",
                ".location",
                ".posting-location",
                ".job-meta .location",
                "[itemprop='jobLocation']",
            ],
            "description": [
                "[data-automation-id='jobPostingDescription']",
                "[data-testid='job-description']",
                ".job-description",
                ".posting-description",
                ".job-posting-description",
                ".job-content",
                ".job-details",
                "[itemprop='description']",
                "#job-description",
            ],
            "requirements": [
                ".requirements",
                ".qualifications",
                ".job-requirements",
                "[data-automation-id='requirements']",
                ".requirements-section",
            ],
            "benefits": [
                ".benefits",
                ".perks",
                ".job-benefits",
                ".benefits-section",
            ],
        }
        
        extracted = {}
        for field, sels in selectors.items():
            for sel in sels:
                try:
                    elem = await page.query_selector(sel)
                    if elem:
                        text = await elem.inner_text()
                        if text and text.strip():
                            extracted[field] = text.strip()
                            if field == "description":
                                html = await elem.inner_html()
                                extracted[f"{field}_html"] = html
                            break
                except:
                    continue
        
        if not extracted.get("title"):
            return None
        
        location_raw = extracted.get("location", "")
        location = Location.parse(location_raw)
        
        # Check for remote in description
        desc_text = extracted.get("description", "").lower()
        if any(kw in desc_text for kw in ["remote", "work from home", "anywhere", "distributed"]):
            location.remote = True
        
        return self._create_job(
            company,
            external_id=url.split("/")[-1].split("?")[0],
            title=extracted.get("title", ""),
            source_url=url,
            apply_url=url,
            location=location,
            description=extracted.get("description", ""),
            description_html=extracted.get("description_html", ""),
            requirements=extracted.get("requirements", ""),
            benefits=extracted.get("benefits", ""),
            job_type=self._extract_job_type_from_text(extracted.get("description", "")),
            experience_level=self._extract_experience_level(
                extracted.get("title", ""), 
                extracted.get("description", "")
            ),
            raw_data={"method": "css_selectors"},
        )
    
    async def _try_text_fallback(self, page: Page, url: str, company: Company) -> Optional[Job]:
        """Last resort: extract from page text."""
        try:
            text = await page.inner_text("body")
            lines = [l.strip() for l in text.split("\n") if l.strip()]
            
            # Find title (usually first substantial heading)
            title = ""
            for line in lines[:20]:
                if 10 < len(line) < 200 and not line.lower().startswith(("home", "jobs", "career", "search", "filter")):
                    title = line
                    break
            
            if not title:
                return None
            
            return self._create_job(
                company,
                external_id=url.split("/")[-1],
                title=title,
                source_url=url,
                apply_url=url,
                description=text[:5000],
                raw_data={"method": "text_fallback"},
            )
        except:
            return None
    
    def _map_job_type(self, type_str: str) -> str:
        type_str = type_str.lower()
        if "full" in type_str: return "full_time"
        if "part" in type_str: return "part_time"
        if "contract" in type_str: return "contract"
        if "intern" in type_str: return "internship"
        if "temporary" in type_str: return "temporary"
        return "unknown"
    
    def _extract_job_type_from_text(self, text: str) -> str:
        text = text.lower()
        if any(kw in text for kw in ["full-time", "full time", "fulltime"]): return "full_time"
        if any(kw in text for kw in ["part-time", "part time", "parttime"]): return "part_time"
        if any(kw in text for kw in ["contract", "contractor", "freelance"]): return "contract"
        if "intern" in text: return "internship"
        if any(kw in text for kw in ["temporary", "temp ", "seasonal"]): return "temporary"
        return "unknown"
    
    def _extract_experience_level(self, title: str, description: str) -> str:
        title_lower = title.lower()
        desc_lower = description.lower()
        
        if any(kw in title_lower for kw in ["principal", "staff", "distinguished", "fellow"]):
            return "principal"
        if any(kw in title_lower for kw in ["lead", "architect", "manager", "director", "head of", "vp", "vice president", "chief"]):
            return "lead"
        if "senior" in title_lower or "sr." in title_lower:
            return "senior"
        if any(kw in title_lower for kw in ["junior", "jr.", "entry", "graduate", "intern", "apprentice"]):
            return "junior"
        if any(kw in title_lower for kw in ["associate", "analyst", "coordinator", "specialist"]):
            return "entry"
        
        if "years of experience" in desc_lower:
            import re
            matches = re.findall(r"(\d+)\+?\s*years?", desc_lower)
            if matches:
                years = max(int(m) for m in matches)
                if years >= 10: return "principal"
                if years >= 7: return "lead"
                if years >= 5: return "senior"
                if years >= 2: return "mid"
                return "junior"
        
        return "mid"
    
    def _parse_date(self, date_str: Optional[str]) -> Optional[str]:
        if not date_str:
            return None
        try:
            from datetime import datetime
            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).isoformat()
        except:
            return None


# Also update the factory to use browser scraper for unknown sites
def get_scraper_for_company(company: Company, config: ScraperConfig) -> BaseScraper:
    """Factory function to get the appropriate scraper for a company."""
    from .greenhouse import GreenhouseScraper
    from .lever import LeverScraper
    from .workday import WorkdayScraper
    from .generic import GenericScraper
    from .browser_scraper import BrowserScraper
    
    # Use API scrapers for known platforms (faster)
    api_scrapers = {
        JobSource.GREENHOUSE: GreenhouseScraper(config),
        JobSource.LEVER: LeverScraper(config),
        JobSource.WORKDAY: WorkdayScraper(config),
    }
    
    if company.ats_platform in api_scrapers:
        return api_scrapers[company.ats_platform]
    
    # For custom/unknown, use browser scraper if enabled
    if config.use_browser and company.ats_platform in (JobSource.CUSTOM, JobSource.UNKNOWN):
        return BrowserScraper(config)
    
    # Fallback to generic HTML scraper
    return GenericScraper(config)