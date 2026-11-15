"""
Scrapers package with all ATS platform scrapers.
"""
from .base import (
    BaseScraper, 
    ScraperFactory, 
    ProxyManager, 
    CaptchaSolver, 
    RateLimiter,
    AntiDetection,
    BrowserType,
    ProxyInfo,
    ScraperMetrics,
)
from .greenhouse import GreenhouseScraper
from .lever import LeverScraper
from .workday import WorkdayScraper
from .generic import GenericScraper

# Import all to register them
from . import greenhouse, lever, workday, generic

__all__ = [
    "BaseScraper",
    "ScraperFactory",
    "ProxyManager",
    "CaptchaSolver",
    "RateLimiter",
    "AntiDetection",
    "BrowserType",
    "ProxyInfo",
    "ScraperMetrics",
    "GreenhouseScraper",
    "LeverScraper",
    "WorkdayScraper",
    "GenericScraper",
]


def get_scraper_for_company(
    company,
    scraping_config,
    browser_config,
    proxy_config,
    captcha_config,
    rate_limit_config,
):
    """Factory function to create appropriate scraper for a company."""
    return ScraperFactory.create(
        company,
        scraping_config,
        browser_config,
        proxy_config,
        captcha_config,
        rate_limit_config,
    )