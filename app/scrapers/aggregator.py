from typing import List, Tuple
from .indeed import IndeedScraper
from .linkedin import LinkedInScraper
from .naukri import NaukriScraper
from .companies import CompanySitesScraper
from .boards import SCRAPERS as BOARD_SCRAPERS
from .extra_boards import (WorkingNomadsScraper, SkipTheDriveScraper,
                           JobspressoScraper)
from .ats import ATSScraper
from .cutshort import CutShortScraper
from .internshala import InternshalaScraper
from .foundit import FounditScraper
from .freshersworld import FreshersworldScraper
from .ncs import NCSScraper
from .rss_feeds import RSSFeedScraper
from .shine import ShineScraper
from .glassdoor import GlassdoorScraper
from .currency_markets import CurrencyMarketScraper
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging

logger = logging.getLogger(__name__)

SCRAPERS = {
    "indeed": IndeedScraper,
    "linkedin": LinkedInScraper,
    "naukri": NaukriScraper,
    "companies": CompanySitesScraper,
    **BOARD_SCRAPERS,  # remoteok, remotive, arbeitnow, jobicy, weworkremotely,
                       # hackernews, himalayas, pythonorg, landingjobs, eurojobs
    "workingnomads": WorkingNomadsScraper,
    "skipthedrive": SkipTheDriveScraper,
    "jobspresso": JobspressoScraper,
    "ats": ATSScraper,
    "freshersworld": FreshersworldScraper,
    "internshala": InternshalaScraper,
    "cutshort": CutShortScraper,
    "foundit": FounditScraper,
    "ncs": NCSScraper,
    "rss": RSSFeedScraper,
    "shine": ShineScraper,
    "glassdoor": GlassdoorScraper,
    "currency_markets": CurrencyMarketScraper,
}

# ---------------------------------------------------------------------------
# Broad UI categories (used by filters, UI pills, category pages)
# These map 1:1 to the aggregator's historic CATEGORIES list.
# ---------------------------------------------------------------------------
CATEGORIES = [
    "engineering", "design", "data", "marketing", "sales",
    "hr", "operations", "customer support",
    "product", "finance", "healthcare", "legal", "education",
    "logistics", "manufacturing", "consulting", "web3-crypto",
    "devrel-sales", "customer-success", "research-science", "other",
]

# Granular sub-categories used by the categorizer (app/categorizer.py).
# Each broad category maps to one or more granular sub-categories.
CATEGORY_SUBCATEGORIES = {
    "engineering": [
        "software-development", "frontend", "backend", "fullstack",
        "mobile", "devops-cloud", "qa-testing",
    ],
    "data": ["data-science", "data-analytics", "machine-learning"],
    "product": ["product-management"],
    "design": ["design-ux"],
    "marketing": ["marketing"],
    "sales": ["sales-bd"],
    "finance": ["finance-accounting"],
    "hr": ["hr-recruitment"],
    "operations": ["operations"],
    "customer support": ["customer-support"],
    "healthcare": ["healthcare"],
    "legal": ["legal"],
    "education": ["education"],
    "logistics": ["logistics"],
    "manufacturing": ["manufacturing"],
    "consulting": ["consulting"],
    "web3-crypto": ["web3-crypto"],
    "devrel-sales": ["devrel-sales"],
    "customer-success": ["customer-success"],
    "research-science": ["research-science"],
    "other": ["other"],
}

# Reverse: granular -> broad
_CATEGORY_GRANULAR_TO_BROAD: dict = {}
for _broad, _subs in CATEGORY_SUBCATEGORIES.items():
    for _sub in _subs:
        _CATEGORY_GRANULAR_TO_BROAD[_sub] = _broad


def broad_category(granular: str) -> str:
    """Map a granular categorizer category to a broad aggregator category."""
    return _CATEGORY_GRANULAR_TO_BROAD.get(granular, "other")


def granular_categories_for(broad: str) -> List[str]:
    """Return all granular sub-categories under a broad category."""
    return list(CATEGORY_SUBCATEGORIES.get(broad, ["other"]))


JOB_TYPES = ["full-time", "part-time", "contract", "internship"]
WORK_MODES = ["remote", "onsite", "hybrid"]
SENIORITY_LEVELS = ["intern", "entry", "junior", "mid", "senior",
                    "lead", "staff", "principal", "director", "vp", "head"]
SENIORITY_LABELS = {
    "intern": "Internship",
    "entry": "Entry Level",
    "junior": "Junior",
    "mid": "Mid Level",
    "senior": "Senior",
    "lead": "Lead",
    "staff": "Staff",
    "principal": "Principal",
    "director": "Director",
    "vp": "Vice President",
    "head": "Head of",
}

