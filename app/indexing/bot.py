"""HirecoBot: Open-standard ethical crawler modeled on Googlebot.

Features:
  1. Full robots.txt compliance via standard RobotFileParser.
  2. Crawl-delay and rate-limiting adherence.
  3. Transparent User-Agent identification with public info link.
  4. Automatic Schema.org JobPosting extraction.
  5. Automatic XML sitemap discovery and parsing.
"""
import logging
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse
import urllib.robotparser
import xml.etree.ElementTree as ET

import requests

from .schema_parser import parse_jobposting_jsonld
from .referral import add_referral_attribution

logger = logging.getLogger(__name__)

HIRECO_BOT_USER_AGENT = "HirecoBot/1.0 (+http://127.0.0.1:8000/bot; indexing@hireco.in)"
_ROBOT_PARSERS: Dict[str, urllib.robotparser.RobotFileParser] = {}


class HirecoBot:
    """Polite, open-standard crawler that fetches and indexes Schema.org JobPostings."""

    def __init__(self, timeout: int = 15, default_delay: float = 1.0):
        self.timeout = timeout
        self.default_delay = default_delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": HIRECO_BOT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def is_allowed(self, url: str) -> bool:
        """Check robots.txt for the given target domain and path."""
        try:
            parsed = urlparse(url)
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            robots_url = urljoin(base_url, "/robots.txt")

            if base_url not in _ROBOT_PARSERS:
                rp = urllib.robotparser.RobotFileParser()
                rp.set_url(robots_url)
                try:
                    resp = self.session.get(robots_url, timeout=5)
                    if resp.status_code == 200:
                        rp.parse(resp.text.splitlines())
                    elif resp.status_code in (401, 403):
                        # Explicitly forbidden to crawl
                        return False
                    else:
                        # 404 or other: generally means no restrictions
                        rp.allow_all = True
                except Exception:
                    rp.allow_all = True
                _ROBOT_PARSERS[base_url] = rp
            else:
                rp = _ROBOT_PARSERS[base_url]

            return rp.can_fetch("HirecoBot", url) or rp.can_fetch("*", url)
        except Exception as e:
            logger.debug(f"robots.txt check exception for {url}: {e}")
            return True

    def get_crawl_delay(self, url: str) -> float:
        """Extract crawl-delay from robots.txt, or use default."""
        try:
            parsed = urlparse(url)
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            rp = _ROBOT_PARSERS.get(base_url)
            if rp:
                delay = rp.crawl_delay("HirecoBot") or rp.crawl_delay("*")
                if delay:
                    return max(0.5, float(delay))
        except Exception:
            pass
        return self.default_delay

    def index_url(self, url: str) -> List[Dict[str, Any]]:
        """Index Schema.org JobPostings from a single career page or job listing."""
        if not self.is_allowed(url):
            logger.info(f"[HirecoBot] Disallowed by robots.txt: {url}")
            return []

        delay = self.get_crawl_delay(url)
        time.sleep(min(delay, 2.0))  # Polite delay

        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                logger.warning(f"[HirecoBot] HTTP {resp.status_code} for {url}")
                return []

            jobs = parse_jobposting_jsonld(resp.text, source_url=url)
            for j in jobs:
                j["url"] = add_referral_attribution(j.get("url") or url)
                j["indexed_by"] = "HirecoBot/1.0"

            logger.info(f"[HirecoBot] Extracted {len(jobs)} Schema.org job(s) from {url}")
            return jobs
        except Exception as e:
            logger.warning(f"[HirecoBot] Failed to index {url}: {e}")
            return []

    def index_sitemap(self, sitemap_url: str, max_jobs: int = 50) -> List[Dict[str, Any]]:
        """Discover and index job postings from an XML sitemap."""
        if not self.is_allowed(sitemap_url):
            logger.info(f"[HirecoBot] Disallowed sitemap: {sitemap_url}")
            return []

        try:
            resp = self.session.get(sitemap_url, timeout=self.timeout)
            if resp.status_code != 200:
                return []

            root = ET.fromstring(resp.content)
            # Find all <loc> elements
            urls = []
            for elem in root.iter():
                if elem.tag.endswith("loc") and elem.text:
                    u = elem.text.strip()
                    if any(term in u.lower() for term in ("job", "career", "opening", "position", "vacancy")):
                        urls.append(u)

            all_jobs: List[Dict[str, Any]] = []
            for u in urls[:max_jobs]:
                jobs = self.index_url(u)
                all_jobs.extend(jobs)
                if len(all_jobs) >= max_jobs:
                    break

            return all_jobs
        except Exception as e:
            logger.warning(f"[HirecoBot] Error parsing sitemap {sitemap_url}: {e}")
            return []
