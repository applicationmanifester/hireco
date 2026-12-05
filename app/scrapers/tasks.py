"""
Distributed scraping tasks for Hireco using Celery.

Enables horizontal scaling of job ingestion across multiple worker nodes.
Each task scrapes one source and reports results back through the database
and search index.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from celery import Celery, Task
from celery.utils.log import get_task_logger

import asyncio

from app.config import settings
from app.circuit_breaker import BREAKERS_BY_SOURCE, CircuitBreakerError
from app.scrapers.aggregator import SCRAPERS, run_all
from app.search import ensure_search_index, index_jobs

logger = get_task_logger(__name__)

# ---------------------------------------------------------------------------
# Celery App
# ---------------------------------------------------------------------------

celery_app = Celery(
    "hireco_scraper",
    broker=settings.CELERY_BROKER_URL or settings.REDIS_URL,
    backend=settings.CELERY_RESULT_BACKEND or settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer=settings.CELERY_TASK_SERIALIZER,
    result_serializer=settings.CELERY_RESULT_SERIALIZER,
    accept_content=settings.CELERY_ACCEPT_CONTENT,
    timezone=settings.CELERY_TIMEZONE,
    worker_concurrency=settings.CELERY_WORKER_CONCURRENCY,
    task_acks_late=settings.CELERY_TASK_ACKS_LATE,
    task_reject_on_worker_lost=settings.CELERY_TASK_REJECT_ON_WORKER_LOST,
    task_routes={
        "app.scrapers.tasks.scrape_source": {"queue": "scrape"},
        "app.scrapers.tasks.ingest_all_sources": {"queue": "ingest"},
        "app.scrapers.tasks.index_new_jobs": {"queue": "search"},
    },
)


class BaseScrapeTask(Task):
    """Base task with retry and DB session handling."""
    autoretry_for = (Exception,)
    retry_kwargs = {"max_retries": 3, "countdown": 60}
    retry_backoff = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        logger.error(f"Task {self.name} [{task_id}] failed: {exc}")


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

@celery_app.task(bind=True, base=BaseScrapeTask, name="app.scrapers.tasks.scrape_source")
def scrape_source(
    self,
    source: str,
    query: str = "",
    location: str = "",
    job_type: str = "",
    work_mode: str = "",
    category: str = "",
    limit: int = 1000,
) -> Dict[str, Any]:
    """
    Scrape a single job source and return jobs.

    Runs in a Celery worker. Each source is isolated so one failure
    doesn't block others.
    """
    logger.info(f"[scrape_source] Starting {source} | query={query!r} limit={limit}")
    cls = SCRAPERS.get(source)
    if not cls:
        return {"source": source, "jobs": [], "error": "scraper not registered", "count": 0}

    breaker = BREAKERS_BY_SOURCE.get(source)

    def _scrape_sync():
        scraper = cls()
        return scraper.search(
            query=query,
            location=location,
            job_type=job_type,
            work_mode=work_mode,
            category=category,
            limit=limit,
        )

    try:
        if breaker is not None:
            # Run the sync scraper inside the async circuit breaker context
            jobs = asyncio.run(breaker.call(_scrape_sync))
        else:
            jobs = _scrape_sync()

        logger.info(f"[scrape_source] {source} returned {len(jobs)} jobs")
        return {
            "source": source,
            "jobs": jobs,
            "count": len(jobs),
            "error": None,
        }
    except CircuitBreakerError as exc:
        logger.warning(f"[scrape_source] {source} circuit OPEN — skipping scrape: {exc}")
        return {
            "source": source,
            "jobs": [],
            "count": 0,
            "error": f"circuit breaker open: {exc}",
        }
    except Exception as exc:
        logger.exception(f"[scrape_source] {source} failed: {exc}")
        return {
            "source": source,
            "jobs": [],
            "count": 0,
            "error": str(exc),
        }


@celery_app.task(bind=True, base=BaseScrapeTask, name="app.scrapers.tasks.ingest_all_sources")
def ingest_all_sources(
    self,
    query: str = "",
    location: str = "",
    job_type: str = "",
    work_mode: str = "",
    category: str = "",
    sources: Optional[List[str]] = None,
    limit_per_source: int = 1000,
) -> Dict[str, Any]:
    """
    Fan-out scrape across all sources in parallel using Celery groups.

    Returns aggregated results from all sources.
    """
    from celery import group

    active_sources = sources or list(SCRAPERS.keys())
    logger.info(f"[ingest_all_sources] Fanning out to {len(active_sources)} sources")

    job_group = group(
        scrape_source.s(
            source=s,
            query=query,
            location=location,
            job_type=job_type,
            work_mode=work_mode,
            category=category,
            limit=limit_per_source,
        )
        for s in active_sources
    )

    result = job_group.apply_async()
    # Wait for completion with a bounded timeout; do not block the worker
    # indefinitely. Partial results are returned if timeout occurs.
    try:
        results = result.get(timeout=60)
    except Exception as exc:
        logger.warning(f"[ingest_all_sources] Group timed out or failed: {exc}")
        # Try to get ready results
        try:
            results = [r.get(timeout=1) for r in result.children if r.ready()]
        except Exception:
            results = []

    all_jobs: List[Dict[str, Any]] = []
    per_source: Dict[str, int] = {}
    errors: Dict[str, str] = {}

    for r in results:
        if not r:
            continue
        src = r.get("source", "unknown")
        per_source[src] = r.get("count", 0)
        if r.get("error"):
            errors[src] = r["error"]
        all_jobs.extend(r.get("jobs", []))

    # Apply fuzzy deduplication across all sources
    from app.scrapers.dedup_service import deduplicate_jobs
    original_count = len(all_jobs)
    all_jobs = deduplicate_jobs(all_jobs, threshold=0.85)
    dedup_removed = original_count - len(all_jobs)
    if dedup_removed > 0:
        logger.info(f"[ingest_all_sources] Fuzzy deduplication removed {dedup_removed} duplicate jobs")

    logger.info(f"[ingest_all_sources] Total {len(all_jobs)} jobs from {len(per_source)} sources (after dedup)")

    # Index into search if available
    index_result = {"indexed": 0}
    if all_jobs and (settings.FEATURE_VECTOR_SEARCH or settings.MEILISEARCH_URL):
        try:
            ensure_search_index()
            index_jobs(all_jobs)
            index_result = {"indexed": len(all_jobs)}
        except Exception as exc:
            logger.warning(f"[ingest_all_sources] Search indexing skipped: {exc}")

    # Prune old scrape task records
    _prune_scrape_tasks(max_age_days=7)

    return {
        "total_jobs": len(all_jobs),
        "sources": per_source,
        "errors": errors,
        "indexed": index_result.get("indexed", 0),
    }


def _prune_scrape_tasks(max_age_days: int = 7) -> int:
    """Delete scrape task records older than max_age_days to bound DB growth.

    Returns the number of rows pruned.
    """
    from app.database_extensions import get_session_local, ScrapeTask
    from datetime import datetime, timezone, timedelta

    session = get_session_local()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        deleted = session.query(ScrapeTask).filter(
            ScrapeTask.created_at < cutoff
        ).delete(synchronize_session=False)
        session.commit()
        if deleted:
            logger.info("Scrape task retention: pruned %d rows older than %d days",
                        deleted, max_age_days)
        return deleted
    except Exception:
        logger.exception("scrape task retention pruning failed")
        session.rollback()
        return 0
    finally:
        session.close()


@celery_app.task(bind=True, base=BaseScrapeTask, name="app.scrapers.tasks.index_new_jobs")
def index_new_jobs(
    self,
    jobs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Index a batch of new jobs into Meilisearch.
    
    When called without jobs (e.g., from Celery Beat), re-indexes all jobs
    from the SQLite database.
    """
    try:
        ensure_search_index()
        if jobs is None:
            # Re-index all jobs from the ingested_jobs SQLite table
            from app.ingest import search_stored
            jobs = search_stored(limit=1000000)
        ok = index_jobs(jobs)
        return {"indexed": len(jobs) if ok else 0, "ok": ok}
    except Exception as exc:
        logger.exception(f"[index_new_jobs] failed: {exc}")
        return {"indexed": 0, "ok": False, "error": str(exc)}


@celery_app.task(name="app.scrapers.tasks.periodic_ingest")
def periodic_ingest() -> Dict[str, Any]:
    """Periodic task to re-ingest all sources (called by Celery Beat)."""
    return ingest_all_sources.apply(
        args=(),
        kwargs={"limit_per_source": 500},
    ).get()


@celery_app.task(name="app.scrapers.tasks.refresh_jobs")
def refresh_jobs(limit: int = 1000) -> Dict[str, Any]:
    """Periodic task to refresh job URLs and mark expired ones (called by Celery Beat)."""
    from app.scrapers.job_refresh import run_job_refresh_sync
    return run_job_refresh_sync(limit=limit)


__all__ = [
    "celery_app",
    "scrape_source",
    "ingest_all_sources",
    "index_new_jobs",
    "periodic_ingest",
    "refresh_jobs",
    "BaseScrapeTask",
]
