"""
AI Resume-Job Fit Scoring for Hireco — v2 Hybrid Matcher.

Combines three calibrated components:
1. Skill component  (0.60) — IDF-weighted, bidirectional variant matching
   between the resume's skill taxonomy and the job's skills/description
   ("golang" matches "go", "reactjs" matches "react", "k8s" ↔ "kubernetes").
2. Title component  (0.15) — token overlap + seniority alignment between the
   candidate's inferred role and the job title.
3. Text component   (0.25) — TF-IDF cosine similarity over the full resume vs
   the real job description (only when a description is available).

Public API (backward compatible):
    compute_fit_score(resume_text, job_description, job=None) -> float 0-100
    get_match_missing(resume_text, job_description, job=None) -> (matched, missing)
    score_job(resume_text, job_title, company, jd, job_id, job=None) -> dict
    match_resume_to_jobs(resume_text, jobs, top_n=20) -> list of scored dicts
"""
import logging
import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.resume_parser import extract_skills as extract_resume_skills
from app.utils.skills import (
    extract_skills as extract_job_skills,
    matches_in_text,
    resolve_skill,
    skill_rarity,
    skill_category,
)

logger = logging.getLogger(__name__)

# Component weights (sum to 1.0)
W_SKILLS = 0.60
W_TITLE = 0.15
W_TEXT = 0.25

_SENIORITY_WORDS = {
    "intern": 0, "internship": 0, "trainee": 0,
    "junior": 1, "entry": 1, "associate": 1, "graduate": 1,
    "mid": 2, "intermediate": 2, "engineer": 2, "developer": 2,
    "senior": 3, "sr.": 3, "expert": 3,
    "lead": 4, "staff": 4, "principal": 5, "architect": 5,
    "director": 6, "head": 6, "vp": 7,
}


def _seniority_from_text(text: str) -> int:
    """Return 0-7 seniority rank from a title/headline."""
    t = (text or "").lower()
    ranks = [_SENIORITY_WORDS[w] for w in _SENIORITY_WORDS if re.search(r"\b" + re.escape(w) + r"\b", t)]
    return max(ranks) if ranks else 2


