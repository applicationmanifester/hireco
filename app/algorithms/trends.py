"""
Job market trend analysis.

Analyzes historical job posting data to detect:
  * Trending skills (rising mention frequency)
  * Trending categories/locations
  * Salary trends by category
  * Emerging job titles
  * Seasonality patterns

Outputs trend scores and rankings suitable for dashboards and alerts.
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "was", "were", "job", "jobs", "hiring",
    "opening", "position", "role", "full-time", "part-time",
}


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


def _parse_date(posted: str) -> Optional[datetime]:
    if not posted:
        return None
    try:
        dt = datetime.fromisoformat(str(posted).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _parse_lpa(salary_text: str) -> Optional[float]:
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
        return val / 100.0
    if "/month" in low or "per month" in low or "monthly" in low:
        return val * 12 / 100000
    return val if val > 1 else val / 100.0


class TrendAnalyzer:
    """
    Analyzes job posting trends over time windows.

    Computes:
      * skill momentum (mention count change between windows)
      * category growth (new postings per category)
      * location growth
      * salary trend (median LPA change)
      * emerging titles (new titles appearing recently)
    """

    def __init__(self, window_days: int = 30, comparison_window_days: int = 30):
        self.window_days = window_days
        self.comparison_window_days = comparison_window_days

    def analyze(
        self, jobs: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Run full trend analysis on a list of jobs.

        Returns dict with keys:
          * trending_skills: [{skill, current_count, previous_count, momentum}]
          * trending_categories: [{category, current_count, previous_count, growth_pct}]
          * trending_locations: [{location, current_count, previous_count, growth_pct}]
          * salary_trends: [{category, current_median_lpa, previous_median_lpa, change_pct}]
          * emerging_titles: [{title, count, first_seen}]
          * summary: total_jobs, date_range
        """
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(days=self.window_days)
        prev_start = window_start - timedelta(days=self.comparison_window_days)

        current_jobs: List[Dict[str, Any]] = []
        previous_jobs: List[Dict[str, Any]] = []
        all_dated: List[Tuple[datetime, Dict[str, Any]]] = []

        for job in jobs:
            dt = _parse_date(job.get("posted_date", ""))
            if dt is None:
                # Treat undated as current
                current_jobs.append(job)
                continue
            all_dated.append((dt, job))
            if dt >= window_start:
                current_jobs.append(job)
            elif prev_start <= dt < window_start:
                previous_jobs.append(job)

        # Sort dated jobs by date for emerging titles
        all_dated.sort(key=lambda x: x[0])

        # Skills
        current_skills = self._count_tokens(current_jobs, "skills")
        previous_skills = self._count_tokens(previous_jobs, "skills")
        trending_skills = self._momentum(current_skills, previous_skills)

        # Categories
        current_cats = self._count_field(current_jobs, "category")
        previous_cats = self._count_field(previous_jobs, "category")
        trending_categories = self._growth(current_cats, previous_cats)

        # Locations
        current_locs = self._count_field(current_jobs, "location")
        previous_locs = self._count_field(previous_jobs, "location")
        trending_locations = self._growth(current_locs, previous_locs)

        # Salary trends by category
        salary_trends = self._salary_trends(current_jobs, previous_jobs)

        # Emerging titles (titles first seen in current window)
        emerging_titles = self._emerging_titles(all_dated, window_start)

        return {
            "window_days": self.window_days,
            "comparison_window_days": self.comparison_window_days,
            "total_jobs": len(jobs),
            "current_window_jobs": len(current_jobs),
            "previous_window_jobs": len(previous_jobs),
            "trending_skills": trending_skills,
            "trending_categories": trending_categories,
            "trending_locations": trending_locations,
            "salary_trends": salary_trends,
            "emerging_titles": emerging_titles,
            "generated_at": now.isoformat(),
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _count_tokens(jobs: List[Dict[str, Any]], field: str) -> Dict[str, int]:
        counts: Dict[str, int] = defaultdict(int)
        for job in jobs:
            raw = str(job.get(field, "") or "")
            for token in _tokens(raw):
                counts[token] += 1
        return dict(counts)

    @staticmethod
    def _count_field(jobs: List[Dict[str, Any]], field: str) -> Dict[str, int]:
        counts: Dict[str, int] = defaultdict(int)
        for job in jobs:
            val = str(job.get(field, "") or "").strip()
            if val:
                counts[val] += 1
        return dict(counts)

    def _momentum(
        self, current: Dict[str, int], previous: Dict[str, int], top_k: int = 20
    ) -> List[Dict[str, Any]]:
        """Skill momentum: normalized change in mention frequency."""
        results: List[Dict[str, Any]] = []
        all_skills = set(current) | set(previous)
        for skill in all_skills:
            cur = current.get(skill, 0)
            prev = previous.get(skill, 0)
            if cur == 0 and prev == 0:
                continue
            # Momentum = (cur - prev) / max(prev, 1), scaled by current volume
            change = cur - prev
            denom = max(prev, 1)
            momentum = change / denom
            # Weight by current volume so rare skills don't spike artificially
            volume_weight = min(1.0, cur / 10.0)
            score = momentum * volume_weight
            results.append({
                "skill": skill,
                "current_count": cur,
                "previous_count": prev,
                "change": change,
                "momentum_score": round(score, 4),
            })
        results.sort(key=lambda x: x["momentum_score"], reverse=True)
        return results[:top_k]

    def _growth(
        self, current: Dict[str, int], previous: Dict[str, int], top_k: int = 20
    ) -> List[Dict[str, Any]]:
        """Growth percentage for categorical fields."""
        results: List[Dict[str, Any]] = []
        all_keys = set(current) | set(previous)
        for key in all_keys:
            cur = current.get(key, 0)
            prev = previous.get(key, 0)
            if cur == 0 and prev == 0:
                continue
            if prev == 0:
                growth_pct = 100.0 if cur > 0 else 0.0  # new category
            else:
                growth_pct = (cur - prev) / prev * 100.0
            results.append({
                "name": key,
                "current_count": cur,
                "previous_count": prev,
                "growth_pct": round(growth_pct, 2),
            })
        # Sort by absolute growth then current count
        results.sort(key=lambda x: (abs(x["growth_pct"]), x["current_count"]), reverse=True)
        return results[:top_k]

    def _salary_trends(
        self, current: List[Dict[str, Any]], previous: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Median salary LPA change by category."""
        def _medians(jobs: List[Dict[str, Any]]) -> Dict[str, List[float]]:
            d: Dict[str, List[float]] = defaultdict(list)
            for job in jobs:
                lpa = _parse_lpa(job.get("salary", ""))
                if lpa is None:
                    continue
                cat = str(job.get("category", "other"))
                d[cat].append(lpa)
            return d

        cur_medians = _medians(current)
        prev_medians = _medians(previous)

        results: List[Dict[str, Any]] = []
        all_cats = set(cur_medians) | set(prev_medians)
        for cat in all_cats:
            cur_vals = cur_medians.get(cat, [])
            prev_vals = prev_medians.get(cat, [])
            if not cur_vals:
                continue
            cur_med = sorted(cur_vals)[len(cur_vals) // 2]
            prev_med = sorted(prev_vals)[len(prev_vals) // 2] if prev_vals else cur_med
            change_pct = 0.0 if prev_med == 0 else (cur_med - prev_med) / prev_med * 100.0
            results.append({
                "category": cat,
                "current_median_lpa": round(cur_med, 2),
                "previous_median_lpa": round(prev_med, 2),
                "change_pct": round(change_pct, 2),
                "sample_size": len(cur_vals),
            })
        results.sort(key=lambda x: abs(x["change_pct"]), reverse=True)
        return results

    def _emerging_titles(
        self, all_dated: List[Tuple[datetime, Dict[str, Any]]], window_start: datetime, top_k: int = 20
    ) -> List[Dict[str, Any]]:
        """Titles that first appeared in the current window."""
        seen_before: Set[str] = set()
        emerging: Dict[str, Dict[str, Any]] = {}

        for dt, job in all_dated:
            title = str(job.get("title", "")).strip()
            if not title:
                continue
            if dt < window_start:
                seen_before.add(title.lower())
                continue
            if title.lower() in seen_before:
                continue
            if title.lower() not in emerging:
                emerging[title.lower()] = {
                    "title": title,
                    "count": 0,
                    "first_seen": dt.isoformat(),
                }
            emerging[title.lower()]["count"] += 1

        results = sorted(emerging.values(), key=lambda x: x["count"], reverse=True)
        return results[:top_k]


# Module-level singleton
_default_analyzer: Optional[TrendAnalyzer] = None


def get_default_analyzer() -> TrendAnalyzer:
    global _default_analyzer
    if _default_analyzer is None:
        _default_analyzer = TrendAnalyzer()
    return _default_analyzer


def analyze_trends(
    jobs: List[Dict[str, Any]],
    window_days: int = 30,
    comparison_window_days: int = 30,
) -> Dict[str, Any]:
    """Convenience: analyze trends using default analyzer."""
    analyzer = TrendAnalyzer(window_days=window_days,
                             comparison_window_days=comparison_window_days)
    return analyzer.analyze(jobs)


__all__ = [
    "TrendAnalyzer",
    "get_default_analyzer",
    "analyze_trends",
]
