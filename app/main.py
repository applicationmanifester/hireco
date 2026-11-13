from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from typing import Optional, List, Tuple
import logging
import re
import threading
import uuid
import json
import os
from datetime import datetime, timezone
from collections import Counter
from app.scrapers.aggregator import run_all as run_all_jobs
from app.scrapers.aggregator import JOB_TYPES, WORK_MODES, CATEGORIES, SCRAPERS, LOCATIONS_SUGGESTIONS
from app.ranking import rank_jobs, query_matches
from app.models import JobSearchParams
from app.utils.salary import parse_salary, parse_salary_number, format_salary
_parse_salary_number = parse_salary_number  # backward-compat alias

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Badge helpers — return plain Tailwind class strings
# ---------------------------------------------------------------------------

MODE_BADGES = {
    "remote":  "bg-emerald-100 text-emerald-700 border border-emerald-200",
    "onsite":  "bg-amber-100 text-amber-700 border border-amber-200",
    "hybrid":  "bg-indigo-100 text-indigo-700 border border-indigo-200",
}
DEFAULT_MODE_BADGE = "bg-slate-100 text-slate-600 border border-slate-200"

TYPE_BADGES = {
    "full-time":  "bg-blue-100 text-blue-700 border border-blue-200",
    "part-time":  "bg-purple-100 text-purple-700 border border-purple-200",
    "contract":   "bg-orange-100 text-orange-700 border border-orange-200",
    "internship": "bg-pink-100 text-pink-700 border border-pink-200",
}
DEFAULT_TYPE_BADGE = "bg-slate-100 text-slate-600 border border-slate-200"

JOB_TYPE_LABELS = {
    "full-time":  "Full-time",
    "part-time":  "Part-time",
    "contract":   "Contract",
    "internship": "Internship",
}
WORK_MODE_LABELS = {
    "remote": "Remote",
    "onsite": "Onsite",
    "hybrid": "Hybrid",
}
CAT_LABELS = {c: c.title() for c in CATEGORIES}
CAT_LABELS["hr"] = "HR"
CAT_LABELS["customer support"] = "Customer Support"

SOURCE_LABELS = {
    "indeed": "Indeed",
    "linkedin": "LinkedIn",
    "employer": "Direct Posting",
    "companies": "Company Sites",
    "remoteok": "RemoteOK",
    "remotive": "Remotive",
    "arbeitnow": "Arbeitnow",
    "jobicy": "Jobicy",
    "weworkremotely": "We Work Remotely",
    "hackernews": "HN Who is Hiring",
    "himalayas": "Himalayas",
    "pythonorg": "Python.org Jobs",
}

CAT_ICONS = {
    "engineering":      "fa-code",
    "design":           "fa-palette",
    "data":             "fa-database",
    "marketing":        "fa-bullhorn",
    "sales":            "fa-handshake",
    "hr":               "fa-users",
    "operations":       "fa-cogs",
    "customer support": "fa-headset",
    "product":          "fa-diagram-project",
    "finance":          "fa-coins",
    "healthcare":       "fa-heart-pulse",
    "legal":            "fa-scale-balanced",
    "education":        "fa-graduation-cap",
    "logistics":        "fa-truck",
    "manufacturing":    "fa-industry",
    "consulting":       "fa-user-tie",
    "other":            "fa-briefcase",
}

CAT_COLORS = {
    "engineering":      "bg-blue-100 text-blue-700",
    "design":           "bg-purple-100 text-purple-700",
    "data":             "bg-emerald-100 text-emerald-700",
    "marketing":        "bg-pink-100 text-pink-700",
    "sales":            "bg-orange-100 text-orange-700",
    "hr":               "bg-indigo-100 text-indigo-700",
    "operations":       "bg-amber-100 text-amber-700",
    "customer support": "bg-teal-100 text-teal-700",
    "product":          "bg-cyan-100 text-cyan-700",
    "finance":          "bg-green-100 text-green-700",
    "healthcare":       "bg-rose-100 text-rose-700",
    "legal":            "bg-violet-100 text-violet-700",
    "education":        "bg-lime-100 text-lime-700",
    "logistics":        "bg-sky-100 text-sky-700",
    "manufacturing":    "bg-stone-100 text-stone-700",
    "consulting":       "bg-fuchsia-100 text-fuchsia-700",
    "other":            "bg-slate-100 text-slate-700",
}

