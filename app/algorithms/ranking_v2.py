"""Advanced Ranking & Query Understanding - Hireco Algorithms v3.

Features:
1. Query intent classification (search, browse, explore, compare)
2. Entity extraction (skills, roles, locations, companies, seniority)
3. BM25 + Semantic hybrid scoring
4. Learning-to-rank feature extraction
5. Personalization from user history
6. Query expansion with related skills
"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from app.algorithms.embeddings import embed_text, cosine_similarity, EMBEDDING_DIM
from app.algorithms.skills_v2 import (extract_skills_advanced, normalize_skill,
                                       SKILL_ONTOLOGY, SKILL_ALIAS_MAP, get_related_skills,
                                       expand_skills_with_related, ALL_KNOWN_SKILLS)
from app.algorithms.categorizer_v2 import categorize_job, EXTENDED_CATEGORIES

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Query Intent Classification
# ---------------------------------------------------------------------------

INTENT_PATTERNS = {
    'search': [
        r'\b(find|search|look for|looking for|need|want|hiring for|openings?|positions?|jobs?)\b',
        r'\b(apply|application|career)\b',
    ],
    'browse': [
        r'\b(browse|explore|see|show|list|what.*available|what.*open)\b',
        r'\b(recent|latest|new)\b',
    ],
    'compare': [
        r'\b(compare|versus|vs\.|difference|better|which.*better)\b',
        r'\b(alternative|competitor|similar)\b',
    ],
    'explore': [
        r'\b(learn|discover|explore|understand|what is|how to)\b',
        r'\b(skill|technology|framework|tool)\b',
    ],
    'salary': [
        r'\b(salary|compensation|pay|ctc|package|lpa|per year|per month)\b',
    ],
    'remote': [
        r'\b(remote|work from home|wfh|distributed|anywhere)\b',
    ],
}

INTENT_EMBEDDINGS = {}
for intent, patterns in INTENT_PATTERNS.items():
    INTENT_EMBEDDINGS[intent] = embed_text(' '.join(patterns))


def classify_query_intent(query: str) -> Dict[str, float]:
    """Classify query intent with confidence scores."""
    if not query:
        return {'search': 1.0}
    
    query_emb = embed_text(query)
    scores = {}
    
    for intent, proto in INTENT_EMBEDDINGS.items():
        scores[intent] = cosine_similarity(query_emb, proto)
    
    # Boost with keyword patterns
    query_lower = query.lower()
    for intent, patterns in INTENT_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, query_lower):
                scores[intent] = scores.get(intent, 0) + 0.2
    
    # Normalize
    total = sum(scores.values())
    if total > 0:
        scores = {k: v/total for k, v in scores.items()}
    
    return scores


# ---------------------------------------------------------------------------
# Entity Extraction
# ---------------------------------------------------------------------------

# Seniority keywords
SENIORITY_KEYWORDS = {
    'intern': ['intern', 'internship', 'trainee', 'apprentice'],
    'junior': ['junior', 'jr.', 'entry', 'entry level', 'graduate', 'new grad', '0-1', '0-2'],
    'mid': ['mid', 'mid-level', 'mid level', '2-4', '3-5', 'intermediate'],
    'senior': ['senior', 'sr.', 'lead', '5-7', '6-8', '7-10', 'experienced'],
    'staff': ['staff', 'principal', 'distinguished', 'fellow', 'architect', '10+', '15+'],
    'manager': ['manager', 'lead', 'head of', 'director', 'vp', 'vice president', 'cto', 'cpo'],
}

# Location patterns (Indian focus)
INDIAN_CITIES = {
    'bangalore', 'bengaluru', 'mumbai', 'delhi', 'gurgaon', 'gurugram',
    'noida', 'hyderabad', 'pune', 'chennai', 'kolkata', 'ahmedabad',
    'kochi', 'kozhikode', 'thiruvananthapuram', 'coimbatore', 'madurai',
    'vijayawada', 'visakhapatnam', 'bhubaneswar', 'jaipur', 'lucknow',
    'kanpur', 'nagpur', 'indore', 'bhopal', 'patna', 'ranchi', 'guwahati',
    'remote', 'work from home', 'wfh', 'hybrid', 'anywhere', 'pan india',
}

# Company patterns (known tech companies)
KNOWN_COMPANIES = {
    'google', 'microsoft', 'amazon', 'meta', 'apple', 'netflix', 'uber',
    'airbnb', 'stripe', 'databricks', 'snowflake', 'shopify', 'github',
    'gitlab', 'atlassian', 'salesforce', 'adobe', 'nvidia', 'intel', 'amd',
    'tcs', 'infosys', 'wipro', 'hcl', 'tech mahindra', 'zoho', 'freshworks',
    'razorpay', 'paytm', 'phonepe', 'cred', 'groww', 'zerodha', 'meesho',
    'zepto', 'blinkit', 'swiggy', 'zomato', 'ola', 'byju', 'unacademy',
    'physics wallah', 'vedantu', 'upgrad', 'scaler', 'interviewbit',
}


def extract_query_entities(query: str) -> Dict[str, List[str]]:
    """Extract structured entities from query."""
    if not query:
        return {}
    
    query_lower = query.lower()
    entities = {
        'skills': [],
        'roles': [],
        'locations': [],
        'companies': [],
        'seniority': [],
        'categories': [],
        'salary': [],
        'employment_type': [],
    }
    
    # 1. Skills - match against known skills
    for skill in ALL_KNOWN_SKILLS:
        pattern = rf'\b{re.escape(skill)}\b'
        if re.search(pattern, query_lower):
            entities['skills'].append(skill)
    
    # 2. Roles - from category archetypes
    for cat, data in EXTENDED_CATEGORIES.items():
        for archetype in data.get('archetypes', []):
            archetype_readable = archetype.replace('_', ' ')
            if archetype_readable in query_lower:
                entities['roles'].append(archetype_readable)
        for subcat in data.get('subcategories', {}):
            if subcat.replace('_', ' ') in query_lower:
                entities['roles'].append(subcat.replace('_', ' '))
    
    # 3. Locations
    for city in INDIAN_CITIES:
        if city in query_lower:
            entities['locations'].append(city)
    
    # 4. Companies
    for company in KNOWN_COMPANIES:
        if company in query_lower:
            entities['companies'].append(company)
    
    # 5. Seniority
    for level, keywords in SENIORITY_KEYWORDS.items():
        for kw in keywords:
            if re.search(rf'\b{re.escape(kw)}\b', query_lower):
                entities['seniority'].append(level)
                break
    
    # 6. Categories
    for cat in EXTENDED_CATEGORIES:
        cat_readable = cat.replace('_', ' ')
        if cat_readable in query_lower:
            entities['categories'].append(cat)
    
    # 7. Salary
    salary_patterns = [
        r'\b(\d+)\s*(?:lpa|lakh|lakhs? per annum)\b',
        r'\b(\d+)\s*(?:cr|crore)\b',
        r'\b(\d+)\s*(?:k|k\/month|per month)\b',
        r'\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:k|k\/yr|per year)',
    ]
    for pattern in salary_patterns:
        matches = re.findall(pattern, query_lower)
        if matches:
            entities['salary'].extend(matches)
    
    # 8. Employment type
    emp_types = ['full-time', 'fulltime', 'part-time', 'parttime', 'contract',
                 'freelance', 'internship', 'temporary', 'permanent']
    for emp in emp_types:
        if emp in query_lower:
            entities['employment_type'].append(emp)
    
    # Deduplicate
    for key in entities:
        entities[key] = list(dict.fromkeys(entities[key]))
    
    return entities


# ---------------------------------------------------------------------------
# BM25 Scorer
# ---------------------------------------------------------------------------

class BM25Scorer:
    """BM25 ranking for keyword-based retrieval."""
    
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.doc_freqs: Dict[str, int] = defaultdict(int)
        self.doc_lens: List[int] = []
        self.avgdl: float = 0
        self.corpus_size: int = 0
        self._fitted = False
    
    def fit(self, documents: List[str]):
        """Fit BM25 on corpus."""
        self.corpus_size = len(documents)
        self.doc_lens = []
        
        for doc in documents:
            tokens = self._tokenize(doc)
            self.doc_lens.append(len(tokens))
            unique_tokens = set(tokens)
            for token in unique_tokens:
                self.doc_freqs[token] += 1
        
        self.avgdl = sum(self.doc_lens) / max(1, self.corpus_size)
        self._fitted = True
    
    def _tokenize(self, text: str) -> List[str]:
        """Simple tokenization."""
    def score(self, query: str, doc_idx: int) -> float:
        """Score a document against query."""
        if not self._fitted:
            return 0.0
        
        query_tokens = self._tokenize(query)
        doc_len = self.doc_lens[doc_idx]
        score = 0.0
        
        for token in query_tokens:
            if token not in self.doc_freqs:
                continue
            df = self.doc_freqs[token]
            idf = math.log((self.corpus_size - df + 0.5) / (df + 0.5) + 1)
            tf = self._get_tf(token, doc_idx)
            
            numerator = tf * (self.k1 + 1)
            denominator = tf + self.k1 * (1 - self.b + self.b * doc_len / self.avgdl)
            score += idf * numerator / denominator
        
        return score
    
    def _get_tf(self, token: str, doc_idx: int) -> int:
        """Get term frequency (placeholder - would need stored docs)."""
        # In production, store tokenized docs
        return 1


def build_bm25_corpus(jobs: List[dict]) -> BM25Scorer:
    """Build BM25 scorer from job corpus."""
    scorer = BM25Scorer()
    documents = []
    for job in jobs:
        text = ' '.join([
            str(job.get('title', '')),
            str(job.get('company', '')),
            str(job.get('skills', '')),
            str(job.get('description', ''))[:1000],
        ])
        documents.append(text)
    scorer.fit(documents)
    return scorer


# ---------------------------------------------------------------------------
# Hybrid Ranking
# ---------------------------------------------------------------------------

@dataclass
class RankingFeatures:
    """Features for learning-to-rank."""
    bm25_score: float = 0.0
    semantic_similarity: float = 0.0
    title_similarity: float = 0.0
    skill_overlap: float = 0.0
    skill_overlap_idf: float = 0.0
    seniority_match: float = 0.0
    location_match: float = 0.0
    company_tier: float = 0.0
    recency_score: float = 0.0
    category_match: float = 0.0
    user_affinity: float = 0.0
    diversity_penalty: float = 0.0


def extract_ranking_features(
    query: str,
    job: dict,
    user_profile: Optional[dict] = None,
    bm25_scorer: Optional[BM25Scorer] = None,
    doc_idx: int = 0
) -> RankingFeatures:
    """Extract all ranking features for a job-query pair."""
    features = RankingFeatures()
    
    # Query embeddings
    query_emb = embed_text(query)
    
    # Job text
    job_text = ' '.join([
        str(job.get('title', '')),
        str(job.get('company', '')),
        str(job.get('skills', '')),
        str(job.get('description', ''))[:500],
    ])
    job_emb = embed_text(job_text)
    
    # 1. BM25
    if bm25_scorer:
        features.bm25_score = bm25_scorer.score(query, doc_idx)
    
    # 2. Semantic similarity
    features.semantic_similarity = cosine_similarity(query_emb, job_emb)
    
    # 3. Title similarity
    title = job.get('title', '')
    if title:
        title_emb = embed_text(title)
        features.title_similarity = cosine_similarity(query_emb, title_emb)
    
    # 4. Skill overlap
    query_entities = extract_query_entities(query)
    query_skills = set(query_entities.get('skills', []))
    job_skills_raw = job.get('skills', '')
    if isinstance(job_skills_raw, str):
        job_skills = {normalize_skill(s.strip()) for s in re.split(r'[,;|/\n]+', job_skills_raw) if s.strip()}
    elif isinstance(job_skills_raw, (list, set)):
        job_skills = {normalize_skill(str(s).strip()) for s in job_skills_raw if str(s).strip()}
    else:
        job_skills = set()
    
    if query_skills and job_skills:
        overlap = query_skills & job_skills
        features.skill_overlap = len(overlap) / max(1, len(query_skills | job_skills))
        
        # IDF-weighted overlap
        idf_sum = sum(SKILL_ONTOLOGY.get(s, {}).get('idf', 1.0) for s in overlap)
        idf_total = sum(SKILL_ONTOLOGY.get(s, {}).get('idf', 1.0) for s in (query_skills | job_skills))
        features.skill_overlap_idf = idf_sum / max(1, idf_total)
    
    # 5. Seniority match
    query_seniority = query_entities.get('seniority', [None])[0]
    job_seniority = _extract_seniority_from_title(job.get('title', ''))
    if query_seniority and job_seniority:
        seniority_order = ['intern', 'junior', 'mid', 'senior', 'staff', 'manager']
        try:
            q_idx = seniority_order.index(query_seniority)
            j_idx = seniority_order.index(job_seniority)
            diff = abs(q_idx - j_idx)
            features.seniority_match = max(0, 1 - diff * 0.2)
        except ValueError:
            features.seniority_match = 0.5
    elif not query_seniority:
        features.seniority_match = 0.5
    
    # 6. Location match
    query_locations = query_entities.get('locations', [])
    job_location = job.get('location', '').lower()
    if query_locations:
        features.location_match = 1.0 if any(loc.lower() in job_location for loc in query_locations) else 0.0
        if 'remote' in job_location or 'wfh' in job_location:
            features.location_match = 1.0
    else:
        features.location_match = 0.5
    
    # 7. Company tier
    features.company_tier = _estimate_company_tier(job.get('company', ''))
    
    # 8. Recency
    features.recency_score = _compute_recency(job.get('posted_date', ''))
    
    # 9. Category match
    query_cats = query_entities.get('categories', [])
    job_cat = job.get('category', '')
    if query_cats and job_cat:
        features.category_match = 1.0 if job_cat in query_cats else 0.0
    else:
        features.category_match = 0.5
    
    # 10. User affinity
    if user_profile:
        features.user_affinity = _compute_user_affinity(job, user_profile)
    
    return features


def compute_hybrid_score(features: RankingFeatures, weights: Optional[Dict[str, float]] = None) -> float:
    """Compute hybrid ranking score from features."""
    default_weights = {
        'bm25_score': 0.15,
        'semantic_similarity': 0.25,
        'title_similarity': 0.10,
        'skill_overlap_idf': 0.20,
        'seniority_match': 0.10,
        'location_match': 0.08,
        'company_tier': 0.05,
        'recency_score': 0.04,
        'category_match': 0.03,
        'user_affinity': 0.05,
        'diversity_penalty': -0.05,
    }
    
    w = weights or default_weights
    
    score = (
        w['bm25_score'] * min(features.bm25_score / 10.0, 1.0) +
        w['semantic_similarity'] * features.semantic_similarity +
        w['title_similarity'] * features.title_similarity +
        w['skill_overlap_idf'] * features.skill_overlap_idf +
        w['seniority_match'] * features.seniority_match +
        w['location_match'] * features.location_match +
        w['company_tier'] * features.company_tier +
        w['recency_score'] * features.recency_score +
        w['category_match'] * features.category_match +
        w['user_affinity'] * features.user_affinity +
        w['diversity_penalty'] * features.diversity_penalty
    )
    
    return max(0.0, min(1.0, score))


def rank_jobs_v2(
    jobs: List[dict],
    query: str,
    user_profile: Optional[dict] = None,
    diversify: bool = True,
    top_k: int = 50
) -> List[dict]:
    """Main ranking function with hybrid scoring."""
    if not jobs:
        return []
    
    # Build BM25 corpus
    bm25_scorer = build_bm25_corpus(jobs)
    
    # Extract features and score
    scored_jobs = []
    for idx, job in enumerate(jobs):
        features = extract_ranking_features(query, job, user_profile, bm25_scorer, idx)
        score = compute_hybrid_score(features)
        
        job['relevance_score'] = score
        job['ranking_features'] = {
            'bm25': round(features.bm25_score, 3),
            'semantic': round(features.semantic_similarity, 3),
            'title_sim': round(features.title_similarity, 3),
            'skill_overlap': round(features.skill_overlap_idf, 3),
            'seniority': round(features.seniority_match, 3),
            'location': round(features.location_match, 3),
            'company': round(features.company_tier, 3),
            'recency': round(features.recency_score, 3),
            'category': round(features.category_match, 3),
            'affinity': round(features.user_affinity, 3),
        }
        scored_jobs.append(job)
    
    # Sort by relevance
    scored_jobs.sort(key=lambda j: j['relevance_score'], reverse=True)
    
    # Diversity re-ranking
    if diversify and len(scored_jobs) > 1:
        scored_jobs = _mmr_diversify(scored_jobs, top_k)
    
    # Calibrate to 0-100
    for job in scored_jobs[:top_k]:
        job['relevance'] = int(job['relevance_score'] * 100)
    
    return scored_jobs[:top_k]


def _mmr_diversify(jobs: List[dict], top_k: int, lambda_param: float = 0.7) -> List[dict]:
    """Maximal Marginal Relevance diversification."""
    if not jobs:
        return []
    
    selected = [jobs[0]]
    candidates = jobs[1:]
    
    while len(selected) < min(top_k, len(jobs)) and candidates:
        best_score = -1
        best_idx = -1
        
        for i, cand in enumerate(candidates):
            relevance = cand['relevance_score']
            
            max_sim = 0.0
            for sel in selected:
                # Skill overlap
                cand_skills = set()
                sel_skills = set()
                
                for job in [cand, sel]:
                    skills_raw = job.get('skills', '')
                    if isinstance(skills_raw, str):
                        skills = {normalize_skill(s.strip()) for s in re.split(r'[,;|/\n]+', skills_raw) if s.strip()}
                    elif isinstance(skills_raw, (list, set)):
                        skills = {normalize_skill(str(s).strip()) for s in skills_raw if str(s).strip()}
                    else:
                        skills = set()
                    
                    if job is cand:
                        cand_skills = skills
                    else:
                        sel_skills = skills
                
                if cand_skills or sel_skills:
                    skill_sim = len(cand_skills & sel_skills) / max(1, len(cand_skills | sel_skills))
                else:
                    skill_sim = 0.0
                
                # Company similarity
                comp_sim = 1.0 if cand.get('company') == sel.get('company') else 0.0
                
                # Category similarity
                cat_sim = 1.0 if cand.get('category') == sel.get('category') else 0.0
                
                combined = 0.6 * skill_sim + 0.2 * comp_sim + 0.2 * cat_sim
                max_sim = max(max_sim, combined)
            
            mmr_score = lambda_param * relevance - (1 - lambda_param) * max_sim
            
            if mmr_score > best_score:
                best_score = mmr_score
                best_idx = i
        
        if best_idx >= 0:
            selected.append(candidates.pop(best_idx))
        else:
            break
    
    return selected


def expand_query(query: str) -> str:
    """Expand query with related skills for better recall."""
    entities = extract_query_entities(query)
    skills = entities.get('skills', [])
    
    if not skills:
        return query
    
    expanded_skills = expand_skills_with_related(set(skills), max_expansion=5)
    new_skills = expanded_skills - set(skills)
    
    if new_skills:
        return f"{query} {' '.join(new_skills)}"
    return query


def _extract_seniority_from_title(title: str) -> Optional[str]:
    """Extract seniority from job title."""
    if not title:
        return None
    title_lower = title.lower()
    for level in ['principal', 'staff', 'lead', 'director', 'vp', 'head', 'senior', 'sr', 'mid', 'junior', 'jr', 'entry', 'associate', 'intern', 'manager']:
        if re.search(rf'\b{level}\b', title_lower):
            return level
    return None


def _estimate_company_tier(company: str) -> float:
    """Estimate company tier (0-1)."""
    if not company:
        return 0.3
    
    company_lower = company.lower()
    
    tier1 = {'google', 'microsoft', 'amazon', 'meta', 'apple', 'netflix',
              'uber', 'airbnb', 'stripe', 'databricks', 'snowflake',
              'shopify', 'github', 'gitlab', 'atlassian', 'salesforce',
              'adobe', 'nvidia', 'intel', 'amd', 'openai', 'anthropic'}
    
    tier2 = {'tcs', 'infosys', 'wipro', 'hcl', 'tech mahindra', 'zoho',
              'freshworks', 'razorpay', 'paytm', 'phonepe', 'cred', 'groww',
              'zerodha', 'meesho', 'zepto', 'blinkit', 'swiggy', 'zomato',
              'ola', 'byju', 'unacademy', 'notion', 'figma', 'discord',
              'linear', 'vercel', 'supabase', 'planetscale', 'neon'}
    
    for c in tier1:
        if c in company_lower:
            return 0.95
    for c in tier2:
        if c in company_lower:
            return 0.8
    
    return 0.5


def _compute_recency(posted_date: str) -> float:
    """Compute recency score (0-1)."""
    if not posted_date:
        return 0.0
    
    posted_str = posted_date.strip().lower()
    
    if 'today' in posted_str or 'just now' in posted_str:
        return 1.0
    if 'yesterday' in posted_str:
        return 0.9
    
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    
    try:
        if 't' in posted_str:
            posted = datetime.datetime.fromisoformat(posted_str.replace('Z', '+00:00'))
            days = (now - posted).total_seconds() / 86400
            return max(0.0, math.exp(-days / 21.0))  # 21-day half-life
    except Exception:
        pass
    
    # Relative formats
    m = re.search(r'(\d+)\s*day', posted_str)
    if m:
        days = float(m.group(1))
        return max(0.0, math.exp(-days / 21.0))
    
    m = re.search(r'(\d+)\s*hour', posted_str)
    if m:
        hours = float(m.group(1))
        return max(0.0, math.exp(-hours / (21*24)))
    
    m = re.search(r'(\d+)\s*week', posted_str)
    if m:
        weeks = float(m.group(1))
        return max(0.0, math.exp(-weeks * 7 / 21.0))
    
    m = re.search(r'(\d+)\s*month', posted_str)
    if m:
        months = float(m.group(1))
        return max(0.0, math.exp(-months * 30 / 21.0))
    
    return 0.0


def _compute_user_affinity(job: dict, user_profile: dict) -> float:
    """Compute user affinity from profile."""
    score = 0.0
    
    # Skill match
    user_skills = set(user_profile.get('skills', []))
    job_skills_raw = job.get('skills', '')
    if isinstance(job_skills_raw, str):
        job_skills = {normalize_skill(s.strip()) for s in re.split(r'[,;|/\n]+', job_skills_raw) if s.strip()}
    elif isinstance(job_skills_raw, (list, set)):
        job_skills = {normalize_skill(str(s).strip()) for s in job_skills_raw if str(s).strip()}
    else:
        job_skills = set()
    
    if user_skills and job_skills:
        overlap = user_skills & job_skills
        score += 0.4 * (len(overlap) / max(1, len(user_skills)))
    
    # Location preference
    user_locs = set(l.lower() for l in user_profile.get('preferred_locations', []))
    job_loc = job.get('location', '').lower()
    if user_locs and any(loc in job_loc for loc in user_locs):
        score += 0.3
    if 'remote' in job_loc or 'wfh' in job_loc:
        score += 0.2
    
    # Company preference
    user_comps = set(c.lower() for c in user_profile.get('preferred_companies', []))
    job_comp = job.get('company', '').lower()
    if user_comps and any(c in job_comp for c in user_comps):
        score += 0.3
    
    return min(1.0, score)

# --------------------------------------------------------------------------- #
# Public ranking API expected by tests                                        #
# --------------------------------------------------------------------------- #

def normalize_salary(salary_str: str) -> int:
    """Normalize a salary string to an annual integer value.

    Supports:
      * Indian LPA format: "12 LPA" -> 1200000, "5.5 LPA" -> 550000
      * USD format: "$120,000" -> 120000
      * Plain integer: "85000" -> 85000
    """
    if not salary_str:
        return 0

    s = salary_str.strip().replace(",", "")

    # LPA (Lakhs Per Annum) — Indian format
    m = re.search(r'([\d.]+)\s*LPA', s, re.IGNORECASE)
    if m:
        lakhs = float(m.group(1))
        return int(lakhs * 100_000)

    # USD with $ prefix
    m = re.search(r'\$?\s*([\d.]+)', s)
    if m:
        return int(float(m.group(1)))

    return 0


def compute_relevance_score(job: dict, query: str) -> float:
    """Compute a relevance score between a job and a search query.

    Returns a float in [0.0, 1.0].  Higher means more relevant.
    """
    if not query:
        return 0.0

    q = query.lower().strip()
    q_tokens = set(q.split())

    title = str(job.get("title", "")).lower()
    description = str(job.get("description", "")).lower()
    skills_raw = job.get("skills", [])
    if isinstance(skills_raw, str):
        skills = [s.strip().lower() for s in re.split(r'[,;|/\\n]+', skills_raw) if s.strip()]
    elif isinstance(skills_raw, (list, tuple, set)):
        skills = [str(s).strip().lower() for s in skills_raw]
    else:
        skills = []

    # Token overlap in title + description + skills
    text = f"{title} {description} {' '.join(skills)}"
    text_tokens = set(text.split())

    if not q_tokens:
        return 0.0

    overlap = len(q_tokens & text_tokens)
    base_score = overlap / len(q_tokens)

    # Boost if query appears in title
    title_boost = 0.3 if q in title else 0.0

    # Boost for skill matches
    skill_matches = sum(1 for tok in q_tokens if any(tok in s for s in skills))
    skill_boost = 0.2 * min(skill_matches, 2) / 2

    score = min(1.0, base_score + title_boost + skill_boost)
    return round(score, 4)


def compute_composite_score(job: dict, query: str) -> dict:
    """Compute a composite score dict for a job.

    Returns:
        {"relevance": float, "composite": float}
    """
    relevance = compute_relevance_score(job, query)

    # Simple composite: relevance weighted with recency and salary presence
    recency_raw = job.get("posted_days_ago", 30)
    try:
        recency = max(0.0, math.exp(-float(recency_raw) / 14.0))
    except (TypeError, ValueError):
        recency = 0.5

    salary_present = 1.0 if job.get("salary_raw") or job.get("salary") else 0.5

    composite = min(1.0, 0.6 * relevance + 0.2 * recency + 0.2 * salary_present)

    return {
        "relevance": round(relevance, 4),
        "composite": round(composite, 4),
    }
