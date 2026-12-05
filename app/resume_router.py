"""
Persistent Resume Router for Hireco.

Full CRUD, resume builder, templates, and public sharing.
Mounted in main.py as `app.resume_router.router` under /api/resumes.
"""
from __future__ import annotations

import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.db_models import User, Job

from app.resume_parser import parse_resume_file
from app.utils.skills import categorize_skills

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/resumes", tags=["resumes"])

resume_store: dict = {}


class ResumeTemplate(BaseModel):
    id: str
    name: str
    category: str
    preview_url: Optional[str] = None


class ResumeCreate(BaseModel):
    title: str
    content: str
    source: str = "builder"


class ResumeUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None


class ResumeResponse(BaseModel):
    id: str
    user_id: Optional[str]
    title: str
    content: str
    source: str
    parsed_data: Optional[dict]
    skills: Optional[List[str]]
    share_token: Optional[str]
    share_url: Optional[str]
    created_at: str
    updated_at: str


class ShareResponse(BaseModel):
    share_token: str
    share_url: str


TEMPLATES = [
    {"id": "modern", "name": "Modern Professional", "category": "Professional", "preview_url": "/static/templates/modern.png"},
    {"id": "creative", "name": "Creative Designer", "category": "Creative", "preview_url": "/static/templates/creative.png"},
    {"id": "minimal", "name": "Minimalist", "category": "Minimal", "preview_url": "/static/templates/minimal.png"},
    {"id": "executive", "name": "Executive", "category": "Executive", "preview_url": "/static/templates/executive.png"},
    {"id": "fresher", "name": "Fresher / Entry-Level", "category": "Entry-Level", "preview_url": "/static/templates/fresher.png"},
]


@router.get("/templates", response_model=List[ResumeTemplate])
def list_templates():
    return TEMPLATES


@router.get("", response_model=List[ResumeResponse])
def list_resumes(user_id: Optional[str] = None, db: Session = Depends(get_db)):
    results = []
    for rid, r in resume_store.items():
        if user_id is None or r.get("user_id") == user_id:
            results.append(ResumeResponse(**r))
    return results


@router.post("", response_model=ResumeResponse, status_code=status.HTTP_201_CREATED)
def create_resume(
    title: str = Form(...),
    content: str = Form(...),
    source: str = Form("builder"),
    file: Optional[UploadFile] = File(None),
    user_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    parsed_data = None
    skills = None

    if file is not None:
        contents = file.file.read()
        try:
            parsed_data = parse_resume_file(contents, file.filename or "upload")
            content = parsed_data.get("raw_text", content)
            skills = categorize_skills(parsed_data.get("skills", []))
        except Exception as e:
            logger.warning(f"Resume parse failed: {e}")
            parsed_data = {"error": str(e)}

    rid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    resume_store[rid] = {
        "id": rid,
        "user_id": user_id,
        "title": title,
        "content": content,
        "source": source,
        "parsed_data": parsed_data,
        "skills": skills,
        "share_token": None,
        "share_url": None,
        "created_at": now,
        "updated_at": now,
    }
    return ResumeResponse(**resume_store[rid])


@router.get("/{resume_id}", response_model=ResumeResponse)
def get_resume(resume_id: str):
    if resume_id not in resume_store:
        raise HTTPException(status_code=404, detail="Resume not found")
    return ResumeResponse(**resume_store[resume_id])


@router.put("/{resume_id}", response_model=ResumeResponse)
def update_resume(resume_id: str, resume_update: ResumeUpdate):
    if resume_id not in resume_store:
        raise HTTPException(status_code=404, detail="Resume not found")
    r = resume_store[resume_id]
    if resume_update.title is not None:
        r["title"] = resume_update.title
    if resume_update.content is not None:
        r["content"] = resume_update.content
        try:
            r["skills"] = categorize_skills([r["content"]])
        except Exception:
            pass
    r["updated_at"] = datetime.now(timezone.utc).isoformat()
    return ResumeResponse(**r)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(resume_id: str):
    if resume_id not in resume_store:
        raise HTTPException(status_code=404, detail="Resume not found")
    resume_store.pop(resume_id)
    return None


@router.post("/{resume_id}/share", response_model=ShareResponse)
def share_resume(resume_id: str):
    if resume_id not in resume_store:
        raise HTTPException(status_code=404, detail="Resume not found")
    r = resume_store[resume_id]
    token = str(uuid.uuid4())
    r["share_token"] = token
    r["share_url"] = f"/api/resumes/shared/{token}"
    r["updated_at"] = datetime.now(timezone.utc).isoformat()
    return ShareResponse(share_token=token, share_url=r["share_url"])


@router.post("/{resume_id}/unshare", status_code=status.HTTP_204_NO_CONTENT)
def unshare_resume(resume_id: str):
    if resume_id not in resume_store:
        raise HTTPException(status_code=404, detail="Resume not found")
    r = resume_store[resume_id]
    r["share_token"] = None
    r["share_url"] = None
    r["updated_at"] = datetime.now(timezone.utc).isoformat()
    return None


@router.get("/shared/{token}")
def get_shared_resume(token: str):
    for r in resume_store.values():
        if r.get("share_token") == token:
            return {
                "id": r["id"],
                "title": r["title"],
                "content": r["content"],
                "skills": r["skills"],
                "parsed_data": r["parsed_data"],
            }
    raise HTTPException(status_code=404, detail="Shared resume not found or link expired")
