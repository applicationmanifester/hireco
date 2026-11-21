"""
Resume upload + AI job-fit scoring endpoints for Hireco.

v2 improvements:
- /fit-score now looks up the REAL job record (description, skills, title)
  instead of scoring against an empty description (which used to force a 0).
- /upload returns a richer analysis: experience years, seniority, skill
  categories and ranked role suggestions.
- New GET /match-jobs: scores the stored resume against all live jobs and
  returns the top matches with breakdowns.
"""
import os
import re
import uuid
import logging
from pathlib import Path as _Path
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse

from app.resume_parser import extract_text, extract_skills, infer_candidate_role
from app.ml_matching import score_job, match_resume_to_jobs
from app.utils.skills import categorize_skills
from app.config import settings
from app.schemas_new import FitScoreRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resume", tags=["resume"])

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# In-memory resume store (resume_id -> parsed data) + user index
RESUMES: dict = {}
RESUMES_BY_USER: dict = {}

_SENIORITY_LABELS = [
    (0, "Entry / Intern"), (1, "Junior"), (2, "Mid-Level"),
    (3, "Senior"), (4, "Lead / Staff"), (5, "Principal / Architect"),
]


def _seniority_label(years: float) -> str:
    if years >= 12: return "Principal / Architect"
    if years >= 8:  return "Lead / Staff"
    if years >= 5:  return "Senior"
    if years >= 2:  return "Mid-Level"
    if years >= 1:  return "Junior"
    return "Entry / Intern"


def _infer_years(text: str) -> float:
    years = []
    for m in re.finditer(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*years?\b", (text or "").lower()):
        val = float(m.group(1))
        if 0 < val <= 40:
            years.append(val)
    return max(years) if years else 0.0


def _get_job_by_id(job_id: str, title: str = "", company: str = "") -> Optional[dict]:
    """Fetch the real job record so fit scoring uses actual description/skills.

    Lookup order:
    1. In-memory JOB_CACHE (posted/saved/live-scraped jobs, keyed by uid) —
       covers uids issued by recent list calls in this process.
    2. SQLite ingested_jobs by id (stable stored-job ids).
    3. SQLite by title/company — recovers jobs whose runtime uid was randomly
       regenerated (get_filtered_jobs issues a new uuid4 per call), which is
       also what happens after a server restart.
    """
    target = str(job_id or "").strip()
    if not target:
        return None
    try:
        from app.main import JOB_CACHE
        job = JOB_CACHE.get(target)
        if job:
            return job
    except Exception as exc:
        logger.warning("JOB_CACHE lookup failed for fit-score: %s", exc)
    try:
        from app.ingest import get_stored_job, find_stored_job
        stored = get_stored_job(target) or find_stored_job(title=title, company=company)
        if stored:
            return stored
    except Exception as exc:
        logger.warning("Stored job lookup failed for fit-score: %s", exc)
    return None


def _pick_resume(resume_id: Optional[str] = None, user_id: int = 1) -> Optional[dict]:
    if resume_id and resume_id in RESUMES:
        return RESUMES[resume_id]
    if user_id in RESUMES_BY_USER:
        return RESUMES_BY_USER[user_id]
    for r in RESUMES.values():
        if r.get("user_id") == user_id:
            return r
    return next(iter(RESUMES.values()), None)


@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(...),
    user_id: Optional[int] = Form(None),
):
    ext = _Path(file.filename or "").suffix.lower()
    if ext not in (".pdf", ".docx", ".txt", ".md", ".rtf"):
        raise HTTPException(status_code=400, detail="Only PDF, DOCX, TXT, MD allowed")

    contents = await file.read()
    max_mb = getattr(settings, "MAX_ATTACHMENT_SIZE_MB", 5)
    if len(contents) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds maximum allowed size ({max_mb} MB)")

    fname = f"{uuid.uuid4().hex}{ext}"
    fpath = os.path.join(UPLOAD_DIR, fname)
    with open(fpath, "wb") as f:
        f.write(contents)

    try:
        text = extract_text(fpath)
    finally:
        # In-memory ephemeral parsing: Purge heavy raw binary to prevent storage build-up
        try:
            if os.path.exists(fpath):
                os.remove(fpath)
        except Exception:
            pass

    skills = extract_skills(text)
    suggested_role = infer_candidate_role(skills)
    experience_years = _infer_years(text)
    categories = categorize_skills(skills)

    resume_id = str(uuid.uuid4())
    record = {
        "id": resume_id,
        "user_id": user_id or 1,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "extracted_text": text,
        "skills": skills,
        "suggested_role": suggested_role,
        "experience_years": experience_years,
        "seniority": _seniority_label(experience_years),
        "skill_categories": categories,
    }
    RESUMES[resume_id] = record
    RESUMES_BY_USER[record["user_id"]] = record

    return JSONResponse({
        "success": True,
        "resume_id": resume_id,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "extracted_text_preview": text[:1500] if text else "",
        "skills": skills,
        "skills_count": len(skills),
        "suggested_role": suggested_role,
        "experience_years": experience_years,
        "seniority": record["seniority"],
        "skill_categories": categories,
    })


@router.post("/fit-score")
async def fit_score(job_fit: FitScoreRequest):
    resume = _pick_resume()
    if not resume:
        raise HTTPException(status_code=404, detail="No resume found for user")

    job = _get_job_by_id(
        str(job_fit.job_id),
        title=job_fit.job_title or "",
        company=job_fit.company or "",
    )
    jd = (job or {}).get("description") or ""
    title = (job or {}).get("title") or job_fit.job_title
    company = (job or {}).get("company") or job_fit.company

    result = score_job(
        resume["extracted_text"], title, company, jd, str(job_fit.job_id), job=job
    )
    return JSONResponse(result)


@router.get("/match-jobs")
async def match_jobs(
    resume_id: Optional[str] = None,
    user_id: int = 1,
    top_n: int = 20,
):
    """Score the stored resume against all live jobs; return the best matches."""
    resume = _pick_resume(resume_id=resume_id, user_id=user_id)
    if not resume or not resume.get("extracted_text"):
        raise HTTPException(status_code=404, detail="No resume found for user")

    try:
        from app.main import get_filtered_jobs
        jobs_list, _ = get_filtered_jobs(limit=15000)
    except Exception as exc:
        logger.exception("Could not load jobs for matching: %s", exc)
        raise HTTPException(status_code=503, detail="Job store unavailable")

    results = match_resume_to_jobs(resume["extracted_text"], jobs_list, top_n=max(1, min(top_n, 100)))
    return JSONResponse({
        "success": True,
        "resume_id": resume["id"],
        "suggested_role": resume.get("suggested_role"),
        "experience_years": resume.get("experience_years"),
        "count": len(results),
        "results": results,
    })


@router.get("/{user_id}")
async def get_resume(user_id: int):
    for r in RESUMES.values():
        if r["user_id"] == user_id:
            return JSONResponse(r)
    return JSONResponse({"error": "no resume found"}, status_code=404)
