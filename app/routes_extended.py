"""Extended routes for Hireco — Profile, Resume, Employer, Network, Messaging, Notifications."""
from typing import Optional, List
from datetime import datetime, timedelta
import uuid
import os
import logging

from fastapi import APIRouter, Request, Query, Depends, HTTPException, UploadFile, File, Form, Header, status
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from pydantic import BaseModel, EmailStr, HttpUrl

from app.db import (
    get_user_by_id, update_user_extended_profile,
    add_experience, update_experience, delete_experience, get_user_experiences,
    add_education, get_user_education,
    add_certification, get_user_certifications,
    add_language, get_user_languages,
    add_resume, get_resume, get_user_resumes, update_resume, delete_resume,
    increment_resume_view, increment_resume_download, get_resume_by_share_token,
    add_job_application, get_job_application, get_job_applications_by_job, get_job_applications_by_candidate, update_job_application,
    add_interview, get_interviews_by_application, update_interview, get_interview,
    add_company, get_company, get_company_by_slug, get_user_companies, add_company_member, get_company_members,
    add_notification, get_user_notifications, mark_notification_read, mark_all_notifications_read,
    track_analytics_event,
    add_message_attachment, get_message_attachments, get_message_attachment, delete_message_attachment,
    prune_old_user_resumes,
)
from app.storage import (
    upload_attachment, delete_attachment, get_attachment_url,
    get_device_storage, get_device_storage_metrics, cleanup_storage
)
from app.config import settings
from app.models import (
    UserProfileUpdate, UserExperienceCreate, UserEducationCreate, UserCertificationCreate, UserLanguageCreate,
    ResumeCreate, ResumeShareRequest,
    JobPostingCreate, JobPostingUpdate, JobApplicationCreate, JobApplicationUpdate,
    InterviewCreate, InterviewUpdate,
    CompanyCreate, SendMessagePayload,
    NotificationType,
)
from app.utils.skills import extract_skills
from app.resume_parser import extract_text
from app.resume_ml import router as resume_ml_router
from app.ml_matching import compute_job_fit, recommend_jobs, skills_gap_analysis
from app.search import search_jobs as advanced_search_jobs, ensure_search_index, index_jobs
from app.algorithms import (
    deduplicate_jobs, detect_fraud, rank_jobs_advanced, recommend_jobs as algo_recommend_jobs,
    analyze_skill_gap as algo_analyze_skill_gap, predict_salary as algo_predict_salary,
    analyze_trends as algo_analyze_trends, process_jobs as algo_process_jobs,
    JobDeduplicator, FraudDetector, LTRRanker, HybridRecommender, SkillGapAnalyzer,
    TrendAnalyzer, SalaryPredictor, _SKLEARN_AVAILABLE, _DATASKETCH_AVAILABLE,
    JobValidityChecker, check_job_validity, filter_applicable_jobs, JobValidityResult,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["extended"])

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Auth helper (reuse from messaging)
def get_current_user_id(
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[int] = Header(None, alias="X-User-Id"),
) -> int:
    """Get current user ID from JWT or X-User-Id header."""
    if x_user_id:
        return x_user_id
    if authorization and authorization.startswith("Bearer "):
        # In production, decode JWT
        pass
    # Demo fallback
    return 1


# ============================================================
# Profile Routes
# ============================================================

@router.get("/profile/me")
async def get_my_profile(user_id: int = Depends(get_current_user_id)):
    """Get current user's full profile with extended data."""
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.pop("password_hash", None)
    return JSONResponse({"success": True, "profile": user})


@router.get("/profile/{user_id}")
async def get_public_profile(user_id: int, current_user_id: int = Depends(get_current_user_id)):
    """Get public profile of another user."""
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Remove sensitive fields
    user.pop("password_hash", None)
    user.pop("email", None)
    user.pop("salary_min", None)
    user.pop("salary_max", None)
    user.pop("salary_currency", None)
    user.pop("salary_equity", None)
    
    # Determine relationship status (reuse from messaging)
    from app.messaging import _relationship_status
    from app.db import _connect
    with _connect() as conn:
        status = _relationship_status(conn, current_user_id, user_id)
    
    user["relationship_status"] = status
    user["is_self"] = (user_id == current_user_id)
    
    return JSONResponse({"success": True, "profile": user})


