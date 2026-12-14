"""User-facing routes for Hireco — employer tools, saved jobs,
application tracker, job alerts and the companies directory.

These routes were removed from main.py during an incomplete refactor.
They live in their own module so main.py only needs `from app import routes`.
"""
from typing import Optional
from datetime import datetime, timezone
import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from urllib.parse import urlencode as _urlencode
from app.utils.salary import parse_salary_number
from app.scrapers.aggregator import SENIORITY_LEVELS, SENIORITY_LABELS
from app.db import _LOCK

# Import shared state lazily to avoid circular imports
# These will be set by init_app()
templates = None
POSTED_JOBS = []
SAVED_JOBS = []
JOB_CACHE = {}
_POSTED_JOBS_LOCK = None
_SAVED_JOBS_LOCK = None
_JOB_CACHE_LOCK = None
_build_job_dict = None
_reload_user_data = None
_admin_auth = None
JOB_TYPES = []
WORK_MODES = []
CATEGORIES = []
SCRAPERS = {}
LOCATIONS_SUGGESTIONS = []
JOB_TYPE_LABELS = {}
WORK_MODE_LABELS = {}
CAT_LABELS = {}
CAT_ICONS = {}
CAT_COLORS = {}
SOURCE_LABELS = {}

try:
    from app.auth import get_current_user
except Exception:  # auth deps unavailable — app still serves without /api/auth
    get_current_user = None
import app.db as db
import app.alerts as alerts_module

logger = logging.getLogger(__name__)
router = APIRouter()


def _init_shared_state(main_module):
    """Initialize shared state from main module (called by init_app)."""
    global templates, POSTED_JOBS, SAVED_JOBS, JOB_CACHE
    global _POSTED_JOBS_LOCK, _SAVED_JOBS_LOCK, _JOB_CACHE_LOCK
    global _build_job_dict, _reload_user_data, _admin_auth
    global JOB_TYPES, WORK_MODES, CATEGORIES, SCRAPERS, LOCATIONS_SUGGESTIONS
    global JOB_TYPE_LABELS, WORK_MODE_LABELS, CAT_LABELS, CAT_ICONS, CAT_COLORS, SOURCE_LABELS
    
    templates = main_module.templates
    if templates is not None and hasattr(templates, "env"):
        templates.env.globals["page_url"] = page_url
    POSTED_JOBS = main_module.POSTED_JOBS
    SAVED_JOBS = main_module.SAVED_JOBS
    JOB_CACHE = main_module.JOB_CACHE
    _POSTED_JOBS_LOCK = main_module._POSTED_JOBS_LOCK
    _SAVED_JOBS_LOCK = main_module._SAVED_JOBS_LOCK
    _JOB_CACHE_LOCK = main_module._JOB_CACHE_LOCK
    _build_job_dict = main_module._build_job_dict
    _reload_user_data = main_module._reload_user_data
    _admin_auth = main_module._admin_auth
    JOB_TYPES = main_module.JOB_TYPES
    WORK_MODES = main_module.WORK_MODES
    CATEGORIES = main_module.CATEGORIES
    SCRAPERS = main_module.SCRAPERS
    LOCATIONS_SUGGESTIONS = main_module.LOCATIONS_SUGGESTIONS
    JOB_TYPE_LABELS = main_module.JOB_TYPE_LABELS
    WORK_MODE_LABELS = main_module.WORK_MODE_LABELS
    CAT_LABELS = main_module.CAT_LABELS
    CAT_ICONS = main_module.CAT_ICONS
    CAT_COLORS = main_module.CAT_COLORS
    SOURCE_LABELS = main_module.SOURCE_LABELS


# ---------------------------------------------------------------------------
# Employer: post a job
# ---------------------------------------------------------------------------

