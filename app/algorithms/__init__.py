"""Hireco Algorithms v3 - Unified Export.

This package provides the complete matching and ranking pipeline:

Core Modules:
- embeddings: Deterministic embeddings with caching
- skills_v2: Advanced skill extraction, normalization, proficiency inference
- categorizer_v2: Multi-level job categorization (category, subcategory, archetype)
- ranking_v2: Hybrid BM25 + semantic ranking with query understanding
- dedup: Multi-signal job deduplication
- matching_pipeline: End-to-end pipeline integrating all components

Usage:
    from app.algorithms import match_and_rank_jobs, UserProfile
    
    jobs = [...]  # list of job dicts
    results = match_and_rank_jobs(jobs, "senior python developer bangalore")
    
    # With user personalization
    user = UserProfile(user_id="123", skills={"python": 0.9, "aws": 0.7})
    results = match_and_rank_jobs(jobs, "python jobs", user=user)
"""

from app.algorithms.embeddings import (
    embed_text,
    embed_batch,
    cosine_similarity,
    embed_job,
    EMBEDDING_DIM,
    save_cache,
    load_cache,
)

from app.algorithms.skills_v2 import (
    extract_skills_advanced,
    infer_skill_proficiency,
    normalize_skill,
    get_related_skills,
    expand_skills_with_related,
    SKILL_ONTOLOGY,
    SKILL_ALIAS_MAP,
    SKILL_CATEGORIES,
    ALL_KNOWN_SKILLS,
    ExtractedSkill,
)

from app.algorithms.categorizer_v2 import (
    categorize_job,
    categorize_jobs_v2,
    filter_by_category,
    get_category_stats,
    EXTENDED_CATEGORIES,
    CategoryResult,
)

from app.algorithms.ranking_v2 import (
    rank_jobs_v2,
    classify_query_intent,
    extract_query_entities,
    expand_query,
    compute_hybrid_score,
    extract_ranking_features,
    BM25Scorer,
    build_bm25_corpus,
    RankingFeatures,
)

from app.algorithms.dedup import (
    deduplicate_jobs,
    deduplicate_jobs_fast,
    are_jobs_duplicate,
    build_job_signature,
    cluster_near_duplicates,
    JobSignature,
)

try:
    from app.algorithms.matching_pipeline import (
        match_and_rank_jobs,
        get_matching_pipeline,
        MatchingPipeline,
        UserProfile,
        JobFeatures,
        QueryFeatures,
        explain_match,
        MATCH_WEIGHTS,
    )
    _HAS_PIPELINE = True
except ImportError:  # matching_pipeline module is optional
    _HAS_PIPELINE = False

__all__ = [
    # embeddings
    'embed_text',
    'embed_batch',
    'cosine_similarity',
    'embed_job',
    'EMBEDDING_DIM',
    'save_cache',
    'load_cache',
    
    # skills
    'extract_skills_advanced',
    'infer_skill_proficiency',
    'normalize_skill',
    'get_related_skills',
    'expand_skills_with_related',
    'SKILL_ONTOLOGY',
    'SKILL_ALIAS_MAP',
    'SKILL_CATEGORIES',
    'ALL_KNOWN_SKILLS',
    'ExtractedSkill',
    
    # categorizer
    'categorize_job',
    'categorize_jobs_v2',
    'filter_by_category',
    'get_category_stats',
    'EXTENDED_CATEGORIES',
    'CategoryResult',
    
    # ranking
    'rank_jobs_v2',
    'classify_query_intent',
    'extract_query_entities',
    'expand_query',
    'compute_hybrid_score',
    'extract_ranking_features',
    'BM25Scorer',
    'build_bm25_corpus',
    'RankingFeatures',
    
    # dedup
    'deduplicate_jobs',
    'deduplicate_jobs_fast',
    'are_jobs_duplicate',
    'build_job_signature',
    'cluster_near_duplicates',
    'JobSignature',
    
    # pipeline (only when the optional module exists)
    *[n for n in (
        'match_and_rank_jobs', 'get_matching_pipeline', 'MatchingPipeline',
        'UserProfile', 'JobFeatures', 'QueryFeatures', 'explain_match',
        'MATCH_WEIGHTS',
    ) if _HAS_PIPELINE],
]

__version__ = '3.0.0'
