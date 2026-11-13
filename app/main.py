from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Query, Depends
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
import asyncio
from datetime import datetime, timezone
from collections import Counter
from app.scrapers.aggregator import run_all as run_all_jobs
from app.scrapers.fetch_algorithm import fetch_jobs, get_engine
from app.scrapers.aggregator import JOB_TYPES, WORK_MODES, CATEGORIES, SCRAPERS, LOCATIONS_SUGGESTIONS
from app.ranking import rank_jobs, query_matches
from app.ingest import search_stored, ingest_status, ingest_once, start_ingest_loop
from app.models import JobSearchParams
from app.utils.salary import parse_salary, parse_salary_number, format_salary
import app.db as db
import app.alerts as alerts_module
# auth module not available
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
    "landingjobs": "Landing.jobs",
    "eurojobs": "EuroJobs",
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
        "verified":    bool(raw.get("verified", False)),
        "promoted":    bool(raw.get("promoted", False)),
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


# Old <-> new spellings so "Bangalore" also matches "Bengaluru" etc.
_CITY_SYNONYMS = (
    ("bangalore", "bengaluru"), ("bombay", "mumbai"), ("madras", "chennai"),
    ("calcutta", "kolkata"), ("mysore", "mysuru"), ("gurgaon", "gurugram"),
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
    for a, b in _CITY_SYNONYMS:
        if (a in q or b in q) and (a in loc or b in loc):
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


def _normalize_company(name: str) -> str:
    """Normalize company name for deduplication."""
    if not name:
        return ""
    n = name.lower().strip()
    # Remove common suffixes
    for suffix in (" inc", " inc.", " llc", " ltd", " ltd.", " corp", " corp.",
                   " co", " co.", " company", " gmbh", " ag", " plc", " pvt",
                   " pvt.", " limited", " technologies", " tech", " solutions"):
        if n.endswith(suffix):
            n = n[:-len(suffix)].strip()
    # Remove punctuation
    n = re.sub(r"[^a-z0-9\s]", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    return n


def _normalize_title(title: str) -> str:
    """Normalize job title for deduplication."""
    if not title:
        return ""
    t = title.lower().strip()
    # Remove parenthetical content and common noise
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    # Remove level indicators
    t = re.sub(r"\b(i{1,3}|iv|v|sr|jr|senior|junior|lead|principal|staff)\b", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _dedup_key(job: dict) -> str:
    """Generate a dedup key from normalized title + company + location."""
    return f"{_normalize_title(job.get('title', ''))}|{_normalize_company(job.get('company', ''))}|{job.get('location', '').lower().strip()}"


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

def _reload_user_data():
    """Load persisted posted/saved jobs into memory (and JOB_CACHE for detail pages)."""
    try:
        POSTED_JOBS[:] = db.load_posted_jobs()
        SAVED_JOBS[:] = db.load_saved_jobs()
        with _JOB_CACHE_LOCK:
            for j in POSTED_JOBS:
                JOB_CACHE[j["uid"]] = j
        logger.info("Loaded %d posted + %d saved jobs from DB", len(POSTED_JOBS), len(SAVED_JOBS))
    except Exception as e:
        logger.error("Failed to load persisted data: %s", e)


async def _refresh_loop():
    """Periodically refresh the feed and fire due job alerts."""
    minutes = int(os.environ.get("HIRECO_REFRESH_MINUTES", "360"))  # default: every 6h
    if os.environ.get("HIRECO_DISABLE_REFRESH", "").lower() in ("1", "true", "yes"):
        logger.info("Refresh scheduler disabled (HIRECO_DISABLE_REFRESH)")
        return
    try:
        while True:
            await asyncio.sleep(minutes * 60)
            try:
                logger.info("Scheduled refresh starting…")
                jobs, total = await asyncio.to_thread(run_all_jobs, limit=25, sources=None)
                logger.info("Scheduled refresh complete: %d unique jobs", total)
            except Exception as e:
                logger.error("Scheduled refresh failed: %s", e)
            try:
                await asyncio.to_thread(alerts_module.run_all_alerts)
            except Exception as e:
                logger.error("Alert runner failed: %s", e)
    except asyncio.CancelledError:
        logger.info("Refresh scheduler stopped")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    _reload_user_data()
    try:
        start_ingest_loop()  # background crawler accumulating jobs into SQLite
    except Exception:
        logger.exception("ingest loop failed to start")
    scheduler_task = asyncio.create_task(_refresh_loop())
    logger.info("Hireco job scraper started — %s IST",
                datetime.now(timezone.utc).astimezone().strftime("%a %d %b %Y %I:%M %p %Z"))
    yield
    scheduler_task.cancel()
    try:
        await scheduler_task
    except asyncio.CancelledError:
        pass
    logger.info("Hireco job scraper shutting down.")


app = FastAPI(title="Hireco - Job Scraper & Aggregator", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
# Disable Jinja2 template caching entirely
templates = Jinja2Templates(directory="app/templates")
templates.env.cache = None  # Jinja2: cache=None disables the template cache

# Wire up authentication routes
# auth router not available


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
    try:
        db_counts = db.counts()
    except Exception:
        db_counts = {}
    return JSONResponse({
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sources": list(SCRAPERS.keys()),
        "posted_jobs": len(POSTED_JOBS),
        "saved_jobs": len(SAVED_JOBS),
        "database": "sqlite",
        **db_counts,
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
    # Pull a large pool from the sources and paginate locally, so the UI total
    # reflects everything the engines found (not just the first slice).
    fetch_limit = 500
    # run_all_jobs now returns (jobs, total_count)
    jobs_raw, total_raw = run_all_jobs(
        query=query or "", location=location or "",
        job_type=job_type or "", work_mode=work_mode or "",
        category=category or "", limit=fetch_limit, sources=srcs,
        page=page, per_page=limit
    )

    # Normalise + dedup by (source, url, title)
    seen_sigs: set = set()
    dedup_keys: set = set()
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
        if sig in seen_sigs:
            continue
        dk = _dedup_key(job)
        if dk and dk in dedup_keys and job.get("source") not in ("employer",):
            continue
        seen_sigs.add(sig)
        if dk:
            dedup_keys.add(dk)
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

    # Accumulated jobs from the ingestion crawler — the stored pool grows
    # over time and is merged into every search.
    try:
        existing_ids = {j.get("id") for j in jobs_list}
        for raw in search_stored(query or "", location or "", job_type or "",
                                 work_mode or "", category or "", source or "",
                                 limit=500):
            job = _build_job_dict(raw)
            if job.get("id") and job.get("id") in existing_ids:
                continue
            sig = (job["source"], job["url"], job["title"])
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)
    except Exception:
        logger.exception("stored-job merge failed")

    # Sort
    jobs_list = _apply_sort(jobs_list, sort, query or "")
    # Promoted (employer-paid) postings pinned first, stable order preserved otherwise
    jobs_list = sorted(jobs_list, key=lambda j: 0 if j.get("promoted") else 1)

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
    # Pull a large pool from the sources and paginate locally, so the UI total
    # reflects everything the engines found (not just the first slice).
    fetch_limit = 500
    _engine_sort_map = {
        "date": "recent",
        "salary-high": "salary",
        "salary-low": "salary",
        "relevance": "relevance",
    }
    _fetch = fetch_jobs(
        query=query or "", location=location or "",
        job_type=job_type or "", work_mode=work_mode or "",
        category=category or "", limit=fetch_limit,
        sources=srcs, sort=_engine_sort_map.get(sort, "smart"),
        page=1, per_page=fetch_limit
    )
    jobs_raw = _fetch.get("jobs", [])
    total_raw = _fetch.get("total", len(jobs_raw))

    seen_sigs: set = set()
    dedup_keys: set = set()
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
        if sig in seen_sigs:
            continue
        dk = _dedup_key(job)
        if dk and dk in dedup_keys and job.get("source") not in ("employer",):
            continue
        seen_sigs.add(sig)
        if dk:
            dedup_keys.add(dk)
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

    # Accumulated jobs from the ingestion crawler — the stored pool grows
    # over time and is merged into every search.
    try:
        existing_ids = {j.get("id") for j in jobs_list}
        for raw in search_stored(query or "", location or "", job_type or "",
                                 work_mode or "", category or "", source or "",
                                 limit=500):
            job = _build_job_dict(raw)
            if job.get("id") and job.get("id") in existing_ids:
                continue
            sig = (job["source"], job["url"], job["title"])
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)
    except Exception:
        logger.exception("stored-job merge failed")

    jobs_list = _apply_sort(jobs_list, sort, query or "")
    jobs_list = sorted(jobs_list, key=lambda j: 0 if j.get("promoted") else 1)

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
    
    sample_size = sum(
        1 for j in all_jobs
        if parse_salary_number(j.get("salary", ""), "high") or parse_salary_number(j.get("salary", ""), "low")
    )

    return templates.TemplateResponse(request, "salaries.html", {
        "request": request,
        "cat_salaries": cat_salaries,
        "mode_salaries": mode_salaries,
        "type_salaries": type_salaries,
        "cat_icons": CAT_ICONS,
        "sample_size": sample_size,
    })


# ---------------------------------------------------------------------------
# Admin: verify / promote employer postings
# ---------------------------------------------------------------------------

def _admin_auth(request: Request):
    token = os.environ.get("HIRECO_ADMIN_TOKEN", "")
    if not token:
        return False, "Admin endpoints disabled — set HIRECO_ADMIN_TOKEN"
    if request.headers.get("x-admin-token", "") != token:
        return False, "Invalid admin token"
    return True, ""


@app.post("/api/admin/posts/{uid}/verify")
def admin_verify(uid: str, request: Request):
    ok, err = _admin_auth(request)
    if not ok:
        return JSONResponse({"success": False, "message": err}, status_code=403)
    saved = db.set_posted_job_flag(uid, "verified", True)
    _reload_user_data()
    return JSONResponse({"success": saved})


@app.post("/api/admin/posts/{uid}/unverify")
def admin_unverify(uid: str, request: Request):
    ok, err = _admin_auth(request)
    if not ok:
        return JSONResponse({"success": False, "message": err}, status_code=403)
    saved = db.set_posted_job_flag(uid, "verified", False)
    _reload_user_data()
    return JSONResponse({"success": saved})


@app.post("/api/admin/posts/{uid}/promote")
def admin_promote(uid: str, request: Request):
    ok, err = _admin_auth(request)
    if not ok:
        return JSONResponse({"success": False, "message": err}, status_code=403)
    saved = db.set_posted_job_flag(uid, "promoted", True)
    _reload_user_data()
    return JSONResponse({"success": saved})


@app.post("/api/admin/posts/{uid}/unpromote")
def admin_unpromote(uid: str, request: Request):
    ok, err = _admin_auth(request)
    if not ok:
        return JSONResponse({"success": False, "message": err}, status_code=403)
    saved = db.set_posted_job_flag(uid, "promoted", False)
    _reload_user_data()
    return JSONResponse({"success": saved})


# ---------------------------------------------------------------------------
# Ingestion store — background crawler status and manual triggers
# ---------------------------------------------------------------------------

@app.get("/api/ingest/status")
def api_ingest_status():
    return JSONResponse(ingest_status())


@app.post("/api/ingest/run")
def api_ingest_run():
    return JSONResponse(ingest_once())


# Register the user-facing routers (saved jobs, tracker, alerts, employer tools)
from app import routes
routes.init_app(app)

