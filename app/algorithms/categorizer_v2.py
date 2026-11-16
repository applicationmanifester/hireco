"""Advanced Job Categorization - Hireco Algorithms v3.

Multi-level categorization with:
1. Primary category (broad domain)
2. Sub-category (specialization)
3. Role archetype (IC vs Manager vs Architect)
4. Industry vertical tags
5. Tech stack fingerprint
6. Confidence scoring
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from app.algorithms.embeddings import embed_text, cosine_similarity
from app.algorithms.skills_v2 import extract_skills_advanced, SKILL_CATEGORIES, normalize_skill

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extended Category Taxonomy
# ---------------------------------------------------------------------------

EXTENDED_CATEGORIES = {
    'software_engineering': {
        'subcategories': {
            'frontend': ['react', 'vue', 'angular', 'svelte', 'typescript', 'javascript',
                          'css', 'html', 'webpack', 'vite', 'tailwind', 'next.js'],
            'backend': ['python', 'java', 'go', 'node.js', 'rust', 'c++', 'c#',
                         'spring', 'django', 'fastapi', 'express', 'grpc', 'graphql'],
            'fullstack': ['react', 'node.js', 'python', 'django', 'next.js', 'typescript',
                           'postgresql', 'mongodb', 'aws', 'docker'],
            'mobile': ['ios', 'android', 'swift', 'kotlin', 'react native', 'flutter',
                        'xamarin', 'ionic', 'swiftui', 'jetpack compose'],
            'devops': ['kubernetes', 'docker', 'aws', 'terraform', 'ci/cd', 'jenkins',
                        'prometheus', 'grafana', 'ansible', 'helm'],
            'data_engineering': ['spark', 'kafka', 'airflow', 'dbt', 'snowflake',
                                  'redshift', 'bigquery', 'hadoop', 'flink', 'pulsar'],
            'ml_engineering': ['tensorflow', 'pytorch', 'mlops', 'kubeflow', 'mlflow',
                                'hugging face', 'transformers', 'onnx', 'triton', 'ray'],
            'embedded': ['c', 'c++', 'rust', 'rtos', 'linux kernel', 'stm32',
                          'freertos', 'zephyr', 'embedded linux', 'yocto'],
            'game_dev': ['unity', 'unreal', 'c++', 'c#', 'godot', 'opengl',
                          'vulkan', 'directx', 'shader', 'gameplay'],
            'blockchain': ['solidity', 'rust', 'go', 'web3', 'ethereum', 'solana',
                            'smart contracts', 'defi', 'nft', 'zk'], 
            'security': ['penetration testing', 'cryptography', 'owasp', 'sast',
                          'dast', 'bug bounty', 'reverse engineering', 'malware'],
            'qa_automation': ['selenium', 'cypress', 'playwright', 'pytest',
                               'testng', 'jmeter', 'k6', 'postman', 'robot framework'],
        },
        'archetypes': ['individual_contributor', 'tech_lead', 'engineering_manager',
                        'staff_engineer', 'principal_engineer', 'architect'],
    },
    'data_science_ai': {
        'subcategories': {
            'machine_learning': ['python', 'scikit-learn', 'xgboost', 'pytorch',
                                  'tensorflow', 'mlflow', 'feature store'],
            'deep_learning': ['pytorch', 'tensorflow', 'jax', 'transformers',
                               'cuda', 'distributed training', 'llm'],
            'nlp': ['transformers', 'hugging face', 'spacy', 'nltk', 'bert',
                     'gpt', 'llama', 'rag', 'fine-tuning'],
            'computer_vision': ['opencv', 'pytorch', 'tensorflow', 'yolo',
                                 'detectron', 'segmentation', 'diffusion'],
            'data_analysis': ['pandas', 'numpy', 'sql', 'tableau', 'power bi',
                               'looker', 'superset', 'jupyter'],
            'mlops': ['kubeflow', 'mlflow', 'airflow', 'docker', 'kubernetes',
                       'terraform', 'prometheus', 'feature store'],
            'generative_ai': ['llm', 'gpt', 'claude', 'gemini', 'llama', 'mistral',
                               'rag', 'fine-tuning', 'rlhf', 'vector database'],
        },
        'archetypes': ['individual_contributor', 'tech_lead', 'ml_engineering_manager',
                        'staff_data_scientist', 'principal_data_scientist', 'ai_architect'],
    },
    'product_design': {
        'subcategories': {
            'product_design': ['figma', 'sketch', 'adobe xd', 'prototyping',
                                'user research', 'usability testing', 'design systems'],
            'ux_research': ['user interviews', 'surveys', 'usability testing',
                             'analytics', 'mixed methods', 'card sorting'],
            'ui_design': ['figma', 'design systems', 'accessibility', 'motion design',
                           'prototyping', 'html/css', 'design tokens'],
            'product_management': ['roadmap', 'prioritization', 'analytics', 'sql',
                                    'a/b testing', 'user stories', 'okrs'],
        },
        'archetypes': ['individual_contributor', 'lead_designer', 'design_manager',
                        'staff_designer', 'principal_designer', 'vp_design'],
    },
    'data_analytics': {
        'subcategories': {
            'business_intelligence': ['tableau', 'power bi', 'looker', 'superset',
                                       'sql', 'dbt', 'data modeling'],
            'data_analysis': ['python', 'pandas', 'sql', 'r', 'jupyter',
                               'statistics', 'visualization'],
            'data_engineering': ['spark', 'kafka', 'airflow', 'dbt', 'snowflake',
                                  'redshift', 'bigquery'],
        },
        'archetypes': ['individual_contributor', 'analytics_lead', 'analytics_manager',
                        'staff_analyst', 'principal_analyst', 'head_of_data'],
    },
    'devops_infrastructure': {
        'subcategories': {
            'cloud_engineering': ['aws', 'azure', 'gcp', 'terraform', 'pulumi',
                                   'kubernetes', 'serverless'],
            'site_reliability': ['kubernetes', 'prometheus', 'grafana', 'linux',
                                  'go', 'python', 'incident response', 'slo'],
            'platform_engineering': ['kubernetes', 'backstage', 'crossplane', 'argocd',
                                      'terraform', 'go', 'developer experience'],
            'release_engineering': ['ci/cd', 'jenkins', 'github actions', 'gitlab ci',
                                     'argo', 'flux', 'helm', 'kustomize'],
        },
        'archetypes': ['individual_contributor', 'tech_lead', 'engineering_manager',
                        'staff_engineer', 'principal_engineer', 'architect'],
    },
    'management': {
        'subcategories': {
            'engineering_management': ['team building', 'hiring', 'career development',
                                        'planning', 'execution', 'stakeholder management'],
            'technical_program_management': ['program management', 'roadmap', 'dependencies',
                                              'risk management', 'agile', 'scrum'],
            'product_management': ['product strategy', 'roadmap', 'metrics', 'user research',
                                    'prioritization', 'stakeholder management'],
            'engineering_leadership': ['org design', 'strategy', 'culture', 'hiring',
                                        'budget', 'executive communication'],
        },
        'archetypes': ['manager', 'director', 'vp', 'cto', 'cpo'],
    },
}

# Category embedding prototypes (pre-computed for fast classification)
_CATEGORY_PROTOTYPES: Dict[str, np.ndarray] = {}
_SUBCATEGORY_PROTOTYPES: Dict[str, Dict[str, np.ndarray]] = {}


def _build_category_prototypes():
    """Build embedding prototypes for each category/subcategory."""
    global _CATEGORY_PROTOTYPES, _SUBCATEGORY_PROTOTYPES
    
    for cat, data in EXTENDED_CATEGORIES.items():
        # Build category prototype from subcategory keywords
        all_keywords = []
        for subcat, keywords in data['subcategories'].items():
            all_keywords.extend(keywords)
            # Subcategory prototype
            sub_text = ' '.join(keywords)
            _SUBCATEGORY_PROTOTYPES.setdefault(cat, {})[subcat] = embed_text(sub_text)
        
        # Category prototype
        cat_text = ' '.join(all_keywords)
        _CATEGORY_PROTOTYPES[cat] = embed_text(cat_text)

# Initialize on import
_build_category_prototypes()


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class CategoryResult:
    """Categorization result with confidence."""
    primary_category: str
    primary_confidence: float
    subcategory: Optional[str] = None
    subcategory_confidence: float = 0.0
    archetype: Optional[str] = None
    archetype_confidence: float = 0.0
    industry_tags: List[str] = field(default_factory=list)
    tech_stack_fingerprint: Dict[str, float] = field(default_factory=dict)
    all_scores: Dict[str, float] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Core Categorization Functions
# ---------------------------------------------------------------------------


def categorize_job(job: dict) -> CategoryResult:
    """Categorize a single job posting."""
    # Extract all text signals
    title = job.get('title', '')
    description = job.get('description', '')
    skills_field = job.get('skills', '')
    company = job.get('company', '')
    
    # Combine text
    all_text = f"{title} {description} {skills_field}"
    
    # Extract skills for tech stack fingerprint
    extracted_skills = extract_skills_advanced(job)
    skill_names = [s.normalized for s in extracted_skills]
    
    # 1. Primary category classification (embedding-based)
    job_embedding = embed_text(all_text[:2000])  # truncate for speed
    
    cat_scores = {}
    for cat, proto in _CATEGORY_PROTOTYPES.items():
        cat_scores[cat] = cosine_similarity(job_embedding, proto)
    
    # Boost with skill category overlap
    skill_categories = Counter()
    for skill in skill_names:
        for cat, data in EXTENDED_CATEGORIES.items():
            for subcat, keywords in data['subcategories'].items():
                if skill in keywords:
                    skill_categories[cat] += 1
    
    for cat, count in skill_categories.items():
        if cat in cat_scores:
            cat_scores[cat] += 0.1 * min(count / 5.0, 1.0)  # boost up to 0.1
    
    # Normalize
    total = sum(cat_scores.values())
    if total > 0:
        cat_scores = {k: v/total for k, v in cat_scores.items()}
    
    primary_cat = max(cat_scores, key=cat_scores.get) if cat_scores else 'software_engineering'
    primary_conf = cat_scores.get(primary_cat, 0.0)
    
    # 2. Subcategory classification
    subcat = None
    subcat_conf = 0.0
    if primary_cat in _SUBCATEGORY_PROTOTYPES:
        sub_scores = {}
        for sub, proto in _SUBCATEGORY_PROTOTYPES[primary_cat].items():
            sub_scores[sub] = cosine_similarity(job_embedding, proto)
        
        # Boost with direct skill matches
        for sub, keywords in EXTENDED_CATEGORIES[primary_cat]['subcategories'].items():
            matches = sum(1 for s in skill_names if s in keywords)
            if matches > 0:
                sub_scores[sub] = sub_scores.get(sub, 0) + 0.15 * min(matches / 3.0, 1.0)
        
        if sub_scores:
            subcat = max(sub_scores, key=sub_scores.get)
            subcat_conf = sub_scores[subcat]
    
    # 3. Archetype detection (seniority + scope)
    archetype, archetype_conf = _detect_archetype(job, primary_cat, skill_names)
    
    # 4. Industry tags from company/description
    industry_tags = _extract_industry_tags(job)
    
    # 5. Tech stack fingerprint
    tech_fingerprint = _build_tech_fingerprint(extracted_skills)
    
    return CategoryResult(
        primary_category=primary_cat,
        primary_confidence=round(primary_conf, 3),
        subcategory=subcat,
        subcategory_confidence=round(subcat_conf, 3),
        archetype=archetype,
        archetype_confidence=round(archetype_conf, 3),
        industry_tags=industry_tags,
        tech_stack_fingerprint=tech_fingerprint,
        all_scores={k: round(v, 3) for k, v in cat_scores.items()},
    )


def _detect_archetype(job: dict, primary_cat: str, skills: List[str]) -> Tuple[str, float]:
    """Detect role archetype from title, seniority, and scope keywords."""
    title = job.get('title', '').lower()
    description = job.get('description', '').lower()
    
    # Seniority keywords
    seniority_scores = {
        'intern': 0.0,
        'junior': 1.0,
        'mid': 2.0,
        'senior': 3.0,
        'lead': 4.0,
        'staff': 5.0,
        'principal': 6.0,
        'distinguished': 7.0,
        'fellow': 7.0,
        'manager': 4.0,
        'director': 5.0,
        'vp': 6.0,
        'head': 5.0,
        'cto': 7.0,
        'cpo': 7.0,
    }
    
    max_seniority = 0.0
    for level, score in seniority_scores.items():
        if re.search(rf'\b{level}\b', title):
            max_seniority = max(max_seniority, score)
    
    # Scope keywords
    scope_keywords = {
        'architect': ['architect', 'architecture', 'system design', 'technical strategy'],
        'lead': ['lead', 'leadership', 'mentor', 'guide', 'drive', 'own end-to-end'],
        'manager': ['manage', 'team', 'hiring', 'performance', 'career', 'budget'],
        'director': ['director', 'organization', 'strategy', 'cross-functional', 'vp'],
    }
    
    scope_scores = {}
    for scope, keywords in scope_keywords.items():
        count = sum(1 for kw in keywords if kw in title or kw in description)
        scope_scores[scope] = count
    
    # Map to archetype
    archetypes = EXTENDED_CATEGORIES.get(primary_cat, {}).get('archetypes', [])
    
    # Simple heuristic
    if max_seniority >= 6 or scope_scores.get('director', 0) > 0:
        return 'principal_engineer' if 'engineer' in primary_cat else 'principal_data_scientist', 0.8
    elif max_seniority >= 5 or scope_scores.get('architect', 0) > 0:
        return 'architect', 0.85
    elif max_seniority >= 4 or scope_scores.get('lead', 0) > 0:
        return 'tech_lead' if 'engineer' in primary_cat else 'ml_engineering_manager', 0.8
    elif max_seniority >= 3 or 'senior' in title:
        return 'senior_engineer' if 'engineer' in primary_cat else 'senior_data_scientist', 0.75
    elif max_seniority >= 2 or scope_scores.get('manager', 0) > 0:
        return 'engineering_manager' if 'engineer' in primary_cat else 'analytics_manager', 0.7
    elif max_seniority >= 1:
        return 'individual_contributor', 0.7
    else:
        return 'individual_contributor', 0.5


def _extract_industry_tags(job: dict) -> List[str]:
    """Extract industry vertical tags from company and description."""
    text = f"{job.get('company', '')} {job.get('description', '')}".lower()
    
    industry_keywords = {
        'fintech': ['fintech', 'financial services', 'banking', 'payments', 'trading',
                     'crypto', 'blockchain', 'defi', 'lending', 'insurance'],
        'healthtech': ['healthtech', 'healthcare', 'medical', 'clinical', 'pharma',
                      'biotech', 'telemedicine', 'ehr', 'hipaa', 'fda'],
        'edtech': ['edtech', 'education', 'learning', 'lms', 'course', 'university',
                    'school', 'student', 'teacher', 'training'],
        'ecommerce': ['ecommerce', 'e-commerce', 'retail', 'marketplace', 'shopify',
                       'amazon', 'shopping', 'merchant', 'cart', 'checkout'],
        'saas': ['saas', 'software as a service', 'b2b', 'subscription', 'enterprise',
                  'multi-tenant', 'api-first', 'platform'],
        'ai_ml': ['artificial intelligence', 'machine learning', 'deep learning',
                   'llm', 'generative ai', 'nlp', 'computer vision', 'mlops'],
        'cybersecurity': ['cybersecurity', 'security', 'infosec', 'threat', 'vulnerability',
                           'penetration', 'compliance', 'soc', 'siem'],
        'gaming': ['gaming', 'game', 'esports', 'unity', 'unreal', 'mobile game',
                    'console', 'pc game', 'game engine'],
        'crypto_web3': ['crypto', 'web3', 'blockchain', 'defi', 'nft', 'dao',
                         'ethereum', 'solana', 'smart contract', 'token'],
        'climate_tech': ['climate', 'sustainability', 'carbon', 'renewable', 'energy',
                          'grid', 'battery', 'solar', 'wind', 'esg'],
        'logistics': ['logistics', 'supply chain', 'shipping', 'freight', 'warehouse',
                       'delivery', 'last mile', 'fleet', 'transportation'],
        'real_estate': ['proptech', 'real estate', 'property', 'rental', 'mortgage',
                         'listing', 'realtor', 'mls', 'home'],
        'travel': ['travel', 'hospitality', 'booking', 'airline', 'hotel', 'airbnb',
                    'expedia', 'trip', 'vacation'],
        'food_delivery': ['food delivery', 'restaurant', 'delivery', 'doordash',
                           'ubereats', 'swiggy', 'zomato', 'meal'],
        'mobility': ['mobility', 'rideshare', 'autonomous', 'electric vehicle', 'ev',
                      'charging', 'fleet', 'uber', 'lyft'],
    }
    
    tags = []
    for industry, keywords in industry_keywords.items():
        if any(kw in text for kw in keywords):
            tags.append(industry)
    
    return tags[:5]  # limit


def _build_tech_fingerprint(skills: List) -> Dict[str, float]:
    """Build normalized tech stack fingerprint from extracted skills."""
    if not skills:
        return {}
    
    # Count by category
    cat_counts = Counter()
    for skill in skills:
        cat_counts[skill.category] += skill.confidence * skill.proficiency_score
    
    # Normalize
    total = sum(cat_counts.values())
    if total == 0:
        return {}
    
    return {cat: round(count / total, 3) for cat, count in cat_counts.items()}


def categorize_jobs_v2(jobs: List[dict]) -> List[dict]:
    """Batch categorize jobs and attach category metadata."""
    for job in jobs:
        result = categorize_job(job)
        job['category'] = result.primary_category
        job['category_confidence'] = result.primary_confidence
        job['subcategory'] = result.subcategory
        job['subcategory_confidence'] = result.subcategory_confidence
        job['archetype'] = result.archetype
        job['archetype_confidence'] = result.archetype_confidence
        job['industry_tags'] = result.industry_tags
        job['tech_stack_fingerprint'] = result.tech_stack_fingerprint
        job['category_scores'] = result.all_scores
    return jobs


def get_category_stats(jobs: List[dict]) -> Dict[str, int]:
    """Get distribution of categories across jobs."""
    stats = Counter()
    for job in jobs:
        cat = job.get('category', 'unknown')
        stats[cat] += 1
    return dict(stats)


def filter_by_category(jobs: List[dict], category: str,
                       subcategory: Optional[str] = None,
                       min_confidence: float = 0.3) -> List[dict]:
    """Filter jobs by category with confidence threshold."""
    filtered = []
    for job in jobs:
        if job.get('category') == category and job.get('category_confidence', 0) >= min_confidence:
            if subcategory is None or job.get('subcategory') == subcategory:
                filtered.append(job)
    return filtered
```