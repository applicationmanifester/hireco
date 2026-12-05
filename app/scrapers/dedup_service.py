"""
Advanced Deduplication Service for Hireco.

Uses fuzzy matching (title + company + location) to detect duplicate jobs
across multiple sources, preventing over-counting while preserving unique listings.
"""
from typing import List, Dict, Any, Set
import hashlib
import re
from difflib import SequenceMatcher

from app.scrapers.base import BaseScraper


class JobDeduplicator:
    """Fuzzy deduplication for job listings."""
    
    def __init__(self, similarity_threshold: float = 0.85):
        self.similarity_threshold = similarity_threshold
        self._cache: Dict[str, Dict] = {}
    
    def normalize_title(self, title: str) -> str:
        """Normalize job title for comparison."""
        if not title:
            return ""
        t = title.lower().strip()
        # Remove parenthetical/bracketed content
        t = re.sub(r'\([^)]*\)', '', t)
        t = re.sub(r'\[[^\]]*\]', '', t)
        # Remove punctuation
        t = re.sub(r'[^a-z0-9\s]', ' ', t)
        # Remove level indicators and hiring noise
        t = re.sub(r'\b(i{1,3}|iv|v|sr|jr|senior|junior|lead|principal|staff|hiring|urgent|immediate|entry|level)\b', '', t)
        t = re.sub(r'\s+', ' ', t).strip()
        return t
    
    def normalize_company(self, company: str) -> str:
        """Normalize company name for comparison."""
        if not company:
            return ""
        c = company.lower().strip()
        # Remove common suffixes
        c = re.sub(r'\b(inc|llc|ltd|pvt|corp|corporation|company|technologies|technology|tech|solutions|services|systems|softwares|software|pvt\.?\s*ltd\.?)\b', '', c)
        c = re.sub(r'[^a-z0-9\s]', ' ', c)
        c = re.sub(r'\s+', ' ', c).strip()
        return c
    
    def normalize_location(self, loc: str) -> str:
        """Normalize location for comparison."""
        if not loc:
            return ""
        l = loc.lower().strip()
        if any(k in l for k in ("remote", "wfh", "anywhere", "telecommute", "virtual", "work from home")):
            return "remote"
        l = re.sub(r'[^a-z0-9\s]', ' ', l)
        return re.sub(r'\s+', ' ', l).strip()
    
    def make_dedup_key(self, job: Dict[str, Any]) -> str:
        """Generate a fuzzy dedup key from normalized fields."""
        title = self.normalize_title(job.get('title', ''))
        company = self.normalize_company(job.get('company', ''))
        location = self.normalize_location(job.get('location', ''))
        return f"{title}|{company}|{location}"
    
    def similarity(self, a: str, b: str) -> float:
        """Calculate similarity ratio between two strings."""
        if not a or not b:
            return 0.0
        return SequenceMatcher(None, a, b).ratio()
    
    def is_duplicate(self, job1: Dict[str, Any], job2: Dict[str, Any]) -> bool:
        """Check if two jobs are duplicates using fuzzy matching."""
        # Quick exact match on URL or source ID
        if job1.get('url') and job1.get('url') == job2.get('url'):
            return True
        if job1.get('id') and job1.get('id') == job2.get('id'):
            return True
        
        # Fuzzy match on title + company + location
        title1 = self.normalize_title(job1.get('title', ''))
        title2 = self.normalize_title(job2.get('title', ''))
        company1 = self.normalize_company(job1.get('company', ''))
        company2 = self.normalize_company(job2.get('company', ''))
        loc1 = self.normalize_location(job1.get('location', ''))
        loc2 = self.normalize_location(job2.get('location', ''))
        
        title_sim = self.similarity(title1, title2)
        company_sim = self.similarity(company1, company2)
        loc_sim = self.similarity(loc1, loc2)
        
        # All three must be highly similar
        return (title_sim >= self.similarity_threshold and 
                company_sim >= self.similarity_threshold and
                loc_sim >= self.similarity_threshold)
    
    def deduplicate(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Remove duplicates from a list of jobs."""
        if not jobs:
            return []
        
        unique = []
        seen_keys: Set[str] = set()
        
        for job in jobs:
            key = self.make_dedup_key(job)
            
            # Check against existing unique jobs using fuzzy matching
            is_dup = False
            for existing in unique:
                if self.is_duplicate(job, existing):
                    is_dup = True
                    # Keep the one with more complete data
                    if len(job.get('description', '')) > len(existing.get('description', '')):
                        unique.remove(existing)
                        unique.append(job)
                    break
            
            if not is_dup and key not in seen_keys:
                seen_keys.add(key)
                unique.append(job)
        
        return unique


def deduplicate_jobs(jobs: List[Dict[str, Any]], threshold: float = 0.85) -> List[Dict[str, Any]]:
    """Convenience function for deduplication."""
    dedup = JobDeduplicator(similarity_threshold=threshold)
    return dedup.deduplicate(jobs)


def normalize_job_key(title: str, company: str, location: str) -> str:
    """Build a normalized deduplication key from title, company, and location.

    Lowercases all parts, collapses whitespace, and joins them with '|' so that
    the same job posted under slightly different capitalisation or spacing maps
    to a single stable key.
    """
    parts = []
    for value in (title, company, location):
        if value is None:
            value = ""
        norm = " ".join(str(value).strip().lower().split())
        parts.append(norm)
    return "|".join(parts)


def is_duplicate(key: str, seen: set) -> bool:
    """Return True if *key* has already been seen, False otherwise.

    Does not mutate *seen* — callers are responsible for adding keys after
    confirming they are new. Matching is case-insensitive.
    """
    norm_key = " ".join(str(key).strip().lower().split())
    return norm_key in seen