@router.get("/post-job", response_class=HTMLResponse)
def post_job_page(request: Request):
    return templates.TemplateResponse(request, "post_job.html", {
        "request": request,
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "categories": CATEGORIES,
        "cat_labels": CAT_LABELS,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
        "seniority_levels": SENIORITY_LEVELS if 'SENIORITY_LEVELS' in globals() else [
            "intern", "entry", "junior", "mid", "senior", "lead", "staff",
            "principal", "director", "vp", "head"
        ],
        "seniority_labels": SENIORITY_LABELS if 'SENIORITY_LABELS' in globals() else {
            "intern": "Internship", "entry": "Entry Level", "junior": "Junior",
            "mid": "Mid Level", "senior": "Senior", "lead": "Lead",
            "staff": "Staff", "principal": "Principal", "director": "Director",
            "vp": "Vice President", "head": "Head of Department"
        },
    })


@router.post("/api/post-job")
async def api_post_job(request: Request, current_user: dict = Depends(get_current_user)):
    body = await request.json()

    # Posting requires a valid bearer token; client-supplied identity fields are ignored.
    if not current_user.get("is_active") or current_user.get("role") == "guest":
        return JSONResponse({
            "success": False,
            "message": "Please sign in with an active account to post jobs."
        }, status_code=403)

    employer_id = current_user["id"]

    title = (body.get("title") or "").strip()
    company = (body.get("company") or "").strip()
    location = (body.get("location") or "").strip()
    if not title or not company or not location:
        return JSONResponse({"success": False,
                             "message": "Title, company, and location are required"},
                            status_code=400)

    url = (body.get("url") or "").strip()
    contact_email = (body.get("contact_email") or current_user.get("email") or "").strip()
    if url and url != "#" and not url.startswith(("http://", "https://")):
        url = "https://" + url

    if not url or url == "#":
        if contact_email and "@" in contact_email:
            url = f"mailto:{contact_email}"
        else:
            url = ""

    now = datetime.now(timezone.utc).astimezone().strftime("%d %b %Y")

    raw = {
        "title": title,
        "company": company,
        "location": location,
        "job_type": body.get("job_type") or "full-time",
        "work_mode": body.get("work_mode") or "onsite",
        "category": body.get("category") or "other",
        "salary": body.get("salary") or "",
        "description": body.get("description") or "",
        "url": url,
        "source": "employer",
        "posted_date": now,
        "status": "active",
        "employer_id": int(employer_id),
        "expires_at": body.get("expires_at") or "",
        # Enhanced fields
        "seniority_level": body.get("seniority_level") or "mid",
        "experience_min": int(body.get("experience_min") or 0),
        "experience_max": int(body.get("experience_max") or 10),
        "benefits": body.get("benefits") or "",
        "application_deadline": body.get("application_deadline") or "",
        "contact_person": body.get("contact_person") or "",
        "application_instructions": body.get("application_instructions") or "",
        "equal_opportunity_statement": body.get("equal_opportunity_statement") or "",
        "remote_policy": body.get("remote_policy") or "",
        "relocation_assistance": body.get("relocation_assistance") or "",
        "visa_sponsorship": body.get("visa_sponsorship") or "",
        "screening_questions": body.get("screening_questions") or "",
        "skills": body.get("skills") or "",
        "company_size": body.get("company_size") or "",
        "company_industry": body.get("company_industry") or "",
        "company_logo": body.get("company_logo") or "",
        "website": body.get("website") or "",
        "contact_email": contact_email,
    }
    job = _build_job_dict(raw)
    job.update({key: raw[key] for key in (
        "status", "employer_id", "expires_at", "seniority_level", "experience_min",
        "experience_max", "benefits", "application_deadline", "contact_person",
        "application_instructions", "equal_opportunity_statement", "remote_policy",
        "relocation_assistance", "visa_sponsorship", "screening_questions",
        "company_size", "company_industry", "company_logo", "website", "contact_email",
    )})
    with _JOB_CACHE_LOCK:
        JOB_CACHE[job["uid"]] = job
    db.add_posted_job(job)
    with _POSTED_JOBS_LOCK:
        POSTED_JOBS[:] = db.load_posted_jobs()
    logger.info("Posted job: %s at %s (employer_id=%s)", job["title"], job["company"], employer_id)
    return JSONResponse({"success": True, "message": "Job posted successfully", "job": job})


