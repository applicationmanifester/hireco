"""
AI Resume-Job Fit Scoring for Hireco.
Uses TF-IDF vectorization and cosine similarity.
"""
import logging
from typing import List, Dict, Tuple
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from app.resume_parser import extract_skills as extract_resume_skills
from app.utils.skills import extract_skills as extract_job_skills
logger = logging.getLogger(__name__)
def compute_fit_score(resume_text: str, job_description: str) -> float:
    if not resume_text or not job_description:
        return 0.0
    try:
        vectorizer = TfidfVectorizer(stop_words="english", max_features=5000)
        matrix = vectorizer.fit_transform([resume_text, job_description])
        sim = cosine_similarity(matrix[0], matrix[1])[0][0]
        return round(float(sim) * 100)
    except Exception:
        return 0.0
def get_match_missing(resume_text: str, job_description: str) -> Tuple[List[str], List[str]]:
    res_set = set(s.lower() for s in extract_resume_skills(resume_text))
    job_set = set(s.lower() for s in extract_job_skills(job_description))
    return sorted(res_set & job_set), sorted(job_set - res_set)[:20]
def score_job(resume_text: str, job_title: str, company: str, jd: str, job_id: str) -> Dict:
    fv = compute_fit_score(resume_text, jd)
    mv, mv2 = get_match_missing(resume_text, jd)
    return {"job_id": job_id, "job_title": job_title, "company": company,
            "fit_score": fv, "matched_skills": mv, "missing_skills": mv2}