"""Scraper package for Hireco."""

from .aggregator import (
    run_all,
    SCRAPERS,
    CATEGORIES,
    JOB_TYPES,
    WORK_MODES,
    SENIORITY_LEVELS,
    SENIORITY_LABELS,
    LOCATIONS_SUGGESTIONS,
    SOURCE_LABELS,
)

from .dedup_service import JobDeduplicator, deduplicate_jobs
from .job_refresh import JobRefresher, run_job_refresh, run_job_refresh_sync
from .employer_api import router as employer_api_router

__all__ = [
    "run_all",
    "SCRAPERS",
    "CATEGORIES",
    "JOB_TYPES",
    "WORK_MODES",
    "SENIORITY_LEVELS",
    "SENIORITY_LABELS",
    "LOCATIONS_SUGGESTIONS",
    "SOURCE_LABELS",
    "JobDeduplicator",
    "deduplicate_jobs",
    "JobRefresher",
    "run_job_refresh",
    "run_job_refresh_sync",
    "employer_api_router",
]