# In-memory stores for posted and saved jobs (thread-safe)
POSTED_JOBS: list = []
SAVED_JOBS: list = []
JOB_CACHE: dict = {}
# Locks for thread-safe operations
_POSTED_JOBS_LOCK = threading.Lock()
_SAVED_JOBS_LOCK = threading.Lock()
_JOB_CACHE_LOCK = threading.Lock()


def get_mode_badge(mode: str) -> str:
    return MODE_BADGES.get(mode, DEFAULT_MODE_BADGE)


def get_type_badge(jt: str) -> str:
    return TYPE_BADGES.get(jt, DEFAULT_TYPE_BADGE)


def get_cat_badge(cat: str) -> str:
    return CAT_COLORS.get(cat, "bg-slate-100 text-slate-700")


def get_cat_icon(cat: str) -> str:
    return CAT_ICONS.get(cat, "fa-briefcase")


# ---------------------------------------------------------------------------
# Salary parsing for sort - using centralized utility
# ---------------------------------------------------------------------------

# _parse_salary_number is now imported from app.utils.salary
# format_salary is also available for display formatting


# ---------------------------------------------------------------------------
# Job dict builder
# ---------------------------------------------------------------------------

def _build_job_dict(raw: dict) -> dict:
    """Normalise a raw scraper dict into the canonical job dict."""
    work_mode = raw.get("work_mode", raw.get("_work_mode", "onsite")) or "onsite"
    job_type  = raw.get("job_type",  raw.get("_job_type",  "full-time")) or "full-time"
    return {
        "id":          raw.get("id")          or raw.get("_id")          or str(uuid.uuid4()),
        "uid":         str(uuid.uuid4()),
        "title":       raw.get("title")       or raw.get("_title",       ""),
        "company":     raw.get("company")     or raw.get("_company",     ""),
        "company_size": raw.get("company_size", ""),
        "company_industry": raw.get("company_industry", ""),
        "company_logo": raw.get("company_logo", ""),
        "location":    raw.get("location")    or raw.get("_location",    ""),
        "job_type":    job_type,
        "work_mode":   work_mode,
        "category":    raw.get("category")    or raw.get("_category",    "other"),
        "salary":      raw.get("salary")      or raw.get("_salary",      ""),
        "description": raw.get("description") or raw.get("_description", ""),
        "skills":      raw.get("skills", ""),
        "url":         raw.get("url")         or raw.get("_url",         "#"),
        "source":      raw.get("source")      or raw.get("_source",      ""),
        "posted_date": raw.get("posted_date") or raw.get("_posted_date", ""),
        "mode_badge":  get_mode_badge(work_mode),
        "type_badge":  get_type_badge(job_type),
        "cat_badge":   get_cat_badge(raw.get("category", "other")),
        "cat_icon":    get_cat_icon(raw.get("category", "other")),
    }


# ---------------------------------------------------------------------------
# Filter helpers
# ---------------------------------------------------------------------------

# Major Indian hiring cities/hubs (matched case-insensitively as substrings).
_INDIA_CITY_TOKENS = (
    "bengaluru", "bangalore", "mumbai", "delhi", "new delhi", "gurgaon",
    "gurugram", "noida", "hyderabad", "pune", "chennai", "kolkata",
    "ahmedabad", "jaipur", "kochi", "trivandrum", "coimbatore", "mysore",
    "mangalore", "vijayawada", "visakhapatnam", "nagpur", "indore", "bhopal",
    "lucknow", "kanpur", "surat", "vadodara", "rajkot", "jodhpur", "kota",
)


def _location_matches(query: str, job_location: str) -> bool:
    """Loose location matching: tokens, remote, India."""
    if not query:
        return True
    q = query.strip().lower()
    loc = (job_location or "").lower()
    if q == "india" or q in ("remote", "work from home", "wfh", "anywhere"):
        return True
    if q in loc:
        return True
    for token in _INDIA_CITY_TOKENS:
        if token in q and token in loc:
            return True
    return False


