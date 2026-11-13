from typing import List, Dict, Any
from urllib.parse import quote_plus
from .base import BaseScraper, extract_skills, skills_to_string
import logging
import re

logger = logging.getLogger(__name__)


class LinkedInScraper(BaseScraper):
    source_name = "linkedin"

    def __init__(self):
        super().__init__()
        # Enhanced headers for LinkedIn
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Cache-Control": "max-age=0",
        })

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        try:
            q = quote_plus(query) if query else "jobs"
            loc = quote_plus(location) if location else ""
            # Use guest search endpoint which is more stable
            url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={q}&location={loc}&start=0"
            soup = self.fetch(url)
            
            # Multiple selector fallbacks for LinkedIn's changing HTML
            cards = (soup.select(".base-card") 
                     or soup.select(".job-search-card")
                     or soup.select(".jobs-search__results-list li")
                     or soup.select("li[data-entity-urn]")
                     or soup.select(".job-card-container")
                     or soup.find_all("li", class_=re.compile(r"job|card|result")))
            
            for card in cards[:limit]:
                try:
                    # Multiple title selectors
                    title_el = (card.select_one(".base-search-card__title")
                                or card.select_one(".job-search-card__title")
                                or card.select_one("h3")
                                or card.select_one("a[data-tracking-control-name*='title']")
                                or card.select_one("a[href*='/jobs/view/']"))
                    title = self.clean_text(title_el.get_text()) if title_el else ""
                    
                    # Company selectors
                    company_el = (card.select_one(".base-search-card__subtitle")
                                  or card.select_one(".job-search-card__subtitle")
                                  or card.select_one(".company-name")
                                  or card.select_one("a[data-tracking-control-name*='company']")
                                  or card.select_one("h4"))
                    company = self.clean_text(company_el.get_text()) if company_el else ""
                    
                    # Location selectors
                    loc_el = (card.select_one(".job-search-card__location")
                              or card.select_one(".base-search-card__metadata")
                              or card.select_one(".job-result-card__location")
                              or card.select_one("[class*='location']"))
                    loc_text = self.clean_text(loc_el.get_text()) if loc_el else (location or "Remote")
                    
                    # URL selectors
                    link_el = (card.select_one("a.base-card__full-link")
                               or card.select_one("a.job-search-card__link")
                               or card.select_one("a[href*='/jobs/view/']")
                               or card.select_one("a[data-tracking-control-name*='title']")
                               or card.select_one("a"))
                    href = link_el.get("href") if link_el else ""
                    # Clean URL - remove tracking params
                    url_full = href.split("?")[0] if href else "#"
                    if url_full.startswith("/"):
                        url_full = f"https://www.linkedin.com{url_full}"
                    
                    combined = f"{title} {company} {loc_text}"
                    if not title:
                        continue
                    
                    # Extract posted date if available
                    date_el = card.select_one("time")
                    posted_date = self.clean_text(date_el.get_text()) if date_el else ""
                    
                    # Extract skills from title, company, location
                    skills_text = f"{title} {company} {loc_text}"
                    skills = extract_skills(skills_text, max_skills=10)
                    skills_str = skills_to_string(skills)
                    
                    jobs.append({
                        "id": self.make_id(self.source_name, url_full, title),
                        "title": title,
                        "company": company,
                        "location": loc_text,
                        "job_type": self._infer_job_type(combined, ""),
                        "work_mode": self._infer_work_mode(combined, ""),
                        "category": self._infer_category(combined, ""),
                        "salary": "",
                        "description": "",
                        "skills": skills_str,
                        "url": url_full,
                        "source": self.source_name,
                        "posted_date": posted_date,
                    })
                except Exception as e:
                    logger.warning(f"LinkedIn card parse error: {e}")
                    continue
        except Exception as e:
            logger.error(f"LinkedIn scrape error: {e}")
        return jobs