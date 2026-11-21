"""
Near-duplicate job detection using MinHash + Locality Sensitive Hashing (LSH)
with lightweight fallback when datasketch is not installed.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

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


def _minhash(text: str, num_perm: int = 128) -> Optional[Any]:
    """Build a MinHash signature for a text blob (if datasketch installed)."""
    try:
        from datasketch import MinHash
        m = MinHash(num_perm=num_perm)
        for token in _tokens(text):
            m.update(token.encode("utf-8"))
        return m
    except Exception:
        return None


class JobDeduplicator:
    """
    Near-duplicate job detector using MinHash LSH, with deterministic title+company
    fallback if datasketch is unavailable.
    """

    def __init__(self, threshold: float = 0.85, num_perm: int = 128):
        self.threshold = threshold
        self.num_perm = num_perm
        self._lsh = None
        self._minhashes: Dict[str, Any] = {}
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._fallback_keys: Dict[Tuple[str, str], str] = {}
        self._initialized = False

    def _ensure_lsh(self) -> None:
        if not self._initialized:
            try:
                from datasketch import MinHashLSH
                self._lsh = MinHashLSH(threshold=self.threshold, num_perm=self.num_perm)
            except Exception:
                self._lsh = None
            self._initialized = True

    def _signature_fields(self, job: Dict[str, Any]) -> str:
        """Combine title + company + normalized description into one signature string."""
        parts = [
            str(job.get("title", "")),
            str(job.get("company", "")),
            str(job.get("description", ""))[:500],
            str(job.get("skills", "")),
            str(job.get("location", "")),
        ]
        return " ".join(parts)

    def check(self, job: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        self._ensure_lsh()
        job_id = str(job.get("id") or job.get("uid") or "")
        if not job_id:
            return False, None

        if self._lsh is None:
            # High-performance fallback: Normalized (title, company)
            norm_key = (
                str(job.get("title", "")).strip().lower(),
                str(job.get("company", "")).strip().lower()
            )
            if norm_key[0] and norm_key[1] and norm_key in self._fallback_keys:
                return True, self._fallback_keys[norm_key]
            return False, None

        signature = self._signature_fields(job)
        m = _minhash(signature, num_perm=self.num_perm)
        if m is None:
            return False, None

        matches = self._lsh.query(m) if self._lsh else []
        if job_id in matches:
            matches.remove(job_id)
        if matches:
            return True, matches[0]
        return False, None

    def add(self, job_id: str, job: Dict[str, Any]) -> None:
        self._ensure_lsh()
        if self._lsh is None:
            norm_key = (
                str(job.get("title", "")).strip().lower(),
                str(job.get("company", "")).strip().lower()
            )
            if norm_key[0] and norm_key[1]:
                self._fallback_keys[norm_key] = job_id
            self._jobs[job_id] = job
            return

        signature = self._signature_fields(job)
        m = _minhash(signature, num_perm=self.num_perm)
        if m is not None and self._lsh is not None:
            try:
                self._lsh.insert(job_id, m)
                self._minhashes[job_id] = m
            except Exception:
                pass
        self._jobs[job_id] = job

    def add_if_unique(self, job: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        job_id = str(job.get("id") or job.get("uid") or "")
        if not job_id:
            import uuid
            job_id = str(uuid.uuid4())
            job["id"] = job_id
        is_dup, dup_id = self.check(job)
        if is_dup:
            return False, dup_id
        self.add(job_id, job)
        return True, None

    def deduplicate(self, jobs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
        unique: List[Dict[str, Any]] = []
        duplicates = 0
        for job in jobs:
            added, _ = self.add_if_unique(job)
            if added:
                unique.append(job)
            else:
                duplicates += 1
        return unique, duplicates

    def clear(self) -> None:
        self._lsh = None
        self._minhashes = {}
        self._jobs = {}
        self._fallback_keys = {}
        self._initialized = False


_default_dedup: Optional[JobDeduplicator] = None


def get_default_dedup(threshold: float = 0.85) -> JobDeduplicator:
    global _default_dedup
    if _default_dedup is None:
        _default_dedup = JobDeduplicator(threshold=threshold)
    return _default_dedup


def deduplicate_jobs(
    jobs: List[Dict[str, Any]], threshold: float = 0.85
) -> Tuple[List[Dict[str, Any]], int]:
    dedup = JobDeduplicator(threshold=threshold)
    return dedup.deduplicate(jobs)


__all__ = [
    "JobDeduplicator",
    "get_default_dedup",
    "deduplicate_jobs",
]
