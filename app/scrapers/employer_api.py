"""
Employer API for Hireco.

Allows companies to post jobs directly via API keys, bypassing scraping.
Provides authentication, rate limiting, and job management endpoints.
"""
from typing import Optional, List, Dict, Any
import hashlib
import secrets
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field, EmailStr, HttpUrl

import app.db as db
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/employer", tags=["employer"])


# ============================================================
# Models
# ============================================================

class EmployerAPIKeyCreate(BaseModel):
    company_name: str
    contact_email: EmailStr
    description: Optional[str] = None
    rate_limit_per_hour: int = 100
    rate_limit_per_day: int = 1000


class EmployerAPIKeyResponse(BaseModel):
    id: int
    company_name: str
    contact_email: str
    api_key_prefix: str  # First 8 chars for display
    rate_limit_per_hour: int
    rate_limit_per_day: int
    is_active: bool
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class JobPostingRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    company: str = Field(..., min_length=1, max_length=200)
    location: str = Field(..., min_length=1, max_length=200)
    job_type: str = Field(default="full-time", pattern="^(full-time|part-time|contract|internship)$")
    work_mode: str = Field(default="onsite", pattern="^(remote|onsite|hybrid)$")
    category: str = Field(default="other")
    salary: Optional[str] = None
    description: str = Field(..., min_length=50)
    url: HttpUrl
    skills: Optional[str] = None
    company_size: Optional[str] = None
    company_industry: Optional[str] = None
    company_logo: Optional[HttpUrl] = None
    expires_at: Optional[str] = None
    seniority_level: str = Field(default="mid", pattern="^(intern|entry|junior|mid|senior|lead|staff|principal|director|vp|head)$")
    experience_min: int = Field(default=0, ge=0, le=50)
    experience_max: int = Field(default=10, ge=0, le=50)
    benefits: Optional[str] = None
    application_deadline: Optional[str] = None
    contact_person: Optional[str] = None
    application_instructions: Optional[str] = None
    equal_opportunity_statement: Optional[str] = None
    remote_policy: Optional[str] = None
    relocation_assistance: Optional[str] = None
    visa_sponsorship: Optional[str] = None
    screening_questions: Optional[str] = None


class JobPostingResponse(BaseModel):
    uid: str
    title: str
    company: str
    location: str
    status: str
    created_at: datetime
    views: int = 0
    applies: int = 0


# ============================================================
# API Key Authentication
# ============================================================

def generate_api_key() -> tuple[str, str]:
    """Generate a new API key and its hash.
    Returns (plain_key, key_hash).
    """
    plain = f"hk_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(plain.encode()).hexdigest()
    return plain, key_hash


def verify_api_key(api_key: str, key_hash: str) -> bool:
    """Verify an API key against its hash."""
    return hashlib.sha256(api_key.encode()).hexdigest() == key_hash


def get_api_key_hash(api_key: str) -> str:
    """Get hash of an API key."""
    return hashlib.sha256(api_key.encode()).hexdigest()


async def get_current_employer(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
) -> Dict[str, Any]:
    """Extract and verify employer API key."""
    api_key = None
    if authorization and authorization.startswith("Bearer "):
        api_key = authorization[7:]
    elif x_api_key:
        api_key = x_api_key
    
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required. Provide via Authorization: Bearer <key> or X-API-Key header.",
        )
    
    key_hash = get_api_key_hash(api_key)
    
    with db._connect() as conn:
        row = conn.execute(
            """SELECT * FROM employer_api_keys 
               WHERE key_hash = ? AND is_active = 1 
               AND (expires_at IS NULL OR expires_at > ?)""",
            (key_hash, datetime.now().isoformat())
        ).fetchone()
    
    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API key.",
        )
    
    employer = dict(row)
    
    # Check rate limits
    if not check_rate_limit(employer['id']):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded.",
        )
    
    # Update last_used_at
    with db._connect() as conn:
        conn.execute(
            "UPDATE employer_api_keys SET last_used_at = ? WHERE id = ?",
            (datetime.now().isoformat(), employer['id'])
        )
        conn.commit()
    
    return employer


def check_rate_limit(employer_id: int) -> bool:
    """Check if employer is within rate limits."""
    now = datetime.now()
    hour_ago = (now - timedelta(hours=1)).isoformat()
    day_ago = (now - timedelta(days=1)).isoformat()
    
    with db._connect() as conn:
        # Get limits
        row = conn.execute(
            "SELECT rate_limit_per_hour, rate_limit_per_day FROM employer_api_keys WHERE id = ?",
            (employer_id,)
        ).fetchone()
        if not row:
            return False
        hourly_limit, daily_limit = row
        
        # Count recent requests
        hourly_count = conn.execute(
            "SELECT COUNT(*) FROM employer_api_requests WHERE employer_id = ? AND created_at > ?",
            (employer_id, hour_ago)
        ).fetchone()[0]
        
        daily_count = conn.execute(
            "SELECT COUNT(*) FROM employer_api_requests WHERE employer_id = ? AND created_at > ?",
            (employer_id, day_ago)
        ).fetchone()[0]
        
        return hourly_count < hourly_limit and daily_count < daily_limit


