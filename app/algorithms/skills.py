"""
Skill gap analysis and learning path recommendations.

Compares a user's skill set against target job requirements using:
  * Keyword overlap (fast, dependency-free)
  * Semantic similarity via sentence-transformers embeddings (optional)
  * Skill prerequisite graphs (e.g., "Python" -> "Django" -> "DRF")

Returns matched skills, missing skills, and a prioritized learning path.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "job", "jobs", "hiring", "opening",
    "position", "role", "full-time", "part-time",
}

# Common skill synonyms / aliases for better matching
SKILL_ALIASES = {
    "js": "javascript", "ts": "typescript", "py": "python",
    "ml": "machine learning", "ai": "artificial intelligence",
    "ui": "user interface", "ux": "user experience",
    "qa": "quality assurance", "sde": "software engineer",
    "swe": "software engineer", "db": "database",
    "nodejs": "node.js", "reactjs": "react", "vuejs": "vue",
    "nextjs": "next.js", "angularjs": "angular",
    "gcp": "google cloud", "aws": "amazon web services",
    "tf": "terraform", "devops": "devops", "sre": "site reliability",
    "k8s": "kubernetes", "postgres": "postgresql",
    "mongo": "mongodb", "golang": "go",
}


def _normalize_skill(skill: str) -> str:
    s = skill.strip().lower()
    return SKILL_ALIASES.get(s, s)


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


# Prerequisite graph: skill -> [prerequisite skills]
# Used to order learning paths logically (learn prerequisites first)
SKILL_PREREQS: Dict[str, List[str]] = {
    "typescript": ["javascript"],
    "react": ["javascript", "html", "css"],
    "vue": ["javascript", "html", "css"],
    "angular": ["javascript", "html", "css"],
    "next.js": ["react", "javascript"],
    "django": ["python"],
    "flask": ["python"],
    "fastapi": ["python"],
    "spring boot": ["java"],
    "kubernetes": ["docker"],
    "terraform": ["aws", "azure", "gcp"],
    "docker": [],
    "aws": [],
    "azure": [],
    "gcp": [],
    "postgresql": ["sql"],
    "mysql": ["sql"],
    "mongodb": [],
    "redis": [],
    "graphql": [],
    "rest api": [],
    "machine learning": ["python", "statistics"],
    "deep learning": ["machine learning", "python"],
    "nlp": ["machine learning", "python"],
    "computer vision": ["machine learning", "python"],
    "tableau": ["sql"],
    "power bi": ["sql", "excel"],
    "excel": [],
    "sql": [],
    "git": [],
    "ci/cd": ["git", "docker"],
    "jenkins": ["ci/cd"],
    "figma": [],
    "ui design": ["figma"],
    "ux research": [],
}


def _topological_order(skills: Set[str]) -> List[str]:
    """Order skills so prerequisites come first."""
    visited: Set[str] = set()
    order: List[str] = []

    def visit(skill: str) -> None:
        if skill in visited:
            return
        visited.add(skill)
        for prereq in SKILL_PREREQS.get(skill, []):
            if prereq in skills:
                visit(prereq)
        order.append(skill)

    for skill in skills:
        visit(skill)
    return order


class SkillGapAnalyzer:
    """
    Analyzes skill gaps between a user and target jobs.

    Returns:
      * matched_skills: skills the user has that the job needs
      * missing_skills: skills the job needs that the user lacks
      * coverage_pct: percentage of required skills covered
      * readiness: "ready" / "near_ready" / "gap"
      * learning_path: ordered list of missing skills with prerequisites first
      * estimated_weeks: rough estimate based on gap size
    """

    def __init__(self, use_semantic: bool = False):
        self.use_semantic = use_semantic
        self._embedder = None
        if use_semantic:
            try:
                from sentence_transformers import SentenceTransformer
                self._embedder = SentenceTransformer("all-MiniLM-L6-v2")
            except Exception:
                logger.warning("sentence-transformers unavailable; using keyword matching")
                self.use_semantic = False

    def _parse_skills(self, skills_raw: str) -> List[str]:
        if not skills_raw:
            return []
        parts = re.split(r"[,;|/]", skills_raw)
        return [_normalize_skill(p) for p in parts if p.strip()]

    def _extract_skills_from_text(self, text: str) -> List[str]:
        """Extract skill-like tokens from free text (title + description)."""
        tokens = _tokens(text)
        # Return multi-word and single tokens that look like skills
        return tokens

    def analyze(
        self,
        user_skills: List[str],
        target_job: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Analyze skill gap between user and a target job.

        Args:
            user_skills: list of user skill strings
            target_job: job dict with "skills" field (and optionally title/description)
        """
        user_set = {_normalize_skill(s) for s in user_skills if s.strip()}

        # Extract required skills from job
        job_skills_raw = str(target_job.get("skills", "") or "")
        job_skills = {_normalize_skill(s) for s in self._parse_skills(job_skills_raw) if s}

        # If job has no structured skills, infer from title/description
        if not job_skills:
            text = " ".join([
                str(target_job.get("title", "")),
                str(target_job.get("description", ""))[:1000],
            ])
            inferred = self._extract_skills_from_text(text)
            job_skills = {_normalize_skill(s) for s in inferred if len(s) > 2}

        matched = sorted(user_set & job_skills)
        missing = sorted(job_skills - user_set)
        extra = sorted(user_set - job_skills)

        total_required = len(job_skills)
        matched_count = len(matched)
        coverage = (matched_count / total_required) if total_required else 1.0

        # Readiness classification
        if coverage >= 0.8:
            readiness = "ready"
        elif coverage >= 0.5:
            readiness = "near_ready"
        else:
            readiness = "gap"

        # Learning path: missing skills topologically ordered
        missing_set = set(missing)
        learning_path = _topological_order(missing_set)

        # Estimate weeks: ~1 week per skill, adjusted for complexity
        estimated_weeks = max(1, len(learning_path))

        # Semantic similarity bonus (optional)
        semantic_similarity = None
        if self.use_semantic and self._embedder and user_set and job_skills:
            try:
                user_text = " ".join(user_set)
                job_text = " ".join(job_skills)
                u_emb = self._embedder.encode(user_text, normalize_embeddings=True)
                j_emb = self._embedder.encode(job_text, normalize_embeddings=True)
                import numpy as np
                semantic_similarity = float(np.dot(u_emb, j_emb))
            except Exception:
                pass

        return {
            "job_id": target_job.get("id"),
            "job_title": target_job.get("title"),
            "total_required": total_required,
            "matched_count": matched_count,
            "missing_count": len(missing),
            "coverage_pct": round(coverage * 100, 1),
            "readiness": readiness,
            "matched_skills": matched,
            "missing_skills": missing,
            "extra_skills": extra,
            "learning_path": learning_path,
            "estimated_weeks": estimated_weeks,
            "semantic_similarity": round(semantic_similarity, 4) if semantic_similarity is not None else None,
        }

    def batch_analyze(
        self,
        user_skills: List[str],
        jobs: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Analyze gap for multiple jobs, sorted by coverage (best match first)."""
        results = []
        for job in jobs:
            gap = self.analyze(user_skills, job)
            results.append(gap)
        results.sort(key=lambda x: x["coverage_pct"], reverse=True)
        return results


# Module-level singleton
_default_analyzer: Optional[SkillGapAnalyzer] = None


def get_default_analyzer(use_semantic: bool = False) -> SkillGapAnalyzer:
    global _default_analyzer
    if _default_analyzer is None or _default_analyzer.use_semantic != use_semantic:
        _default_analyzer = SkillGapAnalyzer(use_semantic=use_semantic)
    return _default_analyzer


def analyze_skill_gap(
    user_skills: List[str],
    target_job: Dict[str, Any],
    use_semantic: bool = False,
) -> Dict[str, Any]:
    """Convenience: analyze using default analyzer."""
    analyzer = get_default_analyzer(use_semantic=use_semantic)
    return analyzer.analyze(user_skills, target_job)


__all__ = [
    "SkillGapAnalyzer",
    "get_default_analyzer",
    "analyze_skill_gap",
    "SKILL_PREREQS",
]
