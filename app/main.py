from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from typing import Optional, List, Tuple, Dict, Any
import io
import csv
import logging
import re
import threading
import uuid
import json
import os
import asyncio
from dotenv import load_dotenv

# Rate limiting
from app.rate_limit import RateLimitMiddleware, DEFAULT_RULES
# CSRF Protection
from app.csrf import CSRFMiddleware

# New middleware
from app.middleware import (
    RequestIDMiddleware,
    RequestTimingMiddleware,
    RequestLoggingMiddleware,
    ErrorHandlingMiddleware,
    SecurityHeadersMiddleware,
    setup_middleware,
    register_exception_handlers
)
from app.health_check import run_health_checks, liveness_check, readiness_check
from app.logging_config import setup_logging, get_logger

load_dotenv()
from datetime import datetime, timezone
from collections import Counter
from app.scrapers.aggregator import run_all as run_all_jobs
from app.scrapers.fetch_algorithm import fetch_jobs, get_engine
from app.scrapers.aggregator import (JOB_TYPES, WORK_MODES, CATEGORIES,
                                     SCRAPERS, LOCATIONS_SUGGESTIONS,
                                     SENIORITY_LEVELS, SENIORITY_LABELS,
                                     SOURCE_LABELS as AGGREGATOR_SOURCE_LABELS)
from app.scrapers.roles import all_seniority_levels, infer_seniority, seniority_label
from app.category_filters import (
    CATEGORY_FILTER_GROUPS,
    all_category_filter_values,
    category_matches,
)
from app.ranking import rank_jobs, query_matches
from app.ingest import (
    search_stored, ingest_status, ingest_once, start_ingest_loop,
    filter_genuine_jobs, cleanup_ingested_jobs, _is_valid_job_url,
)
from app.search import ensure_search_index, index_jobs, search_jobs
from app.messaging.ws_manager import ws_manager
from app.messaging.redis_pubsub import redis_pubsub
from app.models import JobSearchParams
from app.utils.salary import parse_salary, parse_salary_number, format_salary
from app.dependencies import init_db, get_db
import app.alerts as alerts_module
# --- Core Extension Feature Routers ---
from app.oauth import router as oauth_router
from app.oauth2 import router as oauth2_router
from app.totp import router as totp_router, init_totp_tables
from app.messaging import router as messaging_router, init_messaging_tables
from app.admin import router as admin_router, init_admin_tables
try:
    from app.reviews import router as reviews_router
except Exception:
    reviews_router = None
try:
    from app.gdpr import router as gdpr_router
except Exception:
    gdpr_router = None
_parse_salary_number = parse_salary_number  # backward-compat alias
try:
    from app.resume_ml import router as resume_ml_router
except Exception:
    resume_ml_router = None

# New persistent resume router with full CRUD, builder, templates, sharing
try:
    from app.resume_router import router as resume_router
except Exception as _e:
    resume_router = None
    logging.getLogger(__name__).warning(f"Resume router not loaded: {_e}")

# Initialize 2FA, Messaging, and Admin tables on module load
try:
    init_totp_tables()
    init_messaging_tables()
    init_admin_tables()
except Exception as _e:
    logging.getLogger(__name__).warning(f"Feature table init notice: {_e}")

# --- Structured Logging Setup ---
setup_logging(
    level=os.getenv("LOG_LEVEL", "INFO"),
    json_format=os.getenv("LOG_JSON", "false").lower() == "true",
    log_file=os.getenv("LOG_FILE")
)
logger = get_logger(__name__)

# ── Sentry error tracking ──
# Initialize after environment loading and logger setup so optional telemetry
# cannot prevent the application from importing when configuration is missing.
try:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
    from sentry_sdk.integrations.redis import RedisIntegration

    sentry_sdk.init(
        dsn=os.environ.get("SENTRY_DSN") or None,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "development"),
        traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        integrations=[
            FastApiIntegration(transaction_style="endpoint"),
            SqlalchemyIntegration(),
            RedisIntegration(),
        ],
        send_default_pii=False,
    )
    logger.info("Sentry error tracking initialized")
except ImportError:
    logger.debug("sentry-sdk not installed; error tracking disabled")
except Exception as exc:  # pragma: no cover - defensive
    logger.warning("Sentry initialization failed: %s", exc)

# --- Log rotation: keep daily logs, 7-day retention ---
import logging.handlers
import os as _os
_log_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "logs")
_os.makedirs(_log_dir, exist_ok=True)
_rotating_handler = logging.handlers.TimedRotatingFileHandler(
    _os.path.join(_log_dir, "hireco.log"),
    when="D", interval=1, backupCount=7, encoding="utf-8",
)
_rotating_handler.setFormatter(logging.Formatter(
    "%(asctime)s %(name)s %(levelname)s %(message)s"
))
logging.getLogger().addHandler(_rotating_handler)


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
CAT_LABELS.update({
    "hr": "HR & Recruitment",
    "hr-recruitment": "HR & Recruitment",
    "customer support": "Customer Support",
    "customer-support": "Customer Support",
    "sales-bd": "Sales & BD",
    "qa-testing": "QA & Testing",
    "devops-cloud": "DevOps & Cloud",
    "software-development": "Software Development",
    "data-science": "Data Science",
    "data-analytics": "Data Analytics",
    "machine-learning": "Machine Learning",
    "finance-accounting": "Finance & Accounting",
    "design-ux": "Design & UX",
    "product-management": "Product Management",
    "cybersecurity": "Cybersecurity",
    "frontend": "Frontend",
    "backend": "Backend",
    "fullstack": "Fullstack",
    "mobile": "Mobile",
    "other": "Other",
})

SOURCE_LABELS = {
    "indeed": "Indeed",
    "linkedin": "LinkedIn",
    "naukri": "Naukri",
    "employer": "Direct Posting",
    "companies": "Company Career Sites",
    "ats": "Greenhouse / Lever / Ashby ATS",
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
    "workingnomads": "Working Nomads",
    "skipthedrive": "SkipTheDrive",
    "jobspresso": "Jobspresso",
    "demo": "Demo",
}
# Merge aggregator labels (covers any additional sources)
SOURCE_LABELS.update(AGGREGATOR_SOURCE_LABELS)

