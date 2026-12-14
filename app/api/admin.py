"""Admin API routes extracted from main.py.

Handles platform moderation: verify/unverify jobs, promote/unpromote,
admin telemetry dashboard.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

logger = logging.getLogger("hireco.api.admin")

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _require_admin(request: Request):
    import app.main as main
    allowed, message = main._admin_auth(request)
    if not allowed:
        raise HTTPException(status_code=403, detail=message)
    return main


# ---------------------------------------------------------------------------
# HTML Admin Routes
# ---------------------------------------------------------------------------

@router.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def admin_dashboard(request: Request):
    """Render a lightweight overview; this project has no separate dashboard template."""
    _require_admin(request)
    from app.db import counts
    metrics = counts()
    rows = "".join(f"<li><strong>{key.replace('_', ' ').title()}:</strong> {value}</li>"
                   for key, value in metrics.items())
    return HTMLResponse(
        "<!doctype html><html><head><title>Hireco Admin</title></head>"
        "<body><main><h1>Hireco Admin Dashboard</h1><ul>" + rows +
        "</ul><p>Detailed telemetry is available from the admin metrics API.</p></main></body></html>"
    )


# ---------------------------------------------------------------------------
# JSON Admin Routes
# ---------------------------------------------------------------------------

@router.post("/verify/{job_id}", summary="Verify a job posting")
async def verify_job(job_id: str, request: Request):
    """Mark a job as verified by platform staff."""
    main = _require_admin(request)
    import app.db as db
    success = db.set_posted_job_flag(job_id, "verified", True)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    main._reload_user_data()
    return {"status": "verified", "job_id": job_id}


@router.post("/unverify/{job_id}", summary="Unverify a job posting")
async def unverify_job(job_id: str, request: Request):
    """Remove verification from a job posting."""
    main = _require_admin(request)
    import app.db as db
    success = db.set_posted_job_flag(job_id, "verified", False)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    main._reload_user_data()
    return {"status": "unverified", "job_id": job_id}


@router.post("/promote/{job_id}", summary="Promote a job posting")
async def promote_job(job_id: str, request: Request):
    """Promote a job to featured status."""
    main = _require_admin(request)
    import app.db as db
    success = db.set_posted_job_flag(job_id, "promoted", True)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    main._reload_user_data()
    return {"status": "promoted", "job_id": job_id}


@router.post("/unpromote/{job_id}", summary="Unpromote a job posting")
async def unpromote_job(job_id: str, request: Request):
    """Remove featured promotion from a job."""
    main = _require_admin(request)
    import app.db as db
    success = db.set_posted_job_flag(job_id, "promoted", False)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    main._reload_user_data()
    return {"status": "unpromoted", "job_id": job_id}


@router.get("/telemetry", response_model=dict, summary="Platform telemetry")
async def get_telemetry(request: Request):
    """Return platform usage telemetry for the admin dashboard."""
    _require_admin(request)
    import app.db as db
    from app.ingest import ingest_status
    return {"counts": db.counts(), "ingestion": ingest_status()}


@router.get("/analytics", response_model=dict, summary="User analytics")
async def get_analytics(
    request: Request,
    days: int = Query(30, ge=1, le=365),
):
    """Return user analytics over the last N days."""
    _require_admin(request)
    import app.db as db
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    conn = db._connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS logins, COUNT(DISTINCT email) AS users "
            "FROM login_activity WHERE logged_at >= ?", (since,),
        ).fetchone()
        return {"days": days, "logins": row["logins"], "active_users": row["users"]}
    finally:
        conn.close()
