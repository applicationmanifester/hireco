from typing import List, Tuple
from .indeed import IndeedScraper
from .linkedin import LinkedInScraper
from .naukri import NaukriScraper
from .companies import CompanySitesScraper
from .boards import SCRAPERS as BOARD_SCRAPERS
from .extra_boards import (WorkingNomadsScraper, SkipTheDriveScraper,
                           JobspressoScraper)
from .ats import ATSScraper
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging

logger = logging.getLogger(__name__)

SCRAPERS = {
    "indeed": IndeedScraper,
    "linkedin": LinkedInScraper,
    "naukri": NaukriScraper,
    "companies": CompanySitesScraper,
    **BOARD_SCRAPERS,  # remoteok, remotive, arbeitnow, jobicy, weworkremotely, hackernews
    "workingnomads": WorkingNomadsScraper,
    "skipthedrive": SkipTheDriveScraper,
    "jobspresso": JobspressoScraper,
    "ats": ATSScraper,
}
JOB_TYPES = ["full-time", "part-time", "contract", "internship"]
WORK_MODES = ["remote", "onsite", "hybrid"]
CATEGORIES = [
    "engineering", "design", "data", "marketing", "sales",
    "hr", "operations", "customer support",
    "product", "finance", "healthcare", "legal", "education",
    "logistics", "manufacturing", "consulting", "other"
]
LOCATIONS_SUGGESTIONS = [
    "India", "Remote", "United States", "United Kingdom", "Canada",
    "Germany", "Australia", "Singapore", "Bangalore"
]


def run_all(query="", location="", job_type="", work_mode="", category="", limit=20, sources=None, page=1, per_page=20):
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
