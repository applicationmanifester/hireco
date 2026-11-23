"""
Glassdoor Scraper for Hireco.
Targets jobs from Glassdoor.com (India and global).
"""
from typing import List, Dict, Any
from urllib.parse import quote_plus
from .base import BaseScraper, extract_skills, skills_to_string
import logging

logger = logging.getLogger(__name__)


class GlassdoorScraper(BaseScraper):
    source_name = "glassdoor"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        try:
            q = quote_plus(query) if query else "software"
            loc = quote_plus(location) if location else "India"
            url = f"https://www.glassdoor.co.in/Job/{loc}-{q}-jobs-SRCH_IL.0,6_IC1147401_KO7,14_IP{page}.htm"
            soup = self.fetch(url)
            if not soup:
                return jobs

            cards = (soup.select(".jobContainer")
                     or soup.select(".job-listing")
                     or soup.find_all("li", class_=lambda x: x and "job" in x.lower()))

            for card in cards[:limit]:
                try:
                    title_el = (card.select_one(".jobTitle")
                                or card.select_one("a[data-test=job-title]")
                                or card.select_one("h3")
                                or card.select_one("a"))
                    title = self.clean_text(title_el.get_text()) if title_el else ""
                    company_el = (card.select_one(".employerName")
                                  or card.select_one("div[data-test=employer-name]"))
                    company = self.clean_text(company_el.get_text()) if company_el else ""
                    loc_el = (card.select_one(".location")
                              or card.select_one("div[data-test=job-location]"))
                    loc_text = self.clean_text(loc_el.get_text()) if loc_el else (location or "India")
                    link_el = card.select_one("a[data-test=job-title]")
                    href = link_el.get("href") if link_el else ""
                    url_full = href if href and href.startswith("http") else (f"https://www.glassdoor.co.in{href}" if href else "#")
                    combined = f"{title} {company} {loc_text}"
                    if not title:
                        continue
                    skills_text = f"{title} {company}"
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
                        "posted_date": "",
                    })
                except Exception as e:
                    logger.warning(f"Glassdoor card parse error: {e}")
                    continue
        except Exception as e:
            logger.error(f"Glassdoor scrape error: {e}")
        return jobs