def _job_passes_filters(job: dict, location: str, job_type: str,
                        work_mode: str, category: str) -> bool:
    if location and not _location_matches(location, job.get("location") or ""):
        return False
    if job_type and job.get("job_type") != job_type:
        return False
    if work_mode and job.get("work_mode") != work_mode:
        return False
    if category and job.get("category") != category:
        return False
    return True


def _matches_query(job: dict, query: str) -> bool:
    """Token-based match: any query token hitting any searchable field passes."""
    if not query:
        return True
    return query_matches(
        {f: (job.get(f) or "") for f in ("title", "company", "description", "location", "skills")},
        query,
    )


# ---------------------------------------------------------------------------
# Sort helper
# ---------------------------------------------------------------------------

def _parse_posted_date(s: str):
    if not s:
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


def _apply_sort(jobs: list, sort: str, query: str = "") -> list:
    if sort == "date":
        return sorted(jobs, key=lambda j: _parse_posted_date(j.get("posted_date", "")) or datetime.min, reverse=True)
    elif sort == "salary-high":
        return sorted(jobs, key=lambda j: _parse_salary_number(j["salary"], "high"), reverse=True)
    elif sort == "salary-low":
        return sorted(jobs, key=lambda j: _parse_salary_number(j["salary"], "low"), reverse=False)
    elif sort == "relevance":
        # Real ranking: weighted field scores + phrase bonus + recency decay.
        # Falls back to newest-first when there is no query.
        return rank_jobs(jobs, query)
    # unknown sort: no reorder
    return jobs


# ---------------------------------------------------------------------------
# Stats helpers
# ---------------------------------------------------------------------------

def _compute_stats(jobs: list) -> dict:
    """Compute aggregate stats for the job list."""
    if not jobs:
        return {"total": 0, "by_category": {}, "by_mode": {}, "by_type": {}, "by_source": {}, "avg_salary": 0}
    
    cats = Counter(j.get("category", "other") for j in jobs)
    modes = Counter(j.get("work_mode", "onsite") for j in jobs)
    types = Counter(j.get("job_type", "full-time") for j in jobs)
    sources = Counter(j.get("source", "unknown") for j in jobs)
    
    salaries = [_parse_salary_number(j.get("salary", ""), "high") for j in jobs if j.get("salary")]
    avg_sal = sum(salaries) / len(salaries) if salaries else 0
    
    return {
        "total": len(jobs),
        "by_category": dict(cats),
        "by_mode": dict(modes),
        "by_type": dict(types),
        "by_source": dict(sources),
        "avg_salary": round(avg_sal, 1)
    }


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Hireco job scraper started — %s IST",
                datetime.now(timezone.utc).astimezone().strftime("%a %d %b %Y %I:%M %p %Z"))
    yield
    logger.info("Hireco job scraper shutting down.")


