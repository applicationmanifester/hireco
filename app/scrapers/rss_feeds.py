"""
RSS Feed Scraper for Hireco.
Targets company career pages and job boards that publish RSS feeds.
"""
from typing import List, Dict, Any
from .base import BaseScraper, extract_skills, skills_to_string
import logging
import feedparser
import hashlib

logger = logging.getLogger(__name__)


# Curated list of RSS feeds for job postings
RSS_FEEDS = [
    # Company career pages with RSS
    {"name": "GitHub Jobs (archive)", "url": "https://jobs.github.com/positions.rss", "company": "GitHub"},
    {"name": "Stack Overflow Jobs", "url": "https://stackoverflow.com/jobs/feed", "company": "Stack Overflow"},
    {"name": "AngelList Jobs", "url": "https://angel.co/jobs.rss", "company": "AngelList"},
    {"name": "Y Combinator Jobs", "url": "https://www.ycombinator.com/jobs.rss", "company": "Y Combinator"},
    {"name": "RemoteOK RSS", "url": "https://remoteok.io/remote-jobs.rss", "company": "RemoteOK"},
    {"name": "We Work Remotely RSS", "url": "https://weworkremotely.com/categories/remote-programming-jobs.rss", "company": "We Work Remotely"},
    {"name": "Remotive RSS", "url": "https://remotive.io/api/remote-jobs?category=software-dev", "company": "Remotive"},
    # Indian companies
    {"name": "TCS Careers", "url": "https://careers.tcs.com/rss", "company": "TCS"},
    {"name": "Infosys Careers", "url": "https://careers.infosys.com/rss", "company": "Infosys"},
    {"name": "Wipro Careers", "url": "https://careers.wipro.com/rss", "company": "Wipro"},
    {"name": "HCL Careers", "url": "https://careers.hcltech.com/rss", "company": "HCL"},
    {"name": "Tech Mahindra Careers", "url": "https://careers.techmahindra.com/rss", "company": "Tech Mahindra"},
    {"name": "HCLTech Careers Alt", "url": "https://www.hcltech.com/careers/rss", "company": "HCLTech"},
    {"name": "Larsen Toubro Careers", "url": "https://www.larsentoubro.com/careers/rss", "company": "L&T"},
    {"name": "Mahindra Careers", "url": "https://careers.mahindra.com/rss", "company": "Mahindra"},
    {"name": "Tata Motors Careers", "url": "https://www.tatamotors.com/careers/rss", "company": "Tata Motors"},
    {"name": "Bajaj Auto Careers", "url": "https://www.bajajauto.com/careers/rss", "company": "Bajaj Auto"},
    {"name": "Hero MotoCorp Careers", "url": "https://www.heromotocorp.com/careers/rss", "company": "Hero MotoCorp"},
    {"name": "Maruti Suzuki Careers", "url": "https://www.marutisuzuki.com/careers/rss", "company": "Maruti Suzuki"},
    {"name": "TVS Motor Careers", "url": "https://www.tvsmotor.com/careers/rss", "company": "TVS Motor"},
    {"name": "Ashok Leyland Careers", "url": "https://www.ashokleyland.com/careers/rss", "company": "Ashok Leyland"},
    {"name": "Cummins India Careers", "url": "https://www.cumminsindia.com/careers/rss", "company": "Cummins India"},
    {"name": "Bosch India Careers", "url": "https://www.bosch.in/careers/rss", "company": "Bosch India"},
    {"name": "Siemens India Careers", "url": "https://new.siemens.com/in/en/company/careers/rss", "company": "Siemens India"},
    {"name": "SAP India Careers", "url": "https://careers.sap.com/rss", "company": "SAP India"},
    {"name": "Oracle India Careers", "url": "https://www.oracle.com/in/careers/rss", "company": "Oracle India"},
    # ATS-provided RSS feeds
    {"name": "Greenhouse RSS", "url": "https://boards-api.greenhouse.io/v1/boards/feeds/rss", "company": "Greenhouse"},
    {"name": "Lever RSS", "url": "https://api.lever.co/v0/feed/rss", "company": "Lever"},
]


class RSSFeedScraper(BaseScraper):
    source_name = "rss"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        
        try:
            for feed_info in RSS_FEEDS:
                if len(jobs) >= limit:
                    break
                try:
                    feed = feedparser.parse(feed_info["url"])
                    if feed.bozo and not feed.entries:
                        logger.warning(f"RSS feed {feed_info['name']} parse warning: {feed.bozo_exception}")
                        continue
                    
                    for entry in feed.entries[:limit]:
                        if len(jobs) >= limit:
                            break
                        try:
                            title = self.clean_text(entry.get("title", ""))
                            description = self.clean_text(entry.get("summary", entry.get("description", "")))
                            link = entry.get("link", "")
                            company = feed_info["company"]
                            
                            # Try to extract location from tags or description
                            loc_text = location or "Remote"
                            if hasattr(entry, 'tags'):
                                for tag in entry.tags:
                                    tag_term = tag.get('term', '').lower()
                                    if any(loc in tag_term for loc in ['remote', 'india', 'bangalore', 'mumbai', 'delhi', 'hyderabad', 'pune', 'chennai']):
                                        loc_text = tag.get('term', loc_text)
                                        break
                            
                            # Extract skills from title + description
                            skills_text = f"{title} {description} {company}"
                            skills = extract_skills(skills_text, max_skills=10)
                            skills_str = skills_to_string(skills)
                            
                            # Generate deterministic ID
                            uid = hashlib.md5(f"rss|{link}|{title}".encode()).hexdigest()[:16]
                            
                            jobs.append({
                                "id": uid,
                                "title": title,
                                "company": company,
                                "location": loc_text,
                                "job_type": self._infer_job_type(skills_text, ""),
                                "work_mode": self._infer_work_mode(skills_text, ""),
                                "category": self._infer_category(skills_text, ""),
                                "salary": "",
                                "description": description[:500] if description else "",
                                "skills": skills_str,
                                "url": link,
                                "source": self.source_name,
                                "posted_date": entry.get("published", entry.get("updated","")),
                            })
                        except Exception as e:
                            logger.warning(f"RSS entry parse error: {e}")
                            continue
                except Exception as e:
                    logger.error(f"RSS feed fetch error for {feed_info['name']}: {e}")
                    continue
        except Exception as e:
            logger.error(f"RSS scrape error: {e}")
        return jobs[:limit]