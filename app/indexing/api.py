"""Hireco Open Indexing API (Modeled on Google Indexing API & Cloud Talent Solution).

Enables partners, employers, and ATS platforms to push real-time job updates:
  * POST /api/v1/indexing/jobs/publish  (PublishUrlEntry equivalent)
  * POST /api/v1/indexing/jobs/delete   (UrlNotificationType.URL_DELETED)
  * POST /api/v1/indexing/feeds/submit  (Sitemap / career feed auto-discovery)
  * GET  /api/v1/indexing/jobs/{uid}/schema (Schema.org JSON-LD exporter)
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from fastapi import APIRouter, HTTPException, BackgroundTasks, Request
from fastapi.responses import JSONResponse

from .bot import HirecoBot
from .referral import add_referral_attribution
from .schema_parser import parse_jobposting_jsonld
import app.db as db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/indexing", tags=["Google-Style Open Indexing"])

_bot = HirecoBot()


class JobNotificationPayload(BaseModel):
    url: str = Field(..., description="Canonical job posting URL")
    type: str = Field("URL_UPDATED", description="URL_UPDATED or URL_DELETED")
    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = "Remote / Flexible"
    salary: Optional[str] = ""
    description: Optional[str] = ""
    employment_type: Optional[str] = "full-time"
    work_mode: Optional[str] = "onsite"


class FeedSubmissionPayload(BaseModel):
    feed_url: str = Field(..., description="XML sitemap or Career RSS feed URL")
    company: Optional[str] = None
    contact_email: Optional[str] = None


@router.post("/jobs/publish")
async def publish_job_notification(payload: JobNotificationPayload, background_tasks: BackgroundTasks):
    """Notify Hireco of a new or updated job posting (mirrors Google Indexing API).

    Accepts structured fields directly, or asynchronously crawls the URL to extract
    Google-standard Schema.org JobPosting JSON-LD.
    """
    url = payload.url.strip()
    if not url.startswith("http"):
        raise HTTPException(status_code=400, detail="Invalid URL: must start with http:// or https://")

    # If title & company are provided, index immediately
    if payload.title and payload.company:
        job_uid = f"idx_{uuid.uuid4().hex[:12]}"
        job = {
            "uid": job_uid,
            "title": payload.title,
            "company": payload.company,
            "location": payload.location or "Remote / Flexible",
            "salary": payload.salary or "",
            "description": payload.description or "",
            "url": add_referral_attribution(url),
            "source": "partner-api",
            "job_type": payload.employment_type or "full-time",
            "work_mode": payload.work_mode or "onsite",
            "posted_date": datetime.now(timezone.utc).strftime("%d %b %Y"),
            "verified": True,
            "schema_indexed": True,
        }
        _store_indexed_job(job)
        return {
            "status": "success",
            "message": "Job indexed immediately via Google-style Partner API",
            "job_uid": job_uid,
            "attribution_url": job["url"],
            "url_notification_metadata": {
                "url": url,
                "latest_update": datetime.now(timezone.utc).isoformat(),
                "type": "URL_UPDATED",
            }
        }

    # Otherwise, schedule HirecoBot to crawl the page for Schema.org JobPosting
    def _crawl_and_index():
        jobs = _bot.index_url(url)
        for j in jobs:
            j["uid"] = f"idx_{uuid.uuid4().hex[:12]}"
            _store_indexed_job(j)

    background_tasks.add_task(_crawl_and_index)

    return {
        "status": "accepted",
        "message": "Crawl queued: HirecoBot will parse Schema.org JobPosting metadata following robots.txt guidelines",
        "target_url": url,
    }


@router.post("/jobs/delete")
async def delete_job_notification(payload: JobNotificationPayload):
    """Notify Hireco that a job has been filled or removed (URL_DELETED)."""
    url = payload.url.strip()
    try:
        with db.get_db() as conn:
            # Mark inactive or remove from ingested_jobs
            conn.execute("DELETE FROM ingested_jobs WHERE url LIKE ?", [f"%{url}%"])
            conn.commit()
    except Exception as e:
        logger.warning(f"Error removing expired job {url}: {e}")

    return {
        "status": "success",
        "url_notification_metadata": {
            "url": url,
            "latest_update": datetime.now(timezone.utc).isoformat(),
            "type": "URL_DELETED",
        }
    }


@router.post("/feeds/submit")
async def submit_feed_notification(payload: FeedSubmissionPayload, background_tasks: BackgroundTasks):
    """Submit an XML sitemap or career RSS feed for automated discovery."""
    feed_url = payload.feed_url.strip()
    if not feed_url.startswith("http"):
        raise HTTPException(status_code=400, detail="Invalid feed URL")

    def _discover_feed():
        jobs = _bot.index_sitemap(feed_url, max_jobs=50)
        for j in jobs:
            j["uid"] = f"idx_{uuid.uuid4().hex[:12]}"
            _store_indexed_job(j)

    background_tasks.add_task(_discover_feed)

    return {
        "status": "accepted",
        "message": "Feed submission accepted. HirecoBot is scheduled to discover and index JobPosting entries.",
        "feed_url": feed_url,
    }


@router.get("/jobs/{job_uid}/schema")
async def get_job_schema_jsonld(job_uid: str):
    """Generate and return Google-compliant Schema.org JobPosting JSON-LD for any job in Hireco."""
    job = None
    try:
        with db.get_db() as conn:
            conn.row_factory = db.sqlite3.Row
            row = conn.execute("SELECT * FROM ingested_jobs WHERE id = ? LIMIT 1", [job_uid]).fetchone()
            if row:
                job = dict(row)
    except Exception:
        pass

    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    schema_org = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": job.get("title", ""),
        "description": job.get("description", job.get("title", "")),
        "datePosted": job.get("posted_date", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
        "employmentType": (job.get("job_type", "FULL_TIME")).upper().replace("-", "_"),
        "hiringOrganization": {
            "@type": "Organization",
            "name": job.get("company", "Hireco Partner"),
        },
        "jobLocation": {
            "@type": "Place",
            "address": {
                "@type": "PostalAddress",
                "addressLocality": job.get("location", "Remote"),
            }
        },
        "url": job.get("url", ""),
    }

    if job.get("work_mode") == "remote":
        schema_org["jobLocationType"] = "TELECOMMUTE"

    from app.utils.salary import parse_salary_to_lpa
    low_lpa, high_lpa = parse_salary_to_lpa(job.get("salary", ""))
    if low_lpa > 0 or high_lpa > 0:
        schema_org["baseSalary"] = {
            "@type": "MonetaryAmount",
            "currency": "INR",
            "value": {
                "@type": "QuantitativeValue",
                "minValue": int(low_lpa * 100000),
                "maxValue": int(high_lpa * 100000),
                "unitText": "YEAR"
            }
        }

    return schema_org


def _store_indexed_job(job: Dict[str, Any]):
    """Persist an indexed job into Hireco's storage."""
    try:
        job_id = job.get("uid") or job.get("id") or f"idx_{uuid.uuid4().hex[:12]}"
        job["id"] = job_id
        job["uid"] = job_id
        now_iso = datetime.now(timezone.utc).isoformat()
        skills_str = json.dumps(job.get("skills", [])) if isinstance(job.get("skills"), list) else str(job.get("skills") or "")
        
        with db.get_db() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO ingested_jobs
                (id, title, company, location, description, skills, url, source, category, job_type, work_mode, salary, posted_date, first_seen, last_seen, times_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    job_id,
                    job.get("title", ""),
                    job.get("company", ""),
                    job.get("location", ""),
                    job.get("description", ""),
                    skills_str,
                    job.get("url", ""),
                    job.get("source", "open-indexing"),
                    job.get("category", "engineering"),
                    job.get("job_type", "full-time"),
                    job.get("work_mode", "onsite"),
                    job.get("salary", ""),
                    job.get("posted_date", ""),
                    now_iso,
                    now_iso,
                    1,
                ]
            )
            conn.commit()
            
        try:
            import app.main as main_mod
            if hasattr(main_mod, "JOB_CACHE"):
                main_mod.JOB_CACHE[job_id] = job
        except Exception:
            pass
    except Exception as e:
        logger.warning(f"Failed to persist indexed job: {e}")