app = FastAPI(title="Hireco - Job Scraper & Aggregator", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
# Disable Jinja2 template caching entirely
templates = Jinja2Templates(directory="app/templates")
templates.env.cache = None  # Jinja2: cache=None disables the template cache


# ---------------------------------------------------------------------------
# Global exception handlers
# ---------------------------------------------------------------------------

@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return templates.TemplateResponse(
        request, "404.html", {"request": request}, status_code=404
    )


@app.exception_handler(500)
async def server_error_handler(request: Request, exc):
    logger.error("Unhandled error: %s", exc)
    return JSONResponse(
        {"error": "Internal server error", "detail": str(exc)},
        status_code=500,
    )


# ---------------------------------------------------------------------------
# Template helpers (available in all templates)
# ---------------------------------------------------------------------------
# FastAPI has no Flask-style @app.template_global(); register helpers on the
# Jinja environment instead.

def mode_badge(mode: str) -> str:
    return get_mode_badge(mode)

def type_badge(jt: str) -> str:
    return get_type_badge(jt)

def cat_badge(cat: str) -> str:
    return get_cat_badge(cat)

def cat_icon(cat: str) -> str:
    return get_cat_icon(cat)

def cat_label(cat: str) -> str:
    return CAT_LABELS.get(cat, cat.title())

def source_label(src: str) -> str:
    return SOURCE_LABELS.get(src, src.title())

templates.env.globals.update({
    "mode_badge": mode_badge,
    "type_badge": type_badge,
    "cat_badge": cat_badge,
    "cat_icon": cat_icon,
    "cat_label": cat_label,
    "source_label": source_label,
    # Built-in helpers used by index.html pagination
    "max": max,
    "min": min,
})


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
def health():
    return JSONResponse({
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sources": list(SCRAPERS.keys()),
        "posted_jobs": len(POSTED_JOBS),
        "saved_jobs": len(SAVED_JOBS),
    })

@app.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    query:     Optional[str] = Query(None),
    location:  Optional[str] = Query(None),
    job_type:  Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category:  Optional[str] = Query(None),
    source:    Optional[str] = Query(None),
    sort:      str           = Query("relevance"),
    limit:     int           = Query(25),
    page:      int           = Query(1),
):
    srcs = [source] if source else None
    fetch_limit = max(limit * 3, 50)
    # run_all_jobs now returns (jobs, total_count)
    jobs_raw, total_raw = run_all_jobs(
        query=query or "", location=location or "",
        job_type=job_type or "", work_mode=work_mode or "",
        category=category or "", limit=fetch_limit, sources=srcs,
        page=page, per_page=limit
    )

    # Normalise + dedup by (source, url, title)
    seen_sigs: set = set()
    jobs_list = []
    for raw in jobs_raw:
        job = _build_job_dict(raw)
        if not job["title"]:
            continue
        if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
            continue
        if not _matches_query(job, query or ""):
            continue
        sig = (job["source"], job["url"], job["title"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)

    # Include employer-posted jobs
    for job in POSTED_JOBS:
        if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
            continue
        if not _matches_query(job, query or ""):
            continue
        if source and job.get("source") != source:
            continue
        sig = (job["source"], job["url"], job["title"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)

    # Sort
    jobs_list = _apply_sort(jobs_list, sort, query or "")

    # Paginate
    page = max(1, page)
    start = (page - 1) * limit
    paginated_jobs = jobs_list[start: start + limit]
    total_pages = max(1, (len(jobs_list) + limit - 1) // limit)

    # Compute stats for sidebar
    stats = _compute_stats(jobs_list)

    # Build flat filters dict for template
    filters = {
        "query": query or "",
        "location": location or "",
        "job_type": job_type or "",
        "work_mode": work_mode or "",
        "category": category or "",
        "source": source or "",
        "sort": sort or "relevance",
        "limit": limit or 20
    }

    # Render template using TemplateResponse with our no-cache environment
    context = {
        "request": request,
        "jobs": paginated_jobs,
        "page": page,
        "total_pages": total_pages,
        "total": len(jobs_list),
        "filters": filters,
        "sort": sort,
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "categories": CATEGORIES,
        "sources": list(SCRAPERS.keys()) + ["employer"],
        "locations": LOCATIONS_SUGGESTIONS,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
        "cat_labels": CAT_LABELS,
        "cat_icons": CAT_ICONS,
        "cat_colors": CAT_COLORS,
        "source_labels": SOURCE_LABELS,
        "stats": stats,
        "cat_counts": {c: sum(1 for j in jobs_list if j.get("category") == c) for c in CATEGORIES},
        "current_time": datetime.now(timezone.utc).astimezone().strftime(
            "%A %d %B %Y · %I:%M %p %Z"
        ),
        "has_active_filters": any([query, location, job_type, work_mode, category, source]),
    }
    return templates.TemplateResponse(request, "index.html", context)


@app.get("/api/jobs")
def api_jobs(
    query:     Optional[str] = Query(None),
    location:  Optional[str] = Query(None),
    job_type:  Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category:  Optional[str] = Query(None),
    source:    Optional[str] = Query(None),
    sort:      str           = Query("relevance"),
    limit:     int           = Query(25),
    page:      int           = Query(1),
):
    """JSON API endpoint for jobs with pagination."""
    srcs = [source] if source else None
    fetch_limit = max(limit * 3, 50)
    jobs_raw, total_raw = run_all_jobs(
        query=query or "", location=location or "",
        job_type=job_type or "", work_mode=work_mode or "",
        category=category or "", limit=fetch_limit, sources=srcs,
        page=page, per_page=limit
    )

    seen_sigs: set = set()
    jobs_list = []
    for raw in jobs_raw:
        job = _build_job_dict(raw)
        if not job["title"]:
            continue
        if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
            continue
        if not _matches_query(job, query or ""):
            continue
        sig = (job["source"], job["url"], job["title"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)

    for job in POSTED_JOBS:
        if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
            continue
        if not _matches_query(job, query or ""):
            continue
        if source and job.get("source") != source:
            continue
        sig = (job["source"], job["url"], job["title"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)

    jobs_list = _apply_sort(jobs_list, sort, query or "")

    page = max(1, page)
    start = (page - 1) * limit
    paginated_jobs = jobs_list[start: start + limit]
    total_pages = max(1, (len(jobs_list) + limit - 1) // limit)
    stats = _compute_stats(jobs_list)

    return JSONResponse({
        "jobs": paginated_jobs,
        "page": page,
        "total_pages": total_pages,
        "total": len(jobs_list),
        "stats": stats,
        "filters": {
            "query": query or "",
            "location": location or "",
            "job_type": job_type or "",
            "work_mode": work_mode or "",
            "category": category or "",
            "source": source or "",
            "sort": sort or "relevance",
            "limit": limit or 20
        }
    })


@app.get("/job/{job_uid}", response_class=HTMLResponse)
def job_detail(request: Request, job_uid: str):
    """Job detail page."""
    job = JOB_CACHE.get(job_uid)
    if not job:
        # Try to find in POSTED_JOBS
        for j in POSTED_JOBS:
            if j.get("uid") == job_uid:
                job = j
                break    
    if not job:
        return templates.TemplateResponse(request, "404.html", {"request": request}, status_code=404)
    
    return templates.TemplateResponse(request, "job_detail.html", {
        "request": request,
        "job": job,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
    })


@app.get("/company/{company_name}", response_class=HTMLResponse)
def company_page(request: Request, company_name: str):
    """Company jobs page."""
    # Find all jobs from this company
    company_jobs = []
    for job in JOB_CACHE.values():
        if job.get("company", "").lower() == company_name.lower():
            company_jobs.append(job)
    for job in POSTED_JOBS:
        if job.get("company", "").lower() == company_name.lower():
            company_jobs.append(job)
    
    if not company_jobs:
        return templates.TemplateResponse(request, "404.html", {"request": request}, status_code=404)
    
    # Company info from first job
    first_job = company_jobs[0]
    company_info = {
        "name": first_job.get("company"),
        "size": first_job.get("company_size", ""),
        "industry": first_job.get("company_industry", ""),
        "logo": first_job.get("company_logo", ""),
        "total_jobs": len(company_jobs),
    }
    
    stats = _compute_stats(company_jobs)
    
    return templates.TemplateResponse(request, "company.html", {
        "request": request,
        "company": company_info,
        "jobs": company_jobs,
        "stats": stats,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
    })


@app.get("/categories/{category}", response_class=HTMLResponse)
def category_page(request: Request, category: str):
    """Category browse page."""
    if category not in CATEGORIES:
        return templates.TemplateResponse(request, "404.html", {"request": request}, status_code=404)
    
    # Redirect to home with category filter
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url=f"/?category={category}")


@app.get("/salaries", response_class=HTMLResponse)
def salaries_page(request: Request):
    """Salary insights page."""
    # Aggregate salary data from all cached jobs
    all_jobs = list(JOB_CACHE.values()) + POSTED_JOBS
    
    salary_by_cat = {}
    salary_by_mode = {}
    salary_by_type = {}
    
    for job in all_jobs:
        sal_high = parse_salary_number(job.get("salary", ""), "high")
        sal_low = parse_salary_number(job.get("salary", ""), "low")
        if sal_high == 0 and sal_low == 0:
            continue
        
        cat = job.get("category", "other")
        mode = job.get("work_mode", "onsite")
        jtype = job.get("job_type", "full-time")
        
        salary_by_cat.setdefault(cat, []).append((sal_low, sal_high))
        salary_by_mode.setdefault(mode, []).append((sal_low, sal_high))
        salary_by_type.setdefault(jtype, []).append((sal_low, sal_high))
    
    def avg_range(ranges):
        if not ranges:
            return "N/A"
        avg_low = sum(r[0] for r in ranges) / len(ranges)
        avg_high = sum(r[1] for r in ranges) / len(ranges)
        return f"₹{avg_low:.0f}–{avg_high:.0f} LPA"
    
    cat_salaries = {CAT_LABELS.get(k, k.title()): avg_range(v) for k, v in salary_by_cat.items()}
    mode_salaries = {WORK_MODE_LABELS.get(k, k.title()): avg_range(v) for k, v in salary_by_mode.items()}
    type_salaries = {JOB_TYPE_LABELS.get(k, k.title()): avg_range(v) for k, v in salary_by_type.items()}
    
    return templates.TemplateResponse(request, "salaries.html", {
        "request": request,
        "cat_salaries": cat_salaries,
        "mode_salaries": mode_salaries,
        "type_salaries": type_salaries,
        "cat_icons": CAT_ICONS,
    })


# /docs and /redoc are auto-provided by FastAPI


@app.get("/api/sources")
def api_sources():
    return JSONResponse({
        "sources": list(SCRAPERS.keys()),
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "categories": CATEGORIES,
        "locations": LOCATIONS_SUGGESTIONS,
    })


@app.post("/api/save-job")
async def api_save_job(request: Request):
    body = await request.json()
    job_id = body.get("job_id") or body.get("uid")
    job = JOB_CACHE.get(job_id) if job_id else None
    if job is None and isinstance(body.get("job"), dict):
        job = body["job"]
    if job is None:
        job = body
    # avoid duplicates
    with _SAVED_JOBS_LOCK:
        if not any((j.get("uid") == job.get("uid")) for j in SAVED_JOBS):
            SAVED_JOBS.append(job)
    logger.info("Saved job: %s", job.get("title"))
    return JSONResponse({"success": True, "message": "Job saved", "job": job})


@app.get("/api/saved-jobs")
def api_saved_jobs():
    return JSONResponse({"jobs": SAVED_JOBS, "total": len(SAVED_JOBS)})


@app.post("/api/post-job")
async def api_post_job(request: Request):
    body = await request.json()
    title = (body.get("title") or "").strip()
    company = (body.get("company") or "").strip()
    location = (body.get("location") or "").strip()
    if not title or not company or not location:
        return JSONResponse({"success": False, "message": "Title, company, and location are required"}, status_code=400)

    # Validate URL if provided
    url = (body.get("url") or "").strip()
    if url and url != "#" and not url.startswith(("http://", "https://")):
        return JSONResponse({"success": False, "message": "Application URL must start with http:// or https://"}, status_code=400)

    raw = {
        "title": title,
        "company": company,
        "location": location,
        "job_type": body.get("job_type") or "full-time",
        "work_mode": body.get("work_mode") or "onsite",
        "category": body.get("category") or "other",
        "salary": body.get("salary") or "",
        "description": body.get("description") or "",
        "url": url if url else "#",
        "source": "employer",
        "posted_date": datetime.now(timezone.utc).astimezone().strftime("%d %b %Y"),
    }
    job = _build_job_dict(raw)
    with _JOB_CACHE_LOCK:
        JOB_CACHE[job["uid"]] = job
    with _POSTED_JOBS_LOCK:
        POSTED_JOBS.append(job)
    logger.info("Posted job: %s at %s", job["title"], job["company"])
    return JSONResponse({"success": True, "message": "Job posted successfully", "job": job})


@app.post("/api/unsave-job")
async def api_unsave_job(request: Request):
    body = await request.json()
    job_id = body.get("job_id") or body.get("uid")
    global SAVED_JOBS
    with _SAVED_JOBS_LOCK:
        SAVED_JOBS = [j for j in SAVED_JOBS if j.get("uid") != job_id]
    return JSONResponse({"success": True, "message": "Job removed"})


@app.get("/companies", response_class=HTMLResponse)
def companies_page(request: Request):
    # Build company list from cached jobs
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


@app.get("/post-job", response_class=HTMLResponse)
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


@app.get("/saved-jobs", response_class=HTMLResponse)
def saved_jobs_page(request: Request):
    return templates.TemplateResponse(request, "saved_jobs.html", {
        "request": request,
        "jobs": SAVED_JOBS,
    })
