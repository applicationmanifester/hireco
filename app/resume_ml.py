"""
Resume upload + AI job-fit scoring endpoints for Hireco.
"""
import os
import uuid
import logging
from pathlib import Path as _Path
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse

from app.resume_parser import extract_text, extract_skills, infer_candidate_role
from app.ml_matching import score_job, compute_fit_score, get_match_missing
from app.schemas_new import ResumeUpload, ResumeJobFit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resume", tags=["resume"])

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# In-memory resume store (user_id -> parsed data)
RESUMES: dict = {}


@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(...),
    user_id: Optional[int] = Form(None),
):
    ext = _Path(file.filename or "").suffix.lower()
    if ext not in (".pdf", ".docx", ".txt", ".md", ".rtf"):
        raise HTTPException(status_code=400, detail="Only PDF, DOCX, TXT, MD allowed")

    fname = f"{uuid.uuid4().hex}{ext}"
    fpath = os.path.join(UPLOAD_DIR, fname)
    contents = await file.read()
    with open(fpath, "wb") as f:
        f.write(contents)

    text = extract_text(fpath)
    skills = extract_skills(text)
    suggested_role = infer_candidate_role(skills)

    resume_id = str(uuid.uuid4())
    RESUMES[resume_id] = {
        "id": resume_id,
        "user_id": user_id or 1,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "extracted_text": text,
        "skills": skills,
        "suggested_role": suggested_role
    }

    return JSONResponse({
        "success": True,
        "resume_id": resume_id,
        "filename": file.filename,
        "file_type": ext.lstrip("."),
        "extracted_text_preview": text[:1500] if text else "",
        "skills": skills,
        "skills_count": len(skills),
        "suggested_role": suggested_role
    })


@router.post("/fit-score", response_model=ResumeJobFit)
async def fit_score(job_fit: ResumeJobFit):
    resume_text = ""
    for r in RESUMES.values():
        if r["user_id"] == 1:
            resume_text = r["extracted_text"]
            break
    if not resume_text:
        raise HTTPException(status_code=404, detail="No resume found for user")

    result = score_job(resume_text, job_fit.job_title, job_fit.company, "", job_fit.job_id)
    return JSONResponse(result)


@router.get("/{user_id}")
async def get_resume(user_id: int):
    for r in RESUMES.values():
        if r["user_id"] == user_id:
            return JSONResponse(r)
    return JSONResponse({"error": "no resume found"}, status_code=404)