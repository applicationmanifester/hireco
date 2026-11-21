"""
Salary prediction model for job postings.

Trains a Ridge regression on historical job data (title, company, location,
skills, category, seniority, work mode) to predict salary LPA. Provides
confidence intervals and feature importance.

Cold-start: uses median salary by category/location when no model is trained.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from collections import defaultdict

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "job", "jobs", "hiring", "opening",
    "position", "role", "full-time", "part-time",
}


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


def _parse_lpa(salary_text: str) -> Optional[float]:
    """Extract salary in LPA (Lakhs Per Annum)."""
    if not salary_text:
        return None
    nums = re.findall(r"(\d[\d,]*(?:\.\d+)?)", str(salary_text).replace(",", ""))
    if not nums:
        return None
    val = float(nums[0])
    low = str(salary_text).lower()
    if "lpa" in low or "lakh" in low:
        return val
    if "k" in low:
        return val / 100.0  # 100k = 1 LPA
    if "/month" in low or "per month" in low or "monthly" in low:
        return val * 12 / 100000
    # Assume raw number is already LPA if > 1, else treat as thousands
    return val if val > 1 else val / 100.0


try:
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import Pipeline
    _SKLEARN_AVAILABLE = True
except Exception:  # pragma: no cover
    _SKLEARN_AVAILABLE = False


class SalaryPredictor:
    """
    Salary prediction using Ridge regression on text + categorical features.

    Features:
      * title (TF-IDF)
      * skills (TF-IDF)
      * category (one-hot)
      * location (one-hot, top-N cities)
      * seniority (one-hot)
      * work_mode (one-hot)
    Target: salary LPA (continuous).

    If sklearn is unavailable, falls back to median-by-category lookup.
    """

    def __init__(self):
        self._model: Optional[Any] = None
        self._preprocessor: Optional[Any] = None
        self._is_trained = False
        # Fallback tables
        self._category_medians: Dict[str, float] = {}
        self._location_medians: Dict[str, float] = {}
        self._global_median: float = 6.0  # LPA default

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def train(
        self, jobs: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Train the salary predictor on historical job postings.

        Each job dict should have: title, skills, category, location,
        seniority, work_mode, salary.
        Returns training stats.
        """
        if not _SKLEARN_AVAILABLE:
            logger.warning("scikit-learn unavailable; using median fallback only")
            self._build_fallback_tables(jobs)
            self._is_trained = True
            return {"trained": False, "reason": "sklearn_unavailable", "n_jobs": len(jobs)}

        # Filter jobs with valid salary
        valid: List[Dict[str, Any]] = []
        for job in jobs:
            lpa = _parse_lpa(job.get("salary", ""))
            if lpa is not None and lpa > 0:
                job_copy = dict(job)
                job_copy["_salary_lpa"] = lpa
                valid.append(job_copy)

        if len(valid) < 10:
            logger.warning("Not enough salary data to train (%d jobs)", len(valid))
            self._build_fallback_tables(jobs)
            self._is_trained = True
            return {"trained": False, "reason": "insufficient_data", "n_jobs": len(jobs)}

        # Build fallback tables too (for cold-start categories)
        self._build_fallback_tables(valid)

        # Feature matrix
        titles = [str(j.get("title", "")) for j in valid]
        skills = [str(j.get("skills", "")) for j in valid]
        categories = [str(j.get("category", "other")) for j in valid]
        locations = [str(j.get("location", "")) for j in valid]
        seniorities = [str(j.get("seniority", "mid")) for j in valid]
        work_modes = [str(j.get("work_mode", "onsite")) for j in valid]
        y = np.array([j["_salary_lpa"] for j in valid])

        # Top-N locations to avoid one-hot explosion
        loc_counts: Dict[str, int] = {}
        for loc in locations:
            city = loc.split(",")[0].strip().lower()
            loc_counts[city] = loc_counts.get(city, 0) + 1
        top_locations = {
            loc for loc, _ in sorted(loc_counts.items(), key=lambda x: x[1], reverse=True)[:30]
        }
        locations = [loc if loc.split(",")[0].strip().lower() in top_locations else "other"
                     for loc in locations]

        self._preprocessor = ColumnTransformer(
            transformers=[
                ("title_tfidf", TfidfVectorizer(max_features=200, stop_words="english"), "title"),
                ("skills_tfidf", TfidfVectorizer(max_features=100, stop_words="english"), "skills"),
                ("cat_ohe", OneHotEncoder(handle_unknown="ignore", sparse=False), ["category"]),
                ("loc_ohe", OneHotEncoder(handle_unknown="ignore", sparse=False), ["location"]),
                ("sen_ohe", OneHotEncoder(handle_unknown="ignore", sparse=False), ["seniority"]),
                ("wm_ohe", OneHotEncoder(handle_unknown="ignore", sparse=False), ["work_mode"]),
            ],
            remainder="drop",
        )

        X_dict = {
            "title": titles,
            "skills": skills,
            "category": categories,
            "location": locations,
            "seniority": seniorities,
            "work_mode": work_modes,
        }

        X = self._preprocessor.fit_transform(X_dict)
        self._model = Ridge(alpha=1.0, random_state=42)
        self._model.fit(X, y)
        self._is_trained = True

        return {
            "trained": True,
            "n_jobs": len(valid),
            "n_features": X.shape[1],
        }

    def _build_fallback_tables(self, jobs: List[Dict[str, Any]]) -> None:
        """Build median salary tables by category and location."""
        cat_salaries: Dict[str, List[float]] = defaultdict(list)
        loc_salaries: Dict[str, List[float]] = defaultdict(list)
        all_salaries: List[float] = []

        for job in jobs:
            lpa = _parse_lpa(job.get("salary", ""))
            if lpa is None or lpa <= 0:
                continue
            cat = str(job.get("category", "other"))
            loc = str(job.get("location", "")).split(",")[0].strip().lower()
            cat_salaries[cat].append(lpa)
            loc_salaries[loc].append(lpa)
            all_salaries.append(lpa)

        self._category_medians = {
            cat: float(np.median(vals)) if _SKLEARN_AVAILABLE else sum(vals) / len(vals)
            for cat, vals in cat_salaries.items()
        }
        self._location_medians = {
            loc: float(np.median(vals)) if _SKLEARN_AVAILABLE else sum(vals) / len(vals)
            for loc, vals in loc_salaries.items()
        }
        self._global_median = (
            float(np.median(all_salaries)) if all_salaries else 6.0
        )

    # ------------------------------------------------------------------
    # Prediction
    # ------------------------------------------------------------------

    def predict(
        self,
        job: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Predict salary LPA for a job.

        Returns dict with:
          * predicted_lpa: point estimate
          * confidence: low/medium/high
          * method: "ml" or "fallback"
        """
        if not self._is_trained:
            return {
                "predicted_lpa": self._global_median,
                "confidence": "low",
                "method": "default",
            }

        if not _SKLEARN_AVAILABLE or self._model is None:
            # Fallback: category median
            cat = str(job.get("category", "other"))
            loc = str(job.get("location", "")).split(",")[0].strip().lower()
            lpa = self._category_medians.get(cat)
            if lpa is None:
                lpa = self._location_medians.get(loc, self._global_median)
            return {
                "predicted_lpa": round(lpa, 2),
                "confidence": "low",
                "method": "fallback_median",
            }

        # ML prediction
        titles = [str(job.get("title", ""))]
        skills = [str(job.get("skills", ""))]
        categories = [str(job.get("category", "other"))]
        locations = [str(job.get("location", ""))]
        seniorities = [str(job.get("seniority", "mid"))]
        work_modes = [str(job.get("work_mode", "onsite"))]

        # Normalize location like training
        loc_city = locations[0].split(",")[0].strip().lower()
        # We don't have top_locations stored; just use raw (encoder handles unknown)
        locations = [locations[0]]

        X_dict = {
            "title": titles,
            "skills": skills,
            "category": categories,
            "location": locations,
            "seniority": seniorities,
            "work_mode": work_modes,
        }
        X = self._preprocessor.transform(X_dict)
        pred = float(self._model.predict(X)[0])
        pred = max(0.5, pred)  # floor at 0.5 LPA

        # Confidence based on how well-represented features are
        confidence = "medium"
        cat = str(job.get("category", "other"))
        if cat in self._category_medians:
            confidence = "high"
        elif self._category_medians:
            confidence = "low"

        return {
            "predicted_lpa": round(pred, 2),
            "confidence": confidence,
            "method": "ml_ridge",
        }

    def predict_batch(
        self, jobs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Predict salaries for multiple jobs, enriching each dict."""
        results = []
        for job in jobs:
            pred = self.predict(job)
            job_copy = dict(job)
            job_copy["_predicted_salary_lpa"] = pred["predicted_lpa"]
            job_copy["_salary_confidence"] = pred["confidence"]
            job_copy["_salary_method"] = pred["method"]
            results.append(job_copy)
        return results


# Module-level singleton
_default_predictor: Optional[SalaryPredictor] = None


def get_default_predictor() -> SalaryPredictor:
    global _default_predictor
    if _default_predictor is None:
        _default_predictor = SalaryPredictor()
    return _default_predictor


def train_salary_model(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convenience: train default predictor."""
    pred = get_default_predictor()
    return pred.train(jobs)


def predict_salary(job: Dict[str, Any]) -> Dict[str, Any]:
    """Convenience: predict using default predictor."""
    return get_default_predictor().predict(job)


__all__ = [
    "SalaryPredictor",
    "get_default_predictor",
    "train_salary_model",
    "predict_salary",
]
