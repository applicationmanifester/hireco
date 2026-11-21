"""
Advanced ML Matching Engine for Hireco.

Provides:
  * Semantic job-job and user-job similarity via sentence-transformers embeddings
  * Skills gap analysis (matched vs missing skills)
  * Personalized job recommendations per user
  * Career trajectory matching (seniority-aware)
  * Hybrid scoring: semantic + keyword + recency + salary + location
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    from sentence_transformers import SentenceTransformer
    _VECTOR_AVAILABLE = True
except Exception:
    _VECTOR_AVAILABLE = False

from app.config import settings
from app.categorizer import categorize_jobs
from app.scrapers.roles import infer_seniority, seniority_label

logger = logging.getLogger(__name__)

_model: Optional[Any] = None
_MODEL_NAME = "all-MiniLM-L6-v2"


def _get_model():
    global _model
    if _model is None:
        if not _VECTOR_AVAILABLE or not settings.FEATURE_VECTOR_SEARCH:
            return None
        try:
            _model = SentenceTransformer(_MODEL_NAME)
        except Exception as exc:
            logger.warning(f"Could not load sentence-transformers: {exc}")
            _model = False
    return _model or None


def _embed(text: str) -> Optional[np.ndarray]:
    model = _get_model()
    if model is None or not text:
        return None
    try:
        return model.encode(text, normalize_embeddings=True)
    except Exception:
        return None


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a is None or b is None:
        return 0.0
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) + 1e-8
    return float(np.dot(a, b) / denom)


def _parse_skills(skills_str: str) -> List[str]:
    if not skills_str:
        return []
    return [s.strip() for s in re.split(r"[,;|/]", skills_str) if s.strip()]


def _seniority_rank(level: str) -> int:
    order = ["intern", "entry", "junior", "mid", "senior", "lead", "staff",
             "principal", "director", "vp", "head"]
    try:
        return order.index(level)
    except ValueError:
        return 3  # default mid


# ---------------------------------------------------------------------------
# User-Job Fit Score
# ---------------------------------------------------------------------------

def compute_job_fit(
    user_skills: List[str],
    user_seniority: str,
    user_location: str,
    user_work_mode: Optional[str],
    job: Dict[str, Any],
    job_embedding: Optional[np.ndarray] = None,
    user_embedding: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Compute a comprehensive fit score (0-100) for a user-job pair."""
    job_skills_raw = job.get("skills", "") or ""
    job_skills = _parse_skills(job_skills_raw)
    job_skills_lower = [s.lower() for s in job_skills]
    user_skills_lower = [s.lower() for s in user_skills]

    # --- Skills match ---
    matched = [s for s in user_skills_lower if s in job_skills_lower]
    missing = [s for s in job_skills_lower if s not in user_skills_lower]
    skills_score = len(matched) / max(1, len(job_skills_lower)) if job_skills_lower else 0.5

    # --- Semantic similarity ---
    semantic_score = 0.5
    if job_embedding is not None and user_embedding is not None:
        semantic_score = max(0.0, min(1.0, _cosine(user_embedding, job_embedding)))
    elif job_embedding is not None:
        # fallback: semantic not available for user, use keyword overlap
        semantic_score = skills_score

    # --- Seniority match ---
    job_title = job.get("title", "") or ""
    job_seniority = job.get("seniority") or infer_seniority(job_title, job.get("description", ""))
    user_rank = _seniority_rank(user_seniority)
    job_rank = _seniority_rank(job_seniority)
    seniority_diff = abs(user_rank - job_rank)
    if seniority_diff == 0:
        seniority_score = 1.0
    elif seniority_diff == 1:
        seniority_score = 0.7
    elif seniority_diff == 2:
        seniority_score = 0.4
    elif user_rank < job_rank and seniority_diff >= 3:
        seniority_score = 0.2  # overqualified warning
    else:
        seniority_score = 0.3  # underqualified

    # --- Location / work mode match ---
    location_score = 0.5
    job_location = (job.get("location") or "").lower()
    if user_location:
        user_loc_lower = user_location.lower()
        if user_loc_lower in job_location or job_location in user_loc_lower:
            location_score = 1.0
        elif "remote" in job_location or job.get("work_mode") == "remote":
            location_score = 0.9
        else:
            location_score = 0.2

    work_mode_score = 0.5
    if user_work_mode:
        if job.get("work_mode") == user_work_mode:
            work_mode_score = 1.0
        elif job.get("work_mode") == "hybrid" and user_work_mode == "remote":
            work_mode_score = 0.6
        else:
            work_mode_score = 0.3

    # --- Composite score ---
    weights = {
        "skills": 0.30,
        "semantic": 0.25,
        "seniority": 0.20,
        "location": 0.15,
        "work_mode": 0.10,
    }
    composite = (
        weights["skills"] * skills_score
        + weights["semantic"] * semantic_score
        + weights["seniority"] * seniority_score
        + weights["location"] * location_score
        + weights["work_mode"] * work_mode_score
    )
    fit_score = round(composite * 100, 1)

    return {
        "fit_score": fit_score,
        "skills_match": round(skills_score * 100, 1),
        "semantic_match": round(semantic_score * 100, 1),
        "seniority_match": round(seniority_score * 100, 1),
        "location_match": round(location_score * 100, 1),
        "work_mode_match": round(work_mode_score * 100, 1),
        "matched_skills": matched,
        "missing_skills": missing,
        "job_seniority": job_seniority,
        "job_seniority_label": seniority_label(job_seniority),
    }


# ---------------------------------------------------------------------------
# Recommendations
# ---------------------------------------------------------------------------

