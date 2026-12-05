"""Multi-objective job sorter - Hireco.

Scores every job on four normalised components:
recency (exponential decay), salary (parsed + batch-normalised),
relevance (injected score or query-token overlap) and source quality.
sort_jobs() orders by mode: relevance | recent | salary | smart.
Smart mode blends all four with fixed configurable weights.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

RELEVANCE_WEIGHT = 0.45
RECENCY_WEIGHT = 0.30
SALARY_WEIGHT = 0.15
QUALITY_WEIGHT = 0.10

RECENCY_HALF_LIFE_DAYS = 14.0
_NEUTRAL = 0.5

SOURCE_QUALITY = {
    "companies": 0.95,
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
}
DEFAULT_SOURCE_QUALITY = 0.70

# Optional persistence handle for dynamic source quality.
_PERSISTENCE = None


def set_persistence(persistence: Any) -> None:
    global _PERSISTENCE
    _PERSISTENCE = persistence


def _get_source_quality_from_db(source: str) -> Optional[float]:
    if _PERSISTENCE is None:
        return None
    try:
        prof = _PERSISTENCE.get_source_quality(source)
        return float(prof.get("quality", DEFAULT_SOURCE_QUALITY))
    except Exception:
        return None

_DATE_FIELDS = (
    "posted_at", "posted_date", "published_at",
    "date_posted", "created_at", "date",
)
_REL_RE = re.compile(r"(\d+)\s*(second|minute|hour|day|week|month|year)", re.I)
_SAL_NUM_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)")
_STOPWORDS = {"a", "an", "the", "and", "or", "for", "in", "at",
              "of", "to", "on", "with", "by", "job", "jobs"}


def _parse_relative_days(text):
    match = _REL_RE.search(text)
    if not match:
        low = text.lower()
        if "today" in low or "just now" in low:
            return 0
        if "yesterday" in low:
            return 1
        return None
    value = int(match.group(1))
    unit = match.group(2).lower()
    if unit.startswith("sec"):
        return value / 86400
    if unit.startswith("min"):
        return value / 1440
    if unit.startswith("hour"):
        return value / 24
    if unit.startswith("day"):
        return float(value)
    if unit.startswith("week"):
        return value * 7
    if unit.startswith("month"):
        return value * 30
    return value * 365


def _job_age_days(job):
    # Direct numeric days field (used by tests and some scrapers)
    days_raw = job.get("posted_days_ago")
    if days_raw is not None:
        try:
            return max(0.0, float(days_raw))
        except (TypeError, ValueError):
            pass

    for field_name in _DATE_FIELDS:
        raw = job.get(field_name)
        if not raw:
            continue
        text = str(raw).strip()
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = datetime.now(timezone.utc) - dt
            return max(0.0, delta.total_seconds() / 86400)
        except ValueError:
            days = _parse_relative_days(text)
            if days is not None:
                return days
    return None


def _recency_score(job):
    days = _job_age_days(job)
    if days is None:
        return _NEUTRAL
    decay = math.exp(-math.log(2) * days / RECENCY_HALF_LIFE_DAYS)
    return max(0.0, min(1.0, decay))


def _parse_salary_value(text):
    clean = str(text).replace(",", "")
    match = _SAL_NUM_RE.search(clean)
    if not match:
        return None
    value = float(match.group(1))
    low = clean.lower()
    if "lpa" in low or "lakh" in low or "lac" in low:
        return value * 100000
    if re.search(r"\dk\b", low):
        return value * 1000
    if "/month" in low or "per month" in low or "monthly" in low:
        return value * 12
    return value


def _job_salary(job):
    direct = job.get("salary_max") or job.get("salary_min")
    if direct:
        parsed = _parse_salary_value(direct)
        if parsed:
            return parsed
    raw = job.get("salary")
    if raw:
        return _parse_salary_value(raw)
    raw_raw = job.get("salary_raw")
    if raw_raw:
        return _parse_salary_value(raw_raw)
    return None


def _salary_scores(jobs):
    values = []
    for job in jobs:
        salary_value = _job_salary(job)
        job["_salary_raw"] = salary_value
        if salary_value:
            values.append(salary_value)
    if not values:
        return {id(job): _NEUTRAL for job in jobs}
    if len(values) == 1:
        return {id(job): _NEUTRAL for job in jobs}
    low_bound = min(values)
    high_bound = max(values)
    span = high_bound - low_bound or 1
    scores = {}
    for job in jobs:
        raw_value = job.get("_salary_raw")
        if raw_value:
            scores[id(job)] = round((raw_value - low_bound) / span, 4)
        else:
            scores[id(job)] = _NEUTRAL
    return scores


def _relevance_score(job, query):
    existing = job.get("relevance_score")
    if isinstance(existing, (int, float)) and not isinstance(existing, bool):
        value = float(existing)
        if value > 1:
            value = value / 100
        return max(0.0, min(1.0, value))
    if not query:
        return _NEUTRAL
    tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower())
              if t not in _STOPWORDS]
    if not tokens:
        return _NEUTRAL
    hay = " ".join(str(job.get(f, "")) for f in
                   ("title", "company", "description", "skills")).lower()
    hits = sum(1 for token in tokens if token in hay)
    return hits / len(tokens)


def _quality_score(job):
    override = job.get("source_quality")
    if isinstance(override, (int, float)) and not isinstance(override, bool):
        return max(0.0, min(1.0, float(override)))
    source_key = str(job.get("source", "")).lower()
    return SOURCE_QUALITY.get(source_key, DEFAULT_SOURCE_QUALITY)


_MODE_CHAINS = {
    "relevance": ("relevance", "recency", "quality"),
    "recent": ("recency", "relevance", "quality"),
    "recency": ("recency", "relevance", "quality"),
    "newest": ("recency", "relevance", "quality"),
    "salary": ("salary", "recency", "quality"),
}


def sort_jobs(jobs, mode="smart", query="", sort_by=None):
    # Backward-compatible alias: sort_by overrides mode
    if sort_by is not None:
        mode = sort_by
    jobs_list = list(jobs or [])
    salary_map = _salary_scores(jobs_list) if jobs_list else {}
    ranked = []
    for job in jobs_list:
        components = {
            "relevance": round(_relevance_score(job, query), 4),
            "recency": round(_recency_score(job), 4),
            "salary": salary_map.get(id(job), _NEUTRAL),
            "quality": round(_quality_score(job), 4),
        }
        composite = (RELEVANCE_WEIGHT * components["relevance"]
                     + RECENCY_WEIGHT * components["recency"]
                     + SALARY_WEIGHT * components["salary"]
                     + QUALITY_WEIGHT * components["quality"])
        components["composite"] = round(composite, 4)
        entry = dict(job)
        entry["_rank"] = components
        ranked.append(entry)

    chain = _MODE_CHAINS.get(mode)

    def sort_key(entry):
        rank = entry["_rank"]
        if chain:
            primary = tuple(-rank[c] for c in chain)
        else:
            primary = (-rank["composite"],)
        stable_id = entry.get("id")
        if not stable_id:
            seed_text = str(entry.get("title", "")) + str(entry.get("company", ""))
            stable_id = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16]
        return primary + (-rank["composite"], str(stable_id))

    ranked.sort(key=sort_key)
    return ranked


def compute_scores(jobs):
    return sort_jobs(list(jobs), mode="smart")


__all__ = ["sort_jobs", "compute_scores", "SOURCE_QUALITY"]
