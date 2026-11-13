"""
Scrapers package.
"""
from .base import BaseScraper, APIScraper, HTMLScraper, BrowserScraper, ScraperContext, detect_ats_platform, get_scraper_for_company
from .greenhouse import GreenhouseScraper
from .lever import LeverScraper
from .workday import WorkdayScraper
from .generic import GenericScraper

__all__ = [
    "BaseScraper",
    "APIScraper",
    "HTMLScraper",
    "BrowserScraper",
    "ScraperContext",
    "detect_ats_platform",
    "get_scraper_for_company",
    "GreenhouseScraper",
    "LeverScraper",
    "WorkdayScraper",
    "GenericScraper",
]