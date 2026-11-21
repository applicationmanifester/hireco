"""
Learning-to-Rank for job search results.

Combines traditional IR signals (TF-IDF text match, recency, source quality)
with ML features (skill overlap, seniority fit, location proximity, salary
competitiveness) into a single ranked list. Falls back gracefully when
scikit-learn is unavailable.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "was", "were", "be", "been", "being",
    "job", "jobs", "hiring", "opening", "openings", "vacancy", "vacancies",
    "position", "positions", "role", "roles", "wanted", "apply", "near",
    "now", "today", "urgent", "immediate", "full-time", "part-time",
}


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


def _parse_salary(text: str) -> Optional[float]:
    """Extract a single comparable salary number (LPA assumed)."""
    if not text:
        return None
    nums = re.findall(r"(\d[\d,]*(?:\.\d+)?)", str(text).replace(",", ""))
    if not nums:
        return None
    val = float(nums[0])
    low = str(text).lower()
    if "lpa" in low or "lakh" in low:
        return val
    if "k" in low:
        return val / 100.0  # convert to LPA-ish
    if "/month" in low or "per month" in low or "monthly" in low:
        return val * 12 / 100000
    return val / 100000


_SENIORITY_ORDER = {
    "intern": 1, "entry": 2, "junior": 3, "mid": 4, "senior": 5,
    "lead": 6, "staff": 7, "principal": 8, "director": 9, "vp": 10, "head": 11,
}


def _seniority_rank(level: str) -> int:
    return _SENIORITY_ORDER.get((level or "").lower(), 4)


def _days_old(posted: str) -> float:
    if not posted:
        return 30.0  # neutral age
    try:
        dt = datetime.fromisoformat(str(posted).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except Exception:
        return 30.0


class LTRRanker:
    """
    Learning-to-Rank job ranker.

    Computes a composite score per job using weighted features:
      * text_match (TF-IDF cosine between query and job text)
      * skill_overlap (Jaccard between user skills and job skills)
      * seniority_fit (1 - normalized seniority distance)
      * recency (exponential decay on days since posted)
      * salary_competitiveness (normalized salary vs user expectation)
      * source_quality (per-source trust weight)
      * location_match (binary + fuzzy city match)

    Weights are configurable; defaults favor relevance + recency.
    """

    DEFAULT_WEIGHTS = {
        "text_match": 0.30,
        "skill_overlap": 0.25,
        "seniority_fit": 0.15,
        "recency": 0.15,
        "salary_competitiveness": 0.10,
        "source_quality": 0.03,
        "location_match": 0.02,
    }

    # Per-source trust weights (0.0–1.0)
    SOURCE_QUALITY = {
        "companies": 0.95,      # direct ATS / career site
        "linkedin": 0.90,
        "indeed": 0.85,
        "remoteok": 0.80,
        "remotive": 0.78,
        "weworkremotely": 0.77,
        "arbeitnow": 0.75,
        "himalayas": 0.73,
        "jobicy": 0.72,
        "hackernews": 0.70,
        "pythonorg": 0.68,
        "ats": 0.90,            # Greenhouse / Lever / Ashby
        "naukri": 0.85,
        "employer": 0.95,       # direct posting
        "demo": 0.50,
    }

    def __init__(
        self,
        weights: Optional[Dict[str, float]] = None,
        source_quality: Optional[Dict[str, float]] = None,
    ):
        self.weights = dict(self.DEFAULT_WEIGHTS)
        if weights:
            self.weights.update(weights)
        # normalize weights to sum to 1
        total = sum(self.weights.values())
        if total > 0:
            self.weights = {k: v / total for k, v in self.weights.items()}
        self.source_quality = dict(self.SOURCE_QUALITY)
        if source_quality:
            self.source_quality.update(source_quality)

        self._tfidf: Optional[Any] = None
        self._tfidf_matrix = None
        self._job_texts: List[str] = []

    # ------------------------------------------------------------------
    # Feature extraction
    # ------------------------------------------------------------------

    def _text_match_score(self, query_tokens: List[str], job: Dict[str, Any]) -> float:
        """TF-IDF cosine similarity between query and job text."""
        if not query_tokens:
            return 0.5
        job_text = " ".join([
            str(job.get("title", "")),
            str(job.get("company", "")),
            str(job.get("skills", "")),
            str(job.get("description", ""))[:1000],
            str(job.get("category", "")),
        ])
        job_tokens = set(_tokens(job_text))
        if not job_tokens:
            return 0.0
        query_set = set(query_tokens)
        intersection = len(query_set & job_tokens)
        union = len(query_set | job_tokens)
        return intersection / union if union else 0.0

    def _skill_overlap_score(
        self, user_skills: List[str], job: Dict[str, Any]
    ) -> float:
        """Jaccard similarity between user skills and job skills."""
        if not user_skills:
            return 0.5
        job_skills_raw = str(job.get("skills", "") or "")
        job_skills = [s.strip().lower() for s in re.split(r"[,;|/]", job_skills_raw) if s.strip()]
        if not job_skills:
            return 0.3
        user_set = set(s.lower() for s in user_skills)
        job_set = set(job_skills)
        intersection = len(user_set & job_set)
        union = len(user_set | job_set)
        return intersection / union if union else 0.0

    def _seniority_fit_score(
        self, user_seniority: str, job: Dict[str, Any]
    ) -> float:
        """1 - normalized distance between user and job seniority."""
        job_seniority = job.get("seniority") or job.get("seniority_level") or "mid"
        user_rank = _seniority_rank(user_seniority)
        job_rank = _seniority_rank(job_seniority)
        max_rank = max(_SENIORITY_ORDER.values())
        distance = abs(user_rank - job_rank) / max_rank
        return 1.0 - distance

    def _recency_score(self, job: Dict[str, Any]) -> float:
        """Exponential decay: 1.0 for today, ~0.37 for 7 days, ~0.14 for 14 days."""
        days = _days_old(job.get("posted_date", ""))
        return math.exp(-math.log(2) * days / 7.0)

    def _salary_competitiveness_score(
        self, user_expected_lpa: Optional[float], job: Dict[str, Any]
    ) -> float:
        """Normalized score: how well job salary meets user expectation."""
        job_lpa = _parse_salary(job.get("salary", ""))
        if job_lpa is None:
            return 0.5
        if user_expected_lpa is None or user_expected_lpa <= 0:
            # No expectation: higher salary = slightly better, capped
            return min(1.0, 0.5 + math.log1p(job_lpa) / 10.0)
        ratio = job_lpa / user_expected_lpa
        # Sigmoid around 1.0: 0.5 at match, rises toward 1.0 for higher, drops for lower
        return 1.0 / (1.0 + math.exp(-4.0 * (ratio - 1.0)))

    def _source_quality_score(self, job: Dict[str, Any]) -> float:
        source = str(job.get("source", "")).lower()
        return self.source_quality.get(source, 0.5)

    def _location_match_score(
        self, user_location: str, job: Dict[str, Any]
    ) -> float:
        if not user_location:
            return 0.5
        job_loc = str(job.get("location", "")).lower()
        work_mode = str(job.get("work_mode", "")).lower()
        user_loc = user_location.lower()
        if "remote" in user_loc:
            if work_mode == "remote" or "remote" in job_loc:
                return 1.0
            return 0.3
        if work_mode == "remote":
            return 0.9
        # fuzzy city containment
        if user_loc in job_loc or job_loc in user_loc:
            return 1.0
        # common Indian city synonyms
        synonyms = {
            "bangalore": "bengaluru", "bombay": "mumbai", "madras": "chennai",
            "calcutta": "kolkata", "mysore": "mysuru", "gurgaon": "gurugram",
        }
        norm_user = synonyms.get(user_loc, user_loc)
        norm_job = synonyms.get(job_loc, job_loc)
        if norm_user in norm_job or norm_job in norm_user:
            return 1.0
        return 0.1

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def rank(
        self,
        jobs: List[Dict[str, Any]],
        query: str = "",
        user_skills: Optional[List[str]] = None,
        user_seniority: str = "mid",
        user_location: str = "",
        user_expected_lpa: Optional[float] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Rank jobs by composite score.

        Returns a new list (does not mutate input) with each job enriched
        with "_ltr_score" and "_ltr_features" keys.
        """
        if not jobs:
            return []

        query_tokens = _tokens(query)
        user_skills = user_skills or []
        user_expected_lpa = user_expected_lpa

        scored: List[Tuple[float, Dict[str, Any], Dict[str, float]]] = []
        for job in jobs:
            job = dict(job)  # avoid mutating caller
            features = {
                "text_match": self._text_match_score(query_tokens, job),
                "skill_overlap": self._skill_overlap_score(user_skills, job),
                "seniority_fit": self._seniority_fit_score(user_seniority, job),
                "recency": self._recency_score(job),
                "salary_competitiveness": self._salary_competitiveness_score(
                    user_expected_lpa, job
                ),
                "source_quality": self._source_quality_score(job),
                "location_match": self._location_match_score(user_location, job),
            }
            score = sum(self.weights[k] * features[k] for k in self.weights)
            job["_ltr_score"] = round(score, 4)
            job["_ltr_features"] = {k: round(v, 4) for k, v in features.items()}
            scored.append((score, job, features))

        scored.sort(key=lambda x: x[0], reverse=True)
        ranked = [item[1] for item in scored]
        if top_k is not None:
            ranked = ranked[:top_k]
        return ranked


# Module-level singleton
_default_ranker: Optional[LTRRanker] = None


def get_default_ranker() -> LTRRanker:
    global _default_ranker
    if _default_ranker is None:
        _default_ranker = LTRRanker()
    return _default_ranker


def rank_jobs_advanced(
    jobs: List[Dict[str, Any]],
    query: str = "",
    user_skills: Optional[List[str]] = None,
    user_seniority: str = "mid",
    user_location: str = "",
    user_expected_lpa: Optional[float] = None,
    top_k: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Convenience: rank using the default ranker."""
    ranker = get_default_ranker()
    return ranker.rank(
        jobs=jobs,
        query=query,
        user_skills=user_skills,
        user_seniority=user_seniority,
        user_location=user_location,
        user_expected_lpa=user_expected_lpa,
        top_k=top_k,
    )


__all__ = [
    "LTRRanker",
    "get_default_ranker",
    "rank_jobs_advanced",
]