def log_api_request(employer_id: int, endpoint: str, method: str, status_code: int):
    """Log an API request for rate limiting."""
    with db._connect() as conn:
        conn.execute(
            """INSERT INTO employer_api_requests (employer_id, endpoint, method, status_code, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (employer_id, endpoint, method, status_code, datetime.now().isoformat())
        )
        conn.commit()


# ============================================================
# Admin Routes (for creating API keys)
# ============================================================

@router.post("/admin/api-keys", response_model=EmployerAPIKeyResponse)
async def create_api_key(
    request: EmployerAPIKeyCreate,
    admin_user_id: int = Header(..., alias="X-Admin-User-Id"),
):
    """Create a new employer API key (admin only)."""
    plain_key, key_hash = generate_api_key()
    
    with db._connect() as conn:
        cur = conn.execute(
            """INSERT INTO employer_api_keys 
               (company_name, contact_email, key_hash, description, 
                rate_limit_per_hour, rate_limit_per_day, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
            (request.company_name, request.contact_email, key_hash,
             request.description, request.rate_limit_per_hour,
             request.rate_limit_per_day, datetime.now().isoformat())
        )
        conn.commit()
        key_id = cur.lastrowid
        
        row = conn.execute("SELECT * FROM employer_api_keys WHERE id = ?", (key_id,)).fetchone()
        employer = dict(row)
    
    # Return the plain key only once
    response = EmployerAPIKeyResponse(
        id=employer['id'],
        company_name=employer['company_name'],
        contact_email=employer['contact_email'],
        api_key_prefix=plain_key[:12],
        rate_limit_per_hour=employer['rate_limit_per_hour'],
        rate_limit_per_day=employer['rate_limit_per_day'],
        is_active=bool(employer['is_active']),
        created_at=employer['created_at'],
        last_used_at=employer['last_used_at'],
        expires_at=employer['expires_at'],
    )
    
    # Include plain key in response (only time it's shown)
    response_dict = response.model_dump()
    response_dict["api_key"] = plain_key
    
    logger.info(f"Created API key for {request.company_name} (id={key_id})")
    return response_dict


@router.get("/admin/api-keys", response_model=List[EmployerAPIKeyResponse])
async def list_api_keys(admin_user_id: int = Header(..., alias="X-Admin-User-Id")):
    """List all employer API keys (admin only)."""
    with db._connect() as conn:
        rows = conn.execute("SELECT * FROM employer_api_keys ORDER BY created_at DESC").fetchall()
    
    return [
        EmployerAPIKeyResponse(
            id=r['id'],
            company_name=r['company_name'],
            contact_email=r['contact_email'],
            api_key_prefix=r['key_hash'][:12],  # Show hash prefix
            rate_limit_per_hour=r['rate_limit_per_hour'],
            rate_limit_per_day=r['rate_limit_per_day'],
            is_active=bool(r['is_active']),
            created_at=r['created_at'],
            last_used_at=r['last_used_at'],
            expires_at=r['expires_at'],
        )
        for r in rows
    ]


@router.delete("/admin/api-keys/{key_id}")
async def revoke_api_key(key_id: int, admin_user_id: int = Header(..., alias="X-Admin-User-Id")):
    """Revoke an employer API key (admin only)."""
    with db._connect() as conn:
        cur = conn.execute("UPDATE employer_api_keys SET is_active = 0 WHERE id = ?", (key_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="API key not found")
    
    logger.info(f"Revoked API key id={key_id}")
    return {"success": True, "message": "API key revoked"}


# ============================================================
# Employer Job Posting Routes
# ============================================================

@router.post("/jobs", response_model=JobPostingResponse)
async def create_job_posting(
    job: JobPostingRequest,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """Post a new job directly (employer authenticated)."""
    from app.main import _build_job_dict
    
    raw = {
        **job.model_dump(),
        "employer_id": employer['id'],
        "posted_date": datetime.now().strftime("%d %b %Y"),
        "created_at": datetime.now().isoformat(),
        "source": "employer",
        "verified": True,
    }
    job_dict = _build_job_dict(raw)
    
    # Save to posted_jobs
    from app.db import add_posted_job
    add_posted_job(job_dict)
    
    log_api_request(employer['id'], "/jobs", "POST", 201)
    
    logger.info(f"Employer {employer['company_name']} posted job: {job_dict['title']}")
    
    return JobPostingResponse(
        uid=job_dict['uid'],
        title=job_dict['title'],
        company=job_dict['company'],
        location=job_dict['location'],
        status="active",
        created_at=datetime.now(),
        views=0,
        applies=0,
    )


@router.get("/jobs", response_model=List[JobPostingResponse])
async def list_my_jobs(
    status: Optional[str] = None,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """List all jobs posted by this employer."""
    with db._connect() as conn:
        query = "SELECT * FROM posted_jobs WHERE employer_id = ?"
        params = [employer['id']]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC"
        rows = conn.execute(query, params).fetchall()
        jobs = [dict(r) for r in rows]
    
    log_api_request(employer['id'], "/jobs", "GET", 200)
    
    return [
        JobPostingResponse(
            uid=j['uid'],
            title=j['title'],
            company=j['company'],
            location=j['location'],
            status=j.get('status', 'active'),
            created_at=j.get('created_at', datetime.now()),
            views=j.get('views', 0),
            applies=j.get('applies', 0),
        )
        for j in jobs
    ]


@router.get("/jobs/{job_uid}", response_model=JobPostingResponse)
async def get_job(
    job_uid: str,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """Get a specific job posting."""
    with db._connect() as conn:
        row = conn.execute(
            "SELECT * FROM posted_jobs WHERE uid = ? AND employer_id = ?",
            (job_uid, employer['id'])
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        job = dict(row)
    
    log_api_request(employer['id'], f"/jobs/{job_uid}", "GET", 200)
    
    return JobPostingResponse(
        uid=job['uid'],
        title=job['title'],
        company=job['company'],
        location=job['location'],
        status=job.get('status', 'active'),
        created_at=job.get('created_at', datetime.now()),
        views=job.get('views', 0),
        applies=job.get('applies', 0),
    )


@router.put("/jobs/{job_uid}", response_model=JobPostingResponse)
async def update_job(
    job_uid: str,
    job_update: JobPostingRequest,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """Update a job posting."""
    from app.db import _connect, _utcnow
    
    allowed = ("title", "location", "job_type", "work_mode", "category", "salary", 
               "description", "skills", "status", "expires_at", "seniority_level",
               "experience_min", "experience_max", "benefits", "application_deadline",
               "contact_person", "application_instructions", "equal_opportunity_statement",
               "remote_policy", "relocation_assistance", "visa_sponsorship",
               "screening_questions")
    clean = {k: str(v).strip() for k, v in job_update.model_dump().items() if k in allowed}
    if not clean:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    
    with _connect() as conn:
        row = conn.execute(
            "SELECT uid FROM posted_jobs WHERE uid = ? AND employer_id = ?",
            (job_uid, employer['id'])
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        
        set_clauses = [f"{k} = ?" for k in clean.keys()]
        values = list(clean.values()) + [job_uid, employer['id']]
        conn.execute(
            f"UPDATE posted_jobs SET {', '.join(set_clauses)}, updated_at = ? WHERE uid = ? AND employer_id = ?",
            values + [_utcnow(), job_uid, employer['id']]
        )
        conn.commit()
        
        row = conn.execute("SELECT * FROM posted_jobs WHERE uid = ?", (job_uid,)).fetchone()
        job = dict(row)
    
    log_api_request(employer['id'], f"/jobs/{job_uid}", "PUT", 200)
    
    return JobPostingResponse(
        uid=job['uid'],
        title=job['title'],
        company=job['company'],
        location=job['location'],
        status=job.get('status', 'active'),
        created_at=job.get('created_at', datetime.now()),
        views=job.get('views', 0),
        applies=job.get('applies', 0),
    )


@router.delete("/jobs/{job_uid}")
async def delete_job(
    job_uid: str,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """Delete a job posting."""
    with db._connect() as conn:
        cur = conn.execute(
            "DELETE FROM posted_jobs WHERE uid = ? AND employer_id = ?",
            (job_uid, employer['id'])
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
    
    log_api_request(employer['id'], f"/jobs/{job_uid}", "DELETE", 200)
    
    return {"success": True, "message": "Job deleted"}


@router.get("/jobs/{job_uid}/applications")
async def get_job_applications(
    job_uid: str,
    status: Optional[str] = None,
    employer: Dict[str, Any] = Depends(get_current_employer),
):
    """Get applications for a specific job."""
    with db._connect() as conn:
        # Verify ownership
        row = conn.execute(
            "SELECT uid FROM posted_jobs WHERE uid = ? AND employer_id = ?",
            (job_uid, employer['id'])
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        
        query = "SELECT * FROM job_applications WHERE job_uid = ?"
        params = [job_uid]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY applied_at DESC"
        rows = conn.execute(query, params).fetchall()
        applications = [dict(r) for r in rows]
    
    log_api_request(employer['id'], f"/jobs/{job_uid}/applications", "GET", 200)
    
    return {"success": True, "applications": applications}