def _years_of_experience(resume_text: str) -> float:
    """Best-guess total years of experience from a resume."""
    years = []
    for m in re.finditer(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*years?\b(?![^.]{0,40}\bold\b)", (resume_text or "").lower()):
        val = float(m.group(1))
        if 0 < val <= 40:
            years.append(val)
    # "since 2018" style
    current_year = datetime.now(timezone.utc).year
    for m in re.finditer(r"\b(?:since|from)\s+(20\d{2}|19\d{2})\b", (resume_text or "").lower()):
        val = current_year - int(m.group(1))
        if 0 < val <= 40:
            years.append(float(val))
    return max(years) if years else 0.0


def _seniority_from_years(years: float) -> int:
    if years >= 12: return 5
    if years >= 8:  return 4
    if years >= 5:  return 3
    if years >= 2:  return 2
    if years >= 1:  return 1
    return 0


def _canonical_resume_skills(resume_text: str) -> List[str]:
    """Resume skills mapped onto the job-skills canonical vocabulary."""
    raw = extract_resume_skills(resume_text)
    canon, seen = [], set()
    for s in raw:
        c = resolve_skill(s)
        if c and c not in seen:
            seen.add(c)
            canon.append(c)
    return canon


def _job_skill_set(job: Optional[dict], job_description: str) -> List[str]:
    """Canonical job skills from an explicit skills field and/or the JD text."""
    canon, seen = [], set()

    def _add(name: str):
        c = resolve_skill(name)
        if c and c not in seen:
            seen.add(c)
            canon.append(c)

    if job:
        skills_field = job.get("skills") or ""
        if isinstance(skills_field, (list, set, tuple)):
            for s in skills_field:
                _add(str(s))
        elif skills_field:
            for s in re.split(r"[,;\n|/]+", str(skills_field)):
                _add(s)
    for s in extract_job_skills(job_description or ""):
        _add(s)
    return canon


def _skill_overlap_component(resume_skills: List[str], job_skills: List[str]) -> Tuple[float, List[str], List[str]]:
    """IDF-weighted, direction-aware overlap.

    70% weight on covering what the job asks for (precision),
    30% on how much of the candidate's stack is used (breadth).
    """
    if not resume_skills or not job_skills:
        return 0.0, [], []

    job_want = {resolve_skill(s): skill_rarity(s) for s in job_skills}
    resume_set = {resolve_skill(s) for s in resume_skills}

    matched, missing = [], []
    w_match = 0.0
    w_total = 0.0
    for want, w in job_want.items():
        w_total += w
        if want in resume_set or any(matches_in_text(want, f" {r} ") for r in resume_set):
            w_match += w
            matched.append(want)
        else:
            missing.append(want)

    if w_total <= 0:
        return 0.0, [], []

    precision = w_match / w_total                       # how much of the JD we cover
    used = sum(1 for r in resume_set if r in job_want or any(matches_in_text(r, f" {j} ") for j in job_want))
    breadth = used / len(resume_set)                     # how much of the resume is used

    component = 0.70 * precision + 0.30 * breadth
    # missing sorted by importance (rarity) — the gaps that matter most first
    missing.sort(key=lambda s: -skill_rarity(s))
    matched.sort(key=lambda s: -skill_rarity(s))
    return min(1.0, component), matched, missing[:25]


def _title_component(resume_text: str, job_title: str, resume_skills: List[str]) -> float:
    """Role similarity: title token overlap blended with seniority alignment."""
    if not job_title:
        return 0.60
    j_words = set(re.findall(r"[a-z0-9+#.]+", job_title.lower())) - {"a", "the", "of", "and", "for", "in", "at", "with"}
    # Candidate words: skill names + the resume headline (first lines carry the role)
    c_words = set(re.findall(r"[a-z0-9+#.]+", " ".join(resume_skills).lower()))
    headline = " ".join((resume_text or "")[:400].split())
    c_words |= set(re.findall(r"[a-z0-9+#.]+", headline.lower()))
    c_words -= {"a", "the", "of", "and", "for", "in", "at", "with", "years", "experience"}
    if j_words and c_words:
        overlap = len(j_words & c_words) / max(1, len(j_words))
    else:
        overlap = 0.0

    # Seniority alignment via experience years in the resume
    years = _years_of_experience(resume_text)
    cand_rank = _seniority_from_years(years)
    job_rank = _seniority_from_text(job_title)
    delta = abs(cand_rank - job_rank)
    seniority = math.exp(-(delta ** 2) / 4.0)            # sigma ≈ 1.4 ranks

    return min(1.0, 0.65 * overlap + 0.35 * seniority + (0.10 if overlap >= 0.34 else 0.0))


def _text_component(resume_text: str, job_description: str) -> float:
    """TF-IDF cosine between full resume text and the job description."""
    if not resume_text or not job_description:
        return 0.0
    try:
        vectorizer = TfidfVectorizer(stop_words="english", max_features=5000)
        matrix = vectorizer.fit_transform([resume_text, job_description])
        sim = cosine_similarity(matrix[0], matrix[1])[0][0]
        return max(0.0, min(1.0, float(sim) * 1.6))      # rescale: raw cosine runs low
    except Exception:
        return 0.0


def compute_fit_score(resume_text: str, job_description: str, job: Optional[dict] = None) -> float:
    """Hybrid resume↔job fit score, 0-100 (backward compatible float return)."""
    if not resume_text or not (job_description or (job and (job.get("skills") or job.get("title")))):
        return 0.0
    try:
        resume_skills = _canonical_resume_skills(resume_text)
        if not resume_skills:
            return 0.0
        job_skills = _job_skill_set(job, job_description)
        skill_comp, _, _ = _skill_overlap_component(resume_skills, job_skills)
        title_comp = _title_component(resume_text, (job or {}).get("title", ""), resume_skills)
        text_comp = _text_component(resume_text, job_description)
        if not job_description:
            # no JD: lean fully on skills + title
            fit = (0.80 * skill_comp + 0.20 * title_comp)
        else:
            fit = W_SKILLS * skill_comp + W_TITLE * title_comp + W_TEXT * text_comp
        return round(max(0.0, min(1.0, fit)) * 100)
    except Exception:
        logger.exception("compute_fit_score failed")
        return 0.0


def get_match_missing(
    resume_text: str,
    job_description: str,
    job: Optional[dict] = None,
) -> Tuple[List[str], List[str]]:
    """(matched, missing) canonical skill lists, most important first."""
    try:
        resume_skills = _canonical_resume_skills(resume_text)
        job_skills = _job_skill_set(job, job_description)
        _, matched, missing = _skill_overlap_component(resume_skills, job_skills)
        return matched, missing
    except Exception:
        return [], []


def score_job(
    resume_text: str,
    job_title: str,
    company: str,
    jd: str,
    job_id: str,
    job: Optional[dict] = None,
) -> Dict:
    """Score one job against a resume with a transparent breakdown."""
    # Prefer the real job record when available
    if job is None and (jd or "").strip():
        job = {"title": job_title, "company": company, "description": jd, "skills": ""}
    skill_comp, matched, missing = _skill_overlap_component(
        _canonical_resume_skills(resume_text), _job_skill_set(job, jd)
    ) if resume_text else (0.0, [], [])
    title_comp = _title_component(resume_text, job_title or (job or {}).get("title", ""), _canonical_resume_skills(resume_text)) if resume_text else 0.0
    text_comp = _text_component(resume_text, jd)

    if jd:
        fit = W_SKILLS * skill_comp + W_TITLE * title_comp + W_TEXT * text_comp
    else:
        fit = 0.80 * skill_comp + 0.20 * title_comp

    fit_score = round(max(0.0, min(1.0, fit)) * 100)

    # Group the biggest gaps by category for actionable suggestions
    gaps: Dict[str, List[str]] = {}
    for s in missing[:10]:
        gaps.setdefault(skill_category(s), []).append(s)

    return {
        "job_id": job_id,
        "job_title": job_title or (job or {}).get("title", ""),
        "company": company or (job or {}).get("company", ""),
        "fit_score": fit_score,
        "matched_skills": matched,
        "missing_skills": missing[:20],
        "breakdown": {
            "skills": round(skill_comp * 100),
            "title": round(title_comp * 100),
            "text": round(text_comp * 100),
        },
        "gap_by_category": {k: v for k, v in gaps.items() if v},
    }


def match_resume_to_jobs(resume_text: str, jobs: List[dict], top_n: int = 20) -> List[Dict]:
    """Score a resume against many jobs; returns top_n sorted by fit (best first)."""
    if not resume_text:
        return []
    resume_skills = _canonical_resume_skills(resume_text)
    if not resume_skills:
        return []
    years = _years_of_experience(resume_text)
    results = []
    for job in jobs:
        jd = job.get("description") or ""
        skill_comp, matched, missing = _skill_overlap_component(resume_skills, _job_skill_set(job, jd))
        title_comp = _title_component(resume_text, job.get("title") or "", resume_skills)
        text_comp = _text_component(resume_text, jd)
        if jd:
            fit = W_SKILLS * skill_comp + W_TITLE * title_comp + W_TEXT * text_comp
        else:
            fit = 0.80 * skill_comp + 0.20 * title_comp
        fit_score = round(max(0.0, min(1.0, fit)) * 100)
        results.append({
            "job_id": str(job.get("id") or job.get("uid") or ""),
            "job_title": job.get("title") or "",
            "company": job.get("company") or "",
            "location": job.get("location") or "",
            "url": job.get("url") or job.get("link") or "",
            "fit_score": fit_score,
            "matched_skills": matched[:15],
            "missing_skills": missing[:10],
            "breakdown": {
                "skills": round(skill_comp * 100),
                "title": round(title_comp * 100),
                "text": round(text_comp * 100),
            },
        })
    results.sort(key=lambda r: (-r["fit_score"], r["job_title"].lower()))
    return results[:top_n]
