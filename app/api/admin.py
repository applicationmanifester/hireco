"""Admin API routes extracted from main.py.

Handles platform moderation: verify/unverify jobs, promote/unpromote,
admin telemetry dashboard.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from app.dependencies import get_db

logger = logging.getLogger("hireco.api.admin")

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ---------------------------------------------------------------------------
# HTML Admin Routes
# ---------------------------------------------------------------------------

@router.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def admin_dashboard(request):
    """Render the admin telemetry dashboard."""
    from app.middleware import templates
    return templates.TemplateResponse("admin_dashboard.html", {"request": request})


# ---------------------------------------------------------------------------
# JSON Admin Routes
# ---------------------------------------------------------------------------

@router.post("/verify/{job_id}", summary="Verify a job posting")
async def verify_job(job_id: str, db=Depends(get_db)):
    """Mark a job as verified by platform staff."""
    from app.db import verify_job as db_verify_job

    success = db_verify_job(db=db, job_id=job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "verified", "job_id": job_id}


@router.post("/unverify/{job_id}", summary="Unverify a job posting")
async def unverify_job(job_id: str, db=Depends(get_db)):
    """Remove verification from a job posting."""
    from app.db import unverify_job as db_unverify_job

    success = db_unverify_job(db=db, job_id=job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "unverified", "job_id": job_id}


@router.post("/promote/{job_id}", summary="Promote a job posting")
async def promote_job(job_id: str, db=Depends(get_db)):
    """Promote a job to featured status."""
    from app.db import promote_job as db_promote_job

    success = db_promote_job(db=db, job_id=job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "promoted", "job_id": job_id}


@router.post("/unpromote/{job_id}", summary="Unpromote a job posting")
async def unpromote_job(job_id: str, db=Depends(get_db)):
    """Remove featured promotion from a job."""
    from app.db import unpromote_job as db_unpromote_job

    success = db_unpromote_job(db=db, job_id=job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "unpromoted", "job_id": job_id}


@router.get("/telemetry", response_model=dict, summary="Platform telemetry")
async def get_telemetry(db=Depends(get_db)):
    """Return platform usage telemetry for the admin dashboard."""
    from app.db import get_platform_telemetry

    return get_platform_telemetry(db=db)


@router.get("/analytics", response_model=dict, summary="User analytics")
async def get_analytics(
    days: int = Query(30, ge=1, le=365),
    db=Depends(get_db),
):
    """Return user analytics over the last N days."""
    from app.db import get_user_analytics

    return get_user_analytics(db=db, days=days)