CAT_ICONS = {
    "engineering":      "fa-code",
    "design":           "fa-palette",
    "data":             "fa-database",
    "marketing":        "fa-bullhorn",
    "sales":            "fa-handshake",
    "hr":               "fa-users",
    "operations":       "fa-cogs",
    "customer support": "fa-headset",
    "customer-support": "fa-headset",
    "product":          "fa-diagram-project",
    "finance":          "fa-coins",
    "healthcare":       "fa-heart-pulse",
    "legal":            "fa-scale-balanced",
    "education":        "fa-graduation-cap",
    "logistics":        "fa-truck",
    "manufacturing":    "fa-industry",
    "consulting":       "fa-user-tie",
    "other":            "fa-briefcase",
    "hr-recruitment":   "fa-users",
    "qa-testing":       "fa-vial-circle-check",
    "devops-cloud":     "fa-cloud",
    "sales-bd":         "fa-handshake",
    "cybersecurity":    "fa-shield-halved",
    "frontend":         "fa-laptop-code",
    "backend":          "fa-server",
    "fullstack":        "fa-layer-group",
    "mobile":           "fa-mobile-screen",
    "data-science":     "fa-chart-pie",
    "data-analytics":   "fa-chart-line",
    "machine-learning": "fa-brain",
    "finance-accounting": "fa-coins",
    "software-development": "fa-code",
    "product-management": "fa-diagram-project",
    "design-ux":        "fa-palette",
    # display name lookups
    "hr & recruitment": "fa-users",
    "qa & testing":     "fa-vial-circle-check",
    "devops & cloud":   "fa-cloud",
    "sales & bd":       "fa-handshake",
    "finance & accounting": "fa-coins",
    "design & ux":      "fa-palette",
    "software development": "fa-code",
    "product management": "fa-diagram-project",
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
    jid = raw.get("id") or raw.get("_id") or raw.get("uid") or str(uuid.uuid4())
    job = {
        "id":          jid,
        "uid":         jid,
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
    for key in (
        "employer_id", "status", "expires_at", "views", "applies", "seniority",
        "seniority_level", "experience_min", "experience_max", "benefits",
        "application_deadline", "contact_person", "application_instructions",
        "equal_opportunity_statement", "remote_policy", "relocation_assistance",
        "visa_sponsorship", "screening_questions", "source_type", "source_url",
        "consent_verified", "robots_txt_ok", "snippet_only", "deep_link_only",
        "schema_json_ld",
    ):
        if key in raw:
            job[key] = raw[key]
    return job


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


_LOCATION_MARKET_TERMS = {
    "india": ("india", *_INDIA_CITY_TOKENS),
    "remote": (),
    "work from home": (),
    "wfh": (),
    "anywhere": (),
    "united states": (
        "united states", "united states of america", "usa", "u.s.", "us only",
        "remote - us", "san francisco", "new york", "austin", "seattle",
        "chicago", "boston", "los angeles", "california", "texas", "washington",
    ),
    "usa": (
        "united states", "united states of america", "usa", "u.s.", "us only",
        "remote - us", "san francisco", "new york", "austin", "seattle",
        "chicago", "boston", "los angeles", "california", "texas", "washington",
    ),
    "us": (
        "united states", "united states of america", "usa", "u.s.", "us only",
        "remote - us", "san francisco", "new york", "austin", "seattle",
        "chicago", "boston", "los angeles", "california", "texas", "washington",
    ),
    "united kingdom": ("united kingdom", "uk", "britain", "england", "scotland", "wales", "london", "manchester", "edinburgh", "glasgow"),
    "uk": ("united kingdom", "uk", "britain", "england", "scotland", "wales", "london", "manchester", "edinburgh", "glasgow"),
    "germany": ("germany", "berlin", "munich", "frankfurt", "hamburg", "cologne", "stuttgart"),
    "canada": ("canada", "toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo"),
    "australia": ("australia", "sydney", "melbourne", "brisbane", "perth", "canberra"),
    "singapore": ("singapore",),
    "europe": (
        "europe", "united kingdom", "uk", "germany", "france", "netherlands", "ireland", "spain", "italy",
        "portugal", "poland", "sweden", "denmark", "norway", "switzerland", "austria",
        "belgium", "finland", "greece", "czech", "prague", "berlin", "munich", "paris",
        "london", "dublin", "amsterdam", "lisbon", "madrid", "rome", "stockholm", "oslo",
        "zurich", "zürich", "geneva", "copenhagen", "warsaw", "vienna", "helsinki",
    ),
    "eurozone": (
        "eurozone", "euro zone", "germany", "france", "netherlands", "ireland", "spain",
        "italy", "portugal", "austria", "belgium", "finland", "greece", "estonia", "latvia",
        "lithuania", "luxembourg", "malta", "cyprus", "slovakia", "slovenia", "croatia",
        "berlin", "munich", "frankfurt", "paris", "lyon", "marseille", "amsterdam",
        "rotterdam", "dublin", "cork", "madrid", "barcelona", "rome", "milan", "lisbon",
        "vienna", "brussels", "helsinki", "athens", "tallinn", "riga", "vilnius",
    ),
    "switzerland": ("switzerland", "zurich", "zürich", "geneva", "basel", "bern", "lausanne"),
    "united arab emirates": ("united arab emirates", "uae", "dubai", "abu dhabi", "sharjah"),
    "uae": ("united arab emirates", "uae", "dubai", "abu dhabi", "sharjah"),
    "japan": ("japan", "tokyo", "osaka", "kyoto", "nagoya", "fukuoka"),
    "new zealand": ("new zealand", "auckland", "wellington", "christchurch"),
    "hong kong": ("hong kong",),
    "kuwait": ("kuwait", "kuwait city"),
    "bahrain": ("bahrain", "manama"),
    "oman": ("oman", "muscat"),
    "jordan": ("jordan", "amman"),
    "qatar": ("qatar", "doha"),
    "saudi arabia": ("saudi arabia", "riyadh", "jeddah", "dammam", "khobar"),
    "france": ("france", "paris", "lyon", "marseille", "toulouse", "bordeaux", "nantes"),
    "ireland": ("ireland", "dublin", "cork", "galway"),
    "netherlands": ("netherlands", "amsterdam", "rotterdam", "eindhoven", "utrecht", "the hague"),
    "sweden": ("sweden", "stockholm", "gothenburg", "malmö", "malmo"),
    "norway": ("norway", "oslo", "bergen", "trondheim"),
    "denmark": ("denmark", "copenhagen", "aarhus"),
}


def _location_matches(query: str, job_location: str, work_mode: str = "") -> bool:
    """Match country, region, and city variants used by job sources."""
    if not query:
        return True
    q = query.strip().lower()
    loc = (job_location or "").lower()
    if q in loc:
        return True
    if q in ("remote", "work from home", "wfh", "anywhere"):
        return (
            "remote" in (work_mode or "").lower()
            or any(term in loc for term in ("remote", "work from home", "wfh", "anywhere", "worldwide"))
        )
    market_terms = _LOCATION_MARKET_TERMS.get(q)
    if market_terms and any(term in loc for term in market_terms):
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
    if category and not category_matches(job.get("category"), category, job.get("title", "")):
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
    # Remove parenthetical / bracketed content
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\[[^\]]*\]", "", t)
    # Remove punctuation
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    # Remove level indicators and hiring noise
    t = re.sub(r"\b(i{1,3}|iv|v|sr|jr|senior|junior|lead|principal|staff|hiring|urgent|immediate)\b", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _normalize_location(loc: str) -> str:
    if not loc:
        return ""
    l = loc.lower().strip()
    if any(k in l for k in ("remote", "wfh", "anywhere", "telecommute", "virtual")):
        return "remote"
    l = re.sub(r"[^a-z0-9\s]", " ", l)
    return re.sub(r"\s+", " ", l).strip()


def _dedup_key(job: dict) -> str:
    """Generate a dedup key from normalized title + company + canonical location."""
    return f"{_normalize_title(job.get('title', ''))}|{_normalize_company(job.get('company', ''))}|{_normalize_location(job.get('location', ''))}"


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
        return sorted(jobs, key=lambda j: _parse_salary_number(j.get("salary", ""), "high"), reverse=True)
    elif sort == "salary-low":
        return sorted(jobs, key=lambda j: _parse_salary_number(j.get("salary", ""), "low"), reverse=False)
    elif sort in ("match", "fit"):
        # Best Fit Match: blends ranking with high skill overlap and recency
        from app.sorter import sort_jobs
        return sort_jobs(jobs, mode="relevance", query=query)
    elif sort == "smart":
        from app.sorter import sort_jobs
        return sort_jobs(jobs, mode="smart", query=query)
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
        return {"total": 0, "by_category": {}, "by_mode": {}, "by_type": {},
                "by_source": {}, "by_seniority": {}, "avg_salary": 0}
    
    cats = Counter(j.get("category", "other") for j in jobs)
    modes = Counter(j.get("work_mode", "onsite") for j in jobs)
    types = Counter(j.get("job_type", "full-time") for j in jobs)
    sources = Counter(j.get("source", "unknown") for j in jobs)
    seniorities = Counter(j.get("seniority", "mid") for j in jobs)
    
    salaries = [_parse_salary_number(j.get("salary", ""), "high") for j in jobs if j.get("salary")]
    avg_sal = sum(salaries) / len(salaries) if salaries else 0
    
    return {
        "total": len(jobs),
        "companies": len(set(j.get("company") for j in jobs if j.get("company"))),
        "by_category": dict(cats),
        "by_mode": dict(modes),
        "by_type": dict(types),
        "by_source": dict(sources),
        "by_seniority": dict(seniorities),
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
                jobs, total = await asyncio.to_thread(run_all_jobs, limit=1000000, sources=None)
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
    # --- Advanced DB ---
    try:
        from app.database_extensions import init_advanced_db
        init_advanced_db()
    except Exception as _e:
        logging.getLogger(__name__).warning(f"Advanced DB init notice: {_e}")
    try:
        start_ingest_loop()  # background crawler accumulating jobs into SQLite
    except Exception:
        logger.exception("ingest loop failed to start")
    # --- Advanced: Redis pub/sub for WebSocket scaling ---
    try:
        await redis_pubsub.connect()
    except Exception:
        logger.exception("Redis pub/sub failed to start")
    # --- Advanced: Search index ---
    try:
        ensure_search_index()
    except Exception:
        logger.exception("Search index init failed")
    scheduler_task = asyncio.create_task(_refresh_loop())
    logger.info("Hireco job scraper started — %s IST",
                datetime.now(timezone.utc).astimezone().strftime("%a %d %b %Y %I:%M %p %Z"))
    yield
    scheduler_task.cancel()
    try:
        await scheduler_task
    except asyncio.CancelledError:
        pass
    try:
        await redis_pubsub.disconnect()
    except Exception:
        pass
    try:
        from app.scrapers.ethical_crawler import close_ethical_crawler
        await close_ethical_crawler()
    except Exception:
        pass
    logger.info("Hireco job scraper shutting down.")


app = FastAPI(title="Hireco - Job Scraper & Aggregator", lifespan=lifespan)

# ── CORS middleware ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:8010",
        "http://127.0.0.1:8010",
        "https://hireco-jobs.web.app",
        "https://hireco-jobs.firebaseapp.com",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-User-Id"],
)

# ── Rate limiting middleware ──
redis_url = os.environ.get("REDIS_URL")
app.add_middleware(
    RateLimitMiddleware,
    rules=DEFAULT_RULES,
    redis_url=redis_url,
    header_prefix="X-RateLimit"
)

# ── CSRF Protection middleware ──
app.add_middleware(
    CSRFMiddleware,
    secret_key=os.environ.get("HIRECO_CSRF_SECRET"),
    cookie_name="csrf_token",
    header_name="X-CSRF-Token",
    exempt_paths={
        "/health", "/api/health", "/api/sources", "/api/auth/login",
        "/api/auth/register", "/api/auth/google-login", "/api/auth/apple-login",
        "/api/auth/guest-login", "/api/auth/me", "/static/", "/favicon.ico",
        "/manifest.json", "/api/ingest/status", "/api/ingest/run",
        "/api/telemetry", "/api/admin/", "/api/post-job",
        "/api/save-job", "/api/unsave-job", "/api/track-job",
        "/api/tracked/", "/api/alerts", "/api/alerts/run-all",
        "/api/messages/", "/api/connections/", "/api/network/",
        "/api/profile/", "/api/resume/", "/api/employer/",
        "/api/network/", "/api/notifications/", "/api/analytics/",
        "/api/messages/attachments", "/api/search/"
    },
    cookie_secure=True,  # Set to True in production (HTTPS)
    cookie_samesite="lax"
)

# Setup middleware (request ID, timing, logging, error handling, security headers)
setup_middleware(app)

# Register exception handlers
register_exception_handlers(app)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
# Disable Jinja2 template caching entirely
templates = Jinja2Templates(directory="app/templates")
templates.env.cache = None  # Jinja2: cache=None disables the template cache

# Wire up authentication routes
from app.auth import router as auth_router
app.include_router(auth_router)

# Mount Social Login (OAuth2), Two-Factor Authentication (TOTP), Messaging, and Admin
app.include_router(oauth_router)
app.include_router(oauth2_router)
app.include_router(totp_router)
app.include_router(messaging_router)
app.include_router(admin_router)

if reviews_router:
    app.include_router(reviews_router)
if gdpr_router:
    app.include_router(gdpr_router)
if resume_ml_router:
    app.include_router(resume_ml_router)

# New persistent resume router with CRUD, builder, templates, sharing
if resume_router:
    app.include_router(resume_router)

# Mount Extended Routes (Profile, Resume, Employer, Network, Notifications, Analytics)
from app.routes_extended import router as extended_router
app.include_router(extended_router)

# Mount Employer API routes (direct job posting via API keys)
from app.scrapers import employer_api_router
app.include_router(employer_api_router)

# ── New modular API routers ──
from app.api.jobs import router as jobs_router
from app.api.admin import router as admin_router
from app.api.ingest import router as ingest_router
from app.api.companies import router as companies_router
from app.api.search import router as search_router

app.include_router(jobs_router)
app.include_router(admin_router)
app.include_router(ingest_router)
app.include_router(companies_router)
app.include_router(search_router)

logger.info("Modular API routers registered")


# ── Service Worker scope header ──
@app.middleware("http")
async def sw_scope_header(request, call_next):
    response = await call_next(request)
    if request.url.path.endswith("sw.js"):
        response.headers["Service-Worker-Allowed"] = "/"
    return response

# ── Prometheus metrics ──
try:
    from app.metrics import setup_metrics
    setup_metrics(app)
    logger.info("Prometheus metrics enabled at /metrics")
except ImportError:
    logger.debug("prometheus_client not installed; metrics disabled")
except Exception as exc:  # pragma: no cover - defensive
    logger.warning("Prometheus metrics setup failed: %s", exc)

# ── Cache warm-up on startup ──
@app.on_event("startup")
async def _warm_cache():
    try:
        from app.cache import warm_cache
        await warm_cache()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Cache warm-up failed: %s", exc)

# ── Security headers middleware ──
@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    
    # Only set HSTS on HTTPS
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    
    # Content Security Policy
    csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
        "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com data:; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://*.supabase.co https://*.supabase.io https://cdnjs.cloudflare.com https://fonts.googleapis.com https://fonts.gstatic.com; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "base-uri 'self'; "
        "object-src 'none'"
    )
    response.headers["Content-Security-Policy"] = csp
    
    return response


# ---------------------------------------------------------------------------
# Global exception handlers
# ---------------------------------------------------------------------------

@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    # API routes should get JSON errors, not the HTML 404 page
    if request.url.path.startswith("/api/"):
        detail = getattr(exc, "detail", None) or "Not found"
        return JSONResponse({"detail": detail}, status_code=404)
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


# --- Health Check Endpoints ---
@app.get("/health", include_in_schema=False)
async def health():
    """Full health check with dependency verification."""
    return run_health_checks()


@app.get("/liveness", include_in_schema=False)
async def liveness():
    """Liveness probe - minimal check for k8s."""
    return liveness_check()


@app.get("/readiness", include_in_schema=False)
async def readiness():
    """Readiness probe - checks critical dependencies."""
    return readiness_check()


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

def format_number(val) -> str:
    try:
        return f"{int(val):,}"
    except (ValueError, TypeError):
        return str(val)

templates.env.filters["format_number"] = format_number

orig_url_for = templates.env.globals.get("url_for")
if orig_url_for:
    def safe_url_for(name: str, **params):
        if name == "static" and "filename" in params and "path" not in params:
            params["path"] = params.pop("filename")
        return orig_url_for(name, **params)
    templates.env.globals["url_for"] = safe_url_for

from app.config import settings

# VAPID public key for push notifications (injected into templates)
VAPID_PUBLIC_KEY = settings.VAPID_PUBLIC_KEY or ""

templates.env.globals.update({
    "mode_badge": mode_badge,
    "type_badge": type_badge,
    "cat_badge": cat_badge,
    "cat_icon": cat_icon,
    "cat_label": cat_label,
    "source_label": source_label,
    "cat_labels": CAT_LABELS,
    "cat_icons": CAT_ICONS,
    "job_type_labels": JOB_TYPE_LABELS,
    "work_mode_labels": WORK_MODE_LABELS,
    "source_labels": SOURCE_LABELS,
    "job_types": JOB_TYPES,
    "work_modes": WORK_MODES,
    "categories": CATEGORIES,
    "category_filter_groups": CATEGORY_FILTER_GROUPS,
    # Built-in helpers used by index.html pagination
    "max": max,
    "min": min,
    "VAPID_PUBLIC_KEY": VAPID_PUBLIC_KEY,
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

def get_filtered_jobs(
    query: Optional[str] = None,
    location: Optional[str] = None,
    job_type: Optional[str] = None,
    work_mode: Optional[str] = None,
    category: Optional[str] = None,
    source: Optional[str] = None,
    seniority: Optional[str] = None,
    sort: str = "relevance",
    refresh: bool = False,
    limit: int = 1000000,
    track: Optional[str] = None,
    min_salary: Optional[float] = None,
    posted_within: Optional[int] = None,
    genuine_only: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Instant database-first search with SQLite stored jobs and live fallback."""
    seen_sigs: set = set()
    dedup_keys: set = set()
    jobs_list: List[Dict[str, Any]] = []

    # 1. Search SQLite stored database jobs (instant, sub-5ms)
    try:
        # Country and region shortcuts use city aliases too, so let the matcher
        # below evaluate them instead of narrowing SQL to the literal label.
        stored_location = "" if (location or "").strip().lower() in _LOCATION_MARKET_TERMS else (location or "")
        stored = search_stored(
            query=query or "", location=stored_location,
            job_type=job_type or "", work_mode=work_mode or "",
            category=category or "", source=source or "",
            limit=limit
        )
        for raw in stored:
            job = _build_job_dict(raw)
            if not job["title"]:
                continue
            if location and not _location_matches(location, job.get("location") or "", job.get("work_mode") or ""):
                continue
            # Infer seniority if not already present
            if not job.get("seniority"):
                job["seniority"] = infer_seniority(job.get("title", ""), job.get("description", ""))
                job["seniority_label"] = seniority_label(job["seniority"])
            # Seniority filter
            if seniority and job.get("seniority") != seniority:
                continue
            sig = (job["source"], job["url"], job["title"])
            if sig in seen_sigs:
                continue
            dk = _dedup_key(job)
            if dk and dk in dedup_keys:
                continue
            seen_sigs.add(sig)
            if dk:
                dedup_keys.add(dk)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)
    except Exception as exc:
        logger.exception("Error searching stored jobs: %s", exc)

    # 2. Merge employer-posted jobs
    for job in POSTED_JOBS:
        if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
            continue
        if not _matches_query(job, query or ""):
            continue
        if source and job.get("source") != source:
            continue
        if seniority and job.get("seniority") != seniority:
            continue
        sig = (job["source"], job["url"], job["title"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            with _JOB_CACHE_LOCK:
                JOB_CACHE[job["uid"]] = job
            jobs_list.append(job)

    # 3. Live fallback: if database has 0 matches or refresh=True is requested
    if (len(jobs_list) == 0 or refresh) and (query or location or source or refresh):
        try:
            srcs = [source] if source else None
            jobs_raw, _ = run_all_jobs(
                query=query or "", location=location or "",
                job_type=job_type or "", work_mode=work_mode or "",
                category=category or "", limit=1000000, sources=srcs
            )
            for raw in jobs_raw:
                job = _build_job_dict(raw)
                if not job["title"]:
                    continue
                if not job.get("seniority"):
                    job["seniority"] = infer_seniority(job.get("title", ""), job.get("description", ""))
                    job["seniority_label"] = seniority_label(job["seniority"])
                if not _job_passes_filters(job, location or "", job_type or "", work_mode or "", category or ""):
                    continue
                if seniority and job.get("seniority") != seniority:
                    continue
                if not _matches_query(job, query or ""):
                    continue
                sig = (job["source"], job["url"], job["title"])
                if sig in seen_sigs:
                    continue
                seen_sigs.add(sig)
                with _JOB_CACHE_LOCK:
                    JOB_CACHE[job["uid"]] = job
                jobs_list.append(job)
        except Exception as exc:
            logger.error("Live fetch fallback error: %s", exc)

    # 3.5 Dual-Track Filtering (Tech IT vs Business Non-Tech)
    if track:
        t_clean = track.strip().lower()
        non_tech_cats = {'sales-gtm', 'marketing-growth', 'hr-talent', 'finance-accounting', 'operations-bizops', 'customer-success', 'legal-compliance', 'sales', 'marketing', 'hr', 'finance', 'operations'}
        if t_clean == 'non-tech':
            jobs_list = [j for j in jobs_list if j.get('track') == 'non-tech' or j.get('category') in non_tech_cats]
        elif t_clean == 'tech':
            jobs_list = [j for j in jobs_list if j.get('track') != 'non-tech' and j.get('category') not in non_tech_cats]

    # 3.6 Minimum salary (LPA) & Freshness (days) filtering
    if min_salary is not None and min_salary > 0:
        jobs_list = [
            j for j in jobs_list
            if parse_salary_number(j.get("salary", "")) >= float(min_salary)
        ]

    if posted_within is not None and posted_within > 0:
        from app.ranking import _days_since_posted
        filtered_recent = []
        for j in jobs_list:
            days = _days_since_posted(j.get("posted_date", ""))
            if days is not None and days <= float(posted_within):
                filtered_recent.append(j)
        jobs_list = filtered_recent

    # 3.7 Genuinity & URL validation filter
    if genuine_only:
        trusted_sources = {"ats", "companies", "employer", "linkedin", "indeed", "remoteok", "remotive", "arbeitnow", "himalayas", "jobicy", "weworkremotely", "hackernews", "pythonorg"}
        clean_jobs: List[Dict[str, Any]] = []
        for j in jobs_list:
            src = str(j.get("source", "")).strip().lower()
            if src == "demo":
                continue
            if not _is_valid_job_url(j.get("url", "")):
                continue
            j["verified_source"] = src in trusted_sources or bool(j.get("verified"))
            clean_jobs.append(j)
        jobs_list = clean_jobs

    # 4. Sorting & Ranking
    jobs_list = _apply_sort(jobs_list, sort, query or "")
    jobs_list = sorted(jobs_list, key=lambda j: 0 if j.get("promoted") else 1)
    stats = _compute_stats(jobs_list)
    return jobs_list, stats


@app.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    query:     Optional[str] = Query(None, alias="q"),
    location:  Optional[str] = Query(None),
    job_type:  Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category:  Optional[str] = Query(None),
    source:    Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    min_salary: Optional[float] = Query(None),
    posted_within: Optional[int] = Query(None),
    genuine_only: bool         = Query(True),
    sort:      str           = Query("relevance"),
    refresh:   bool          = Query(False),
    limit:     int           = Query(50),
    page:      int           = Query(1),
):
    if not query and request.query_params.get("query"):
        query = request.query_params.get("query")
        
    jobs_list, stats = get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority,
        sort=sort, refresh=refresh, limit=1000000,
        min_salary=min_salary, posted_within=posted_within,
        genuine_only=genuine_only,
    )

    page = max(1, page)
    start = (page - 1) * limit
    paginated_jobs = jobs_list[start: start + limit]
    total_pages = max(1, (len(jobs_list) + limit - 1) // limit)

    filters = {
        "query": query or "",
        "location": location or "",
        "job_type": job_type or "",
        "work_mode": work_mode or "",
        "category": category or "",
        "source": source or "",
        "seniority": seniority or "",
        "sort": sort or "relevance",
        "limit": limit
    }

    # Generate pagination queries
    def make_page_query(p):
        params = dict(request.query_params)
        params["page"] = str(p)
        return "&".join(f"{k}={v}" for k, v in params.items())

    page_numbers = []
    if total_pages <= 7:
        page_numbers = list(range(1, total_pages + 1))
    else:
        if page <= 4:
            page_numbers = [1, 2, 3, 4, 5, "...", total_pages]
        elif page >= total_pages - 3:
            page_numbers = [1, "...", total_pages - 4, total_pages - 3, total_pages - 2, total_pages - 1, total_pages]
        else:
            page_numbers = [1, "...", page - 1, page, page + 1, "...", total_pages]

    pagination = {
        "page": page,
        "total_pages": total_pages,
        "pages": page_numbers,
        "prev_query": make_page_query(max(1, page - 1)),
        "next_query": make_page_query(min(total_pages, page + 1)),
        "page_queries": {p: make_page_query(p) for p in page_numbers if isinstance(p, int)}
    }

    context = {
        "request": request,
        "jobs": paginated_jobs,
        "page": page,
        "total_pages": total_pages,
        "total_jobs": stats.get("total", len(jobs_list)),
        "companies": stats.get("companies", len(set(j.get("company") for j in jobs_list))),
        "total": len(jobs_list),
        "filters": filters,
        "query": query or "",
        "selected_location": location or "",
        "location": location or "",
        "selected_category": category or "",
        "selected_work_mode": work_mode or "",
        "selected_job_type": job_type or "",
        "selected_source": source or "",
        "selected_seniority": seniority or "",
        "selected_sort": sort,
        "sort": sort,
        "pagination": pagination,
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "seniority_levels": all_seniority_levels(),
        "seniority_labels": SENIORITY_LABELS,
        "categories": CATEGORIES,
        "category_filter_groups": CATEGORY_FILTER_GROUPS,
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
        "has_active_filters": any([query, location, job_type, work_mode, category, source, seniority]),
    }
    return templates.TemplateResponse(request, "index.html", context)


@app.get("/api/jobs")
def api_jobs(
    request:   Request,
    query:     Optional[str] = Query(None, alias="q"),
    location:  Optional[str] = Query(None),
    job_type:  Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category:  Optional[str] = Query(None),
    source:    Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    track:     Optional[str] = Query(None),
    domain:    Optional[str] = Query(None),
    min_salary: Optional[float] = Query(None),
    posted_within: Optional[int] = Query(None),
    genuine_only: bool         = Query(True),
    sort:      str           = Query("relevance"),
    refresh:   bool          = Query(False),
    limit:     int           = Query(50),
    page:      int           = Query(1),
):
    """JSON API endpoint for jobs with instant database-first response."""
    if not query and request.query_params.get("query"):
        query = request.query_params.get("query")
        
    resolved_track = track or domain or request.query_params.get("track") or request.query_params.get("domain")

    jobs_list, stats = get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority,
        sort=sort, refresh=refresh, limit=1000000, track=resolved_track,
        min_salary=min_salary, posted_within=posted_within,
        genuine_only=genuine_only,
    )

    page = max(1, page)
    start = (page - 1) * limit
    paginated_jobs = jobs_list[start: start + limit]
    total_pages = max(1, (len(jobs_list) + limit - 1) // limit)

    return JSONResponse({
        "success": True,
        "jobs": paginated_jobs,
        "page": page,
        "total_pages": total_pages,
        "total": len(jobs_list),
        "total_jobs": stats.get("total", len(jobs_list)),
        "companies": stats.get("companies", len(set(j.get("company") for j in jobs_list))),
        "stats": stats,
        "filters": {
            "query": query or "",
            "location": location or "",
            "job_type": job_type or "",
            "work_mode": work_mode or "",
            "category": category or "",
            "source": source or "",
            "seniority": seniority or "",
            "sort": sort or "relevance",
            "limit": limit
        }
    })


@app.get("/api/job/{job_uid}")
def api_job_detail(job_uid: str):
    """Fetch single job JSON for instant Quick View drawer."""
    job = JOB_CACHE.get(job_uid)
    if not job:
        for j in POSTED_JOBS:
            if j.get("uid") == job_uid:
                job = j
                break
    if not job:
        try:
            conn = db._connect()
            row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ?", (job_uid,)).fetchone()
            if row:
                job = _build_job_dict(dict(row))
            conn.close()
        except Exception:
            pass
    if not job:
        return JSONResponse({"success": False, "error": "Job not found"}, status_code=404)
    return JSONResponse({"success": True, "job": job})


@app.post("/api/generate-cover-letter")
async def api_generate_cover_letter(request: Request):
    """Generate a personalized, tailored cover letter based on job requirements and candidate skills."""
    data = await request.json()
    job_title = (data.get("job_title") or "the role").strip()
    company = (data.get("company") or "your company").strip()
    skills = (data.get("skills") or "software development, problem solving").strip()
    candidate_name = (data.get("candidate_name") or "Candidate").strip()
    experience = (data.get("experience") or "several years of hands-on experience").strip()
    location = (data.get("location") or "").strip()
    description = (data.get("description") or "").strip()

    date_str = datetime.now(timezone.utc).astimezone().strftime("%B %d, %Y")
    skills_list = [s.strip() for s in skills.split(",") if s.strip()]
    key_skills_str = ", ".join(skills_list[:4]) if skills_list else skills

    cover_letter = f"""{candidate_name}
{location}
{date_str}

Hiring Team
{company}

Dear Hiring Team,

I am writing to express my strong enthusiasm for the {job_title} position at {company}. With {experience} and proven expertise in {key_skills_str}, I am excited about the opportunity to contribute immediately to your team's mission.

Throughout my career, I have focused on delivering scalable, high-impact solutions while maintaining exceptional standards of code quality and team collaboration. Having followed {company}'s impressive growth, I admire your approach to engineering and product development.

My core competencies directly align with the requirements of this role:
• Advanced practical experience with {key_skills_str}
• Track record of designing and deploying reliable, user-focused applications
• Proactive problem-solving, rapid adaptability, and cross-functional communication

I welcome the opportunity to discuss how my skill set and background will bring substantial value to {company}. Thank you for your time and consideration.

Sincerely,
{candidate_name}
"""
    return JSONResponse({
        "success": True,
        "cover_letter": cover_letter.strip(),
        "job_title": job_title,
        "company": company
    })


@app.get("/api/export-jobs")
def export_jobs(
    query: Optional[str] = Query(None, alias="q"),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    sort: str = Query("relevance")
):
    """Export current filtered search results as a downloadable CSV."""
    jobs_list, _ = get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority,
        sort=sort, limit=1000000
    )
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Title", "Company", "Location", "Job Type", "Work Mode", "Seniority", "Category", "Salary", "Source", "URL", "Posted Date"])
    for j in jobs_list:
        writer.writerow([
            j.get("title", ""),
            j.get("company", ""),
            j.get("location", ""),
            j.get("job_type", ""),
            j.get("work_mode", ""),
            j.get("seniority", ""),
            j.get("category", ""),
            j.get("salary", ""),
            j.get("source", ""),
            j.get("url", ""),
            j.get("posted_date", "")
        ])
    
    csv_bytes = output.getvalue().encode("utf-8-sig")
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="hireco_jobs.csv"'}
    )


@app.get("/api/sources")
def api_sources():
    return JSONResponse({
        "sources": list(SCRAPERS.keys()) + ["demo"],
        "job_types": JOB_TYPES,
        "work_modes": WORK_MODES,
        "seniority_levels": all_seniority_levels(),
        "seniority_labels": SENIORITY_LABELS,
        "categories": CATEGORIES,
        "category_filter_groups": CATEGORY_FILTER_GROUPS,
        "locations": LOCATIONS_SUGGESTIONS,
    })


@app.get("/api/search")
def api_search(
    request: Request,
    query: Optional[str] = Query(None, alias="q"),
    location: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    semantic: bool = Query(False),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
):
    """Advanced job search via Meilisearch with optional semantic re-ranking."""
    result = search_jobs(
        query=query or "",
        location=location or "",
        category=category or "",
        seniority=seniority or "",
        job_type=job_type or "",
        work_mode=work_mode or "",
        source=source or "",
        limit=limit,
        offset=offset,
        semantic=semantic,
    )
    return JSONResponse(result)


@app.get("/job/{job_uid}", response_class=HTMLResponse)
def job_detail(request: Request, job_uid: str):
    """Job detail page with related jobs and full metadata."""
    job = JOB_CACHE.get(job_uid)
    if not job:
        # Try to find in POSTED_JOBS
        for j in POSTED_JOBS:
            if j.get("uid") == job_uid:
                job = j
                break
    if not job:
        # Fallback: look up in ingested_jobs by id/uid
        try:
            conn = db._connect()
            row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ?", (job_uid,)).fetchone()
            if row:
                job = _build_job_dict(dict(row))
            conn.close()
        except Exception:
            pass
    if not job:
        return templates.TemplateResponse(request, "404.html", {"request": request}, status_code=404)

    # Find up to 6 similar opportunities by category + skill overlap
    related_jobs: List[Dict[str, Any]] = []
    try:
        candidates = list(JOB_CACHE.values()) + list(POSTED_JOBS)
        if len(candidates) < 12:
            for raw in search_stored(category=job.get("category") or "", limit=30):
                candidates.append(_build_job_dict(raw))
        target_skills = {s.strip().lower() for s in str(job.get("skills") or "").split(",") if s.strip()}
        target_cat = (job.get("category") or "").lower()
        target_mode = (job.get("work_mode") or "").lower()
        seen_uids = {job.get("uid")}
        scored_related = []
        for cand in candidates:
            cuid = cand.get("uid")
            if not cuid or cuid in seen_uids or not cand.get("title"):
                continue
            seen_uids.add(cuid)
            cand_skills = {s.strip().lower() for s in str(cand.get("skills") or "").split(",") if s.strip()}
            overlap = len(target_skills & cand_skills) if target_skills and cand_skills else 0
            score = overlap * 3
            if target_cat and (cand.get("category") or "").lower() == target_cat:
                score += 4
            if target_mode and (cand.get("work_mode") or "").lower() == target_mode:
                score += 1
            if score > 0:
                scored_related.append((score, cand))
        scored_related.sort(key=lambda item: item[0], reverse=True)
        related_jobs = [c for _, c in scored_related[:6]]
    except Exception as exc:
        logger.debug("Related jobs lookup skipped: %s", exc)

    return templates.TemplateResponse(request, "job_detail.html", {
        "request": request,
        "job": job,
        "related_jobs": related_jobs,
        "job_type_labels": JOB_TYPE_LABELS,
        "work_mode_labels": WORK_MODE_LABELS,
        "cat_labels": CAT_LABELS,
        "cat_icons": CAT_ICONS,
        "source_labels": SOURCE_LABELS,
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
    if category not in CATEGORIES and category not in all_category_filter_values():
        return templates.TemplateResponse(request, "404.html", {"request": request}, status_code=404)
    
    # Redirect to home with category filter
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url=f"/?category={category}")


@app.get("/salaries", response_class=HTMLResponse)
def salaries_page(request: Request):
    """Salary insights page."""
    # Aggregate salary data from cached jobs and stored ingested jobs
    all_jobs = list(JOB_CACHE.values()) + POSTED_JOBS
    if not any(j.get("salary") for j in all_jobs):
        try:
            import sqlite3
            with db.get_db() as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM ingested_jobs WHERE salary IS NOT NULL AND salary != ''").fetchall()
                all_jobs = [dict(r) for r in rows] + POSTED_JOBS
        except Exception as _e:
            logger.warning(f"Failed to load salaries from DB: {_e}")
    
    salary_by_cat = {}
    salary_by_mode = {}
    salary_by_type = {}
    
    for job in all_jobs:
        sal_high = parse_salary_number(job.get("salary", ""), "high")
        sal_low = parse_salary_number(job.get("salary", ""), "low")
        if sal_high == 0 and sal_low == 0:
            continue
        
        raw_cat = (job.get("category") or "").strip().lower()
        if not raw_cat or raw_cat == "other":
            cat = "other"
        else:
            cat = raw_cat.replace(" ", "-")
            if cat in ("customer-support", "customer support"):
                cat = "customer-support"
            elif cat in ("hr", "hr-recruitment"):
                cat = "hr-recruitment"
            elif cat in ("sales", "sales-bd"):
                cat = "sales-bd"
        
        mode = (job.get("work_mode") or "onsite").strip().lower()
        jtype = (job.get("job_type") or "full-time").strip().lower()
        
        salary_by_cat.setdefault(cat, []).append((sal_low, sal_high))
        salary_by_mode.setdefault(mode, []).append((sal_low, sal_high))
        salary_by_type.setdefault(jtype, []).append((sal_low, sal_high))
    
    def avg_range(ranges):
        if not ranges:
            return "N/A"
        avg_low = sum(r[0] for r in ranges) / len(ranges)
        avg_high = sum(r[1] for r in ranges) / len(ranges)
        if avg_low > avg_high:
            avg_low, avg_high = avg_high, avg_low
        if round(avg_low) == round(avg_high):
            return f"₹{avg_low:.0f} LPA"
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
# Googlebot & Google Gemini Open Indexing Routes
# ---------------------------------------------------------------------------

from app.indexing.api import router as indexing_router
app.include_router(indexing_router)

@app.get("/bot", response_class=HTMLResponse)
def bot_info_page(request: Request):
    """Public documentation for HirecoBot & Open Indexing Standard."""
    return templates.TemplateResponse(request, "bot.html", {"request": request})


@app.post("/api/v1/jobs/{job_uid}/gemini-fit")
async def gemini_job_fit(job_uid: str, request: Request):
    """Evaluate candidate resume against a job using Google Gemini models."""
    from app.indexing.google_gemini import gemini_service
    body = await request.json()
    resume_text = body.get("resume_text", "")
    if not resume_text:
        return JSONResponse({"error": "resume_text required"}, status_code=400)

    job = JOB_CACHE.get(job_uid)
    if not job:
        try:
            with db.get_db() as conn:
                conn.row_factory = db.sqlite3.Row
                row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ? LIMIT 1", [job_uid]).fetchone()
                if row:
                    job = dict(row)
        except Exception:
            pass

    if not job:
        return JSONResponse({"error": "Job not found"}, status_code=404)

    job_text = f"{job.get('title', '')} at {job.get('company', '')}. {job.get('description', '')}"
    analysis = gemini_service.score_candidate_fit(resume_text, job_text)
    return JSONResponse({
        "job_uid": job_uid,
        "job_title": job.get("title", ""),
        "company": job.get("company", ""),
        **analysis,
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
def api_ingest_run(deep_scan: bool = False, query: str = ""):
    return JSONResponse(ingest_once(deep_scan=deep_scan, query=query))


@app.post("/api/ingest/cleanup")
def api_ingest_cleanup():
    """Remove duplicate URLs and invalid/demo postings from the stored pool."""
    return JSONResponse({"ok": True, **cleanup_ingested_jobs()})


# ---------------------------------------------------------------------------
# Companies & Categories API — metadata endpoints for UI filters
# ---------------------------------------------------------------------------

@app.get("/api/companies")
def api_companies(
    request: Request,
    query: Optional[str] = Query(None, alias="q"),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    sort: str = Query("jobs_desc"),  # jobs_desc, name_asc, name_desc
    limit: int = Query(100),
    page: int = Query(1),
):
    """JSON API endpoint for companies with job counts and filters."""
    # Get filtered jobs first
    jobs_list, _ = get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=category, source=source,
        seniority=seniority,
        sort="relevance", refresh=False, limit=1000000
    )
    
    # Aggregate by company
    company_stats = {}
    for job in jobs_list:
        company = job.get("company", "").strip()
        if not company:
            continue
        key = company.lower()
        if key not in company_stats:
            company_stats[key] = {
                "name": company,
                "jobs": 0,
                "categories": set(),
                "locations": set(),
                "work_modes": set(),
                "job_types": set(),
                "sources": set(),
                "latest_date": None,
            }
        cs = company_stats[key]
        cs["jobs"] += 1
        if job.get("category"):
            cs["categories"].add(job["category"])
        if job.get("location"):
            cs["locations"].add(job["location"])
        if job.get("work_mode"):
            cs["work_modes"].add(job["work_mode"])
        if job.get("job_type"):
            cs["job_types"].add(job["job_type"])
        if job.get("source"):
            cs["sources"].add(job["source"])
        # Track latest posting date
        posted = job.get("posted_date", "")
        if posted and (cs["latest_date"] is None or posted > cs["latest_date"]):
            cs["latest_date"] = posted
    
    # Convert sets to lists and sort
    companies = []
    for cs in company_stats.values():
        cs["categories"] = sorted(list(cs["categories"]))
        cs["locations"] = sorted(list(cs["locations"]))
        cs["work_modes"] = sorted(list(cs["work_modes"]))
        cs["job_types"] = sorted(list(cs["job_types"]))
        cs["sources"] = sorted(list(cs["sources"]))
        companies.append(cs)
    
    # Sort
    if sort == "jobs_desc":
        companies.sort(key=lambda x: x["jobs"], reverse=True)
    elif sort == "name_asc":
        companies.sort(key=lambda x: x["name"].lower())
    elif sort == "name_desc":
        companies.sort(key=lambda x: x["name"].lower(), reverse=True)
    
    # Paginate
    page = max(1, page)
    start = (page - 1) * limit
    paginated = companies[start:start + limit]
    total_pages = max(1, (len(companies) + limit - 1) // limit)
    
    return JSONResponse({
        "success": True,
        "companies": paginated,
        "page": page,
        "total_pages": total_pages,
        "total": len(companies),
        "filters": {
            "query": query or "",
            "location": location or "",
            "job_type": job_type or "",
            "work_mode": work_mode or "",
            "category": category or "",
            "source": source or "",
            "sort": sort,
            "limit": limit
        }
    })


@app.get("/api/categories")
def api_categories(
    request: Request,
    query: Optional[str] = Query(None, alias="q"),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    sort: str = Query("jobs_desc"),  # jobs_desc, name_asc, name_desc
    limit: int = Query(50),
    page: int = Query(1),
):
    """JSON API endpoint for categories with job counts and metadata."""
    # Get filtered jobs first
    jobs_list, _ = get_filtered_jobs(
        query=query, location=location, job_type=job_type,
        work_mode=work_mode, category=None, source=source,
        seniority=seniority,
        sort="relevance", refresh=False, limit=1000000
    )
    
    # Aggregate by category
    cat_stats = {}
    for job in jobs_list:
        cat = job.get("category", "other")
        if cat not in cat_stats:
            cat_stats[cat] = {
                "id": cat,
                "label": CAT_LABELS.get(cat, cat.title()),
                "icon": CAT_ICONS.get(cat, "fa-briefcase"),
                "color": CAT_COLORS.get(cat, "bg-slate-100 text-slate-700"),
                "jobs": 0,
                "companies": set(),
                "locations": set(),
                "work_modes": set(),
                "job_types": set(),
                "sources": set(),
                "avg_salary": 0,
            }
        cs = cat_stats[cat]
        cs["jobs"] += 1
        if job.get("company"):
            cs["companies"].add(job["company"])
        if job.get("location"):
            cs["locations"].add(job["location"])
        if job.get("work_mode"):
            cs["work_modes"].add(job["work_mode"])
        if job.get("job_type"):
            cs["job_types"].add(job["job_type"])
        if job.get("source"):
            cs["sources"].add(job["source"])
    
    # Compute avg salary per category
    for cat in cat_stats:
        cat_jobs = [j for j in jobs_list if j.get("category") == cat]
        salaries = [_parse_salary_number(j.get("salary", ""), "high") 
                    for j in cat_jobs if j.get("salary")]
        if salaries:
            cat_stats[cat]["avg_salary"] = round(sum(salaries) / len(salaries), 1)
    
    # Convert sets to counts/lists
    categories = []
    for cs in cat_stats.values():
        cs["companies"] = len(cs["companies"])
        cs["locations"] = sorted(list(cs["locations"]))
        cs["work_modes"] = sorted(list(cs["work_modes"]))
        cs["job_types"] = sorted(list(cs["job_types"]))
        cs["sources"] = sorted(list(cs["sources"]))
        categories.append(cs)
    
    # Sort
    if sort == "jobs_desc":
        categories.sort(key=lambda x: x["jobs"], reverse=True)
    elif sort == "name_asc":
        categories.sort(key=lambda x: x["label"].lower())
    elif sort == "name_desc":
        categories.sort(key=lambda x: x["label"].lower(), reverse=True)
    
    # Paginate
    page = max(1, page)
    start = (page - 1) * limit
    paginated = categories[start:start + limit]
    total_pages = max(1, (len(categories) + limit - 1) // limit)
    
    return JSONResponse({
        "success": True,
        "categories": paginated,
        "page": page,
        "total_pages": total_pages,
        "total": len(categories),
        "filters": {
            "query": query or "",
            "location": location or "",
            "job_type": job_type or "",
            "work_mode": work_mode or "",
            "source": source or "",
            "sort": sort,
            "limit": limit
        }
    })


# Register the user-facing routers (saved jobs, tracker, alerts, employer tools)
from app import routes
routes.init_app(app)