LOCATIONS_SUGGESTIONS = [
    "India", "Remote", "United States", "United Kingdom", "Canada",
    "Germany", "Australia", "Singapore", "Bangalore", "Hyderabad",
    "Pune", "Mumbai", "Chennai", "Gurgaon", "Noida", "Jaipur",
    "Kochi", "Coimbatore", "Indore", "Ahmedabad", "Kolkata",
    "Dubai", "Singapore", "London", "Toronto", "Berlin",
    "Europe", "Asia-Pacific",
    # Tier-2 Indian cities for expanded coverage
    "Delhi", "Chandigarh", "Lucknow", "Bhopal", "Surat", "Nagpur",
    "Visakhapatnam", "Vadodara", "Thiruvananthapuram", "Mysore",
    "Vijayawada", "Madurai", "Coimbatore", "Jodhpur", "Raipur",
    "Guwahati", "Patna", "Ranchi", "Bhubaneswar", "Mangalore",
    # International tech hubs
    "San Francisco", "New York", "Seattle", "Austin", "Boston",
    "Amsterdam", "Paris", "Stockholm", "Copenhagen", "Zurich",
    "Tel Aviv", "Tokyo", "Seoul", "Sydney", "Melbourne",
    "Vancouver", "Montreal", "Berlin", "Munich", "Frankfurt",
    "Dublin", "Lisbon", "Barcelona", "Madrid", "Warsaw",
    "Prague", "Vienna", "Helsinki", "Oslo", "Copenhagen",
    # Additional high-value currency markets
    "Switzerland", "United Arab Emirates", "Japan", "New Zealand",
    "Hong Kong", "Kuwait", "Bahrain", "Oman", "Jordan", "Qatar",
    "Saudi Arabia", "France", "Ireland", "Netherlands", "Sweden",
    "Norway", "Denmark", "Eurozone", "Geneva", "Zurich", "Dubai",
    "Tokyo", "Auckland", "Hong Kong", "Kuwait City", "Manama",
    "Muscat", "Amman", "Doha", "Riyadh", "Jeddah", "Copenhagen",
]
LOCATIONS_SUGGESTIONS = list(dict.fromkeys(LOCATIONS_SUGGESTIONS))

SOURCE_LABELS = {
    "indeed": "Indeed",
    "linkedin": "LinkedIn",
    "naukri": "Naukri",
    "employer": "Direct Posting",
    "companies": "Company Career Sites",
    "ats": "Greenhouse / Lever / Ashby ATS",
    "remoteok": "RemoteOK",
    "remotive": "Remotive",
    "arbeitnow": "Arbeitnow",
    "jobicy": "Jobicy",
    "weworkremotely": "We Work Remotely",
    "hackernews": "HN Who Is Hiring",
    "himalayas": "Himalayas",
    "pythonorg": "Python.org Jobs",
    "landingjobs": "Landing.jobs",
    "eurojobs": "EuroJobs",
    "workingnomads": "Working Nomads",
    "skipthedrive": "SkipTheDrive",
    "jobspresso": "Jobspresso",
    "freshersworld": "Freshersworld",
    "internshala": "Internshala",
    "cutshort": "CutShort",
    "foundit": "Foundit",
    "ncs": "NCS",
    "rss": "RSS Feeds",
    "shine": "Shine.com",
    "glassdoor": "Glassdoor",
    "currency_markets": "International Currency Market ATS Feeds",
    "demo": "Demo",
}


def run_all(query="", location="", job_type="", work_mode="", category="", limit=500, sources=None, page=1, per_page=20):
    """Run all scrapers and return (jobs_list, total_count)."""
    all_jobs = []

    if sources is None:
        active_sources = list(SCRAPERS.keys())
    else:
        active_sources = sources

    def _run_source(name: str):
        cls = SCRAPERS.get(name)
        if not cls:
            return name, []
        try:
            scraper = cls()
            jobs = scraper.search(
                query=query, location=location, job_type=job_type,
                work_mode=work_mode, category=category, limit=limit
            )
            logger.info("%s returned %d jobs" % (name, len(jobs)))
            return name, jobs
        except Exception as e:
            logger.error("Scraper %s failed: %s" % (name, e))
            return name, []

    # Fetch sources concurrently — LinkedIn alone can take seconds.
    live = active_sources
    results = {}
    if live:
        with ThreadPoolExecutor(max_workers=min(10, len(live))) as pool:
            futures = {pool.submit(_run_source, n): n for n in live}
            for fut in as_completed(futures):
                name, jobs = fut.result()
                results[name] = jobs
    for name in live:  # keep insertion order
        all_jobs.extend(results.get(name, []))

    seen = set()
    unique = []
    for j in all_jobs:
        jid = j.get("id")
        if jid and jid not in seen:
            seen.add(jid)
            unique.append(j)

    # Interleave round-robin by source so no single source dominates page 1
    by_source = {}
    for j in unique:
        by_source.setdefault(j.get("source", ""), []).append(j)
    buckets = list(by_source.values())
    interleaved = []
    while any(buckets):
        for bucket in buckets:
            if bucket:
                interleaved.append(bucket.pop(0))

    return interleaved[:limit], len(interleaved)
