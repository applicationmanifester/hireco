"""
Celery Beat schedule for Hireco distributed ingestion.

Defines periodic tasks for scraping, indexing, and alerts.
"""
from celery.schedules import crontab

beat_schedule = {
    # Full ingestion every 30 minutes
    "ingest-all-sources-30min": {
        "task": "app.scrapers.tasks.ingest_all_sources",
        "schedule": 1800.0,  # 30 minutes
        "kwargs": {
            "limit_per_source": 500,
        },
        "options": {"queue": "ingest"},
    },
    # Search index refresh every hour — re-indexes all jobs from DB
    "refresh-search-index-hourly": {
        "task": "app.scrapers.tasks.index_new_jobs",
        "schedule": 3600.0,
        "options": {"queue": "search"},
    },
    # Daily deep scrape (all sources, higher limits)
    "daily-deep-scrape": {
        "task": "app.scrapers.tasks.ingest_all_sources",
        "schedule": crontab(hour=2, minute=0),  # 2:00 AM UTC
        "kwargs": {
            "limit_per_source": 2000,
        },
        "options": {"queue": "scrape"},
    },
}

timezone = "UTC"
