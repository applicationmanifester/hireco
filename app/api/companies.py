"""Company API and HTML routes extracted from main.py.

Handles company profiles, company members, and company-specific job listings.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse

from app.dependencies import get_db

logger = logging.getLogger("hireco.api.companies")

router = APIRouter(prefix="/api/companies", tags=["companies"])


# ---------------------------------------------------------------------------
# HTML Routes
# ---------------------------------------------------------------------------

@router.get("/{company_name}", response_class=HTMLResponse, include_in_schema=False)
async def company_page(request, company_name: str):
    """Render company page with its jobs."""
    from app.middleware import templates
    return templates.TemplateResponse("company.html", {"request": request, "company_name": company_name})


# ---------------------------------------------------------------------------
# JSON API Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=list[dict], summary="List all companies")
async def list_companies(
    limit: int = Query(50, ge=1, le=200),
    db=Depends(get_db),
):
    """List companies with job counts."""
    from app.db import get_companies_with_counts

    return get_companies_with_counts(db=db, limit=limit)


@router.get("/{company_name}/jobs", response_model=dict, summary="Get jobs for a company")
async def get_company_jobs(
    company_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db=Depends(get_db),
):
    """Get paginated jobs posted by a specific company."""
    from app.db import get_jobs_by_company

    jobs, total = get_jobs_by_company(
        db=db,
        company_name=company_name,
        page=page,
        page_size=page_size,
    )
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
    db=Depends(get_db),
):
    """Get team members listed for a company."""
    from app.db import get_company_members as db_get_members

    return db_get_members(db=db, company_name=company_name)