@router.put("/api/employer/jobs/{uid}")
async def api_update_posted_job(uid: str, request: Request,
                                current_user: dict = Depends(get_current_user)):
    """Update an existing posted job."""
    existing = db.get_posted_job(uid)
    if not existing:
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    if int(existing.get("employer_id") or 0) != int(current_user["id"]) and current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="You cannot update this job")
    body = await request.json()
    updates = {}
    allowed_fields = {
        "title", "company", "location", "job_type", "work_mode", "category",
        "salary", "description", "url", "status", "expires_at", "seniority_level",
        "experience_min", "experience_max", "benefits", "application_deadline",
        "contact_person", "application_instructions", "equal_opportunity_statement",
        "remote_policy", "relocation_assistance", "visa_sponsorship",
        "screening_questions", "skills", "company_size", "company_industry",
        "company_logo",
    }
    for k, v in body.items():
        if k in allowed_fields:
            updates[k] = v
    if not updates:
        return JSONResponse({"success": False, "message": "No valid fields to update"}, status_code=400)
    ok = db.update_posted_job(uid, updates)
    if not ok:
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    # Refresh cache
    updated_job = db.get_posted_job(uid)
    if updated_job:
        with _JOB_CACHE_LOCK:
            JOB_CACHE[uid] = _build_job_dict(updated_job) if updated_job else {}
    return JSONResponse({"success": True, "message": "Job updated successfully"})


@router.delete("/api/employer/jobs/{uid}")
async def api_delete_posted_job(uid: str, current_user: dict = Depends(get_current_user)):
    """Soft-delete a posted job (set status to archived)."""
    existing = db.get_posted_job(uid)
    if not existing:
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    if int(existing.get("employer_id") or 0) != int(current_user["id"]) and current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="You cannot archive this job")
    ok = db.delete_posted_job(uid)
    if not ok:
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    with _JOB_CACHE_LOCK:
        JOB_CACHE.pop(uid, None)
    return JSONResponse({"success": True, "message": "Job archived successfully"})


@router.post("/api/employer/jobs/{uid}/duplicate")
async def api_duplicate_posted_job(uid: str, request: Request,
                                   current_user: dict = Depends(get_current_user)):
    """Duplicate an existing job posting."""
    original = db.get_posted_job(uid)
    if not original:
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    if int(original.get("employer_id") or 0) != int(current_user["id"]) and current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="You cannot duplicate this job")
    # Build new job from original with new uid
    new_job = dict(original)
    new_job.pop("uid", None)
    new_job["title"] = f"{original.get('title', '')} (Copy)"
    new_job["status"] = "draft"
    new_job["applies"] = 0
    new_job["views"] = 0
    new_job["created_at"] = datetime.now(timezone.utc).astimezone().isoformat()
    new_job["updated_at"] = ""
    job = _build_job_dict(new_job)
    with _JOB_CACHE_LOCK:
        JOB_CACHE[job["uid"]] = job
    db.add_posted_job(job)
    with _POSTED_JOBS_LOCK:
        POSTED_JOBS[:] = db.load_posted_jobs()
    return JSONResponse({"success": True, "message": "Job duplicated successfully", "job": job})


# ---------------------------------------------------------------------------
# User Post Feeds (Community & Direct Postings)
# ---------------------------------------------------------------------------

