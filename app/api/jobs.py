"""Job API routes backed by Hireco's existing search and SQLite layers."""

from __future__ import annotations

import csv
import io
import logging
from collections import Counter, defaultdict
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse

logger = logging.getLogger("hireco.api.jobs")
router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _main():
    # Import lazily so app.main can finish defining shared state before use.
    import app.main as main_module
    return main_module


def _filtered_jobs(
    *, query: Optional[str] = None, location: Optional[str] = None,
    job_type: Optional[str] = None, work_mode: Optional[str] = None,
    category: Optional[str] = None, source: Optional[str] = None,
    seniority: Optional[str] = None, track: Optional[str] = None,
    min_salary: Optional[float] = None, posted_within: Optional[int] = None,
    sort: str = "relevance", refresh: bool = False,
):
    main = _main()
    return main.get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority, track=track, min_salary=min_salary,
        posted_within=posted_within, sort=sort, refresh=refresh,
        limit=1_000_000,
    )


# Legacy HTML paths now point to their canonical pages.
@router.get("/home", include_in_schema=False)
async def home():
    return RedirectResponse("/", status_code=307)


@router.get("/jobs/{job_id}", include_in_schema=False)
async def job_detail(job_id: str):
    return RedirectResponse(f"/job/{quote(job_id, safe='')}", status_code=307)


@router.get("/company/{company_name}", include_in_schema=False)
async def company_page(company_name: str):
    return RedirectResponse(f"/company/{quote(company_name, safe='')}", status_code=307)


@router.get("/category/{category_name}", include_in_schema=False)
async def category_page(category_name: str):
    return RedirectResponse(f"/?category={quote(category_name, safe='')}", status_code=307)


@router.get("/salaries", include_in_schema=False)
async def salaries_page():
    return RedirectResponse("/salaries", status_code=307)


@router.get("", summary="List and filter jobs")
async def list_jobs(
    request: Request,
    q: Optional[str] = Query(None),
    query: Optional[str] = Query(None),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    track: Optional[str] = Query(None),
    domain: Optional[str] = Query(None),
    min_salary: Optional[float] = Query(None),
    posted_within: Optional[int] = Query(None),
    sort: str = Query("relevance"),
    refresh: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    limit: Optional[int] = Query(None, ge=1, le=200),
):
    search_query = q or query or request.query_params.get("query")
    jobs, stats = _filtered_jobs(
        query=search_query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority, track=track or domain,
        min_salary=min_salary, posted_within=posted_within,
        sort=sort, refresh=refresh,
    )
    size = limit or page_size
    total = len(jobs)
    total_pages = max(1, (total + size - 1) // size)
    start = (page - 1) * size
    return {
        "success": True, "jobs": jobs[start:start + size], "page": page,
        "page_size": size, "total_pages": total_pages, "total": total,
        "total_jobs": stats.get("total", total),
        "companies": stats.get("companies", len({j.get("company") for j in jobs if j.get("company")})),
        "stats": stats, "has_more": page < total_pages,
        "filters": {"query": search_query or "", "location": location or "",
                    "job_type": job_type or "", "work_mode": work_mode or "",
                    "category": category or "", "source": source or "",
                    "seniority": seniority or "", "sort": sort, "limit": size},
    }


@router.get("/search", summary="Search jobs")
async def search_jobs(
    q: Optional[str] = Query(None), location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None), work_mode: Optional[str] = Query(None),
    category: Optional[str] = Query(None), source: Optional[str] = Query(None),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
):
    jobs, _ = _filtered_jobs(query=q, location=location, job_type=job_type,
                             work_mode=work_mode, category=category, source=source)
    start = (page - 1) * page_size
    return {"results": jobs[start:start + page_size], "total": len(jobs),
            "query": q or "", "page": page,
            "pages": max(1, (len(jobs) + page_size - 1) // page_size)}


@router.get("/export", response_class=StreamingResponse, summary="Export jobs as CSV")
async def export_jobs(q: Optional[str] = Query(None), location: Optional[str] = Query(None)):
    jobs, _ = _filtered_jobs(query=q, location=location)
    output = io.StringIO(newline="")
    fields = ("uid", "title", "company", "location", "job_type", "work_mode",
              "category", "salary", "source", "posted_date", "url")
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(jobs)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="jobs.csv"'})


@router.get("/sources", summary="List job sources")
async def list_sources():
    main = _main()
    jobs, _ = _filtered_jobs()
    counts = Counter(job.get("source") or "unknown" for job in jobs)
    names = sorted(set(main.SCRAPERS) | set(counts))
    return [{"name": name, "source": name, "jobs": counts.get(name, 0),
             "count": counts.get(name, 0)} for name in names]


@router.get("/companies", summary="List companies")
async def list_companies(limit: int = Query(50, ge=1, le=200)):
    jobs, _ = _filtered_jobs()
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for job in jobs:
        if job.get("company"):
            grouped[job["company"]].append(job)
    rows = [{"name": name, "company": name, "jobs": len(items), "count": len(items)}
            for name, items in grouped.items()]
    return sorted(rows, key=lambda row: (-row["jobs"], row["name"].casefold()))[:limit]


@router.get("/categories", summary="List job categories")
async def list_categories():
    main = _main()
    jobs, _ = _filtered_jobs()
    counts = Counter(job.get("category") or "other" for job in jobs)
    return [{"id": category, "name": category,
             "label": main.CAT_LABELS.get(category, category.replace("-", " ").title()),
             "jobs": count, "count": count}
            for category, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


@router.get("/{job_id}", summary="Get a single job")
async def get_job(job_id: str):
    main = _main()
    job = main.JOB_CACHE.get(job_id)
    if not job:
        job = next((item for item in main.POSTED_JOBS if item.get("uid") == job_id), None)
    if not job:
        try:
            from app.ingest import _connect as ingest_connect, _ensure_schema
            conn = ingest_connect()
            try:
                _ensure_schema(conn)
                raw = conn.execute(
                    "SELECT * FROM ingested_jobs WHERE id = ? AND is_active = 1", (job_id,)
                ).fetchone()
                if raw:
                    job = main._build_job_dict(dict(raw))
            finally:
                conn.close()
        except Exception:
            logger.exception("Stored job lookup failed for %s", job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
