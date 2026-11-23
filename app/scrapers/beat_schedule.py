"""
Celery Beat schedule for Hireco distributed ingestion.

Defines periodic tasks for scraping, indexing, and alerts.
"""
from celery.schedules import crontab

beat_schedule = {
    # Full ingestion every 30 minutes — increased limit for higher job volume
    "ingest-all-sources-30min": {
        "task": "app.scrapers.tasks.ingest_all_sources",
        "schedule": 1800.0,  # 30 minutes
        "kwargs": {
            "limit_per_source": 1500,
        },
        "options": {"queue": "ingest"},
    },
    # Mid-day deep scrape for peak job posting hours
    "midday-deep-scrape": {
        "task": "app.scrapers.tasks.ingest_all_sources",
        "schedule": crontab(hour=12, minute=0),  # 12:00 PM UTC
        "kwargs": {
            "limit_per_source": 1500,
        },
        "options": {"queue": "scrape"},
    },
    # Search index refresh every hour — re-indexes all jobs from DB
    "refresh-search-index-hourly": {
        "task": "app.scrapers.tasks.index_new_jobs",
        "schedule": 3600.0,
        "options": {"queue": "search"},
    },
    # Daily deep scrape (all sources, higher limits) at 2 AM UTC
    "daily-deep-scrape": {
        "task": "app.scrapers.tasks.ingest_all_sources",
        "schedule": crontab(hour=2, minute=0),  # 2:00 AM UTC
        "kwargs": {
            "limit_per_source": 3000,
        },
        "options": {"queue": "scrape"},
    },
    # Job refresh - check active jobs for expiration every 6 hours
    "job-refresh-6h": {
        "task": "app.scrapers.tasks.refresh_jobs",
        "schedule": 21600.0,  # 6 hours
        "kwargs": {
            "limit": 1000,
        },
        "options": {"queue": "maintenance"},
    },
}

timezone = "UTC"