@router.get("/feed", response_class=HTMLResponse)
@router.get("/community", response_class=HTMLResponse)
def feed_page(
    request: Request,
    q: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    sort: Optional[str] = Query(None),
    tab: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    with _POSTED_JOBS_LOCK:
        posted = list(POSTED_JOBS)
    if not posted:
        posted = db.load_posted_jobs()
        with _POSTED_JOBS_LOCK:
            POSTED_JOBS[:] = posted

    filtered = []
    for j in posted:
        if q:
            q_lower = q.lower()
            text = f"{j.get('title','')} {j.get('company','')} {j.get('description','')} {j.get('skills','')}".lower()
            if q_lower not in text:
                continue
        if category and j.get("category", "").lower() != category.lower():
            continue
        if work_mode and j.get("work_mode", "").lower() != work_mode.lower():
            continue
        if job_type and j.get("job_type", "").lower() != job_type.lower():
            continue
        filtered.append(j)

    verified_count = sum(1 for j in posted if j.get("verified"))
    remote_count = sum(1 for j in posted if (j.get("work_mode") or "").lower() == "remote")
    companies_count = len(set(j.get("company") for j in posted if j.get("company")))

    # Apply server-side sorting
    sort = sort or "newest"
    filtered.sort(key=lambda j: (
        0 if sort == "verified" and not j.get("verified") else 1,
        j.get("posted_date", "") if sort in ("newest", "oldest") else "",
        -parse_salary_number(j.get("salary", ""), "high") if sort in ("salary_desc", "salary_asc") else 0,
        j.get("company", "").lower() if sort == "company" else ""
    ), reverse=(sort in ("newest", "salary_desc")))

    filtered_count = len(filtered)
    total_pages = max(1, (filtered_count + page_size - 1) // page_size)
    page = min(page, total_pages)
    page_jobs = filtered[(page - 1) * page_size:page * page_size]

    return templates.TemplateResponse(request, "feed.html", {
        "request": request,
        "jobs": page_jobs,
        "filtered_count": filtered_count,
        "total_filtered": filtered_count,
        "current_page": page,
        "total_pages": total_pages,
        "has_prev": page > 1,
        "has_next": page < total_pages,
        "total_posts": len(posted),
        "verified_count": verified_count,
        "remote_count": remote_count,
        "companies_count": companies_count,
        "categories": CATEGORIES,
        "cat_labels": CAT_LABELS,
        "job_types": JOB_TYPES,
        "job_type_labels": JOB_TYPE_LABELS,
        "active_query": q or "",
        "active_category": category or "",
        "active_mode": work_mode or "",
        "active_job_type": job_type or "",
        "active_sort": sort,
        "active_tab": tab or "all",
    })


# ---------------------------------------------------------------------------
# Companies directory
# ---------------------------------------------------------------------------

@router.get("/companies", response_class=HTMLResponse)
def companies_page(request: Request):
    companies = {}
    for job in list(JOB_CACHE.values()):
        companies.setdefault(job.get("company", "Unknown"), []).append(job)
    for job in POSTED_JOBS:
        companies.setdefault(job.get("company", "Unknown"), []).append(job)
    company_list = sorted(companies.items(), key=lambda x: (-len(x[1]), x[0]))
    return templates.TemplateResponse(request, "companies.html", {
        "request": request,
        "companies": company_list,
        "total_jobs": len(JOB_CACHE) + len(POSTED_JOBS),
    })


# ---------------------------------------------------------------------------
# Saved jobs
# ---------------------------------------------------------------------------

@router.post("/api/save-job")
async def api_save_job(request: Request):
    body = await request.json()
    job_id = body.get("job_id") or body.get("uid")
    job = JOB_CACHE.get(job_id) if job_id else None
    if job is None and job_id:
        job = next((item for item in POSTED_JOBS if item.get("uid") == job_id), None)
    if job is None and job_id:
        try:
            from app.ingest import _connect as ingest_connect, _ensure_schema
            conn = ingest_connect()
            try:
                _ensure_schema(conn)
                row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
                if row:
                    job = _build_job_dict(dict(row))
            finally:
                conn.close()
        except Exception:
            logger.exception("Stored job lookup failed while saving %s", job_id)
    if job is None and isinstance(body.get("job"), dict):
        candidate = body["job"]
        if candidate.get("title") and candidate.get("company"):
            job = _build_job_dict(candidate)
    if job is None or not job.get("uid"):
        return JSONResponse({"success": False, "message": "Job not found"}, status_code=404)
    db.add_saved_job(job)
    with _SAVED_JOBS_LOCK:
        SAVED_JOBS[:] = db.load_saved_jobs()
    logger.info("Saved job: %s", job.get("title"))
    return JSONResponse({"success": True, "message": "Job saved", "job": job})


@router.post("/api/unsave-job")
async def api_unsave_job(request: Request):
    body = await request.json()
    job_id = body.get("job_id") or body.get("uid")
    if not job_id:
        return JSONResponse({"success": False, "message": "Job id is required"}, status_code=400)
    db.remove_saved_job(job_id)
    with _SAVED_JOBS_LOCK:
        SAVED_JOBS[:] = db.load_saved_jobs()
    return JSONResponse({"success": True, "message": "Job removed"})


@router.get("/api/saved-jobs")
def api_saved_jobs():
    return JSONResponse({"jobs": SAVED_JOBS, "total": len(SAVED_JOBS)})


@router.get("/saved-jobs", response_class=HTMLResponse)
@router.get("/saved", response_class=HTMLResponse)
def saved_jobs_page(request: Request):
    return templates.TemplateResponse(request, "saved_jobs.html", {
        "request": request,
        "jobs": SAVED_JOBS,
    })


# ---------------------------------------------------------------------------
# Job alerts (saved searches)
# ---------------------------------------------------------------------------

@router.post("/api/alerts")
async def api_create_alert(request: Request):
    body = await request.json()
    if not any((body.get(k) or "").strip() for k in ("name", "query", "category", "location")):
        return JSONResponse({"success": False,
                             "message": "Provide at least a name, query, category or location"},
                            status_code=400)
    alert = db.add_alert(body)
    return JSONResponse({"success": True, "alert": alert})


@router.get("/api/alerts")
def api_list_alerts():
    return JSONResponse({
        "alerts": db.list_alerts(),
        "smtp_configured": alerts_module.smtp_configured(),
    })


@router.delete("/api/alerts/{alert_id}")
def api_delete_alert(alert_id: str):
    return JSONResponse({"success": db.delete_alert(alert_id)})


@router.post("/api/alerts/{alert_id}/run")
async def api_run_alert(alert_id: str):
    alerts = [a for a in db.list_alerts() if a.get("id") == alert_id]
    if not alerts:
        return JSONResponse({"success": False, "message": "Alert not found"}, status_code=404)
    result = await asyncio.to_thread(alerts_module.run_alert, alerts[0], 15, True)
    return JSONResponse({"success": True, **result})


@router.post("/api/alerts/run-all")
async def api_run_all_alerts(request: Request):
    ok, err = _admin_auth(request)
    if not ok:
        return JSONResponse({"success": False, "message": err}, status_code=403)
    results = await asyncio.to_thread(alerts_module.run_all_alerts)
    return JSONResponse({"success": True,
                         "results": [{k: v for k, v in r.items() if k != "jobs"} for r in results]})


@router.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request):
    return templates.TemplateResponse(request, "alerts.html", {
        "request": request,
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "categories": CATEGORIES,
        "locations": LOCATIONS_SUGGESTIONS,
        "cat_labels": CAT_LABELS,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
        "sources": list(SCRAPERS.keys()),
        "source_labels": SOURCE_LABELS,
        "smtp_configured": alerts_module.smtp_configured(),
    })


# ---------------------------------------------------------------------------
# Application tracker
# ---------------------------------------------------------------------------

@router.post("/api/track-job")
async def api_track_job(request: Request):
    body = await request.json()
    uid = body.get("uid") or body.get("job_id") or ""
    job = JOB_CACHE.get(uid) if uid else None
    if job is None and uid:
        for j in POSTED_JOBS:
            if j.get("uid") == uid:
                job = j
                break
    if job is None and uid:
        try:
            conn = db._connect()
            row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ?", (uid,)).fetchone()
            conn.close()
            if row and _build_job_dict:
                job = _build_job_dict(dict(row))
        except Exception:
            pass
    if job is None and isinstance(body.get("job"), dict):
        job = body["job"]
    if job is None:
        job = body
    entry = db.track_job(job, status=body.get("status", "applied"), note=body.get("note", ""))
    return JSONResponse({"success": True, "tracking": entry})


@router.get("/api/tracked")
def api_tracked(status: Optional[str] = Query(None)):
    return JSONResponse({"tracked": db.list_tracked(status or "")})


@router.get("/api/tracked/export")
def api_export_tracked(status: Optional[str] = Query(None)):
    """Export tracked job applications as CSV."""
    import csv, io
    from fastapi.responses import Response
    rows = db.list_tracked(status or "")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Title", "Company", "Location", "Status", "Source", "URL", "Note", "Created At", "Updated At"])
    for r in rows:
        writer.writerow([
            r.get("id", ""), r.get("title", ""), r.get("company", ""),
            r.get("location", ""), r.get("status", ""), r.get("source", ""),
            r.get("url", ""), r.get("note", ""), r.get("created_at", ""), r.get("updated_at", "")
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=hireco_applications.csv"},
    )


@router.post("/api/tracked/{track_id}")
async def api_update_tracked(track_id: str, request: Request):
    body = await request.json()
    status_val = body.get("status")
    note_val = body.get("note")
    entry = db.update_tracked(track_id, status=status_val if status_val != "" else None, note=note_val)
    if not entry:
        return JSONResponse({"success": False, "message": "Tracking entry not found"}, status_code=404)
    return JSONResponse({"success": True, "tracking": entry})


@router.post("/api/update-tracker-status")
async def api_update_tracker_status_compat(request: Request):
    """Backward-compatible alias for updating tracked application status or note."""
    body = await request.json()
    track_id = body.get("id") or body.get("track_id") or ""
    if not track_id:
        return JSONResponse({"success": False, "message": "Missing id"}, status_code=400)
    entry = db.update_tracked(track_id, status=body.get("status"), note=body.get("note"))
    if not entry:
        return JSONResponse({"success": False, "message": "Tracking entry not found"}, status_code=404)
    return JSONResponse({"success": True, "tracking": entry})


@router.post("/api/remove-from-tracker")
async def api_remove_from_tracker_compat(request: Request):
    """Backward-compatible alias for removing a tracked application."""
    body = await request.json()
    track_id = body.get("id") or body.get("track_id") or ""
    return JSONResponse({"success": db.untrack_job(track_id) if track_id else False})


@router.delete("/api/tracked/{track_id}")
def api_untrack(track_id: str):
    return JSONResponse({"success": db.untrack_job(track_id)})


@router.get("/tracker", response_class=HTMLResponse)
def tracker_page(request: Request, status: Optional[str] = Query(None)):
    all_tracked = db.list_tracked("")
    counts = {s: sum(1 for j in all_tracked if j["status"] == s) for s in db.TRACK_STATUSES}
    return templates.TemplateResponse(request, "tracker.html", {
        "request": request,
        "jobs": db.list_tracked(status or "") if status else all_tracked,
        "active_status": status or "",
        "counts": counts,
        "statuses": db.TRACK_STATUSES,
    })


# ---------------------------------------------------------------------------
# Authentication & Activity Tracking (Guest, Hireco, and Email)
# ---------------------------------------------------------------------------

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    activity = db.list_login_activity(limit=25)
    return templates.TemplateResponse(request, "login.html", {
        "request": request,
        "activity": activity,
    })


@router.post("/api/auth/guest-login")
async def api_guest_login(request: Request):
    ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")
    guest_id = f"guest_{uuid.uuid4().hex[:8]}"
    email = f"{guest_id}@hireco.internal"
    rec = db.record_login(email=email, login_type="guest", user_id=guest_id, ip_address=ip, user_agent=ua)
    user = {
        "id": guest_id,
        "email": "Guest Explorer",
        "full_name": "Guest Seeker",
        "role": "guest",
        "is_guest": True,
        "provider": "guest"
    }
    return JSONResponse({"success": True, "user": user, "record": rec})


@router.get("/api/profile")
def api_get_profile(email: str = Query(...)):
    user = db.get_user(email.strip())
    if not user:
        return JSONResponse({"success": False, "message": "User not found"}, status_code=404)
    # Strip sensitive fields
    user.pop("password_hash", None)
    return JSONResponse({"success": True, "profile": user})


@router.post("/api/profile")
async def api_update_profile(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip()
    if not email:
        return JSONResponse({"success": False, "message": "Email is required"}, status_code=400)
    updated = db.update_user_profile(email, body)
    if not updated:
        return JSONResponse({"success": False, "message": "Failed to update profile"}, status_code=500)
    updated.pop("password_hash", None)
    return JSONResponse({"success": True, "message": "Profile updated successfully", "profile": updated})


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request):
    return templates.TemplateResponse(request, "profile.html", {
        "request": request
    })


# ---------------------------------------------------------------------------
# Messaging — dedicated page/tab
# ---------------------------------------------------------------------------

@router.get("/messages", response_class=HTMLResponse)
def messages_page(request: Request):
    """Standalone 1-on-1 direct messaging page (separate tab)."""
    return templates.TemplateResponse(request, "messaging.html", {
        "request": request,
    })


@router.get("/api/auth/activity")
def api_auth_activity(limit: int = 50):
    return JSONResponse({"activity": db.list_login_activity(limit=limit)})


@router.get("/resume-matches", response_class=HTMLResponse)
def resume_matches_page(request: Request):
    """Guided resume -> ranked job matches wizard."""
    return templates.TemplateResponse(request, "resume_matches.html", {"request": request})


@router.get("/compare-jobs", response_class=HTMLResponse)
def compare_jobs_page(request: Request):
    """Side-by-side comparison of shortlisted jobs (selection in sessionStorage)."""
    return templates.TemplateResponse(request, "compare.html", {"request": request})


def init_app(app):
    """Register all routers on the shared FastAPI app.

    Called explicitly from main.py after the app is fully constructed,
    breaking the previous circular import where routes.py imported app
    from main.py at module load time.
    """
    # Initialize shared state from main module
    import app.main as main_module
    _init_shared_state(main_module)
    
    app.include_router(router)


# ---------------------------------------------------------------------------
# Pagination helper — preserves all query params while switching pages
# ---------------------------------------------------------------------------

def page_url(request: Request, page: int) -> str:
    """Build '?...&page=N' keeping current filters (replaces the fragile
    `request.query_params | replace(...)` pattern that dropped filters when the
    URL had no page parameter yet)."""
    params = [(k, v) for k, v in request.query_params.multi_items() if k != "page"]
    params.append(("page", page))
    return "?" + _urlencode(params)
# ============================================================
# Employer API Key Management
# ============================================================

@router.post("/api/employer/api-keys")
async def api_create_employer_api_key(request: Request):
    """Create a new API key for employer job submission."""
    body = await request.json()
    name = body.get("name", "").strip()
    company_id = body.get("company_id")
    rate_limit = int(body.get("rate_limit", 100))
    expires_at = body.get("expires_at", "")

    if not name:
        return JSONResponse({"success": False, "message": "API key name is required"}, status_code=400)

    import hashlib, uuid, secrets
    raw_key = f"hireco_{uuid.uuid4().hex[:16]}"
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    key_prefix = raw_key[:8]

    api_key_id = db.add_employer_api_key(
        company_id=company_id,
        name=name,
        key_hash=key_hash,
        key_prefix=key_prefix,
        rate_limit=rate_limit,
        expires_at=expires_at or None,
    )

    return JSONResponse({
        "success": True,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "key_id": api_key_id,
        "message": "Save this key securely - it cannot be retrieved again",
    })


@router.get("/api/employer/api-keys")
async def api_list_employer_api_keys(request: Request):
    """List all API keys for the authenticated employer."""
    employer_id = int(request.query_params.get("employer_id", 0))
    with _LOCK:
        conn = db._connect()
        try:
            rows = conn.execute("""SELECT * FROM employer_api_keys
               WHERE company_id = ? AND is_active = 1 ORDER BY created_at DESC""",
                               (employer_id,)).fetchall()
            return JSONResponse({"success": True, "api_keys": [dict(r) for r in rows]})
        finally:
            conn.close()


@router.delete("/api/employer/api-keys/{key_id}")
async def api_revoke_employer_api_key(key_id: str, request: Request):
    """Revoke an API key."""
    with _LOCK:
        conn = db._connect()
        try:
            row = conn.execute("SELECT key_hash FROM employer_api_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                return JSONResponse({"success": False, "message": "API key not found"}, status_code=404)
            db.revoke_api_key(row["key_hash"])
            return JSONResponse({"success": True, "message": "API key revoked"})
        finally:
            conn.close()


# Employer Consent Management

@router.post("/api/employer/consent")
async def api_record_consent(request: Request):
    """Record employer consent for job aggregation."""
    body = await request.json()
    company_name = body.get("company_name", "").strip()
    company_domain = body.get("company_domain", "").strip()
    contact_email = body.get("contact_email", "").strip()
    consent_type = body.get("consent_type", "explicit").strip()
    source_url = body.get("source_url", "").strip()
    allowed_sources = body.get("allowed_sources", "")
    notes = body.get("notes", "")
    company_id = body.get("company_id")

    if not company_name or not company_domain or not contact_email or not source_url:
        return JSONResponse({"success": False, "message": "Missing required fields"}, status_code=400)

    consent_id = db.add_employer_consent(
        company_name=company_name,
        company_domain=company_domain,
        contact_email=contact_email,
        consent_type=consent_type,
        source_url=source_url,
        allowed_sources=allowed_sources,
        notes=notes,
        company_id=company_id,
    )

    return JSONResponse({
        "success": True,
        "consent_id": consent_id,
        "message": "Consent recorded successfully",
    })


@router.get("/api/employer/consent/{company_domain}")
async def api_get_consent(company_domain: str):
    """Check consent status for a company domain."""
    consent = db.get_employer_consent(company_domain)
    if not consent:
        return JSONResponse({
            "success": True,
            "consented": False,
            "message": "No consent on file for this domain",
        })
    return JSONResponse({
        "success": True,
        "consented": True,
        "consent": consent,
    })


# Employer Removal Request Management

@router.post("/api/employer/removal-request")
async def api_create_removal_request(request: Request):
    """Submit a removal request (right to be forgotten / opt-out)."""
    body = await request.json()
    company_name = body.get("company_name", "").strip()
    company_domain = body.get("company_domain", "").strip()
    contact_email = body.get("contact_email", "").strip()
    job_uid = body.get("job_uid", "").strip()
    request_type = body.get("request_type", "remove_job").strip()
    reason = body.get("reason", "").strip()

    if not company_name or not company_domain or not contact_email or not request_type:
        return JSONResponse({"success": False, "message": "Missing required fields"}, status_code=400)

    if request_type not in ("remove_job", "remove_all", "pause", "resume"):
        return JSONResponse({"success": False, "message": "Invalid request type"}, status_code=400)

    request_id = db.add_removal_request(
        company_name=company_name,
        company_domain=company_domain,
        contact_email=contact_email,
        job_uid=job_uid,
        request_type=request_type,
        reason=reason,
    )

    return JSONResponse({
        "success": True,
        "request_id": request_id,
        "message": "Removal request submitted successfully",
    })


@router.get("/api/employer/removal-requests")
async def api_list_removal_requests(request: Request):
    """List all pending removal requests (admin only)."""
    requests = db.get_pending_removal_requests()
    return JSONResponse({
        "success": True,
        "requests": requests,
    })


@router.post("/api/employer/removal-requests/{request_id}/process")
async def api_process_removal_request(request_id: str, request: Request):
    """Process a removal request (approve/reject). Admin only."""
    body = await request.json()
    status = body.get("status", "").strip()
    processed_by = body.get("processed_by", "admin").strip()

    if status not in ("processed", "rejected"):
        return JSONResponse({"success": False, "message": "Invalid status"}, status_code=400)

    ok = db.process_removal_request(request_id, status, processed_by)
    if not ok:
        return JSONResponse({"success": False, "message": "Request not found or already processed"}, status_code=404)

    if status == "processed":
        db.apply_removal_request(request_id)

    return JSONResponse({"success": True, "message": f"Removal request {status}"})
