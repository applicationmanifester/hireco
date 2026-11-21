"""
Hireco Advanced Algorithms Package.

Production-grade algorithms for:
  * Near-duplicate job detection (MinHash LSH)
  * Learning-to-rank job search ranking
  * Hybrid recommendation (collaborative + content-based)
  * Salary prediction (regression)
  * Job market trend analysis
  * Fake job / spam detection
  * Skill embedding gap analysis + learning paths
  * End-to-end algorithm pipeline orchestration
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Optional heavy imports — degrade gracefully if unavailable
try:
    import numpy as np
    _NUMPY_AVAILABLE = True
except Exception:  # pragma: no cover
    _NUMPY_AVAILABLE = False

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    from sklearn.linear_model import Ridge
    from sklearn.neighbors import NearestNeighbors
    _SKLEARN_AVAILABLE = True
except Exception:  # pragma: no cover
    _SKLEARN_AVAILABLE = False

try:
    from datasketch import MinHash, MinHashLSH
    _DATASKETCH_AVAILABLE = True
except Exception:  # pragma: no cover
    _DATASKETCH_AVAILABLE = False

# Re-export key algorithm classes and functions
from app.algorithms.dedup import JobDeduplicator, deduplicate_jobs
from app.algorithms.fraud import FraudDetector, detect_fraud
from app.algorithms.ranking import LTRRanker, rank_jobs_advanced
from app.algorithms.recommendation import HybridRecommender, recommend_jobs
from app.algorithms.skills import SkillGapAnalyzer, analyze_skill_gap
from app.algorithms.salary_prediction import SalaryPredictor, predict_salary
from app.algorithms.trends import TrendAnalyzer, analyze_trends
from app.algorithms.pipeline import process_jobs
from app.algorithms.job_validity import (
    JobValidityChecker, check_job_validity, filter_applicable_jobs, JobValidityResult
)

__all__ = [
    "_NUMPY_AVAILABLE",
    "_SKLEARN_AVAILABLE",
    "_DATASKETCH_AVAILABLE",
    "JobDeduplicator",
    "deduplicate_jobs",
    "FraudDetector",
    "detect_fraud",
    "LTRRanker",
    "rank_jobs_advanced",
    "HybridRecommender",
    "recommend_jobs",
    "SkillGapAnalyzer",
    "analyze_skill_gap",
    "SalaryPredictor",
    "predict_salary",
    "TrendAnalyzer",
    "analyze_trends",
    "process_jobs",
    "JobValidityChecker",
    "check_job_validity",
    "filter_applicable_jobs",
    "JobValidityResult",
]
