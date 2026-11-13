"""
Job Scraper - A modular, scalable job listing scraper for company career portals.

Supports major ATS platforms:
- Greenhouse.io (API)
- Lever.co (API)
- Workday (GraphQL)
- iCIMS, SmartRecruiters, BambooHR, Jobvite, Taleo, etc. (HTML)

Features:
- Async/await for high performance
- Rate limiting and retry logic
- Automatic ATS detection
- Deduplication
- Multiple output formats
- Extensible scraper architecture
"""

from .config import ScraperConfig, get_config, ATS_PATTERNS, KNOWN_CAREER_URLS
from .models import (
    Job, Company, Location, Salary,
    JobSource, JobType, ExperienceLevel,
    ScrapingResult,
)
from .orchestrator import JobScraperOrchestrator, run_scraper
from .scrapers.base import BaseScraper, detect_ats_platform
from .scrapers.greenhouse import GreenhouseScraper
from .scrapers.lever import LeverScraper
from .scrapers.workday import WorkdayScraper
from .scrapers.generic import GenericScraper

__version__ = "1.0.0"
__all__ = [
    "ScraperConfig",
    "get_config",
    "ATS_PATTERNS",
    "KNOWN_CAREER_URLS",
    "Job",
    "Company",
    "Location",
    "Salary",
    "JobSource",
    "JobType",
    "ExperienceLevel",
    "ScrapingResult",
    "JobScraperOrchestrator",
    "run_scraper",
    "BaseScraper",
    "detect_ats_platform",
    "GreenhouseScraper",
    "LeverScraper",
    "WorkdayScraper",
    "GenericScraper",
]