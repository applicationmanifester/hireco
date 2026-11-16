"""Advanced Job Deduplication - Hireco Algorithms v3.

Multi-signal deduplication:
1. Exact URL/UID matching
2. Title + Company fuzzy matching
3. Semantic similarity (embedding-based)
4. Skill set Jaccard similarity
5. Location + Date proximity
6. Clustering for near-duplicates
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from app.algorithms.embeddings import embed_text, cosine_similarity
from app.algorithms.skills_v2 import normalize_skill, extract_skills_advanced

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Thresholds
EXACT_URL_THRESHOLD = 1.0
TITLE_COMPANY_THRESHOLD = 0.92
SEMANTIC_THRESHOLD = 0.88
SKILL_JACCARD_THRESHOLD = 0.85
LOCATION_DATE_THRESHOLD = 0.90

# Clustering
CLUSTER_SIMILARITY_THRESHOLD = 0.80
MAX_CLUSTER_SIZE = 10

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class JobSignature:
    """Computed signature for deduplication."""
    job_id: str
    url: str
    uid: str
    title_norm: str
    company_norm: str
    location_norm: str
    posted_days_ago: float
    title_embedding: np.ndarray
    skill_set: Set[str]
    skill_embedding: np.ndarray
    content_hash: str


# ---------------------------------------------------------------------------
# Normalization Functions
# ---------------------------------------------------------------------------


def _normalize_title(title: str) -> str:
    """Normalize job title for comparison."""
    if not title:
        return ''
    
    # Lowercase
    t = title.lower().strip()
    
    # Remove common prefixes/suffixes
    prefixes = ['hiring for', 'opening for', 'job:', 'position:', 'role:', 'vacancy:']
    for p in prefixes:
        if t.startswith(p):
            t = t[len(p):].strip()
    
    # Remove seniority markers for core title comparison
    seniority_markers = [
        r'\b(senior|sr\.|junior|jr\.|lead|principal|staff|entry|mid)\b',
        r'\b(intern|trainee|apprentice)\b',
        r'\b(i{1,3}|iv|v|vi|vii|viii|ix|x)\b',  # roman numerals
    ]
    for pattern in seniority_markers:
        t = re.sub(pattern, '', t)
    
    # Remove location in title
    t = re.sub(r'\s*\([^)]*\)\s*$', '', t)  # trailing parens
    t = re.sub(r'\s*-\s*[A-Za-z\s]+\s*$', '', t)  # trailing - Location
    
    # Normalize whitespace
    t = re.sub(r'\s+', ' ', t).strip()
    
    return t


def _normalize_company(company: str) -> str:
    """Normalize company name."""
    if not company:
        return ''
    
    c = company.lower().strip()
    
    # Remove common suffixes
    suffixes = ['inc', 'inc.', 'llc', 'llc.', 'ltd', 'ltd.', 'pvt', 'pvt.',
                'private', 'limited', 'corporation', 'corp', 'corp.',
                'technologies', 'technology', 'tech', 'solutions', 'solution',
                'services', 'service', 'systems', 'system', 'labs', 'lab']
    
    for suf in suffixes:
        pattern = rf'\s+{re.escape(suf)}\.?$'
        c = re.sub(pattern, '', c)
    
    # Remove punctuation
    c = re.sub(r'[^a-z0-9\s]', ' ', c)
    c = re.sub(r'\s+', ' ', c).strip()
    
    return c


def _normalize_location(location: str) -> str:
    """Normalize location."""
    if not location:
        return ''
    
    loc = location.lower().strip()
    
    # Remote variants
    if any(kw in loc for kw in ['remote', 'work from home', 'wfh', 'anywhere', 'distributed']):
        return 'remote'
    
    # Indian city aliases
    aliases = {
        'bangalore': 'bengaluru',
        'bombay': 'mumbai',
        'gurgaon': 'gurugram',
        'new delhi': 'delhi',
        'ncr': 'delhi ncr',
        'noida': 'delhi ncr',
        'hyd': 'hyderabad',
        'cyberabad': 'hyderabad',
        'chennai': 'chennai',
        'madras': 'chennai',
        'pune': 'pune',
        'poona': 'pune',
        'kolkata': 'kolkata',
        'calcutta': 'kolkata',
    }
    
    for alias, canonical in aliases.items():
        if alias in loc:
            return canonical
    
    # Extract first city-like token
    tokens = re.split(r'[,;/\-|]+', loc)
    return tokens[0].strip() if tokens else loc


def _parse_posted_days(posted_str: str) -> float:
    """Parse posted date to days ago."""
    if not posted_str:
        return -1.0
    
    posted_str = posted_str.strip().lower()
    now = datetime.now(timezone.utc)
    
    try:
        if 't' in posted_str:
            posted = datetime.fromisoformat(posted_str.replace('Z', '+00:00'))
            return (now - posted).total_seconds() / 86400
    except Exception:
        pass
    
    if 'today' in posted_str or 'just now' in posted_str:
        return 0.0
    if 'yesterday' in posted_str:
        return 1.0
    
    m = re.search(r'(\d+)\s*day', posted_str)
    if m:
        return float(m.group(1))
    
    m = re.search(r'(\d+)\s*hour', posted_str)
    if m:
        return float(m.group(1)) / 24
    
    m = re.search(r'(\d+)\s*week', posted_str)
    if m:
        return float(m.group(1)) * 7
    
    m = re.search(r'(\d+)\s*month', posted_str)
    if m:
        return float(m.group(1)) * 30
    
    return -1.0


def _compute_content_hash(job: dict) -> str:
    """Compute content hash for exact duplicate detection."""
    parts = [
        str(job.get('title', '')),
        str(job.get('company', '')),
        str(job.get('location', '')),
        str(job.get('description', ''))[:2000],
    ]
    content = '|'.join(parts)
    return hashlib.sha256(content.encode()).hexdigest()[:32]


def build_job_signature(job: dict) -> JobSignature:
    """Build deduplication signature for a job."""
    job_id = job.get('uid') or job.get('id') or job.get('url') or 'unknown'
    url = job.get('url', '')
    uid = job.get('uid', '')
    
    title_norm = _normalize_title(job.get('title', ''))
    company_norm = _normalize_company(job.get('company', ''))
    location_norm = _normalize_location(job.get('location', ''))
    posted_days = _parse_posted_days(job.get('posted_date', ''))
    
    # Embeddings
    title_emb = embed_text(title_norm) if title_norm else np.zeros(384, dtype=np.float32)
    
    # Skills
    extracted = extract_skills_advanced(job)
    skill_set = {s.normalized for s in extracted}
    skill_text = ' '.join(skill_set)
    skill_emb = embed_text(skill_text) if skill_text else np.zeros(384, dtype=np.float32)
    
    content_hash = _compute_content_hash(job)
    
    return JobSignature(
        job_id=job_id,
        url=url,
        uid=uid,
        title_norm=title_norm,
        company_norm=company_norm,
        location_norm=location_norm,
        posted_days_ago=posted_days,
        title_embedding=title_emb,
        skill_set=skill_set,
        skill_embedding=skill_emb,
        content_hash=content_hash,
    )


# ---------------------------------------------------------------------------
# Similarity Functions
# ---------------------------------------------------------------------------


def _title_company_similarity(sig1: JobSignature, sig2: JobSignature) -> float:
    """Title + company similarity."""
    if not sig1.title_norm or not sig2.title_norm:
        return 0.0
    if not sig1.company_norm or not sig2.company_norm:
        return 0.0
    
    # Exact match after normalization
    if sig1.title_norm == sig2.title_norm and sig1.company_norm == sig2.company_norm:
        return 1.0
    
    # Fuzzy: embedding similarity
    title_sim = cosine_similarity(sig1.title_embedding, sig2.title_embedding)
    
    # Company exact match
    comp_match = 1.0 if sig1.company_norm == sig2.company_norm else 0.0
    
    return 0.7 * title_sim + 0.3 * comp_match


def _skill_jaccard(sig1: JobSignature, sig2: JobSignature) -> float:
    """Skill set Jaccard similarity."""
    if not sig1.skill_set or not sig2.skill_set:
        return 0.0
    
    intersection = sig1.skill_set & sig2.skill_set
    union = sig1.skill_set | sig2.skill_set
    
    return len(intersection) / len(union)


def _semantic_similarity(sig1: JobSignature, sig2: JobSignature) -> float:
    """Full semantic similarity (title + skills)."""
    title_sim = cosine_similarity(sig1.title_embedding, sig2.title_embedding)
    skill_sim = cosine_similarity(sig1.skill_embedding, sig2.skill_embedding)
    return 0.5 * title_sim + 0.5 * skill_sim


def _location_date_similarity(sig1: JobSignature, sig2: JobSignature) -> float:
    """Location + posting date proximity."""
    # Location
    loc_match = 1.0 if sig1.location_norm == sig2.location_norm else 0.0
    
    # Date proximity (within 7 days = high similarity)
    if sig1.posted_days_ago >= 0 and sig2.posted_days_ago >= 0:
        day_diff = abs(sig1.posted_days_ago - sig2.posted_days_ago)
        date_sim = max(0.0, 1.0 - day_diff / 7.0)
    else:
        date_sim = 0.5
    
    return 0.6 * loc_match + 0.4 * date_sim


def are_jobs_duplicate(sig1: JobSignature, sig2: JobSignature,
                       thresholds: Optional[Dict[str, float]] = None) -> Tuple[bool, str, float]:
    """Determine if two jobs are duplicates with reason.
    
    Returns: (is_duplicate, reason, confidence)
    """
    th = thresholds or {}
    
    # 1. Exact URL/UID
    if sig1.url and sig2.url and sig1.url == sig2.url:
        return True, 'exact_url', 1.0
    if sig1.uid and sig2.uid and sig1.uid == sig2.uid:
        return True, 'exact_uid', 1.0
    
    # 2. Exact content hash
    if sig1.content_hash == sig2.content_hash:
        return True, 'exact_content', 1.0
    
    # 3. Title + Company
    tc_sim = _title_company_similarity(sig1, sig2)
    tc_thresh = th.get('title_company', TITLE_COMPANY_THRESHOLD)
    if tc_sim >= tc_thresh:
        return True, 'title_company', tc_sim
    
    # 4. Semantic similarity
    sem_sim = _semantic_similarity(sig1, sig2)
    sem_thresh = th.get('semantic', SEMANTIC_THRESHOLD)
    if sem_sim >= sem_thresh:
        return True, 'semantic', sem_sim
    
    # 5. Skill Jaccard + Location/Date
    skill_sim = _skill_jaccard(sig1, sig2)
    ld_sim = _location_date_similarity(sig1, sig2)
    
    skill_thresh = th.get('skill_jaccard', SKILL_JACCARD_THRESHOLD)
    ld_thresh = th.get('location_date', LOCATION_DATE_THRESHOLD)
    
    if skill_sim >= skill_thresh and ld_sim >= ld_thresh:
        combined = 0.6 * skill_sim + 0.4 * ld_sim
        return True, 'skill_location_date', combined
    
    return False, 'no_match', 0.0


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------


def cluster_near_duplicates(jobs: List[dict],
                            threshold: float = CLUSTER_SIMILARITY_THRESHOLD) -> List[List[dict]]:
    """Cluster near-duplicate jobs."""
    if len(jobs) <= 1:
        return [jobs] if jobs else []
    
    signatures = [build_job_signature(j) for j in jobs]
    
    # Build adjacency
    clusters = []
    assigned = set()
    
    for i, sig1 in enumerate(signatures):
        if i in assigned:
            continue
        
        cluster = [jobs[i]]
        assigned.add(i)
        
        for j, sig2 in enumerate(signatures[i+1:], i+1):
            if j in assigned:
                continue
            
            is_dup, reason, conf = are_jobs_duplicate(sig1, sig2)
            if is_dup and conf >= threshold:
                cluster.append(jobs[j])
                assigned.add(j)
        
        if len(cluster) > MAX_CLUSTER_SIZE:
            # Split large clusters
            for k in range(0, len(cluster), MAX_CLUSTER_SIZE):
                clusters.append(cluster[k:k+MAX_CLUSTER_SIZE])
        else:
            clusters.append(cluster)
    
    return clusters


# ---------------------------------------------------------------------------
# Main Deduplication Function
# ---------------------------------------------------------------------------


def deduplicate_jobs(jobs: List[dict],
                     thresholds: Optional[Dict[str, float]] = None,
                     keep_best: bool = True) -> Tuple[List[dict], List[dict]]:
    """Deduplicate job list.
    
    Returns: (unique_jobs, duplicates_removed)
    """
    if not jobs:
        return [], []
    
    # Build signatures
    signatures = []
    for job in jobs:
        sig = build_job_signature(job)
        signatures.append((job, sig))
    
    # Sort by recency (newer first) and company tier for keep_best
    if keep_best:
        def sort_key(item):
            job, sig = item
            posted = sig.posted_days_ago
            recency_score = 1.0 / (1.0 + max(0, posted)) if posted >= 0 else 0
            company = job.get('company', '').lower()
            tier1 = {'google', 'microsoft', 'amazon', 'meta', 'apple', 'netflix',
                      'uber', 'airbnb', 'stripe', 'databricks', 'snowflake'}
            tier_score = 1.0 if any(t in company for t in tier1) else 0.0
            return -(recency_score + tier_score)  # negative for descending
        
        signatures.sort(key=sort_key)
    
    unique = []
    duplicates = []
    
    for job, sig in signatures:
        is_dup = False
        dup_reason = ''
        
        for u_job, u_sig in [(u, build_job_signature(u)) for u in unique]:
            dup, reason, conf = are_jobs_duplicate(sig, u_sig, thresholds)
            if dup:
                is_dup = True
                dup_reason = f"{reason}({conf:.2f})"
                break
        
        if is_dup:
            job['duplicate_of'] = dup_reason
            duplicates.append(job)
        else:
            unique.append(job)
    
    logger.info(f"Deduplicated {len(jobs)} jobs -> {len(unique)} unique, {len(duplicates)} duplicates")
    return unique, duplicates


def deduplicate_jobs_fast(jobs: List[dict]) -> Tuple[List[dict], List[dict]]:
    """Fast deduplication using only exact URL/UID and content hash."""
    seen_urls = set()
    seen_uids = set()
    seen_hashes = set()
    
    unique = []
    duplicates = []
    
    for job in jobs:
        url = job.get('url', '')
        uid = job.get('uid', '')
        content_hash = _compute_content_hash(job)
        
        is_dup = False
        if url and url in seen_urls:
            is_dup = True
        elif uid and uid in seen_uids:
            is_dup = True
        elif content_hash in seen_hashes:
            is_dup = True
        
        if is_dup:
            duplicates.append(job)
        else:
            if url:
                seen_urls.add(url)
            if uid:
                seen_uids.add(uid)
            seen_hashes.add(content_hash)
            unique.append(job)
    
    return unique, duplicates
```