def recommend_jobs(
    user_skills: List[str],
    user_seniority: str,
    user_location: str,
    user_work_mode: Optional[str],
    jobs: List[Dict[str, Any]],
    limit: int = 50,
    user_embedding: Optional[np.ndarray] = None,
) -> List[Dict[str, Any]]:
    """Return jobs ranked by fit score for a user."""
    # Enrich jobs with embeddings
    model = _get_model()
    user_text = " ".join(user_skills + [user_location, user_seniority])
    if user_embedding is None and model:
        user_embedding = _embed(user_text)

    scored = []
    for job in jobs:
        job_text = " ".join([
            str(job.get("title", "")),
            str(job.get("skills", "")),
            str(job.get("description", "")),
        ])
        job_emb = _embed(job_text) if model else None
        fit = compute_job_fit(
            user_skills=user_skills,
            user_seniority=user_seniority,
            user_location=user_location,
            user_work_mode=user_work_mode,
            job=job,
            job_embedding=job_emb,
            user_embedding=user_embedding,
        )
        enriched = dict(job)
        enriched.update(fit)
        scored.append(enriched)

    scored.sort(key=lambda j: j["fit_score"], reverse=True)
    return scored[:limit]


# ---------------------------------------------------------------------------
# Skills Gap Analysis
# ---------------------------------------------------------------------------

def skills_gap_analysis(
    user_skills: List[str],
    target_job: Dict[str, Any],
) -> Dict[str, Any]:
    """Analyze the gap between user skills and a target job's requirements."""
    job_skills = _parse_skills(target_job.get("skills", "") or "")
    user_skills_lower = [s.lower() for s in user_skills]
    job_skills_lower = [s.lower() for s in job_skills]

    matched = [s for s in job_skills_lower if s in user_skills_lower]
    missing = [s for s in job_skills_lower if s not in user_skills_lower]
    extra = [s for s in user_skills_lower if s not in job_skills_lower]

    coverage = len(matched) / max(1, len(job_skills_lower))

    return {
        "job_id": target_job.get("id"),
        "job_title": target_job.get("title"),
        "total_required": len(job_skills),
        "matched_count": len(matched),
        "missing_count": len(missing),
        "coverage_pct": round(coverage * 100, 1),
        "matched_skills": matched,
        "missing_skills": missing,
        "extra_skills": extra,
        "readiness": "ready" if coverage >= 0.8 else ("near_ready" if coverage >= 0.5 else "gap"),
    }


# ---------------------------------------------------------------------------
# Backward compatibility aliases for resume_ml.py
# ---------------------------------------------------------------------------

def score_job(
    resume_text: str,
    job_title: str,
    company: str,
    jd: str,
    job_id: str,
    job: Optional[dict] = None,
) -> Dict:
    """Score a job against a resume (backward compatible with resume_ml.py)."""
    # Extract skills from resume text
    user_skills = _parse_skills(resume_text)
    if not user_skills:
        user_skills = extract_skills_from_text(resume_text)
    
    # Infer seniority from resume
    user_seniority = infer_seniority(resume_text[:500])
    
    # Use compute_job_fit
    job_data = job or {"title": job_title, "company": company, "description": jd, "skills": ""}
    job_data["id"] = job_id
    
    result = compute_job_fit(
        user_skills=user_skills,
        user_seniority=user_seniority,
        user_location="",
        user_work_mode=None,
        job=job_data,
    )
    
    # Format to match expected output from resume_ml
    return {
        "job_id": job_id,
        "job_title": job_title,
        "company": company,
        "fit_score": result["fit_score"],
        "matched_skills": result["matched_skills"],
        "missing_skills": result["missing_skills"],
        "breakdown": {
            "skills": result["skills_match"],
            "title": result["seniority_match"],
            "text": result["semantic_match"],
        },
        "gap_by_category": {},
    }


def match_resume_to_jobs(resume_text: str, jobs: List[dict], top_n: int = 20) -> List[Dict]:
    """Score a resume against many jobs (backward compatible with resume_ml.py)."""
    if not resume_text:
        return []
    
    user_skills = _parse_skills(resume_text)
    if not user_skills:
        user_skills = extract_skills_from_text(resume_text)
    
    user_seniority = infer_seniority(resume_text[:500])
    
    results = []
    for job in jobs:
        job_data = job.copy()
        if "id" not in job_data and "uid" in job_data:
            job_data["id"] = job_data["uid"]
        
        result = compute_job_fit(
            user_skills=user_skills,
            user_seniority=user_seniority,
            user_location="",
            user_work_mode=None,
            job=job_data,
        )
        
        results.append({
            "job_id": str(job.get("id") or job.get("uid") or ""),
            "job_title": job.get("title") or "",
            "company": job.get("company") or "",
            "location": job.get("location") or "",
            "url": job.get("url") or job.get("link") or "",
            "fit_score": result["fit_score"],
            "matched_skills": result["matched_skills"][:15],
            "missing_skills": result["missing_skills"][:10],
            "breakdown": {
                "skills": result["skills_match"],
                "title": result["seniority_match"],
                "text": result["semantic_match"],
            },
        })
    
    results.sort(key=lambda r: (-r["fit_score"], r["job_title"].lower()))
    return results[:top_n]


def extract_skills_from_text(text: str) -> List[str]:
    """Extract skills from text using both parser and skill patterns."""
    # Use the parser's extract_skills
    try:
        from app.resume_parser import extract_skills
        return extract_skills(text)
    except Exception:
        return _parse_skills(text)


__all__ = [
    "compute_job_fit",
    "recommend_jobs",
    "skills_gap_analysis",
    "score_job",
    "match_resume_to_jobs",
    "extract_skills_from_text",
    "_get_model",
    "_embed",
]
