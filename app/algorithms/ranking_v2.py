"""Advanced Relevance Ranking Engine v2 - Hireco.

Enhanced ranking with:
- Semantic embedding similarity (when available)
- Personalization based on user history
- Field-aware BM25-style scoring
- Learning-to-rank ready feature extraction
- Diversity-aware re-ranking (MMR)
- Query intent classification
"""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Tuple, Set

from app.ranking import (_tokenize_query, _levenshtein_distance, _light_stem,
                          _SENIORITY_RANKS, _SYNONYMS, _STOPWORDS, _WORD_RE)

try:
    from app.algorithms.embeddings import (semantic_similarity, embed_job,
                                            embed_query, cosine_similarity,
                                            get_global_index)
    _EMBEDDINGS_AVAILABLE = True
except Exception:
    _EMBEDDINGS_AVAILABLE = False

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Field weights for BM25-style scoring
FIELD_WEIGHTS = {
    'title': 6.0,
    'skills': 4.0,
    'company': 1.5,
    'description': 1.0,
    'location': 0.5,
}

# Phrase bonuses for exact phrase matches
PHRASE_BONUSES = {
    'title': 10.0,
    'skills': 4.0,
    'description': 2.0,
    'company': 1.0,
}

# Semantic similarity weight (when embeddings available)
SEMANTIC_WEIGHT = 0.3

# Recency decay half-life in days
RECENCY_HALF_LIFE_DAYS = 21.0
RECENCY_BOOST_MAX = 3.0

# Coverage scaling
COVERAGE_BASE = 0.5
COVERAGE_SCALE = 0.5

# Personalization weights
PERSONALIZATION_WEIGHT = 0.15

# Diversity (MMR) parameter
MMR_LAMBDA = 0.7

# Query intent types
QUERY_INTENTS = ['role_search', 'skill_search', 'company_search', 'location_search', 'mixed']

# ---------------------------------------------------------------------------
# Query Analysis
# ---------------------------------------------------------------------------

_INTENT_PATTERNS = {
    'role_search': [
        r'^(senior|junior|lead|staff|principal|entry|associate)\s+',
        r'\b(developer|engineer|analyst|manager|designer|architect|scientist)\b',
    ],
    'skill_search': [
        r'\b(python|java|javascript|react|aws|docker|kubernetes|sql|ml|ai)\b',
        r'\bwith\s+\w+',
    ],
    'company_search': [
        r'\b(at|@)\s+\w+',
        r'\b(google|microsoft|amazon|meta|apple|netflix|uber|airbnb|stripe)\b',
    ],
    'location_search': [
        r'\b(in|at|near)\s+[A-Z][a-z]+',
        r'\b(remote|bangalore|mumbai|delhi|hyderabad|pune|chennai)\b',
    ],
}


def classify_query_intent(query: str) -> Dict[str, float]:
    """Classify query intent with confidence scores."""
    query_lower = query.lower()
    scores = {intent: 0.0 for intent in QUERY_INTENTS}
    
    for intent, patterns in _INTENT_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, query_lower):
                scores[intent] += 1.0
    
    # Normalize
    total = sum(scores.values()) or 1.0
    scores = {k: v / total for k, v in scores.items()}
    
    # Default to mixed if no clear intent
    if max(scores.values()) < 0.3:
        scores['mixed'] = 1.0
    
    return scores


def extract_query_entities(query: str) -> Dict[str, List[str]]:
    """Extract structured entities from query."""
    tokens = _tokenize_query(query)
    token_strings = [t for t, _ in tokens]
    
    entities = {
        'skills': [],
        'roles': [],
        'companies': [],
        'locations': [],
        'seniority': [],
    }
    
    # Known skill keywords (simplified)
    skill_keywords = {
        'python', 'java', 'javascript', 'typescript', 'react', 'vue', 'angular',
        'aws', 'azure', 'gcp', 'docker', 'kubernetes', 'sql', 'nosql', 'mongodb',
        'postgresql', 'redis', 'elasticsearch', 'kafka', 'spark', 'hadoop',
        'machine learning', 'deep learning', 'nlp', 'computer vision', 'llm',
        'tensorflow', 'pytorch', 'pandas', 'numpy', 'scikit-learn',
    }
    
    role_keywords = {
        'developer', 'engineer', 'analyst', 'manager', 'designer', 'architect',
        'scientist', 'lead', 'director', 'vp', 'head', 'principal', 'staff',
        'intern', 'junior', 'senior', 'associate',
    }
    
    location_keywords = {
        'bangalore', 'bengaluru', 'mumbai', 'delhi', 'hyderabad', 'pune',
        'chennai', 'kolkata', 'gurgaon', 'noida', 'remote', 'india',
        'united states', 'uk', 'london', 'singapore', 'germany', 'canada',
    }
    
    for token, synonyms in tokens:
        token_lower = token.lower()
        if token_lower in skill_keywords:
            entities['skills'].append(token_lower)
        if token_lower in role_keywords:
            entities['roles'].append(token_lower)
        if token_lower in location_keywords:
            entities['locations'].append(token_lower)
        if token_lower in _SENIORITY_RANKS:
            entities['seniority'].append(token_lower)
    
    return entities

