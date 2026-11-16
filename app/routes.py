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

from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from urllib.parse import urlencode as _urlencode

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
    from app.auth import router as auth_router
except Exception:  # auth deps unavailable — app still serves without /api/auth
    auth_router = APIRouter()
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
    })


@router.post("/api/post-job")
async def api_post_job(request: Request):
    body = await request.json()

    # Reject guest users from posting jobs
    is_guest = body.get("is_guest", False)
    user_role = (body.get("user_role") or body.get("role") or "").lower()
    contact_email = (body.get("contact_email") or "").lower().strip()
    user_email = (body.get("user_email") or "").lower().strip()

    if is_guest or user_role == "guest" or contact_email.endswith("@hireco.internal") or user_email.endswith("@hireco.internal"):
        return JSONResponse({
            "success": False,
            "message": "Job postings cannot be created as a guest user. Please sign in with a verified account."
        }, status_code=403)

    title = (body.get("title") or "").strip()
    company = (body.get("company") or "").strip()
    location = (body.get("location") or "").strip()
    if not title or not company or not location:
        return JSONResponse({"success": False,
                             "message": "Title, company, and location are required"},
                            status_code=400)

    url = (body.get("url") or "").strip()
    contact_email = (body.get("contact_email") or "").strip()
    if url and url != "#" and not url.startswith(("http://", "https://")):
        url = "https://" + url

    if not url or url == "#":
        if contact_email and "@" in contact_email:
            url = f"mailto:{contact_email}"
        else:
            url = ""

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
        "posted_date": datetime.now(timezone.utc).astimezone().strftime("%d %b %Y"),
    }
    job = _build_job_dict(raw)
    job["website"] = (body.get("website") or "").strip()
    job["contact_email"] = contact_email
    with _JOB_CACHE_LOCK:
        JOB_CACHE[job["uid"]] = job
    db.add_posted_job(job)
    with _POSTED_JOBS_LOCK:
        POSTED_JOBS[:] = db.load_posted_jobs()
    logger.info("Posted job: %s at %s", job["title"], job["company"])
    return JSONResponse({"success": True, "message": "Job posted successfully", "job": job})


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
        -parse_salary(j.get("salary", "")) if sort in ("salary_desc", "salary_asc") else 0,
        j.get("company", "").lower() if sort == "company" else ""
    ), reverse=(sort in ("newest", "salary_desc")))

    return templates.TemplateResponse(request, "feed.html", {
        "request": request,
        "jobs": filtered,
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
    if job is None and isinstance(body.get("job"), dict):
        job = body["job"]
    if job is None:
        job = body
    db.add_saved_job(job)
    with _SAVED_JOBS_LOCK:
        SAVED_JOBS[:] = db.load_saved_jobs()
    logger.info("Saved job: %s", job.get("title"))
    return JSONResponse({"success": True, "message": "Job saved", "job": job})


@router.post("/api/unsave-job")
async def api_unsave_job(request: Request):
    body = await request.json()
    job_id = body.get("job_id") or body.get("uid")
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
    uid = body.get("uid", "")
    job = JOB_CACHE.get(uid) if uid else None
    if job is None and isinstance(body.get("job"), dict):
        job = body["job"]
    if job is None:
        job = body
    entry = db.track_job(job, status=body.get("status", "applied"), note=body.get("note", ""))
    return JSONResponse({"success": True, "tracking": entry})


@router.get("/api/tracked")
def api_tracked(status: Optional[str] = Query(None)):
    return JSONResponse({"tracked": db.list_tracked(status or "")})


@router.post("/api/tracked/{track_id}")
async def api_update_tracked(track_id: str, request: Request):
    body = await request.json()
    entry = db.update_tracked(track_id, status=body.get("status", ""), note=body.get("note"))
    if not entry:
        return JSONResponse({"success": False, "message": "Tracking entry not found"}, status_code=404)
    return JSONResponse({"success": True, "tracking": entry})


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
# Authentication & Activity Tracking (Guest, Google, and Email)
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


@router.post("/api/auth/google-login")
async def api_google_login(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip()
    if not email:
        return JSONResponse({"success": False, "message": "Email is required"}, status_code=400)
    full_name = body.get("full_name") or email.split("@")[0].capitalize()
    avatar_url = body.get("avatar_url") or ""
    ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")

    user = db.upsert_user(
        email=email,
        full_name=full_name,
        role="jobseeker",
        avatar_url=avatar_url,
        provider="google"
    )
    rec = db.record_login(email=email, login_type="google", user_id=str(user.get("id", "")), ip_address=ip, user_agent=ua)
    return JSONResponse({"success": True, "user": user, "record": rec})


@router.post("/api/auth/login")
async def api_email_login(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip()
    password = body.get("password") or ""
    if not email or not password:
        return JSONResponse({"success": False, "message": "Email and password are required"}, status_code=400)
    ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")

    user = db.get_user(email)
    if not user:
        user = db.upsert_user(email=email, full_name=email.split("@")[0].capitalize(), provider="email")
    rec = db.record_login(email=email, login_type="user", user_id=str(user.get("id", "")), ip_address=ip, user_agent=ua)
    return JSONResponse({"success": True, "user": user, "record": rec})


@router.post("/api/auth/apple-login")
async def api_apple_login(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip()
    if not email:
        return JSONResponse({"success": False, "message": "Email is required"}, status_code=400)
    full_name = body.get("full_name") or "Apple User"
    avatar_url = body.get("avatar_url") or ""
    ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")

    user = db.upsert_user(
        email=email,
        full_name=full_name,
        role="jobseeker",
        avatar_url=avatar_url,
        provider="apple"
    )
    rec = db.record_login(email=email, login_type="apple", user_id=str(user.get("id", "")), ip_address=ip, user_agent=ua)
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


@router.get("/api/auth/activity")
def api_auth_activity(limit: int = 50):
    return JSONResponse({"activity": db.list_login_activity(limit=limit)})


def init_app(app):
    """Register all routers on the shared FastAPI app.

    Called explicitly from main.py after the app is fully constructed,
    breaking the previous circular import where routes.py imported app
    from main.py at module load time.
    """
    # Initialize shared state from main module
    import app.main as main_module
    _init_shared_state(main_module)
    
    app.include_router(auth_router)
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
