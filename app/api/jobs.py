"""Job API and HTML routes extracted from main.py.

Handles:
- HTML: home, job detail, company page, category page, salaries page
- API: /api/jobs, /api/jobs/{id}, /api/jobs/search, export_jobs
- Companies & categories listings
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from app.dependencies import get_db
from app.db_models import Job as JobModel
from app.middleware import templates

logger = logging.getLogger("hireco.api.jobs")

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


# ---------------------------------------------------------------------------
# HTML Routes
# ---------------------------------------------------------------------------

@router.get("/home", response_class=HTMLResponse, include_in_schema=False)
async def home(request: Request, db=Depends(get_db)):
    """Render the homepage with featured jobs."""
    return templates.TemplateResponse("index.html", {"request": request})


@router.get("/jobs/{job_id}", response_class=HTMLResponse, include_in_schema=False)
async def job_detail(request: Request, job_id: str, db=Depends(get_db)):
    """Render a single job detail page."""
    return templates.TemplateResponse("job_detail.html", {"request": request, "job_id": job_id})


@router.get("/company/{company_name}", response_class=HTMLResponse, include_in_schema=False)
async def company_page(request: Request, company_name: str, db=Depends(get_db)):
    """Render a company page with its jobs."""
    return templates.TemplateResponse("company.html", {"request": request, "company_name": company_name})


@router.get("/category/{category_name}", response_class=HTMLResponse, include_in_schema=False)
async def category_page(request: Request, category_name: str, db=Depends(get_db)):
    """Render a category page with filtered jobs."""
    return templates.TemplateResponse("category.html", {"request": request, "category_name": category_name})


@router.get("/salaries", response_class=HTMLResponse, include_in_schema=False)
async def salaries_page(request: Request, db=Depends(get_db)):
    """Render the salaries explorer page."""
    return templates.TemplateResponse("salaries.html", {"request": request})


# ---------------------------------------------------------------------------
# JSON API Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=dict, summary="List/search jobs")
async def list_jobs(
    request: Request,
    q: Optional[str] = Query(None, description="Search query"),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db=Depends(get_db),
):
    """List jobs with optional filtering and pagination."""
    # Delegate to existing db layer functions
    from app.db import get_filtered_jobs

    jobs, total = get_filtered_jobs(
        db=db,
        query=q,
        location=location,
        job_type=job_type,
        work_mode=work_mode,
        page=page,
        page_size=page_size,
    )
    return {
        "jobs": jobs,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": page * page_size < total,
    }


@router.get("/search", response_model=dict, summary="Full-text job search")
async def search_jobs(
    q: str = Query(..., min_length=1),
    location: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db=Depends(get_db),
):
    """Full-text search across job titles and descriptions."""
    from app.db import search_jobs as db_search_jobs

    results, total = db_search_jobs(
        db=db,
        query=q,
        location=location,
        page=page,
        page_size=page_size,
    )
    return {"results": results, "total": total, "query": q}


@router.get("/export", response_class=StreamingResponse, summary="Export jobs as CSV")
async def export_jobs(
    q: Optional[str] = Query(None),
    location: Optional[str] = Query(None),
    db=Depends(get_db),
):
    """Export filtered jobs as a CSV download."""
    from app.db import export_jobs_csv

    csv_content = export_jobs_csv(db=db, query=q, location=location)
    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="jobs.csv"'},
    )


@router.get("/sources", response_model=list[dict], summary="List job sources")
async def list_sources(db=Depends(get_db)):
    """List all active job sources with counts."""
    from app.db import get_sources_with_counts

    return get_sources_with_counts(db=db)


@router.get("/companies", response_model=list[dict], summary="List companies")
async def list_companies(
    limit: int = Query(50, ge=1, le=200),
    db=Depends(get_db),
):
    """List companies with job counts."""
    from app.db import get_companies_with_counts

    return get_companies_with_counts(db=db, limit=limit)


@router.get("/categories", response_model=list[dict], summary="List categories")
async def list_categories(db=Depends(get_db)):
    """List job categories with counts."""
    from app.db import get_categories_with_counts

    return get_categories_with_counts(db=db)


@router.get("/{job_id}", response_model=dict, summary="Get a single job")
async def get_job(job_id: str, db=Depends(get_db)):
    """Get a single job by ID."""
    from app.db import get_job_by_id

    job = get_job_by_id(db=db, job_id=job_id)
    if not job:
        return JSONResponse(status_code=404, content={"error": "Job not found"})
    return job
