"""Ingestion / scraping orchestration routes extracted from main.py.

Handles scraper status, manual runs, and cleanup triggers.
Protected by circuit breakers per source to avoid cascading failures.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse

from app.circuit_breaker import BREAKERS_BY_SOURCE
from app.dependencies import get_db

logger = logging.getLogger("hireco.api.ingest")

router = APIRouter(prefix="/api/ingest", tags=["ingestion"])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/status", summary="Get scraper pipeline status")
async def ingest_status():
    """Return current status of all scraper sources and circuit breakers."""
    breaker_status = {
        name: {
            "state": breaker.state.value,
            "failure_count": breaker.failure_count,
        }
        for name, breaker in BREAKERS_BY_SOURCE.items()
    }
    return {
        "sources": breaker_status,
        "message": "Use /api/ingest/run/{source} to trigger a scrape.",
    }


@router.post("/run/{source}", summary="Trigger a manual scrape run")
async def run_scraper(
    source: str,
    background_tasks: BackgroundTasks,
    limit: int = 50,
):
    """Manually trigger a scrape for a given source (indeed, linkedin, naukri, etc.)."""
    if source not in BREAKERS_BY_SOURCE:
        raise HTTPException(status_code=400, detail=f"Unknown source: {source}")

    breaker = BREAKERS_BY_SOURCE[source]

    async def _run():
        try:
            async with breaker.call():
                # Import lazily to avoid circular imports
                from app.scrapers.fetch_algorithm import run_source_scrape

                result = await run_source_scrape(source=source, limit=limit)
                logger.info("Scrape completed for %s: %s", source, result)
                return result
        except Exception as exc:
            logger.exception("Scrape failed for %s: %s", source, exc)
            raise

    background_tasks.add_task(_run)
    return {
        "status": "started",
        "source": source,
        "circuit_state": breaker.state.value,
        "message": f"Scrape for {source} running in background.",
    }


@router.post("/cleanup", summary="Run deduplication and stale-job cleanup")
async def run_cleanup(
    background_tasks: BackgroundTasks,
    older_than_days: int = 30,
):
    """Run deduplication and remove stale job postings."""
    from app.db import cleanup_stale_jobs

    background_tasks.add_task(cleanup_stale_jobs, older_than_days=older_than_days)
    return {
        "status": "started",
        "message": f"Cleanup for jobs older than {older_than_days} days running.",
    }
