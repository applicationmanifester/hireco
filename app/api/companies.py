"""Company API and HTML routes extracted from main.py.

Handles company profiles, company members, and company-specific job listings.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

logger = logging.getLogger("hireco.api.companies")

router = APIRouter(prefix="/api/companies", tags=["companies"])


# ---------------------------------------------------------------------------
# HTML Routes
# ---------------------------------------------------------------------------

@router.get("/{company_name}", include_in_schema=False)
async def company_page(company_name: str):
    """Route legacy company URLs to the app's canonical company page."""
    from urllib.parse import quote
    return RedirectResponse(f"/company/{quote(company_name, safe='')}", status_code=307)


# ---------------------------------------------------------------------------
# JSON API Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=list[dict], summary="List all companies")
async def list_companies(
    limit: int = Query(50, ge=1, le=200),
):
    """List companies with job counts."""
    import app.main as main
    jobs, _ = main.get_filtered_jobs(limit=1_000_000)
    grouped = {}
    for job in jobs:
        name = (job.get("company") or "").strip()
        if name:
            grouped[name] = grouped.get(name, 0) + 1
    return [{"name": name, "jobs": count, "count": count}
            for name, count in sorted(grouped.items(), key=lambda item: (-item[1], item[0].casefold()))[:limit]]


@router.get("/{company_name}/jobs", response_model=dict, summary="Get jobs for a company")
async def get_company_jobs(
    company_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Get paginated jobs posted by a specific company."""
    import app.main as main
    all_jobs, _ = main.get_filtered_jobs(limit=1_000_000)
    jobs = [job for job in all_jobs if (job.get("company") or "").casefold() == company_name.casefold()]
    total = len(jobs)
    jobs = jobs[(page - 1) * page_size:page * page_size]
    return {
        "company": company_name,
        "jobs": jobs,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": page * page_size < total,
    }


@router.get("/{company_name}/members", response_model=list[dict], summary="Get company members")
async def get_company_members(
    company_name: str,
):
    """Get team members listed for a company."""
    import app.db as db
    conn = db._connect()
    try:
        row = conn.execute(
            "SELECT id FROM companies WHERE LOWER(name) = LOWER(?) OR LOWER(slug) = LOWER(?) LIMIT 1",
            (company_name, company_name),
        ).fetchone()
    finally:
        conn.close()
    return db.get_company_members(row["id"]) if row else []
