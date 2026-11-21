import os
from typing import List, Dict, Any
from urllib.parse import quote_plus
from .base import BaseScraper, extract_skills, skills_to_string
import logging
import time
import random

logger = logging.getLogger(__name__)

try:
    from curl_cffi import requests as _cf_requests
    _CURL_AVAILABLE = True
except Exception:  # pragma: no cover
    _CURL_AVAILABLE = False


class IndeedScraper(BaseScraper):
    source_name = "indeed"

    def __init__(self):
        super().__init__()
        # Rate limiting - don't hammer Indeed
        self._last_request_time = 0
        self._min_interval = 2.0  # seconds between requests

    def _rate_limit(self):
        """Enforce minimum interval between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed + random.uniform(0, 0.5))
        self._last_request_time = time.time()

    def _fetch_with_retry(self, url: str, max_retries: int = 3):
        """Fetch with exponential backoff and jitter."""
        for attempt in range(max_retries):
            try:
                self._rate_limit()
                if _CURL_AVAILABLE:
                    proxies = None
                    _px = None
                    try:
                        from app.config import settings
                        _px = getattr(settings, "PROXY_URL", None)
                    except Exception:
                        _px = None
                    _px = (_px or os.environ.get("PROXY_URL")
                           or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"))
                    if not _px:
                        try:
                            from app.scrapers.proxy_pool import get_proxy
                            _px = get_proxy()
                        except Exception:
                            _px = None
                    if _px:
                        proxies = {"http": _px, "https": _px}
                    resp = _cf_requests.get(url, impersonate="chrome124", timeout=20, proxies=proxies)
                    resp.raise_for_status()
                    from bs4 import BeautifulSoup
                    return BeautifulSoup(resp.text, "lxml")
                else:
                    return self.fetch(url)
            except Exception as e:
                if attempt == max_retries - 1:
                    raise
                wait_time = (2 ** attempt) + random.uniform(0, 1)
                logger.warning(f"Indeed fetch attempt {attempt + 1} failed: {e}, retrying in {wait_time:.1f}s")
                time.sleep(wait_time)
        return None

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        
        # Calculate start offset for pagination (Indeed uses start=0,10,20...)
        start = (page - 1) * per_page
        
        try:
            q = quote_plus(query) if query else "jobs"
            loc = quote_plus(location) if location else "remote"
            url = f"https://in.indeed.com/jobs?q={q}&l={loc}&start={start}"
            
            soup = self._fetch_with_retry(url)
            if not soup:
                return jobs
            
            # Multiple selector fallbacks for Indeed's changing HTML
            cards = (soup.select("div.job_seen_beacon")
                     or soup.select("td.resultContent")
                     or soup.select(".jobsearch-SerpJobCard")
                     or soup.select("div[data-jk]")
                     or soup.find_all("div", class_=lambda x: x and "job" in x.lower() and "card" in x.lower()))
            
            for card in cards:
                try:
                    # Multiple title selectors
                    title_el = (card.select_one("h2.jobTitle span")
                                or card.select_one("h2.jobTitle")
                                or card.select_one("h2")
                                or card.select_one("a[data-jk]")
                                or card.select_one("a[href*='/viewjob?']"))
                    title = self.clean_text(title_el.get_text()) if title_el else ""
                    
                    # Company selectors
                    company_el = (card.select_one("span.companyName")
                                  or card.select_one(".companyName")
                                  or card.select_one(".company")
                                  or card.select_one("a[data-tn-element='companyName']"))
                    company = self.clean_text(company_el.get_text()) if company_el else ""
                    
                    # Location selectors
                    loc_el = (card.select_one("div.companyLocation")
                              or card.select_one(".companyLocation")
                              or card.select_one(".location")
                              or card.select_one("[data-testid='job-location']"))
                    loc_text = self.clean_text(loc_el.get_text()) if loc_el else (location or "Remote")
                    
                    # URL selectors
                    link_el = (card.select_one("h2 a")
                               or card.select_one("a[data-jk]")
                               or card.select_one("a[href*='/viewjob?']")
                               or card.select_one("a"))
                    href = link_el.get("href") if link_el else ""
                    url_full = f"https://in.indeed.com{href}" if href and href.startswith("/") else href
                    
                    # Description/snippet
                    snippet_el = (card.select_one("div.job-snippet")
                                  or card.select_one(".job-snippet")
                                  or card.select_one(".summary")
                                  or card.select_one("[data-testid='job-snippet']"))
                    desc = self.clean_text(snippet_el.get_text()) if snippet_el else ""
                    
                    # Salary if available
                    salary_el = (card.select_one(".salary-snippet")
                                 or card.select_one("[data-testid='attribute_snippet_testid']")
                                 or card.select_one(".attribute_snippet"))
                    salary = self.clean_text(salary_el.get_text()) if salary_el else ""
                    
                    # Posted date
                    date_el = (card.select_one("span.date")
                               or card.select_one(".date")
                               or card.select_one("[data-testid='job-age']"))
                    posted_date = self.clean_text(date_el.get_text()) if date_el else ""
                    
                    combined = f"{title} {company} {desc} {loc_text}"
                    if not title:
                        continue
                    
                    # Extract skills from title, company, description, location
                    skills_text = f"{title} {company} {desc} {loc_text}"
                    skills = extract_skills(skills_text, max_skills=10)
                    skills_str = skills_to_string(skills)
                    
                    jobs.append({
                        "id": self.make_id(self.source_name, url_full or query, title),
                        "title": title,
                        "company": company,
                        "location": loc_text,
                        "job_type": self._infer_job_type(combined, ""),
                        "work_mode": self._infer_work_mode(combined, ""),
                        "category": self._infer_category(combined, ""),
                        "salary": salary,
                        "description": desc[:500],
                        "skills": skills_str,
                        "url": url_full or "#",
                        "source": self.source_name,
                        "posted_date": posted_date,
                    })
                except Exception as e:
                    logger.warning(f"Indeed card parse error: {e}")
                    continue
        except Exception as e:
            logger.error(f"Indeed scrape error: {e}")
        return jobs