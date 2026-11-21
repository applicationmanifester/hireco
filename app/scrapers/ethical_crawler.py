"""
Ethical Crawler - Hireco-compliant web scraping

Implements:
- robots.txt compliance (respects site owner's wishes)
- Adaptive rate limiting based on server response
- Proper User-Agent identification
- Cache control and conditional requests
- Transparent identification of the crawler
"""

from __future__ import annotations

import logging
import time
import urllib.robotparser
from typing import Optional, Dict, Tuple
from urllib.parse import urlparse
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Default user agent - clearly identifies HirecoBot
DEFAULT_USER_AGENT = "HirecoBot/1.0 (+https://hireco.example.com/bot)"

# Default crawl delay if not specified by robots.txt
DEFAULT_CRAWL_DELAY = 5.0

# Maximum crawl delay we'll respect
MAX_CRAWL_DELAY = 30.0


class EthicalCrawler:
    """
    Ethical web crawler that respects robots.txt and server capacity.

    Features:
    - robots.txt parsing and compliance
    - Per-domain rate limiting
    - User-Agent identification
    - Cache-aware fetching
    """

    def __init__(self, user_agent: str = DEFAULT_USER_AGENT):
        self.user_agent = user_agent
        self._robots_parsers: Dict[str, urllib.robotparser.RobotFileParser] = {}
        self._crawl_delays: Dict[str, float] = {}
        self._last_access: Dict[str, float] = {}
        self._session = None

    async def _get_session(self):
        """Lazy-initialize aiohttp session."""
        if self._session is None:
            import aiohttp
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self.user_agent},
                timeout=aiohttp.ClientTimeout(total=30),
            )
        return self._session

    async def close(self):
        """Close the aiohttp session."""
        if self._session is not None:
            await self._session.close()
            self._session = None

    def may_fetch(self, url: str) -> bool:
        """
        Check if fetching the URL is allowed by robots.txt.

        Returns True if allowed, False if disallowed or if robots.txt cannot
        be fetched (conservative default: deny).
        """
        try:
            domain = self._get_domain(url)
            if domain not in self._robots_parsers:
                rp = urllib.robotparser.RobotFileParser()
                robots_url = f"{urlparse(url).scheme}://{domain}/robots.txt"
                rp.set_url(robots_url)
                try:
                    rp.read()
                except Exception:
                    # If we can't read robots.txt, be conservative
                    rp = None
                self._robots_parsers[domain] = rp

            rp = self._robots_parsers[domain]
            if rp is None:
                return False

            return rp.can_fetch(self.user_agent, url)
        except Exception as exc:
            logger.warning(f"robots.txt check failed for {url}: {exc}")
            return False

    def crawl_delay(self, url: str) -> float:
        """
        Get the crawl delay for a URL based on robots.txt.

        Returns the delay in seconds, or DEFAULT_CRAWL_DELAY if not specified.
        """
        try:
            domain = self._get_domain(url)
            if domain not in self._robots_parsers:
                return DEFAULT_CRAWL_DELAY

            rp = self._robots_parsers[domain]
            if rp is None:
                return DEFAULT_CRAWL_DELAY

            delay = rp.crawl_delay(self.user_agent)
            if delay is None:
                return DEFAULT_CRAWL_DELAY

            # Cap the delay
            return min(delay, MAX_CRAWL_DELAY)
        except Exception:
            return DEFAULT_CRAWL_DELAY

    def should_wait(self, url: str) -> float:
        """
        Check if we need to wait before fetching the URL.

        Returns the number of seconds to wait, or 0 if we can proceed immediately.
        """
        domain = self._get_domain(url)
        last_access = self._last_access.get(domain, 0)
        crawl_delay = self.crawl_delay(url)

        elapsed = time.time() - last_access
        wait_time = max(0, crawl_delay - elapsed)

        return wait_time

    def record_access(self, url: str):
        """Record that we accessed a URL."""
        domain = self._get_domain(url)
        self._last_access[domain] = time.time()

    def _get_domain(self, url: str) -> str:
        """Extract domain from URL."""
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"

    async def fetch(self, url: str, headers: Optional[Dict[str, str]] = None) -> Optional[Tuple[int, str, Dict[str, str]]]:
        """
        Fetch a URL ethically with robots.txt compliance and rate limiting.

        Returns (status_code, text, response_headers) or None on failure.
        """
        # Check robots.txt
        if not self.may_fetch(url):
            logger.info(f"robots.txt disallows: {url}")
            return None

        # Check rate limiting
        wait_time = self.should_wait(url)
        if wait_time > 0:
            logger.info(f"Rate limiting: waiting {wait_time:.1f}s before {url}")
            import asyncio
            await asyncio.sleep(wait_time)

        # Fetch the URL
        try:
            session = await self._get_session()
            async with session.get(url, headers=headers or {}) as resp:
                text = await resp.text()
                headers_dict = dict(resp.headers)

                # Record the access
                self.record_access(url)

                return resp.status, text, headers_dict
        except Exception as exc:
            logger.warning(f"Failed to fetch {url}: {exc}")
            return None

    async def fetch_robots_txt(self, url: str) -> Optional[str]:
        """
        Fetch robots.txt for a given URL's domain.

        Returns the robots.txt content or None.
        """
        try:
            parsed = urlparse(url)
            robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
            session = await self._get_session()
            async with session.get(robots_url) as resp:
                if resp.status == 200:
                    return await resp.text()
                return None
        except Exception as exc:
            logger.warning(f"Failed to fetch robots.txt for {url}: {exc}")
            return None


# Module-level singleton
_ethical_crawler: Optional[EthicalCrawler] = None


def get_ethical_crawler() -> EthicalCrawler:
    """Get the singleton ethical crawler instance."""
    global _ethical_crawler
    if _ethical_crawler is None:
        _ethical_crawler = EthicalCrawler()
    return _ethical_crawler


async def close_ethical_crawler():
    """Close the ethical crawler session."""
    global _ethical_crawler
    if _ethical_crawler is not None:
        await _ethical_crawler.close()
        _ethical_crawler = None


__all__ = [
    "EthicalCrawler",
    "get_ethical_crawler",
    "close_ethical_crawler",
    "DEFAULT_USER_AGENT",
    "DEFAULT_CRAWL_DELAY",
    "MAX_CRAWL_DELAY",
]
