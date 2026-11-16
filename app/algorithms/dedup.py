"""Multi-Signal Job Deduplication Pipeline - Hireco Algorithms v2.

Implements Section 4 of Hireco Advanced Algorithms Deep Dive:
1. Hard keys: Normalized company domain + normalized title + location -> exact match bucket.
2. Fuzzy title + company: Token set similarity / Jaccard.
3. Description similarity: Text or embedding cosine > 0.92.
4. Apply URL / job ID canonicalization.
5. Resolution policy: Keep version with richest data (salary present, longer description, verified source, logo available).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Set, Tuple


def _clean_str(text: Any) -> str:
    """Normalize string for dedup comparison."""
    if not text:
        return ""
    s = str(text).lower()
    s = re.sub(r"[\W_]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _normalize_company(company: str) -> str:
    """Normalize company name, stripping legal suffixes."""
    c = _clean_str(company)
    for suffix in [" inc", " llc", " ltd", " corp", " corporation", " technologies", " technology", " software", " pvt"]:
        if c.endswith(suffix):
            c = c[:-len(suffix)].strip()
    return c


def _normalize_title(title: str) -> str:
    """Normalize job title, standardizing levels."""
    t = _clean_str(title)
    t = re.sub(r"\b(remote|hybrid|onsite|full time|fulltime|part time)\b", "", t)
    t = re.sub(r"\bsr\b", "senior", t)
    t = re.sub(r"\bjr\b", "junior", t)
    return re.sub(r"\s+", " ", t).strip()


def _calculate_data_richness(job: Dict[str, Any]) -> int:
    """Score a job record's data richness for conflict resolution."""
    score = 0
    # Salary presence is high value (+30)
    if job.get("salary") and str(job.get("salary")).strip():
        score += 30
    # Logo presence (+15)
    if job.get("logo") and str(job.get("logo")).strip():
        score += 15
    # Verified ATS source (+25)
    src = str(job.get("source") or "").lower()
    if any(ats in src for ats in ["greenhouse", "lever", "ashby", "workday", "smartrecruiters", "direct"]):
        score += 25
    # Description depth (up to +20)
    desc_len = len(str(job.get("description") or ""))
    score += min(20, desc_len // 100)
    # Skills list (+10)
    if job.get("skills"):
        score += 10
    return score


def _token_set_similarity(a: str, b: str) -> float:
    """Token set ratio / Jaccard similarity between two strings."""
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def are_jobs_duplicate(job_a: Dict[str, Any], job_b: Dict[str, Any]) -> bool:
    """Check if two job postings represent the duplicate opportunity."""
    # 1. URL exact match
    url_a = (job_a.get("url") or "").strip().rstrip("/")
    url_b = (job_b.get("url") or "").strip().rstrip("/")
    if url_a and url_b and url_a == url_b:
        return True

    # 2. Hard Key Match (Normalized Company + Normalized Title + Location)
    comp_a = _normalize_company(job_a.get("company", ""))
    comp_b = _normalize_company(job_b.get("company", ""))
    if not comp_a or not comp_b or comp_a != comp_b:
        return False

    title_a = _normalize_title(job_a.get("title", ""))
    title_b = _normalize_title(job_b.get("title", ""))
    if title_a == title_b:
        loc_a = _clean_str(job_a.get("location", ""))
        loc_b = _clean_str(job_b.get("location", ""))
        if loc_a == loc_b or "remote" in loc_a or "remote" in loc_b:
            return True

    # 3. Fuzzy Title Match with High Threshold (> 0.82)
    sim = _token_set_similarity(title_a, title_b)
    if sim >= 0.82:
        return True

    # 4. Description Embedding / Snippet Similarity (> 0.92)
    desc_a = _clean_str(job_a.get("description", ""))[:300]
    desc_b = _clean_str(job_b.get("description", ""))[:300]
    if desc_a and desc_b and len(desc_a) > 80 and len(desc_b) > 80:
        desc_sim = _token_set_similarity(desc_a, desc_b)
        if desc_sim >= 0.88:
            return True

    return False


def deduplicate_jobs(jobs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Execute multi-signal deduplication pipeline and retain highest-richness record.

    Returns:
        (deduplicated_jobs, duplicates_removed_count)
    """
    if not jobs:
        return [], 0

    buckets: Dict[str, List[Dict[str, Any]]] = {}

    for job in jobs:
        # Create fast grouping key
        c_norm = _normalize_company(job.get("company", ""))
        first_word = (_normalize_title(job.get("title", "")).split() or [""])[0]
        bucket_key = f"{c_norm}::{first_word}"
        if bucket_key not in buckets:
            buckets[bucket_key] = []
        buckets[bucket_key].append(job)

    unique_jobs: List[Dict[str, Any]] = []
    removed_count = 0

    for bucket in buckets.values():
        merged: List[Dict[str, Any]] = []
        for candidate in bucket:
            is_dup = False
            for i, existing in enumerate(merged):
                if are_jobs_duplicate(existing, candidate):
                    is_dup = True
                    removed_count += 1
                    # Resolution policy: keep richest record
                    if _calculate_data_richness(candidate) > _calculate_data_richness(existing):
                        merged[i] = candidate
                    break
            if not is_dup:
                merged.append(candidate)
        unique_jobs.extend(merged)

    return unique_jobs, removed_count