@router.put("/profile/me")
async def update_my_profile(
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    """Update current user's extended profile."""
    body = await request.json()
    updated = update_user_extended_profile(user_id, body)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update profile")
    updated.pop("password_hash", None)
    return JSONResponse({"success": True, "message": "Profile updated successfully", "profile": updated})


# Experience
@router.post("/profile/me/experience")
async def add_my_experience(
    exp: UserExperienceCreate,
    user_id: int = Depends(get_current_user_id),
):
    result = add_experience(user_id, exp.model_dump())
    return JSONResponse({"success": True, "experience": result})


@router.get("/profile/me/experience")
async def get_my_experience(user_id: int = Depends(get_current_user_id)):
    experiences = get_user_experiences(user_id)
    return JSONResponse({"success": True, "experiences": experiences})


@router.put("/profile/me/experience/{exp_id}")
async def update_my_experience(
    exp_id: int,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    result = update_experience(exp_id, user_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Experience not found")
    return JSONResponse({"success": True, "experience": result})


@router.delete("/profile/me/experience/{exp_id}")
async def delete_my_experience(
    exp_id: int,
    user_id: int = Depends(get_current_user_id),
):
    success = delete_experience(exp_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Experience not found")
    return JSONResponse({"success": True, "message": "Experience deleted"})


# Education
@router.post("/profile/me/education")
async def add_my_education(
    edu: UserEducationCreate,
    user_id: int = Depends(get_current_user_id),
):
    result = add_education(user_id, edu.model_dump())
    return JSONResponse({"success": True, "education": result})


@router.get("/profile/me/education")
async def get_my_education(user_id: int = Depends(get_current_user_id)):
    education = get_user_education(user_id)
    return JSONResponse({"success": True, "education": education})


# Certifications
@router.post("/profile/me/certifications")
async def add_my_certification(
    cert: UserCertificationCreate,
    user_id: int = Depends(get_current_user_id),
):
    result = add_certification(user_id, cert.model_dump())
    return JSONResponse({"success": True, "certification": result})


@router.get("/profile/me/certifications")
async def get_my_certifications(user_id: int = Depends(get_current_user_id)):
    certs = get_user_certifications(user_id)
    return JSONResponse({"success": True, "certifications": certs})


# Languages
@router.post("/profile/me/languages")
async def add_my_language(
    lang: UserLanguageCreate,
    user_id: int = Depends(get_current_user_id),
):
    result = add_language(user_id, lang.model_dump())
    return JSONResponse({"success": True, "language": result})


@router.get("/profile/me/languages")
async def get_my_languages(user_id: int = Depends(get_current_user_id)):
    langs = get_user_languages(user_id)
    return JSONResponse({"success": True, "languages": langs})


# ============================================================
# Resume Routes
# ============================================================

@router.post("/resume/upload")
async def upload_resume(
    file: UploadFile = File(...),
    user_id: int = Depends(get_current_user_id),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".pdf", ".docx", ".txt", ".md", ".rtf"):
        raise HTTPException(status_code=400, detail="Only PDF, DOCX, TXT, MD allowed")

    contents = await file.read()
    max_mb = getattr(settings, "MAX_ATTACHMENT_SIZE_MB", 5)
    if len(contents) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds maximum allowed size ({max_mb} MB)")

    # 1. Device-First Upload with Content Deduplication (Avoid Cloud Storage Build-Up)
    upload_res = upload_attachment(contents, file.filename or f"resume{ext}", f"application/{ext.lstrip('.')}", force_device=True)
    fpath = upload_res["storage_path"]

    # 2. Extract Text & Skills
    text = extract_text(fpath)
    skills = extract_skills(text)
    
    # Infer experience and role
    from app.resume_parser import infer_candidate_role
    suggested_role = infer_candidate_role(skills)
    
    # Extract years
    import re
    years = []
    for m in re.finditer(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*years?\b", (text or "").lower()):
        val = float(m.group(1))
        if 0 < val <= 40:
            years.append(val)
    experience_years = max(years) if years else 0.0
    
    # Categorize skills
    from app.utils.skills import categorize_skills
    categories = categorize_skills(skills)

    # 3. Optional: Parse-and-Purge (Zero file storage overhead)
    if getattr(settings, "PURGE_RAW_RESUME_AFTER_PARSE", False):
        delete_attachment(fpath)
        fpath = ""

    resume_id = str(uuid.uuid4())
    record = {
        "id": resume_id,
        "user_id": user_id,
        "version": 1,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "file_path": fpath,
        "extracted_text": text,
        "skills": skills,
        "suggested_role": suggested_role,
        "experience_years": experience_years,
        "seniority": "Entry" if experience_years < 1 else "Junior" if experience_years < 3 else "Mid" if experience_years < 5 else "Senior" if experience_years < 8 else "Lead" if experience_years < 12 else "Principal",
        "skill_categories": categories,
        "is_primary": True,
    }
    add_resume(record)

    # 4. Storage Prevention: Auto-prune older resume versions to prevent build-up
    max_versions = getattr(settings, "MAX_RESUME_VERSIONS", 2)
    pruned_resumes = prune_old_user_resumes(user_id, max_keep=max_versions)
    for old_rec in pruned_resumes:
        old_path = old_rec.get("file_path")
        if old_path:
            delete_attachment(old_path)

    return JSONResponse({
        "success": True,
        "resume_id": resume_id,
        "filename": file.filename,
        "storage_tier": "device",
        "skills": skills,
        "skills_count": len(skills),
        "suggested_role": suggested_role,
        "experience_years": experience_years,
        "skill_categories": categories,
        "pruned_old_versions_count": len(pruned_resumes),
    })


@router.get("/resume/me")
async def get_my_resumes(user_id: int = Depends(get_current_user_id)):
    resumes = get_user_resumes(user_id)
    return JSONResponse({"success": True, "resumes": resumes})


@router.get("/resume/{resume_id}")
async def get_resume_detail(resume_id: str, user_id: int = Depends(get_current_user_id)):
    resume = get_resume(resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    # Check ownership or public access
    if resume["user_id"] != user_id and not resume.get("is_public"):
        raise HTTPException(status_code=403, detail="Access denied")
    increment_resume_view(resume_id)
    return JSONResponse({"success": True, "resume": resume})


@router.put("/resume/{resume_id}")
async def update_my_resume(
    resume_id: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    result = update_resume(resume_id, user_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Resume not found")
    return JSONResponse({"success": True, "resume": result})


@router.delete("/resume/{resume_id}")
async def delete_my_resume(
    resume_id: str,
    user_id: int = Depends(get_current_user_id),
):
    resume = get_resume(resume_id)
    if not resume or resume["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Resume not found")

    # Cascading deletion: remove file from device/cloud storage before deleting row
    file_path = resume.get("file_path")
    if file_path:
        delete_attachment(file_path)

    success = delete_resume(resume_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Resume not found")
    return JSONResponse({"success": True, "message": "Resume and associated storage file deleted"})


@router.post("/resume/{resume_id}/share")
async def share_resume(
    resume_id: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    expires_days = body.get("expires_in_days", 30)
    password = body.get("password")
    
    resume = get_resume(resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    if resume["user_id"] != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    share_token = str(uuid.uuid4())
    expires_at = (datetime.now() + timedelta(days=expires_days)).isoformat()
    
    update_resume(resume_id, user_id, {
        "is_public": True,
        "share_token": share_token,
        "share_expires": expires_at,
    })
    
    share_url = f"/resume/shared/{share_token}"
    
    return JSONResponse({
        "success": True,
        "share_url": share_url,
        "share_token": share_token,
        "expires_at": expires_at,
    })


@router.get("/resume/shared/{share_token}")
async def view_shared_resume(share_token: str):
    resume = get_resume_by_share_token(share_token)
    if not resume:
        raise HTTPException(status_code=404, detail="Shared resume not found or expired")
    
    # Remove sensitive info
    resume.pop("user_id", None)
    resume.pop("file_path", None)
    resume.pop("extracted_text", None)
    resume.pop("share_token", None)
    resume.pop("share_expires", None)
    
    increment_resume_view(resume["id"])
    return JSONResponse({"success": True, "resume": resume})


@router.get("/resume/{resume_id}/download")
async def download_resume(resume_id: str, user_id: int = Depends(get_current_user_id)):
    resume = get_resume(resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    if resume["user_id"] != user_id and not resume.get("is_public"):
        raise HTTPException(status_code=403, detail="Access denied")
    
    file_path = resume.get("file_path")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    
    increment_resume_download(resume_id)
    return FileResponse(file_path, filename=resume["filename"])


# ============================================================
# Employer / Job Posting Routes
# ============================================================

@router.post("/employer/jobs")
async def create_job_posting(
    job: JobPostingCreate,
    user_id: int = Depends(get_current_user_id),
):
    from app.main import _build_job_dict
    
    raw = {
        **job.model_dump(),
        "employer_id": user_id,
        "posted_date": datetime.now().strftime("%d %b %Y"),
        "created_at": datetime.now().isoformat(),
    }
    job_dict = _build_job_dict(raw)
    
    # Save to posted_jobs
    from app.db import add_posted_job
    add_posted_job(job_dict)
    
    return JSONResponse({"success": True, "message": "Job posted successfully", "job": job_dict})


@router.get("/employer/jobs")
async def get_my_job_postings(
    status: Optional[str] = Query(None),
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect
    with _connect() as conn:
        query = "SELECT * FROM posted_jobs WHERE employer_id = ?"
        params = [user_id]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC"
        rows = conn.execute(query, params).fetchall()
        jobs = [dict(r) for r in rows]
    
    return JSONResponse({"success": True, "jobs": jobs})


@router.get("/employer/jobs/{job_uid}")
async def get_job_posting(job_uid: str, user_id: int = Depends(get_current_user_id)):
    from app.db import _connect
    with _connect() as conn:
        row = conn.execute("SELECT * FROM posted_jobs WHERE uid = ? AND employer_id = ?", (job_uid, user_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        job = dict(row)
    
    return JSONResponse({"success": True, "job": job})


@router.put("/employer/jobs/{job_uid}")
async def update_job_posting(
    job_uid: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect, _utcnow
    body = await request.json()
    
    allowed = ("title", "location", "job_type", "work_mode", "category", "salary", "description", "skills", "status", "expires_at")
    clean = {k: str(v).strip() for k, v in body.items() if k in allowed}
    if not clean:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    
    with _connect() as conn:
        row = conn.execute("SELECT uid FROM posted_jobs WHERE uid = ? AND employer_id = ?", (job_uid, user_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        
        set_clauses = [f"{k} = ?" for k in clean.keys()]
        values = list(clean.values()) + [job_uid, user_id]
        conn.execute(f"UPDATE posted_jobs SET {', '.join(set_clauses)}, updated_at = ? WHERE uid = ? AND employer_id = ?", values + [job_uid, user_id])
        conn.commit()
    
    # Fetch updated
    with _connect() as conn:
        row = conn.execute("SELECT * FROM posted_jobs WHERE uid = ?", (job_uid,)).fetchone()
        job = dict(row)
    
    return JSONResponse({"success": True, "job": job})


@router.delete("/employer/jobs/{job_uid}")
async def delete_job_posting(job_uid: str, user_id: int = Depends(get_current_user_id)):
    from app.db import _connect
    with _connect() as conn:
        cur = conn.execute("DELETE FROM posted_jobs WHERE uid = ? AND employer_id = ?", (job_uid, user_id))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
    
    return JSONResponse({"success": True, "message": "Job deleted"})


# ============================================================
# Job Application Routes (Employer side)
# ============================================================

@router.get("/employer/jobs/{job_uid}/applications")
async def get_job_applications(
    job_uid: str,
    status: Optional[str] = Query(None),
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect
    with _connect() as conn:
        # Verify ownership
        row = conn.execute("SELECT uid FROM posted_jobs WHERE uid = ? AND employer_id = ?", (job_uid, user_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        
        query = "SELECT * FROM job_applications WHERE job_uid = ?"
        params = [job_uid]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY applied_at DESC"
        rows = conn.execute(query, params).fetchall()
        apps = [dict(r) for r in rows]
    
    return JSONResponse({"success": True, "applications": apps})


@router.put("/employer/applications/{app_id}")
async def update_application_status(
    app_id: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    allowed = ("status", "stage", "notes", "employer_rating", "employer_feedback")
    clean = {k: str(v).strip() for k, v in body.items() if k in allowed}
    if not clean:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    
    # Verify ownership through job
    from app.db import _connect
    with _connect() as conn:
        row = conn.execute(
            """SELECT ja.id FROM job_applications ja
               JOIN posted_jobs pj ON ja.job_uid = pj.uid
               WHERE ja.id = ? AND pj.employer_id = ?""",
            (app_id, user_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Application not found")
    
    result = update_job_application(app_id, clean)
    if not result:
        raise HTTPException(status_code=404, detail="Application not found")
    
    return JSONResponse({"success": True, "application": result})


# Interview scheduling
@router.post("/employer/applications/{app_id}/interviews")
async def schedule_interview(
    app_id: str,
    interview: InterviewCreate,
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect
    with _connect() as conn:
        # Verify ownership
        row = conn.execute(
            """SELECT ja.id FROM job_applications ja
               JOIN posted_jobs pj ON ja.job_uid = pj.uid
               WHERE ja.id = ? AND pj.employer_id = ?""",
            (app_id, user_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Application not found")
    
    interview_data = interview.model_dump()
    interview_data["id"] = str(uuid.uuid4())
    interview_data["application_id"] = app_id
    add_interview(interview_data)
    
    # Notify candidate
    from app.db import get_job_application
    app = get_job_application(app_id)
    if app:
        add_notification({
            "id": str(uuid.uuid4()),
            "user_id": app["candidate_id"],
            "type": NotificationType.INTERVIEW,
            "title": "Interview Scheduled",
            "message": f"You have an interview scheduled for {interview_data['type']} at {interview_data['scheduled_at']}",
            "data": {"application_id": app_id, "interview_id": interview_data["id"]},
        })
    
    return JSONResponse({"success": True, "interview": interview_data})


@router.get("/employer/applications/{app_id}/interviews")
async def get_application_interviews(app_id: str, user_id: int = Depends(get_current_user_id)):
    from app.db import _connect
    with _connect() as conn:
        # Verify ownership
        row = conn.execute(
            """SELECT ja.id FROM job_applications ja
               JOIN posted_jobs pj ON ja.job_uid = pj.uid
               WHERE ja.id = ? AND pj.employer_id = ?""",
            (app_id, user_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Application not found")
    
    interviews = get_interviews_by_application(app_id)
    return JSONResponse({"success": True, "interviews": interviews})


@router.put("/employer/interviews/{interview_id}")
async def update_interview(
    interview_id: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    allowed = ("type", "scheduled_at", "duration_min", "timezone", "meeting_link", "location", "interviewers", "status", "feedback", "rating")
    clean = {}
    for k, v in body.items():
        if k in allowed:
            if k == "interviewers":
                import json
                clean[k] = json.dumps(v)
            else:
                clean[k] = v
    
    if not clean:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    
    result = update_interview(interview_id, clean)
    if not result:
        raise HTTPException(status_code=404, detail="Interview not found")
    
    # Notify candidate if status changed
    if "status" in clean:
        from app.db import get_interview
        interview = get_interview(interview_id)
        if interview:
            from app.db import get_job_application
            app = get_job_application(interview["application_id"])
            if app:
                add_notification({
                    "id": str(uuid.uuid4()),
                    "user_id": app["candidate_id"],
                    "type": NotificationType.INTERVIEW,
                    "title": f"Interview {clean['status'].title()}",
                    "message": f"Your interview has been {clean['status']}",
                    "data": {"interview_id": interview_id},
                })
    
    return JSONResponse({"success": True, "interview": result})


# ============================================================
# Candidate Application Routes
# ============================================================

@router.post("/jobs/{job_uid}/apply")
async def apply_to_job(
    job_uid: str,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect
    with _connect() as conn:
        # Check job exists
        row = conn.execute("SELECT uid, title, company FROM posted_jobs WHERE uid = ? AND status = 'active'", (job_uid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found or not active")
        
        # Check if already applied
        existing = conn.execute("SELECT id FROM job_applications WHERE job_uid = ? AND candidate_id = ?", (job_uid, user_id)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Already applied to this job")
    
    body = await request.json()
    resume_id = body.get("resume_id")
    cover_letter = body.get("cover_letter", "")
    
    app_id = str(uuid.uuid4())
    app_data = {
        "id": app_id,
        "job_uid": job_uid,
        "job_title": row["title"],
        "company": row["company"],
        "candidate_id": user_id,
        "resume_id": resume_id,
        "cover_letter": cover_letter,
        "status": "applied",
        "stage": "applied",
        "source": "direct",
    }
    add_job_application(app_data)
    
    # Increment apply count
    with _connect() as conn:
        conn.execute("UPDATE posted_jobs SET applies = applies + 1 WHERE uid = ?", (job_uid,))
        conn.commit()
    
    # Notify employer
    job = conn.execute("SELECT employer_id FROM posted_jobs WHERE uid = ?", (job_uid,)).fetchone()
    if job:
        add_notification({
            "id": str(uuid.uuid4()),
            "user_id": job["employer_id"],
            "type": NotificationType.APPLICATION,
            "title": "New Application",
            "message": f"New application for {row['title']}",
            "data": {"job_uid": job_uid, "application_id": app_id},
        })
    
    return JSONResponse({"success": True, "message": "Application submitted", "application_id": app_id})


@router.get("/my-applications")
async def get_my_applications(
    status: Optional[str] = Query(None),
    user_id: int = Depends(get_current_user_id),
):
    apps = get_job_applications_by_candidate(user_id)
    if status:
        apps = [a for a in apps if a["status"] == status]
    return JSONResponse({"success": True, "applications": apps})


@router.get("/my-applications/{app_id}")
async def get_my_application(app_id: str, user_id: int = Depends(get_current_user_id)):
    app = get_job_application(app_id)
    if not app or app["candidate_id"] != user_id:
        raise HTTPException(status_code=404, detail="Application not found")
    return JSONResponse({"success": True, "application": app})


# ============================================================
# Company Routes
# ============================================================

@router.post("/employer/company")
async def create_company(
    company: CompanyCreate,
    user_id: int = Depends(get_current_user_id),
):
    company_data = company.model_dump()
    company_data["owner_id"] = user_id
    result = add_company(company_data)
    return JSONResponse({"success": True, "company": result})


@router.get("/employer/company/me")
async def get_my_companies(user_id: int = Depends(get_current_user_id)):
    companies = get_user_companies(user_id)
    return JSONResponse({"success": True, "companies": companies})


@router.get("/company/{slug}")
async def get_company_by_slug(slug: str):
    company = get_company_by_slug(slug)
    if not company or not company.get("is_published"):
        raise HTTPException(status_code=404, detail="Company not found")
    return JSONResponse({"success": True, "company": company})


@router.get("/company/{company_id}/members")
async def get_company_members_list(company_id: int, user_id: int = Depends(get_current_user_id)):
    # Verify ownership
    company = get_company(company_id)
    if not company or company["owner_id"] != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    members = get_company_members(company_id)
    return JSONResponse({"success": True, "members": members})


@router.post("/company/{company_id}/members")
async def add_company_member_route(
    company_id: int,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    member_user_id = body.get("user_id")
    role = body.get("role", "member")
    
    # Verify ownership
    company = get_company(company_id)
    if not company or company["owner_id"] != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    result = add_company_member(company_id, member_user_id, role)
    return JSONResponse({"success": True, "member": result})


# ============================================================
# Network / Network Directory
# ============================================================

@router.get("/network/members")
async def search_network_members(
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    user_id: int = Depends(get_current_user_id),
):
    from app.db import _connect
    from app.messaging import _public_member, _relationship_status
    
    term = f"%{(q or '').strip()}%"
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.full_name, u.headline, u.avatar_url, u.location, u.skills, u.bio,
                   u.last_login_at, u.created_at,
                   (SELECT COUNT(*) FROM user_follows f2
                     WHERE f2.requester_id = u.id AND f2.status = 'accepted') AS connections
            FROM users u
            WHERE u.id != ? AND u.is_active = 1
              AND (? = '' OR u.full_name LIKE ? OR u.headline LIKE ? OR u.skills LIKE ?)
            ORDER BY CASE WHEN u.last_login_at > u.created_at THEN u.last_login_at ELSE u.created_at END DESC
            LIMIT ?
            """,
            (user_id, (q or "").strip(), term, term, term, limit),
        ).fetchall()
        
        members = []
        for r in rows:
            member = _public_member(r)
            member["status"] = _relationship_status(conn, user_id, r["id"])
            members.append(member)
    
    return JSONResponse({"success": True, "members": members})


@router.get("/network/members/{member_id}")
async def get_network_member(member_id: int, user_id: int = Depends(get_current_user_id)):
    from app.db import _connect
    from app.messaging import _public_member, _relationship_status
    
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT id, full_name, headline, avatar_url, location, skills, bio,
                   github_url, linkedin_url, provider, created_at, last_login_at,
                   (SELECT COUNT(*) FROM user_follows f2
                     WHERE f2.requester_id = users.id AND f2.status = 'accepted') AS connections
            FROM users WHERE id = ?
            """,
            (member_id,),
        ).fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail="Member not found")
        
        member = _public_member(row)
        member["is_self"] = member_id == user_id
        member["status"] = "self" if member["is_self"] else _relationship_status(conn, user_id, member_id)
    
    return JSONResponse({"success": True, "member": member})


# ============================================================
# Notifications
# ============================================================

@router.get("/notifications")
async def get_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    user_id: int = Depends(get_current_user_id),
):
    notifications = get_user_notifications(user_id, unread_only, limit)
    return JSONResponse({"success": True, "notifications": notifications})


@router.put("/notifications/{notification_id}/read")
async def mark_notification_read_route(
    notification_id: str,
    user_id: int = Depends(get_current_user_id),
):
    success = mark_notification_read(notification_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Notification not found")
    return JSONResponse({"success": True})


@router.put("/notifications/read-all")
async def mark_all_notifications_read_route(user_id: int = Depends(get_current_user_id)):
    count = mark_all_notifications_read(user_id)
    return JSONResponse({"success": True, "marked_read": count})


# ============================================================
# Analytics
# ============================================================

@router.post("/analytics/event")
async def track_event(
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    body = await request.json()
    event = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "event_type": body.get("event_type"),
        "event_data": body.get("event_data", {}),
        "session_id": body.get("session_id"),
    }
    track_analytics_event(event)
    return JSONResponse({"success": True})


# ============================================================
# Message Attachments & Device-First Storage
# ============================================================

@router.post("/messages/attachments")
async def upload_message_attachment(
    file: UploadFile = File(...),
    message_id: str = Form(...),
    user_id: int = Depends(get_current_user_id),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    allowed_ext = {".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
    if ext not in allowed_ext:
        raise HTTPException(status_code=400, detail="File type not allowed")
    
    contents = await file.read()
    max_mb = getattr(settings, "MAX_ATTACHMENT_SIZE_MB", 5)
    if len(contents) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds maximum allowed size ({max_mb} MB)")
    
    # Store directly on host device storage with deduplication (keeps heavy files off cloud)
    upload_res = upload_attachment(
        contents,
        file.filename or f"attachment{ext}",
        f"application/{ext.lstrip('.')}",
        force_device=True,
    )
    
    attachment = {
        "id": str(uuid.uuid4()),
        "message_id": message_id,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "file_size": len(contents),
        "file_path": upload_res["storage_path"],
        "storage_tier": "device",
        "uploaded_by": user_id,
    }
    add_message_attachment(attachment)
    
    return JSONResponse({"success": True, "attachment": attachment})


@router.get("/messages/{message_id}/attachments")
async def get_message_attachments_route(message_id: str, user_id: int = Depends(get_current_user_id)):
    attachments = get_message_attachments(message_id)
    return JSONResponse({"success": True, "attachments": attachments})


@router.delete("/messages/attachments/{attachment_id}")
async def delete_message_attachment_route(attachment_id: str, user_id: int = Depends(get_current_user_id)):
    attachment = get_message_attachment(attachment_id)
    if not attachment or attachment.get("uploaded_by") != user_id:
        raise HTTPException(status_code=404, detail="Attachment not found or permission denied")
    
    # Delete underlying device/cloud file
    file_path = attachment.get("file_path")
    if file_path:
        delete_attachment(file_path)
    
    success = delete_message_attachment(attachment_id, user_id)
    return JSONResponse({"success": success, "message": "Attachment file deleted"})


# ============================================================
# Storage Management & Cloud Storage Reduction APIs
# ============================================================

@router.get("/storage/metrics")
async def get_storage_metrics_route():
    """Retrieve host device storage metrics and cloud bypass stats."""
    return JSONResponse({"success": True, "metrics": get_device_storage_metrics()})


@router.post("/storage/cleanup")
async def run_storage_cleanup_route(
    dry_run: bool = False,
    max_age_hours: int = 24,
    user_id: int = Depends(get_current_user_id),
):
    """
    Run the storage garbage collector to reclaim disk space from:
      - Unreferenced orphaned uploads
      - Expired GDPR export files older than max_age_hours
    """
    summary = cleanup_storage(dry_run=dry_run, max_age_hours=max_age_hours)
    return JSONResponse({"success": True, "summary": summary})


# ============================================================
# Search & Discovery
# ============================================================

@router.get("/search/candidates")
async def search_candidates(
    q: str = Query("", max_length=100),
    skills: Optional[str] = Query(None),
    location: Optional[str] = Query(None),
    availability: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    user_id: int = Depends(get_current_user_id),
):
    """Search for candidates (employer only)."""
    from app.db import _connect
    from app.messaging import _public_member
    
    # Check if user is employer
    user = get_user_by_id(user_id)
    if not user or user.get("role") not in ("employer", "admin", "recruiter"):
        raise HTTPException(status_code=403, detail="Employer access required")
    
    term = f"%{(q or '').strip()}%"
    with _connect() as conn:
        query = """
            SELECT u.id, u.full_name, u.headline, u.avatar_url, u.location, u.skills, u.bio,
                   u.availability, u.salary_min, u.salary_max, u.salary_currency,
                   u.last_login_at, u.created_at
            FROM users u
            WHERE u.id != ? AND u.is_active = 1 AND u.role = 'jobseeker'
              AND (? = '' OR u.full_name LIKE ? OR u.headline LIKE ? OR u.skills LIKE ? OR u.bio LIKE ?)
        """
        params = [user_id, (q or "").strip(), term, term, term, term]
        
        if skills:
            skill_terms = [f"%{s.strip()}%" for s in skills.split(",")]
            query += " AND (" + " OR ".join(["u.skills LIKE ?"] * len(skill_terms)) + ")"
            params.extend(skill_terms)
        
        if location:
            query += " AND u.location LIKE ?"
            params.append(f"%{location}%")
        
        if availability:
            query += " AND u.availability = ?"
            params.append(availability)
        
        query += " ORDER BY CASE WHEN u.last_login_at > u.created_at THEN u.last_login_at ELSE u.created_at END DESC LIMIT ?"
        params.append(limit)
        
        rows = conn.execute(query, params).fetchall()
        candidates = []
        for r in rows:
            c = _public_member(r)
            c["availability"] = r["availability"]
            c["salary_min"] = r["salary_min"]
            c["salary_max"] = r["salary_max"]
            c["salary_currency"] = r["salary_currency"]
            candidates.append(c)
    
    return JSONResponse({"success": True, "candidates": candidates})


@router.get("/search/jobs")
async def search_jobs(
    q: str = Query("", max_length=100),
    location: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    salary_min: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    """Public job search."""
    from app.main import get_filtered_jobs
    
    jobs_list, stats = get_filtered_jobs(
        query=q, location=location, job_type=job_type,
        work_mode=work_mode, category=category, limit=limit
    )
    
    if salary_min:
        jobs_list = [j for j in jobs_list if j.get("salary") and _parse_salary_number(j["salary"], "high") >= salary_min]
    
    return JSONResponse({
        "success": True,
        "jobs": jobs_list,
        "total": len(jobs_list),
        "stats": stats,
    })


# ============================================================
# ML Matching — Personalized Recommendations & Fit Scoring
# ============================================================

class FitScoreRequest(BaseModel):
    user_skills: List[str] = []
    user_seniority: str = "mid"
    user_location: str = ""
    user_work_mode: Optional[str] = None
    job_id: str


@router.post("/ml/fit-score")
async def ml_fit_score(
    request: Request,
    body: FitScoreRequest,
    user_id: int = Depends(get_current_user_id),
):
    """Compute fit score for a specific user-job pair."""
    from app.main import JOB_CACHE
    job = JOB_CACHE.get(body.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    fit = compute_job_fit(
        user_skills=body.user_skills,
        user_seniority=body.user_seniority,
        user_location=body.user_location,
        user_work_mode=body.user_work_mode,
        job=job,
    )
    return JSONResponse({"success": True, "fit": fit})


@router.post("/ml/recommend")
async def ml_recommend(
    request: Request,
    user_skills: List[str] = [],
    user_seniority: str = "mid",
    user_location: str = "",
    user_work_mode: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    user_id: int = Depends(get_current_user_id),
):
    """Get personalized job recommendations ranked by fit score."""
    from app.main import JOB_CACHE
    jobs = list(JOB_CACHE.values())

    recommendations = recommend_jobs(
        user_skills=user_skills,
        user_seniority=user_seniority,
        user_location=user_location,
        user_work_mode=user_work_mode,
        jobs=jobs,
        limit=limit,
    )
    return JSONResponse({
        "success": True,
        "recommendations": recommendations,
        "total": len(recommendations),
    })


@router.post("/ml/skills-gap")
async def ml_skills_gap(
    request: Request,
    body: FitScoreRequest,
    user_id: int = Depends(get_current_user_id),
):
    """Analyze skills gap between user and a target job."""
    from app.main import JOB_CACHE
    job = JOB_CACHE.get(body.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    gap = skills_gap_analysis(
        user_skills=body.user_skills,
        target_job=job,
    )
    return JSONResponse({"success": True, "gap": gap})


# ============================================================
# Advanced Search — Semantic / Meilisearch
# ============================================================

@router.get("/search/semantic")
async def search_semantic(
    q: str = Query("", max_length=200),
    location: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    seniority: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    work_mode: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Semantic job search via Meilisearch + vector re-ranking."""
    result = advanced_search_jobs(
        query=q,
        location=location or "",
        category=category or "",
        seniority=seniority or "",
        job_type=job_type or "",
        work_mode=work_mode or "",
        source=source or "",
        limit=limit,
        offset=offset,
        semantic=True,
    )
    return JSONResponse(result)


# ============================================================
# Distributed Scraping — Trigger Ingestion (Admin)
# ============================================================

@router.post("/scrape/trigger")
async def trigger_scrape(
    request: Request,
    sources: Optional[List[str]] = Query(None),
    limit_per_source: int = Query(500, ge=1, le=5000),
    user_id: int = Depends(get_current_user_id),
):
    """Trigger distributed ingestion across all sources (Celery)."""
    from app.scrapers.tasks import ingest_all_sources
    result = ingest_all_sources.delay(
        sources=sources,
        limit_per_source=limit_per_source,
    )
    return JSONResponse({
        "success": True,
        "task_id": result.id,
        "message": "Scraping triggered",
    })


@router.get("/scrape/status/{task_id}")
async def scrape_status(
    task_id: str,
    user_id: int = Depends(get_current_user_id),
):
    """Check status of a scraping task."""
    from app.scrapers.tasks import celery_app
    result = celery_app.AsyncResult(task_id)
    return JSONResponse({
        "task_id": task_id,
        "status": result.status,
        "result": result.result if result.ready() else None,
    })


# Helper
def _parse_salary_number(salary: str, bound: str) -> int:
    from app.utils.salary import parse_salary_number
    return parse_salary_number(salary, bound)


# ============================================================
# Advanced Algorithms — Dedup, Fraud, Rank, Recommend, Salary,
# Skill Gap, Trends, Full Pipeline
# ============================================================

class AlgoDedupRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    threshold: float = 0.85


class AlgoFraudRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    risk_threshold: float = 0.6


class AlgoRankRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    query: str = ""
    user_skills: List[str] = []
    user_seniority: str = "mid"
    user_location: str = ""
    user_expected_lpa: Optional[float] = None
    top_k: Optional[int] = 50


class AlgoRecommendRequest(BaseModel):
    user_id: str
    candidate_jobs: List[Dict[str, Any]]
    content_scores: Optional[Dict[str, float]] = None
    collab_weight: float = 0.4
    content_weight: float = 0.4
    popularity_weight: float = 0.2
    top_k: Optional[int] = 50


class AlgoSalaryTrainRequest(BaseModel):
    jobs: List[Dict[str, Any]]


class AlgoSalaryPredictRequest(BaseModel):
    job: Dict[str, Any]


class AlgoSkillGapRequest(BaseModel):
    user_skills: List[str]
    target_job: Dict[str, Any]
    use_semantic: bool = False


class AlgoTrendsRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    window_days: int = 30
    comparison_window_days: int = 30


class AlgoProcessRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    query: str = ""
    user_skills: List[str] = []
    user_seniority: str = "mid"
    user_location: str = ""
    user_expected_lpa: Optional[float] = None
    top_k: Optional[int] = 50
    exclude_fraudulent: bool = False


class AlgoValidityCheckRequest(BaseModel):
    job: Dict[str, Any]
    min_applicable_score: float = 40.0


class AlgoValidityBatchRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    min_applicable_score: float = 40.0


class AlgoValidityFilterRequest(BaseModel):
    jobs: List[Dict[str, Any]]
    min_applicable_score: float = 40.0


@router.post("/algo/dedup")
async def algo_dedup(body: AlgoDedupRequest):
    """Remove near-duplicate jobs using MinHash LSH."""
    unique, dup_count = deduplicate_jobs(body.jobs, threshold=body.threshold)
    return JSONResponse({
        "success": True,
        "input_count": len(body.jobs),
        "output_count": len(unique),
        "duplicate_count": dup_count,
        "jobs": unique,
    })


@router.post("/algo/fraud-detect")
async def algo_fraud_detect(body: AlgoFraudRequest):
    """Detect fake/spam job postings."""
    results = []
    for job in body.jobs:
        score, reasons = detect_fraud(job, risk_threshold=body.risk_threshold)
        job_copy = dict(job)
        job_copy["_fraud_risk_score"] = round(score, 4)
        job_copy["_fraud_reasons"] = reasons
        job_copy["_fraud_suspicious"] = score >= body.risk_threshold
        results.append(job_copy)
    suspicious = sum(1 for r in results if r["_fraud_suspicious"])
    return JSONResponse({
        "success": True,
        "total": len(results),
        "suspicious_count": suspicious,
        "jobs": results,
    })


@router.post("/algo/rank")
async def algo_rank(body: AlgoRankRequest):
    """Learning-to-rank job search results."""
    ranked = rank_jobs_advanced(
        jobs=body.jobs,
        query=body.query,
        user_skills=body.user_skills,
        user_seniority=body.user_seniority,
        user_location=body.user_location,
        user_expected_lpa=body.user_expected_lpa,
        top_k=body.top_k,
    )
    return JSONResponse({
        "success": True,
        "total": len(ranked),
        "jobs": ranked,
    })


@router.post("/algo/recommend")
async def algo_recommend(body: AlgoRecommendRequest):
    """Hybrid job recommendations (collaborative + content-based)."""
    rec = HybridRecommender()
    ranked = rec.recommend_for_user(
        user_id=body.user_id,
        candidate_jobs=body.candidate_jobs,
        content_scores=body.content_scores,
        collab_weight=body.collab_weight,
        content_weight=body.content_weight,
        popularity_weight=body.popularity_weight,
        top_k=body.top_k,
    )
    return JSONResponse({
        "success": True,
        "user_id": body.user_id,
        "total": len(ranked),
        "jobs": ranked,
    })


@router.post("/algo/salary/train")
async def algo_salary_train(body: AlgoSalaryTrainRequest):
    """Train the salary prediction model on historical job data."""
    result = train_salary_model(body.jobs)
    return JSONResponse({"success": True, **result})


@router.post("/algo/salary/predict")
async def algo_salary_predict(body: AlgoSalaryPredictRequest):
    """Predict salary LPA for a job."""
    pred = algo_predict_salary(body.job)
    job_copy = dict(body.job)
    job_copy["_predicted_salary_lpa"] = pred["predicted_lpa"]
    job_copy["_salary_confidence"] = pred["confidence"]
    job_copy["_salary_method"] = pred["method"]
    return JSONResponse({"success": True, "job": job_copy, "prediction": pred})


@router.post("/algo/skill-gap")
async def algo_skill_gap(body: AlgoSkillGapRequest):
    """Analyze skill gap between user and target job."""
    gap = algo_analyze_skill_gap(
        user_skills=body.user_skills,
        target_job=body.target_job,
        use_semantic=body.use_semantic,
    )
    return JSONResponse({"success": True, "gap": gap})


@router.post("/algo/trends")
async def algo_trends(body: AlgoTrendsRequest):
    """Analyze job market trends."""
    result = algo_analyze_trends(
        jobs=body.jobs,
        window_days=body.window_days,
        comparison_window_days=body.comparison_window_days,
    )
    return JSONResponse({"success": True, **result})


@router.post("/algo/process")
async def algo_process(body: AlgoProcessRequest):
    """Run the full algorithm pipeline: dedup → fraud → salary → skills → rank."""
    result = algo_process_jobs(
        jobs=body.jobs,
        query=body.query,
        user_skills=body.user_skills,
        user_seniority=body.user_seniority,
        user_location=body.user_location,
        user_expected_lpa=body.user_expected_lpa,
        top_k=body.top_k,
        exclude_fraudulent=body.exclude_fraudulent,
    )
    return JSONResponse({"success": True, **result})


@router.post("/algo/validity/check")
async def algo_validity_check(body: AlgoValidityCheckRequest):
    """Check if a single job is eligible for application."""
    result = check_job_validity(
        body.job,
        min_applicable_score=body.min_applicable_score,
    )
    return JSONResponse({"success": True, "validity": result.to_dict()})


@router.post("/algo/validity/check-batch")
async def algo_validity_check_batch(body: AlgoValidityBatchRequest):
    """Check validity for multiple jobs."""
    checker = JobValidityChecker(min_applicable_score=body.min_applicable_score)
    results = checker.check_batch(body.jobs)
    return JSONResponse({
        "success": True,
        "total": len(results),
        "applicable_count": sum(1 for r in results if r.is_applicable),
        "invalid_count": sum(1 for r in results if not r.is_applicable),
        "results": [r.to_dict() for r in results],
    })


@router.post("/algo/validity/filter")
async def algo_validity_filter(body: AlgoValidityFilterRequest):
    """Filter jobs to only those eligible for application."""
    applicable, results = filter_applicable_jobs(
        body.jobs,
        min_applicable_score=body.min_applicable_score,
    )
    return JSONResponse({
        "success": True,
        "input_count": len(body.jobs),
        "output_count": len(applicable),
        "filtered_count": len(body.jobs) - len(applicable),
        "jobs": applicable,
        "validity": [r.to_dict() for r in results],
    })


@router.get("/algo/capabilities")
async def algo_capabilities():
    """List available algorithm capabilities and their status."""
    return JSONResponse({
        "success": True,
        "algorithms": {
            "deduplication": {
                "name": "MinHash LSH Near-Duplicate Detection",
                "available": True,
                "description": "Removes near-duplicate job postings across sources",
            },
            "fraud_detection": {
                "name": "Fake Job / Spam Detection",
                "available": True,
                "description": "Flags suspicious postings using heuristics",
            },
            "learning_to_rank": {
                "name": "Learning-to-Rank",
                "available": True,
                "description": "ML-weighted job search ranking",
            },
            "hybrid_recommendation": {
                "name": "Hybrid Recommendation",
                "available": True,
                "description": "Collaborative + content-based job recommendations",
            },
            "salary_prediction": {
                "name": "Salary Prediction",
                "available": True,
                "description": "Ridge regression salary LPA prediction",
            },
            "skill_gap_analysis": {
                "name": "Skill Gap Analysis",
                "available": True,
                "description": "Skill matching + learning path generation",
            },
            "trend_analysis": {
                "name": "Job Market Trend Analysis",
                "available": True,
                "description": "Trending skills, categories, salaries, titles",
            },
            "full_pipeline": {
                "name": "End-to-End Pipeline",
                "available": True,
                "description": "Dedup → fraud → validity → salary → skills → rank",
            },
            "job_validity": {
                "name": "Job Validity & Eligibility Checking",
                "available": True,
                "description": "Checks expiration, status, required fields, URL, salary, employer, location, age, and duplication to determine if a job supports applications",
            },
        },
        "optional_dependencies": {
            "scikit-learn": _SKLEARN_AVAILABLE if "_SKLEARN_AVAILABLE" in dir() else False,
            "sentence-transformers": False,
            "datasketch": _DATASKETCH_AVAILABLE if "_DATASKETCH_AVAILABLE" in dir() else False,
        },
    })
