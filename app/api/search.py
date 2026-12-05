"""Full-text search API routes extracted from main.py.

Integrates Meilisearch for faceted job search with filtering and ranking.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_db

logger = logging.getLogger("hireco.api.search")

router = APIRouter(prefix="/api/search", tags=["search"])


@router.get("", response_model=dict, summary="Full-text job search via Meilisearch")
async def search(
    q: str = Query(..., min_length=1),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Search jobs using Meilisearch full-text index with faceted filters."""
    try:
        from app.indexing.meilisearch_client import search_jobs as ms_search

        results = ms_search(
            query=q,
            location=location,
            job_type=job_type,
            work_mode=work_mode,
            page=page,
            page_size=page_size,
        )
        return results
    except ImportError:
        # Fallback to database-backed search if Meilisearch client unavailable
        from app.db import search_jobs as db_search
        results, total = db_search(query=q, location=location, page=page, page_size=page_size)
        return {"results": results, "total": total, "query": q}


@router.get("/facets", response_model=dict, summary="Search facets")
async def get_facets():
    """Return available facet values for search filtering."""
    try:
        from app.indexing.meilisearch_client import get_facets as ms_facets

        return ms_facets()
    except ImportError:
        return {
            "job_types": ["full-time", "part-time", "contract", "internship"],
            "work_modes": ["remote", "hybrid", "onsite"],
            "locations": [],
        }


@router.post("/reindex", summary="Reindex jobs into Meilisearch")
async def reindex_jobs():
    """Trigger a full reindex of all jobs into Meilisearch."""
    try:
        from app.indexing.meilisearch_client import reindex_all

        count = reindex_all()
        return {"status": "reindexed", "count": count}
    except ImportError:
        return {"status": "skipped", "reason": "meilisearch_client not available"}