# ---------------------------------------------------------------------------
# Field-aware BM25 Scoring
# ---------------------------------------------------------------------------

class BM25Scorer:
    """BM25-style scorer with field-level statistics."""
    
    def __init__(self, jobs: List[Dict], k1: float = 1.2, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.field_stats = self._compute_field_stats(jobs)
    
    def _compute_field_stats(self, jobs: List[Dict]) -> Dict[str, Dict]:
        """Compute per-field document frequencies and average lengths."""
        stats = {}
        for field in FIELD_WEIGHTS.keys():
            doc_freq = Counter()
            total_length = 0
            doc_count = 0
            
            for job in jobs:
                text = str(job.get(field, '')).lower()
                if not text:
                    continue
                words = _WORD_RE.findall(text)
                unique_words = set(words)
                for word in unique_words:
                    doc_freq[word] += 1
                total_length += len(words)
                doc_count += 1
            
            avg_len = total_length / max(1, doc_count)
            stats[field] = {
                'doc_freq': doc_freq,
                'avg_len': avg_len,
                'doc_count': doc_count,
                'total_docs': len(jobs),
            }
        return stats
    
    def score_field(self, field: str, query_tokens: List[str], job: Dict) -> float:
        """Score a single field for a job."""
        text = str(job.get(field, '')).lower()
        if not text:
            return 0.0
        
        words = _WORD_RE.findall(text)
        doc_len = len(words)
        if doc_len == 0:
            return 0.0
        
        word_counts = Counter(words)
        stats = self.field_stats[field]
        total_docs = stats['total_docs']
        avg_len = stats['avg_len']
        doc_freq = stats['doc_freq']
        
        score = 0.0
        for token in query_tokens:
            tf = word_counts.get(token, 0)
            if tf == 0:
                # Check synonyms
                for syn_token, syn_expansions in _SYNONYMS.items():
                    if token == syn_token:
                        for expansion in syn_expansions:
                            tf += word_counts.get(expansion, 0)
                        break
            
            if tf == 0:
                continue
            
            df = doc_freq.get(token, 0)
            # Check synonyms in doc_freq too
            if df == 0:
                for syn_token, syn_expansions in _SYNONYMS.items():
                    if token == syn_token:
                        for expansion in syn_expansions:
                            df += doc_freq.get(expansion, 0)
                        break
            
            if df == 0:
                continue
            
            idf = math.log((total_docs - df + 0.5) / (df + 0.5) + 1)
            
            # BM25 formula
            numerator = tf * (self.k1 + 1)
            denominator = tf + self.k1 * (1 - self.b + self.b * doc_len / max(1, avg_len))
            score += idf * (numerator / denominator)
        
        return score
    
    def score_job(self, job: Dict, query_tokens: List[str]) -> float:
        """Compute weighted BM25 score across all fields."""
        total = 0.0
        for field, weight in FIELD_WEIGHTS.items():
            field_score = self.score_field(field, query_tokens, job)
            total += weight * field_score
        return total

# ---------------------------------------------------------------------------
# Personalization
# ---------------------------------------------------------------------------


def compute_user_profile(user_history: List[Dict]) -> Dict[str, float]:
    """Build user interest profile from interaction history."""
    if not user_history:
        return {}
    
    profile = Counter()
    
    for interaction in user_history:
        job = interaction.get('job', {})
        action = interaction.get('action', 'view')  # view, save, apply, dismiss
        
        # Weight by action type
        action_weight = {
            'view': 1.0,
            'save': 3.0,
            'apply': 5.0,
            'dismiss': -2.0,
        }.get(action, 1.0)
        
        # Extract features from job
        skills = str(job.get('skills', '')).lower()
        for skill in _WORD_RE.findall(skills):
            profile[f'skill:{skill}'] += action_weight
        
        title = str(job.get('title', '')).lower()
        for word in _WORD_RE.findall(title):
            if word not in _STOPWORDS:
                profile[f'title:{word}'] += action_weight * 0.5
        
        company = str(job.get('company', '')).lower()
        if company:
            profile[f'company:{company}'] += action_weight * 0.3
        
        location = str(job.get('location', '')).lower()
        if location:
            profile[f'location:{location}'] += action_weight * 0.2
    
    # Normalize to probabilities
    total = sum(max(0, v) for v in profile.values()) or 1
    return {k: max(0, v) / total for k, v in profile.items()}


def personalization_score(job: Dict, user_profile: Dict[str, float]) -> float:
    """Compute personalization score for a job given user profile."""
    if not user_profile:
        return 0.5  # neutral
    
    score = 0.0
    matches = 0
    
    skills = str(job.get('skills', '')).lower()
    for skill in _WORD_RE.findall(skills):
        key = f'skill:{skill}'
        if key in user_profile:
            score += user_profile[key]
            matches += 1
    
    title = str(job.get('title', '')).lower()
    for word in _WORD_RE.findall(title):
        if word in _STOPWORDS:
            continue
        key = f'title:{word}'
        if key in user_profile:
            score += user_profile[key]
            matches += 1
    
    company = str(job.get('company', '')).lower()
    if company:
        key = f'company:{company}'
        if key in user_profile:
            score += user_profile[key]
            matches += 1
    
    location = str(job.get('location', '')).lower()
    if location:
        key = f'location:{location}'
        if key in user_profile:
            score += user_profile[key]
            matches += 1
    
    if matches == 0:
        return 0.5
    
    # Normalize to 0-1 range
    return min(1.0, score / matches * 2)

# ---------------------------------------------------------------------------
# Diversity Re-ranking (MMR)
# ---------------------------------------------------------------------------


def mmr_rerank(jobs: List[Dict], query: str, lambda_param: float = MMR_LAMBDA,
               top_k: int = None) -> List[Dict]:
    """Maximal Marginal Relevance re-ranking for diversity."""
    if not jobs or len(jobs) <= 1:
        return jobs
    
    if _EMBEDDINGS_AVAILABLE:
        # Use embeddings for similarity
        job_embeddings = {}
        for job in jobs:
            job_id = job.get('id') or job.get('uid') or str(id(job))
            job_embeddings[job_id] = embed_job(job)
        
        selected = []
        remaining = list(jobs)
        
        # Start with highest scoring job
        remaining.sort(key=lambda j: j.get('relevance_raw', 0), reverse=True)
        selected.append(remaining.pop(0))
        
        while remaining and (top_k is None or len(selected) < top_k):
            best_score = -1
            best_job = None
            best_idx = -1
            
            for idx, job in enumerate(remaining):
                job_id = job.get('id') or job.get('uid') or str(id(job))
                relevance = job.get('relevance_raw', 0) / 100.0  # normalize
                
                # Compute max similarity to already selected
                max_sim = 0.0
                for sel in selected:
                    sel_id = sel.get('id') or sel.get('uid') or str(id(sel))
                    if job_id in job_embeddings and sel_id in job_embeddings:
                        sim = cosine_similarity(job_embeddings[job_id], job_embeddings[sel_id])
                        max_sim = max(max_sim, sim)
                
                # MMR score
                mmr_score = lambda_param * relevance - (1 - lambda_param) * max_sim
                
                if mmr_score > best_score:
                    best_score = mmr_score
                    best_job = job
                    best_idx = idx
            
            if best_job:
                selected.append(best_job)
                remaining.pop(best_idx)
            else:
                break
        
        return selected
    
    # Fallback: simple field-based diversity
    selected = []
    remaining = list(jobs)
    remaining.sort(key=lambda j: j.get('relevance_raw', 0), reverse=True)
    selected.append(remaining.pop(0))
    
    while remaining and (top_k is None or len(selected) < top_k):
        best_score = -1
        best_job = None
        best_idx = -1
        
        for idx, job in enumerate(remaining):
            relevance = job.get('relevance_raw', 0) / 100.0
            
            # Diversity based on company and category
            max_sim = 0.0
            for sel in selected:
                sim = 0.0
                if job.get('company') == sel.get('company'):
                    sim += 0.5
                if job.get('category') == sel.get('category'):
                    sim += 0.3
                if job.get('source') == sel.get('source'):
                    sim += 0.2
                max_sim = max(max_sim, sim)
            
            mmr_score = lambda_param * relevance - (1 - lambda_param) * max_sim
            
            if mmr_score > best_score:
                best_score = mmr_score
                best_job = job
                best_idx = idx
        
        if best_job:
            selected.append(best_job)
            remaining.pop(best_idx)
        else:
            break
    
    return selected

# ---------------------------------------------------------------------------
# Main Ranking Function
# ---------------------------------------------------------------------------


def _parse_posted_date(date_str: str) -> Optional[datetime]:
    """Parse various date formats to UTC datetime."""
    if not date_str:
        return None
    try:
        # ISO format
        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        pass
    try:
        # RFC 2822 / email format
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    return None


def _recency_boost(job: Dict) -> float:
    """Calculate recency boost (0 to RECENCY_BOOST_MAX)."""
    date_str = (job.get('posted_date') or job.get('posted_at') or 
                job.get('date_posted') or job.get('created_at') or '')
    dt = _parse_posted_date(str(date_str))
    if dt is None:
        return 0.0
    
    days_old = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    boost = RECENCY_BOOST_MAX * math.exp(-math.log(2) * days_old / RECENCY_HALF_LIFE_DAYS)
    return boost


def _coverage_scale(query_tokens: List[str], matched_fields: Set[str]) -> float:
    """Scale score by query coverage across fields."""
    if not query_tokens:
        return 1.0
    # Each token matched in any field counts
    matched_token_count = len(matched_fields)
    coverage = matched_token_count / len(query_tokens)
    return COVERAGE_BASE + COVERAGE_SCALE * coverage


def score_job_v2(job: Dict, query: str, bm25_scorer: BM25Scorer = None,
                 user_profile: Dict = None, query_intent: Dict = None) -> float:
    """Enhanced job scoring with multiple signals."""
    # Tokenize query
    tokens_data = _tokenize_query(query)
    query_tokens = [t for t, _ in tokens_data]
    
    if not query_tokens:
        return 0.0
    
    # BM25 score (lexical)
    if bm25_scorer:
        bm25_score = bm25_scorer.score_job(job, query_tokens)
    else:
        # Fallback to original scoring logic
        bm25_score = _legacy_score_job(job, query_tokens)
    
    # Phrase bonuses
    phrase_bonus = 0.0
    query_lower = query.lower()
    for field, bonus in PHRASE_BONUSES.items():
        field_text = str(job.get(field, '')).lower()
        if query_lower in field_text:
            phrase_bonus += bonus
    
    # Semantic similarity
    semantic_score = 0.0
    if _EMBEDDINGS_AVAILABLE:
        semantic_score = semantic_similarity(job, query)
    
    # Recency boost
    recency = _recency_boost(job)
    
    # Coverage
    matched_fields = set()
    for field in FIELD_WEIGHTS.keys():
        field_text = str(job.get(field, '')).lower()
        for token in query_tokens:
            if token in field_text:
                matched_fields.add(token)
    coverage = _coverage_scale(query_tokens, matched_fields)
    
    # Personalization
    personal = 0.0
    if user_profile:
        personal = personalization_score(job, user_profile)
    
    # Intent-aware weighting
    if query_intent:
        # Boost fields relevant to query intent
        pass  # Could add intent-specific field weight adjustments
    
    # Combine scores
    # Normalize BM25 (rough approximation)
    bm25_normalized = min(1.0, bm25_score / 10.0)
    
    combined = (
        (bm25_normalized + phrase_bonus / 20.0) * coverage
        + recency
        + SEMANTIC_WEIGHT * semantic_score
        + PERSONALIZATION_WEIGHT * (personal - 0.5) * 2  # center at 0
    )
    
    return max(0.0, combined)


def _legacy_score_job(job: Dict, query_tokens: List[str]) -> float:
    """Fallback to original ranking logic."""
    # Simplified version of original score_job
    score = 0.0
    for field, weight in FIELD_WEIGHTS.items():
        field_text = str(job.get(field, '')).lower()
        matches = sum(1 for token in query_tokens if token in field_text)
        score += weight * matches
    return score


def rank_jobs_v2(jobs: List[Dict], query: str,
                 user_profile: Dict = None,
                 apply_mmr: bool = True,
                 top_k: int = None) -> List[Dict]:
    """Enhanced ranking with all signals."""
    if not jobs:
        return []
    
    # Build BM25 scorer
    bm25_scorer = BM25Scorer(jobs)
    
    # Classify query intent
    query_intent = classify_query_intent(query)
    
    # Score all jobs
    scored_jobs = []
    for job in jobs:
        score = score_job_v2(job, query, bm25_scorer, user_profile, query_intent)
        job_copy = job.copy()
        job_copy['relevance_raw'] = score
        job_copy['relevance'] = min(100, int(score * 20))  # scale to 0-100
        scored_jobs.append(job_copy)
    
    # Sort by relevance
    scored_jobs.sort(key=lambda j: j['relevance_raw'], reverse=True)
    
    # Apply MMR for diversity
    if apply_mmr:
        scored_jobs = mmr_rerank(scored_jobs, query, top_k=top_k)
    elif top_k:
        scored_jobs = scored_jobs[:top_k]
    
    # Re-normalize relevance to 0-100
    if scored_jobs:
        max_raw = scored_jobs[0]['relevance_raw']
        min_raw = scored_jobs[-1]['relevance_raw']
        if max_raw > min_raw:
            for job in scored_jobs:
                normalized = (job['relevance_raw'] - min_raw) / (max_raw - min_raw)
                job['relevance'] = int(normalized * 100)
        else:
            for job in scored_jobs:
                job['relevance'] = 100
    
    return scored_jobs


# ---------------------------------------------------------------------------
# Learning-to-Rank Feature Extraction
# ---------------------------------------------------------------------------


def extract_ltr_features(job: Dict, query: str, user_profile: Dict = None) -> Dict[str, float]:
    """Extract features for learning-to-rank models."""
    tokens_data = _tokenize_query(query)
    query_tokens = [t for t, _ in tokens_data]
    
    features = {}
    
    # Lexical match features per field
    for field in FIELD_WEIGHTS.keys():
        field_text = str(job.get(field, '')).lower()
        words = _WORD_RE.findall(field_text)
        
        # Exact match count
        exact_matches = sum(1 for token in query_tokens if token in field_text)
        features[f'{field}_exact_match'] = exact_matches
        
        # Match ratio
        features[f'{field}_match_ratio'] = exact_matches / max(1, len(query_tokens))
        
        # TF-IDF style (simplified)
        if words:
            word_counts = Counter(words)
            tf_sum = sum(word_counts.get(t, 0) for t in query_tokens)
            features[f'{field}_tf'] = tf_sum / len(words)
        else:
            features[f'{field}_tf'] = 0.0
    
    # Phrase match
    query_lower = query.lower()
    for field in FIELD_WEIGHTS.keys():
        field_text = str(job.get(field, '')).lower()
        features[f'{field}_phrase_match'] = 1.0 if query_lower in field_text else 0.0
    
    # Semantic similarity
    if _EMBEDDINGS_AVAILABLE:
        features['semantic_similarity'] = semantic_similarity(job, query)
    else:
        features['semantic_similarity'] = 0.0
    
    # Recency
    features['recency_days'] = 0.0
    date_str = (job.get('posted_date') or job.get('posted_at') or '')
    dt = _parse_posted_date(str(date_str))
    if dt:
        days = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
        features['recency_days'] = max(0.0, days)
        features['recency_score'] = math.exp(-math.log(2) * days / RECENCY_HALF_LIFE_DAYS)
    else:
        features['recency_score'] = 0.0
    
    # Source quality
    source = job.get('source', '').lower()
    source_quality_map = {
        'companies': 0.95, 'linkedin': 0.90, 'indeed': 0.85,
        'remoteok': 0.80, 'remotive': 0.78, 'weworkremotely': 0.77,
    }
    features['source_quality'] = source_quality_map.get(source, 0.70)
    
    # Salary signal
    salary_raw = job.get('salary') or job.get('salary_max') or job.get('salary_min')
    features['has_salary'] = 1.0 if salary_raw else 0.0
    
    # Skills richness
    skills_text = str(job.get('skills', '')).lower()
    skills_count = len([s for s in skills_text.split(',') if s.strip()])
    features['skills_count'] = min(1.0, skills_count / 20.0)
    
    # Personalization
    if user_profile:
        features['personalization_score'] = personalization_score(job, user_profile)
    else:
        features['personalization_score'] = 0.5
    
    # Query intent alignment
    query_intent = classify_query_intent(query)
    for intent, score in query_intent.items():
        features[f'query_intent_{intent}'] = score
    
    return features


def prepare_training_data(jobs: List[Dict], query: str,
                          user_feedback: List[Dict]) -> List[Dict]:
    """Prepare training data for LTR from user feedback.
    
    user_feedback: list of {job_id, action, relevance_label}
    where action in ['click', 'save', 'apply', 'dismiss']
    and relevance_label in [0, 1, 2, 3] (irrelevant to perfect)
    """
    feedback_by_job = {f['job_id']: f for f in user_feedback}
    
    training_examples = []
    for job in jobs:
        job_id = job.get('id') or job.get('uid')
        if job_id not in feedback_by_job:
            continue
        
        feedback = feedback_by_job[job_id]
        features = extract_ltr_features(job, query)
        features['label'] = feedback.get('relevance_label', 0)
        features['job_id'] = job_id
        features['query'] = query
        training_examples.append(features)
    
    return training_examples
