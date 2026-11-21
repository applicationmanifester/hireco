"""
End-to-end algorithm pipeline for Hireco.

Orchestrates all algorithm modules in a single pass:
  1. Near-duplicate detection (MinHash LSH)
  2. Fraud/spam detection
  3. Learning-to-rank scoring
  4. Skill gap analysis
  5. Salary prediction

Designed to be called after job aggregation, before storing/returning results.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from app.algorithms.dedup import JobDeduplicator, deduplicate_jobs
from app.algorithms.fraud import FraudDetector, detect_fraud
from app.algorithms.job_validity import JobValidityChecker, check_job_validity, filter_applicable_jobs
from app.algorithms.ranking import LTRRanker, rank_jobs_advanced
from app.algorithms.salary_prediction import predict_salary, train_salary_model
from app.algorithms.skills import SkillGapAnalyzer, analyze_skill_gap

logger = logging.getLogger(__name__)


class AlgorithmPipeline:
    """
    Full algorithm pipeline.

    Usage:
        pipeline = AlgorithmPipeline()
        result = pipeline.process(
            jobs=raw_jobs,
            user_skills=["python", "react"],
            user_seniority="senior",
            user_location="bangalore",
            user_expected_lpa=25.0,
            query="python developer",
        )
    """

    def __init__(
        self,
        dedup_threshold: float = 0.85,
        fraud_risk_threshold: float = 0.6,
        validity_threshold: float = 40.0,
        enable_fraud: bool = True,
        enable_dedup: bool = True,
        enable_validity: bool = True,
        enable_ranking: bool = True,
        enable_salary: bool = True,
        enable_skills: bool = True,
    ):
        self.dedup_threshold = dedup_threshold
        self.fraud_risk_threshold = fraud_risk_threshold
        self.validity_threshold = validity_threshold
        self.enable_fraud = enable_fraud
        self.enable_dedup = enable_dedup
        self.enable_validity = enable_validity
        self.enable_ranking = enable_ranking
        self.enable_salary = enable_salary
        self.enable_skills = enable_skills

        self._dedup: Optional[JobDeduplicator] = None
        self._fraud: Optional[FraudDetector] = None
        self._validity: Optional[JobValidityChecker] = None
        self._ranker: Optional[LTRRanker] = None
        self._skill_analyzer: Optional[SkillGapAnalyzer] = None

    @property
    def dedup(self) -> JobDeduplicator:
        if self._dedup is None:
            self._dedup = JobDeduplicator(threshold=self.dedup_threshold)
        return self._dedup

    @property
    def fraud(self) -> FraudDetector:
        if self._fraud is None:
            self._fraud = FraudDetector(risk_threshold=self.fraud_risk_threshold)
        return self._fraud

    @property
    def validity(self) -> JobValidityChecker:
        if self._validity is None:
            self._validity = JobValidityChecker(min_applicable_score=self.validity_threshold)
        return self._validity

    @property
    def ranker(self) -> LTRRanker:
        if self._ranker is None:
            self._ranker = LTRRanker()
        return self._ranker

    @property
    def skill_analyzer(self) -> SkillGapAnalyzer:
        if self._skill_analyzer is None:
            self._skill_analyzer = SkillGapAnalyzer()
        return self._skill_analyzer

    # ------------------------------------------------------------------
    # Single job enrichment
    # ------------------------------------------------------------------

    def enrich_job(
        self,
        job: Dict[str, Any],
        user_skills: Optional[List[str]] = None,
        user_seniority: str = "mid",
        user_location: str = "",
        user_expected_lpa: Optional[float] = None,
        query: str = "",
    ) -> Dict[str, Any]:
        """Enrich a single job with algorithm outputs."""
        job = dict(job)

        # Fraud detection
        if self.enable_fraud:
            score, reasons = self.fraud.detect(job)
            job["_fraud_risk_score"] = round(score, 4)
            job["_fraud_reasons"] = reasons
            job["_fraud_suspicious"] = score >= self.fraud_risk_threshold

        # Job validity / eligibility check
        if self.enable_validity:
            validity = self.validity.check(job, all_jobs=None)
            job["_validity_is_applicable"] = validity.is_applicable
            job["_validity_score"] = validity.eligibility_score
            job["_validity_blocking_issues"] = validity.blocking_issues
            job["_validity_warnings"] = validity.warnings
            job["_validity_reasons"] = validity.reasons

        # Salary prediction
        if self.enable_salary:
            pred = predict_salary(job)
            job["_predicted_salary_lpa"] = pred["predicted_lpa"]
            job["_salary_confidence"] = pred["confidence"]
            job["_salary_method"] = pred["method"]

        # Skill gap
        if self.enable_skills and user_skills:
            gap = analyze_skill_gap(user_skills, job)
            job["_skill_coverage_pct"] = gap["coverage_pct"]
            job["_skill_readiness"] = gap["readiness"]
            job["_skill_matched"] = gap["matched_skills"]
            job["_skill_missing"] = gap["missing_skills"]
            job["_skill_learning_path"] = gap["learning_path"]

        return job

    # ------------------------------------------------------------------
    # Batch processing
    # ------------------------------------------------------------------

    def process(
        self,
        jobs: List[Dict[str, Any]],
        query: str = "",
        user_skills: Optional[List[str]] = None,
        user_seniority: str = "mid",
        user_location: str = "",
        user_expected_lpa: Optional[float] = None,
        top_k: Optional[int] = None,
        exclude_fraudulent: bool = False,
    ) -> Dict[str, Any]:
        """
        Process a batch of jobs through the full pipeline.

        Steps:
          1. Near-duplicate removal (MinHash LSH)
          2. Fraud detection (flag/suspicious jobs)
          3. Optional exclusion of fraudulent jobs
          4. Salary prediction
          5. Skill gap analysis
          6. Learning-to-rank

        Returns dict with processed jobs and pipeline stats.
        """
        stats: Dict[str, Any] = {
            "input_count": len(jobs),
            "deduplicated": 0,
            "fraudulent_flagged": 0,
            "fraudulent_excluded": 0,
            "invalid_flagged": 0,
            "invalid_excluded": 0,
            "output_count": 0,
        }

        # Step 1: Deduplication
        if self.enable_dedup and jobs:
            unique_jobs, dup_count = deduplicate_jobs(jobs, threshold=self.dedup_threshold)
            stats["deduplicated"] = dup_count
        else:
            unique_jobs = list(jobs)

        # Step 2: Fraud detection + Job validity check
        processed: List[Dict[str, Any]] = []
        for job in unique_jobs:
            job = self.enrich_job(
                job,
                user_skills=user_skills,
                user_seniority=user_seniority,
                user_location=user_location,
                user_expected_lpa=user_expected_lpa,
                query=query,
            )
            if job.get("_fraud_suspicious"):
                stats["fraudulent_flagged"] += 1
                if exclude_fraudulent:
                    stats["fraudulent_excluded"] += 1
                    continue
            # Validity: exclude non-applicable jobs
            if self.enable_validity and not job.get("_validity_is_applicable", True):
                stats["invalid_flagged"] += 1
                continue
            processed.append(job)

        # Step 3: Ranking
        if self.enable_ranking and processed:
            processed = rank_jobs_advanced(
                jobs=processed,
                query=query,
                user_skills=user_skills,
                user_seniority=user_seniority,
                user_location=user_location,
                user_expected_lpa=user_expected_lpa,
                top_k=top_k,
            )
        elif top_k is not None:
            processed = processed[:top_k]

        stats["output_count"] = len(processed)
        return {
            "jobs": processed,
            "stats": stats,
        }


# Module-level singleton
_default_pipeline: Optional[AlgorithmPipeline] = None


def get_default_pipeline() -> AlgorithmPipeline:
    global _default_pipeline
    if _default_pipeline is None:
        _default_pipeline = AlgorithmPipeline()
    return _default_pipeline


def process_jobs(
    jobs: List[Dict[str, Any]],
    query: str = "",
    user_skills: Optional[List[str]] = None,
    user_seniority: str = "mid",
    user_location: str = "",
    user_expected_lpa: Optional[float] = None,
    top_k: Optional[int] = None,
    exclude_fraudulent: bool = False,
) -> Dict[str, Any]:
    """Convenience: process using default pipeline."""
    pipeline = get_default_pipeline()
    return pipeline.process(
        jobs=jobs,
        query=query,
        user_skills=user_skills,
        user_seniority=user_seniority,
        user_location=user_location,
        user_expected_lpa=user_expected_lpa,
        top_k=top_k,
        exclude_fraudulent=exclude_fraudulent,
    )


__all__ = [
    "AlgorithmPipeline",
    "get_default_pipeline",
    "process_jobs",
]
