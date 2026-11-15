"""
Scrapers package.
"""
from .base import BaseScraper, APIScraper, HTMLScraper, ScraperContext, detect_ats_platform
from .greenhouse import GreenhouseScraper
from .lever import LeverScraper
from .workday import WorkdayScraper
from .generic import GenericScraper
from .browser_scraper import BrowserScraper, get_scraper_for_company

__all__ = [
    "BaseScraper",
    "APIScraper",
    "HTMLScraper",
    "ScraperContext",
    "detect_ats_platform",
    "GreenhouseScraper",
    "LeverScraper",
    "WorkdayScraper",
    "GenericScraper",
    "BrowserScraper",
    "get_scraper_for_company",
]