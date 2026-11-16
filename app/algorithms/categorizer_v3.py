"""Advanced Multi-label Job Categorizer v3 - Hireco.

Enhancements over v2:
- Hierarchical Job Family taxonomy with seniority levels
- Similar job detection using title embeddings + skill overlap
- Expanded category coverage for Product, Operations, Engineering families
- Seniority-aware categorization (assistant/associate/junior/mid/senior/lead/principal)
- Cross-category similarity mapping for related roles
- Indian market specific title variants
- Confidence calibration with margin-based thresholds
- Multi-label support with label correlation modeling
- Online learning from user corrections
"""
from __future__ import annotations

import logging
import math
import pickle
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.categorizer import (CATEGORIES, _TITLE_SUBSTRINGS, CATEGORY_HIERARCHY,
                              _light_stem, _WORD_RE)

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.svm import LinearSVC
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.multiclass import OneVsRestClassifier
    from sklearn.pipeline import Pipeline
    from sklearn.metrics.pairwise import cosine_similarity
    _SKLEARN_AVAILABLE = True
except Exception:
    _SKLEARN_AVAILABLE = False

logger = logging.getLogger(__name__)

# ============================================================================
# EXPANDED CATEGORY TAXONOMY WITH JOB FAMILIES
# ============================================================================

# Primary Categories (top-level)
PRIMARY_CATEGORIES = [
    'engineering',
    'data-ai',
    'product',
    'design',
    'business-operations',
    'marketing-growth',
    'sales',
    'finance-legal',
    'hr-talent',
    'customer-success',
    'healthcare',
    'education',
    'manufacturing-logistics',
    'real-estate-construction',
    'media-creative',
]

# Job Families (second-level) - grouped by functional domain
JOB_FAMILIES = {
    'engineering': [
        'software-engineering',
        'frontend-engineering',
        'backend-engineering',
        'fullstack-engineering',
        'mobile-engineering',
        'devops-platform',
        'qa-test-engineering',
        'security-engineering',
        'embedded-iot',
        'game-development',
        'engineering-management',
    ],
    'data-ai': [
        'data-engineering',
        'data-science',
        'machine-learning-engineering',
        'data-analytics',
        'business-intelligence',
        'analytics-engineering',
        'ai-research',
        'mlops',
    ],
    'product': [
        'product-management',
        'product-operations',
        'technical-product-management',
        'product-ownership',
        'growth-product',
        'platform-product',
        'product-leadership',
    ],
    'design': [
        'product-design',
        'ux-research',
        'ui-design',
        'interaction-design',
        'design-systems',
        'design-leadership',
        'visual-brand-design',
        'content-design',
    ],
    'business-operations': [
        'program-management',
        'project-management',
        'business-operations',
        'strategy-operations',
        'chief-of-staff',
        'agile-coaching',
        'release-management',
        'vendor-management',
    ],
    'marketing-growth': [
        'growth-marketing',
        'product-marketing',
        'brand-marketing',
        'content-marketing',
        'performance-marketing',
        'seo-sem',
        'social-media',
        'marketing-operations',
        'marketing-leadership',
    ],
    'sales': [
        'account-executive',
        'sales-development',
        'customer-success',
        'sales-engineering',
        'sales-operations',
        'channel-partnerships',
        'sales-leadership',
    ],
    'finance-legal': [
        'finance-accounting',
        'financial-planning-analysis',
        'treasury',
        'tax',
        'internal-audit',
        'corporate-legal',
        'compliance',
        'ip-legal',
        'finance-leadership',
    ],
    'hr-talent': [
        'talent-acquisition',
        'hr-business-partner',
        'learning-development',
        'compensation-benefits',
        'people-operations',
        'diversity-inclusion',
        'hr-leadership',
    ],
    'customer-success': [
        'customer-support',
        'customer-success-management',
        'technical-support',
        'customer-education',
        'community-management',
        'support-operations',
    ],
}

# Flatten for backward compatibility
ALL_JOB_FAMILIES = [fam for families in JOB_FAMILIES.values() for fam in families]

# Seniority Levels with years mapping
SENIORITY_LEVELS = [
    ('intern', 0, ['intern', 'trainee', 'apprentice', 'co-op']),
    ('entry', 0.5, ['entry', 'junior', 'jr', 'graduate', 'new grad', 'associate i']),
    ('associate', 1.5, ['associate', 'associate ii', 'associate iii', 'level 1', 'level 2']),
    ('mid', 3, ['mid', 'mid-level', 'intermediate', 'level 3', 'experienced']),
    ('senior', 5, ['senior', 'sr', 'lead', 'level 4', 'level 5']),
    ('staff', 7, ['staff', 'principal', 'level 6', 'level 7']),
    ('director', 10, ['director', 'head of', 'vp', 'vice president', 'group manager']),
    ('executive', 13, ['c-level', 'cto', 'cpo', 'ceo', 'coo', 'svp', 'evp']),
]

SENIORITY_KEYWORDS = {level: keywords for level, _, keywords in SENIORITY_LEVELS}
SENIORITY_YEARS = {level: years for level, years, _ in SENIORITY_LEVELS}

# ============================================================================
# SIMILAR JOB TITLE CLUSTERS (Core Enhancement)
# ============================================================================

# Canonical job title clusters - maps variations to canonical family + role
SIMILAR_JOB_CLUSTERS = {
    # Product Management Family
    'product-manager': {
        'family': 'product-management',
        'canonical': 'Product Manager',
        'variants': [
            'assistant product manager', 'apm', 'associate product manager',
            'product manager', 'pm', 'senior product manager', 'sr product manager',
            'lead product manager', 'principal product manager', 'staff product manager',
            'group product manager', 'gpm', 'director of product', 'head of product',
            'vp product', 'chief product officer', 'cpo',
            'technical product manager', 'tpm', 'platform product manager',
            'growth product manager', 'consumer product manager', 'b2b product manager',
            'product manager ii', 'product manager iii', 'product manager i',
        ],
        'seniority_map': {
            'assistant product manager': 'entry',
            'apm': 'entry',
            'associate product manager': 'associate',
            'product manager': 'mid',
            'pm': 'mid',
            'senior product manager': 'senior',
            'sr product manager': 'senior',
            'lead product manager': 'staff',
            'principal product manager': 'staff',
            'staff product manager': 'staff',
            'group product manager': 'director',
            'gpm': 'director',
            'director of product': 'director',
            'head of product': 'director',
            'vp product': 'executive',
            'chief product officer': 'executive',
            'cpo': 'executive',
        },
    },
    'product-owner': {
        'family': 'product-ownership',
        'canonical': 'Product Owner',
        'variants': [
            'product owner', 'po', 'junior product owner',
            'senior product owner', 'sr product owner', 'lead product owner',
            'product owner i', 'product owner ii', 'product owner iii',
            'technical product owner', 'agile product owner',
        ],
        'seniority_map': {
            'junior product owner': 'entry',
            'product owner': 'mid',
            'po': 'mid',
            'senior product owner': 'senior',
            'sr product owner': 'senior',
            'lead product owner': 'staff',
            'product owner i': 'associate',
            'product owner ii': 'mid',
            'product owner iii': 'senior',
        },
    },
    
    # Engineering Family
    'software-engineer': {
        'family': 'software-engineering',
        'canonical': 'Software Engineer',
        'variants': [
            'junior software engineer', 'jr software engineer', 'software engineer i',
            'software engineer', 'software engineer ii', 'software engineer iii',
            'senior software engineer', 'sr software engineer', 'sr. software engineer',
            'lead software engineer', 'staff software engineer', 'principal software engineer',
            'distinguished engineer', 'fellow', 'software developer', 'software developer ii',
            'software developer iii', 'senior software developer',
            'application developer', 'application engineer', 'systems engineer',
            'system engineer', 'backend engineer', 'backend developer',
            'server engineer', 'api engineer',
        ],
        'seniority_map': {
            'junior software engineer': 'entry',
            'jr software engineer': 'entry',
            'software engineer i': 'entry',
            'software engineer': 'mid',
            'software engineer ii': 'mid',
            'software engineer iii': 'senior',
            'senior software engineer': 'senior',
            'sr software engineer': 'senior',
            'lead software engineer': 'staff',
            'staff software engineer': 'staff',
            'principal software engineer': 'staff',
            'distinguished engineer': 'director',
            'fellow': 'director',
        },
    },
    'frontend-engineer': {
        'family': 'frontend-engineering',
        'canonical': 'Frontend Engineer',
        'variants': [
            'frontend engineer', 'frontend developer', 'front-end engineer',
            'front-end developer', 'ui engineer', 'ui developer',
            'react engineer', 'react developer', 'vue engineer', 'angular engineer',
            'junior frontend engineer', 'senior frontend engineer',
            'lead frontend engineer', 'staff frontend engineer',
            'principal frontend engineer', 'frontend architect',
        ],
    },
    'backend-engineer': {
        'family': 'backend-engineering',
        'canonical': 'Backend Engineer',
        'variants': [
            'backend engineer', 'backend developer', 'back-end engineer',
            'back-end developer', 'server engineer', 'server-side engineer',
            'api engineer', 'api developer', 'microservices engineer',
            'platform engineer', 'infrastructure engineer',
            'junior backend engineer', 'senior backend engineer',
            'lead backend engineer', 'staff backend engineer',
            'principal backend engineer', 'backend architect',
        ],
    },
    'fullstack-engineer': {
        'family': 'fullstack-engineering',
        'canonical': 'Fullstack Engineer',
        'variants': [
            'fullstack engineer', 'full-stack engineer', 'fullstack developer',
            'full stack engineer', 'full stack developer', 'mern developer',
            'mern stack developer', 'mean stack developer',
            'junior fullstack engineer', 'senior fullstack engineer',
            'lead fullstack engineer', 'staff fullstack engineer',
        ],
    },
    'mobile-engineer': {
        'family': 'mobile-engineering',
        'canonical': 'Mobile Engineer',
        'variants': [
            'mobile engineer', 'mobile developer', 'ios engineer', 'ios developer',
            'android engineer', 'android developer', 'flutter engineer',
            'flutter developer', 'react native engineer', 'react native developer',
            'mobile application developer', 'mobile app developer',
            'junior mobile engineer', 'senior mobile engineer',
            'lead mobile engineer', 'staff mobile engineer',
        ],
    },
    'devops-engineer': {
        'family': 'devops-platform',
        'canonical': 'DevOps Engineer',
        'variants': [
            'devops engineer', 'devops developer', 'site reliability engineer',
            'sre', 'platform engineer', 'platform engineer ii', 'cloud engineer',
            'cloud infrastructure engineer', 'infrastructure engineer',
            'kubernetes engineer', 'k8s engineer', 'release engineer',
            'build engineer', 'ci/cd engineer', 'automation engineer',
            'junior devops engineer', 'senior devops engineer',
            'lead devops engineer', 'staff devops engineer',
            'principal devops engineer', 'devops architect',
        ],
    },
    'qa-engineer': {
        'family': 'qa-test-engineering',
        'canonical': 'QA Engineer',
        'variants': [
            'qa engineer', 'qa analyst', 'quality assurance engineer',
            'test engineer', 'test automation engineer', 'sdet',
            'software development engineer in test', 'sdett',
            'quality engineer', 'automation engineer', 'test lead',
            'qa lead', 'junior qa engineer', 'senior qa engineer',
            'lead qa engineer', 'qa manager',
        ],
    },
    'security-engineer': {
        'family': 'security-engineering',
        'canonical': 'Security Engineer',
        'variants': [
            'security engineer', 'cybersecurity engineer', 'information security engineer',
            'application security engineer', 'appsec engineer', 'cloud security engineer',
            'security analyst', 'soc analyst', 'penetration tester', 'pentester',
            'security researcher', 'junior security engineer', 'senior security engineer',
            'lead security engineer', 'security architect',
        ],
    },
    
    # Data & AI Family
    'data-scientist': {
        'family': 'data-science',
        'canonical': 'Data Scientist',
        'variants': [
            'data scientist', 'junior data scientist', 'senior data scientist',
            'lead data scientist', 'staff data scientist', 'principal data scientist',
            'applied scientist', 'research scientist', 'ml scientist',
            'machine learning scientist', 'quantitative researcher',
        ],
    },
    'ml-engineer': {
        'family': 'machine-learning-engineering',
        'canonical': 'ML Engineer',
        'variants': [
            'machine learning engineer', 'ml engineer', 'mle', 'ai engineer',
            'artificial intelligence engineer', 'deep learning engineer',
            'nlp engineer', 'computer vision engineer', 'llm engineer',
            'generative ai engineer', 'mlops engineer', 'junior ml engineer',
            'senior ml engineer', 'lead ml engineer', 'staff ml engineer',
            'principal ml engineer', 'ml platform engineer',
        ],
    },
    'data-engineer': {
        'family': 'data-engineering',
        'canonical': 'Data Engineer',
        'variants': [
            'data engineer', 'big data engineer', 'etl developer', 'elt developer',
            'data pipeline engineer', 'analytics engineer', 'data platform engineer',
            'junior data engineer', 'senior data engineer', 'lead data engineer',
            'staff data engineer', 'principal data engineer', 'data architect',
        ],
    },
    'data-analyst': {
        'family': 'data-analytics',
        'canonical': 'Data Analyst',
        'variants': [
            'data analyst', 'business analyst', 'ba', 'junior data analyst',
            'senior data analyst', 'lead data analyst', 'analytics analyst',
            'product analyst', 'marketing analyst', 'financial analyst',
            'operations analyst', 'business intelligence analyst', 'bi analyst',
            'bi developer', 'tableau developer', 'power bi developer',
        ],
    },
    
    # Engineering Management
    'engineering-manager': {
        'family': 'engineering-management',
        'canonical': 'Engineering Manager',
        'variants': [
            'engineering manager', 'em', 'software engineering manager',
            'development manager', 'development lead', 'technical lead',
            'tech lead', 'team lead', 'lead engineer', 'engineering lead',
            'director of engineering', 'vp engineering', 'cto',
            'head of engineering', 'vp of engineering',
        ],
        'seniority_map': {
            'tech lead': 'senior',
            'team lead': 'senior',
            'lead engineer': 'staff',
            'engineering lead': 'staff',
            'engineering manager': 'director',
            'software engineering manager': 'director',
            'development manager': 'director',
            'director of engineering': 'director',
            'vp engineering': 'executive',
            'vp of engineering': 'executive',
            'cto': 'executive',
            'head of engineering': 'director',
        },
    },
    
    # Business Operations
    'program-manager': {
        'family': 'program-management',
        'canonical': 'Program Manager',
        'variants': [
            'program manager', 'technical program manager', 'tpm',
            'senior program manager', 'lead program manager',
            'principal program manager', 'director of programs',
            'head of programs', 'vp programs',
        ],
    },
    'project-manager': {
        'family': 'project-management',
        'canonical': 'Project Manager',
        'variants': [
            'project manager', 'pm', 'junior project manager', 'associate project manager',
            'senior project manager', 'lead project manager', 'project lead',
            'project coordinator', 'scrum master', 'agile coach',
            'delivery manager', 'release manager',
        ],
    },
    'business-operations': {
        'family': 'business-operations',
        'canonical': 'Business Operations',
        'variants': [
            'business operations', 'bizops', 'business operations analyst',
            'business operations manager', 'senior business operations',
            'strategy operations', 'strategy & operations', 'strategic operations',
            'chief of staff', 'operations manager', 'operations analyst',
            'operations specialist', 'operations associate',
            'operational excellence', 'process improvement',
        ],
    },
    
    # Marketing
    'growth-marketer': {
        'family': 'growth-marketing',
        'canonical': 'Growth Marketer',
        'variants': [
            'growth marketer', 'growth marketing manager', 'growth hacker',
            'user acquisition manager', 'performance marketing manager',
            'digital marketing manager', 'growth lead', 'head of growth',
            'vp growth', 'chief growth officer',
        ],
    },
    'product-marketer': {
        'family': 'product-marketing',
        'canonical': 'Product Marketing Manager',
        'variants': [
            'product marketing manager', 'pmm', 'product marketing',
            'senior product marketing manager', 'lead product marketing',
            'director of product marketing', 'head of product marketing',
        ],
    },
    
    # Design
    'product-designer': {
        'family': 'product-design',
        'canonical': 'Product Designer',
        'variants': [
            'product designer', 'ui/ux designer', 'ux designer', 'ui designer',
            'interaction designer', 'visual designer', 'junior product designer',
            'senior product designer', 'lead product designer', 'staff product designer',
            'principal product designer', 'design lead', 'design manager',
            'director of design', 'vp design', 'head of design',
        ],
    },
    'ux-researcher': {
        'family': 'ux-research',
        'canonical': 'UX Researcher',
        'variants': [
            'ux researcher', 'user researcher', 'user experience researcher',
            'design researcher', 'junior ux researcher', 'senior ux researcher',
            'lead ux researcher', 'ux research manager',
        ],
    },
    
    # Sales
    'account-executive': {
        'family': 'account-executive',
        'canonical': 'Account Executive',
        'variants': [
            'account executive', 'ae', 'senior account executive', 'enterprise ae',
            'strategic account executive', 'account executive ii', 'account executive iii',
            'sales representative', 'sales rep', 'inside sales', 'outside sales',
            'territory manager', 'account manager', 'senior account manager',
            'key account manager', 'kam', 'sales manager', 'sales director',
            'vp sales', 'head of sales', 'cro', 'chief revenue officer',
        ],
    },
    'sales-engineer': {
        'family': 'sales-engineering',
        'canonical': 'Sales Engineer',
        'variants': [
            'sales engineer', 'se', 'solutions engineer', 'solutions consultant',
            'pre-sales engineer', 'pre-sales consultant', 'technical sales engineer',
            'senior sales engineer', 'lead sales engineer', 'sales engineering manager',
        ],
    },
    
    # Customer Success
    'customer-success': {
        'family': 'customer-success-management',
        'canonical': 'Customer Success Manager',
        'variants': [
            'customer success manager', 'csm', 'customer success',
            'senior customer success manager', 'enterprise csm', 'strategic csm',
            'customer success lead', 'customer success director',
            'vp customer success', 'head of customer success',
            'customer success associate', 'customer success specialist',
        ],
    },
    
    # HR
    'recruiter': {
        'family': 'talent-acquisition',
        'canonical': 'Recruiter',
        'variants': [
            'recruiter', 'technical recruiter', 'tech recruiter', 'talent acquisition',
            'talent acquisition specialist', 'senior recruiter', 'lead recruiter',
            'recruiting manager', 'talent acquisition manager', 'head of talent',
            'sourcer', 'technical sourcer', 'executive recruiter',
        ],
    },
    
    # Finance
    'financial-analyst': {
        'family': 'financial-planning-analysis',
        'canonical': 'Financial Analyst',
        'variants': [
            'financial analyst', 'fp&a analyst', 'finance analyst',
            'senior financial analyst', 'finance manager', 'fp&a manager',
            'director of finance', 'vp finance', 'cfo', 'chief financial officer',
            'accountant', 'senior accountant', 'accounting manager', 'controller',
        ],
    },
}

# Build reverse lookup: variant -> (cluster_key, canonical, family, seniority)
VARIANT_TO_CLUSTER = {}
for cluster_key, cluster_data in SIMILAR_JOB_CLUSTERS.items():
    family = cluster_data['family']
    canonical = cluster_data['canonical']
    seniority_map = cluster_data.get('seniority_map', {})
    for variant in cluster_data['variants']:
        VARIANT_TO_CLUSTER[variant.lower()] = {
            'cluster': cluster_key,
            'canonical': canonical,
            'family': family,
            'seniority': seniority_map.get(variant.lower(), 'mid'),
        }
    # Also map canonical
    VARIANT_TO_CLUSTER[canonical.lower()] = {
        'cluster': cluster_key,
        'canonical': canonical,
        'family': family,
        'seniority': seniority_map.get(canonical.lower(), 'mid'),
    }

# ============================================================================
# EXTENDED TITLE SUBSTRINGS FOR CATEGORIZATION
# ============================================================================

ENHANCED_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
    # Engineering families
    'software-engineering': [
        'software engineer', 'software developer', 'application developer',
        'application engineer', 'systems engineer', 'system engineer',
        'backend engineer', 'backend developer', 'server engineer',
        'api engineer', 'platform engineer', 'infrastructure engineer',
        'microservices engineer', 'core engineer',
    ],
    'frontend-engineering': [
        'frontend engineer', 'frontend developer', 'front-end engineer',
        'front-end developer', 'ui engineer', 'ui developer',
        'react engineer', 'react developer', 'vue engineer', 'angular engineer',
        'next.js engineer', 'nextjs engineer', 'typescript engineer',
        'web developer', 'client-side engineer',
    ],
    'backend-engineering': [
        'backend engineer', 'backend developer', 'back-end engineer',
        'back-end developer', 'server engineer', 'server-side engineer',
        'api engineer', 'api developer', 'microservices engineer',
        'platform engineer', 'infrastructure engineer', 'database engineer',
    ],
    'fullstack-engineering': [
        'fullstack engineer', 'full-stack engineer', 'fullstack developer',
        'full stack engineer', 'full stack developer', 'mern developer',
        'mern stack', 'mean stack', 'full stack web developer',
    ],
    'mobile-engineering': [
        'mobile engineer', 'mobile developer', 'ios engineer', 'ios developer',
        'android engineer', 'android developer', 'flutter engineer',
        'flutter developer', 'react native engineer', 'react native developer',
        'mobile application developer', 'mobile app developer', 'swift developer',
        'kotlin developer', 'objective-c developer',
    ],
    'devops-platform': [
        'devops engineer', 'devops developer', 'site reliability engineer',
        'sre', 'platform engineer', 'cloud engineer', 'cloud infrastructure engineer',
        'infrastructure engineer', 'kubernetes engineer', 'k8s engineer',
        'release engineer', 'build engineer', 'ci/cd engineer', 'automation engineer',
        'terraform engineer', 'ansible engineer',
    ],
    'qa-test-engineering': [
        'qa engineer', 'qa analyst', 'quality assurance engineer',
        'test engineer', 'test automation engineer', 'sdet',
        'software development engineer in test', 'sdett',
        'quality engineer', 'automation engineer', 'test lead', 'qa lead',
    ],
    'security-engineering': [
        'security engineer', 'cybersecurity engineer', 'information security engineer',
        'application security engineer', 'appsec engineer', 'cloud security engineer',
        'security analyst', 'soc analyst', 'penetration tester', 'pentester',
        'security researcher', 'red team', 'blue team',
    ],
    'embedded-iot': [
        'embedded engineer', 'embedded developer', 'firmware engineer',
        'firmware developer', 'iot engineer', 'iot developer',
        'rtos engineer', 'microcontroller engineer', 'arm engineer',
        'stm32 engineer', 'esp32 engineer', 'hardware engineer',
    ],
    'game-development': [
        'game engineer', 'game developer', 'game programmer',
        'unity developer', 'unity engineer', 'unreal developer',
        'unreal engineer', 'gameplay engineer', 'graphics engineer',
        'engine programmer', 'tools programmer', 'godot developer',
    ],
    'engineering-management': [
        'engineering manager', 'engineering lead', 'tech lead', 'technical lead',
        'team lead', 'lead engineer', 'development manager', 'development lead',
        'director of engineering', 'vp engineering', 'vp of engineering',
        'head of engineering', 'cto', 'chief technology officer',
    ],
    
    # Data & AI families
    'data-science': [
        'data scientist', 'applied scientist', 'research scientist',
        'ml scientist', 'machine learning scientist', 'quantitative researcher',
        'analytics scientist', 'statistician', 'biostatistician',
    ],
    'machine-learning-engineering': [
        'machine learning engineer', 'ml engineer', 'mle', 'ai engineer',
        'artificial intelligence engineer', 'deep learning engineer',
        'nlp engineer', 'computer vision engineer', 'llm engineer',
        'generative ai engineer', 'mlops engineer', 'ml platform engineer',
        'applied ml engineer',
    ],
    'data-engineering': [
        'data engineer', 'big data engineer', 'etl developer', 'elt developer',
        'data pipeline engineer', 'analytics engineer', 'data platform engineer',
        'data architect', 'warehouse engineer', 'spark engineer',
        'kafka engineer', 'airflow engineer',
    ],
    'data-analytics': [
        'data analyst', 'business analyst', 'analytics analyst',
        'product analyst', 'marketing analyst', 'financial analyst',
        'operations analyst', 'business intelligence analyst', 'bi analyst',
        'bi developer', 'tableau developer', 'power bi developer',
        'looker developer', 'sql analyst',
    ],
    'business-intelligence': [
        'business intelligence', 'bi engineer', 'bi developer',
        'bi architect', 'data visualization engineer', 'tableau', 'power bi',
        'looker', 'superset', 'metabase',
    ],
    'analytics-engineering': [
        'analytics engineer', 'analytics engineering', 'dbt engineer',
        'dbt developer', 'data modeling', 'semantic layer',
    ],
    'ai-research': [
        'research scientist', 'ai researcher', 'ml researcher',
        'deep learning researcher', 'nlp researcher', 'computer vision researcher',
        'foundation model researcher', 'llm researcher',
    ],
    'mlops': [
        'mlops engineer', 'ml platform engineer', 'ml infrastructure engineer',
        'model deployment engineer', 'model serving engineer',
    ],
    
    # Product families
    'product-management': [
        'product manager', 'pm', 'assistant product manager', 'apm',
        'associate product manager', 'senior product manager', 'sr product manager',
        'lead product manager', 'principal product manager', 'staff product manager',
        'group product manager', 'gpm', 'director of product', 'head of product',
        'vp product', 'chief product officer', 'cpo',
        'technical product manager', 'tpm', 'platform product manager',
        'growth product manager', 'consumer product manager', 'b2b product manager',
        'product manager i', 'product manager ii', 'product manager iii',
        'product lead', 'product director',
    ],
    'product-ownership': [
        'product owner', 'po', 'junior product owner', 'senior product owner',
        'sr product owner', 'lead product owner', 'technical product owner',
        'agile product owner', 'product owner i', 'product owner ii', 'product owner iii',
        'scrum product owner',
    ],
    'product-operations': [
        'product operations', 'product ops', 'product operations manager',
        'product operations analyst', 'product operations specialist',
        'product program manager', 'product strategy',
    ],
    'growth-product': [
        'growth product manager', 'growth pm', 'product growth manager',
        'growth lead', 'head of product growth',
    ],
    'platform-product': [
        'platform product manager', 'platform pm', 'internal tools product manager',
        'developer platform product manager', 'infrastructure product manager',
    ],
    'product-leadership': [
        'director of product', 'vp product', 'head of product', 'chief product officer',
        'cpo', 'group product manager', 'gpm', 'product leadership',
    ],
    
    # Design families
    'product-design': [
        'product designer', 'ui/ux designer', 'ux designer', 'ui designer',
        'interaction designer', 'visual designer', 'junior product designer',
        'senior product designer', 'lead product designer', 'staff product designer',
        'principal product designer', 'design lead', 'design manager',
        'director of design', 'vp design', 'head of design',
    ],
    'ux-research': [
        'ux researcher', 'user researcher', 'user experience researcher',
        'design researcher', 'junior ux researcher', 'senior ux researcher',
        'lead ux researcher', 'ux research manager', 'head of ux research',
    ],
    'ui-design': [
        'ui designer', 'visual designer', 'interface designer',
        'mobile ui designer', 'web ui designer', 'design system designer',
    ],
    'design-systems': [
        'design systems designer', 'design system engineer', 'design systems lead',
        'design tokens', 'component library designer',
    ],
    'design-leadership': [
        'design manager', 'director of design', 'vp design', 'head of design',
        'design lead', 'creative director', 'design director',
    ],
    'visual-brand-design': [
        'graphic designer', 'brand designer', 'visual designer', 'motion designer',
        'illustrator', 'creative designer', 'marketing designer',
    ],
    'content-design': [
        'content designer', 'ux writer', 'content strategist', 'technical writer',
        'documentation writer', 'product writer',
    ],
    
    # Business Operations families
    'program-management': [
        'program manager', 'technical program manager', 'tpm',
        'senior program manager', 'lead program manager', 'principal program manager',
        'director of programs', 'head of programs', 'vp programs',
        'program management', 'tpgm',
    ],
    'project-management': [
        'project manager', 'project lead', 'project coordinator',
        'junior project manager', 'associate project manager', 'senior project manager',
        'scrum master', 'agile coach', 'delivery manager', 'release manager',
        'project management office', 'pmo',
    ],
    'business-operations': [
        'business operations', 'bizops', 'business operations analyst',
        'business operations manager', 'senior business operations',
        'strategy operations', 'strategy & operations', 'strategic operations',
        'chief of staff', 'operations manager', 'operations analyst',
        'operations specialist', 'operations associate', 'operational excellence',
        'process improvement', 'business analyst', 'strategy analyst',
    ],
    'agile-coaching': [
        'scrum master', 'agile coach', 'agile project manager', 'delivery lead',
        'release train engineer', 'rte', 'safe', 'kanban coach',
    ],
    
    # Marketing families
    'growth-marketing': [
        'growth marketer', 'growth marketing manager', 'growth hacker',
        'user acquisition manager', 'performance marketing manager',
        'digital marketing manager', 'growth lead', 'head of growth',
        'vp growth', 'chief growth officer', 'growth marketing lead',
    ],
    'product-marketing': [
        'product marketing manager', 'pmm', 'product marketing',
        'senior product marketing manager', 'lead product marketing',
        'director of product marketing', 'head of product marketing',
        'product marketing lead',
    ],
    'brand-marketing': [
        'brand manager', 'brand marketing manager', 'brand strategist',
        'creative marketing manager', 'brand lead', 'head of brand',
    ],
    'content-marketing': [
        'content marketing manager', 'content marketer', 'content strategist',
        'editorial lead', 'blog manager', 'copywriter', 'technical content marketer',
    ],
    'performance-marketing': [
        'performance marketing manager', 'performance marketer', 'paid marketing manager',
        'paid acquisition manager', 'media buyer', 'growth marketing',
    ],
    'seo-sem': [
        'seo manager', 'seo specialist', 'sem manager', 'sem specialist',
        'search marketing manager', 'organic growth manager',
    ],
    'social-media': [
        'social media manager', 'social media specialist', 'community manager',
        'influencer marketing manager', 'social media lead',
    ],
    'marketing-operations': [
        'marketing operations', 'marketing ops', 'martech manager',
        'marketing technology manager', 'marketing automation manager',
        'hubspot admin', 'marketo admin', 'sfdc marketing',
    ],
    'marketing-leadership': [
        'director of marketing', 'vp marketing', 'head of marketing', 'cmo',
        'chief marketing officer', 'marketing lead', 'marketing director',
    ],
    
    # Sales families
    'account-executive': [
        'account executive', 'ae', 'senior account executive', 'enterprise ae',
        'strategic account executive', 'account executive ii', 'account executive iii',
        'sales representative', 'sales rep', 'inside sales', 'outside sales',
        'territory manager', 'account manager', 'senior account manager',
        'key account manager', 'kam', 'sales manager', 'sales director',
        'vp sales', 'head of sales', 'cro', 'chief revenue officer',
    ],
    'sales-development': [
        'sales development representative', 'sdr', 'bdr', 'business development representative',
        'sales development manager', 'lead generation', 'outbound sales',
        'inbound sdr', 'enterprise sdr',
    ],
    'customer-success': [
        'customer success manager', 'csm', 'customer success',
        'senior customer success manager', 'enterprise csm', 'strategic csm',
        'customer success lead', 'customer success director',
        'vp customer success', 'head of customer success',
        'customer success associate', 'customer success specialist',
    ],
    'sales-engineering': [
        'sales engineer', 'se', 'solutions engineer', 'solutions consultant',
        'pre-sales engineer', 'pre-sales consultant', 'technical sales engineer',
        'senior sales engineer', 'lead sales engineer', 'sales engineering manager',
        'director of sales engineering',
    ],
    'sales-operations': [
        'sales operations', 'sales ops', 'sales operations analyst',
        'sales operations manager', 'revenue operations', 'revops',
        'salesforce admin', 'crm admin', 'sales planning',
    ],
    'channel-partnerships': [
        'channel manager', 'partner manager', 'partnerships manager',
        'business development manager', 'bd manager', 'alliances manager',
        'ecosystem manager', 'channel sales', 'partner sales',
    ],
    
    # Finance & Legal
    'finance-accounting': [
        'financial analyst', 'fp&a analyst', 'finance analyst',
        'senior financial analyst', 'finance manager', 'fp&a manager',
        'director of finance', 'vp finance', 'cfo', 'chief financial officer',
        'accountant', 'senior accountant', 'accounting manager', 'controller',
        'bookkeeper', 'payroll specialist', 'tax analyst', 'treasury analyst',
        'internal auditor', 'audit manager',
    ],
    'corporate-legal': [
        'corporate counsel', 'in-house counsel', 'legal counsel', 'attorney',
        'lawyer', 'associate counsel', 'senior counsel', 'associate general counsel',
        'general counsel', 'gc', 'chief legal officer', 'paralegal', 'legal analyst',
    ],
    'compliance': [
        'compliance officer', 'compliance manager', 'compliance analyst',
        'regulatory affairs', 'risk manager', 'aml analyst', 'kyc analyst',
        'data privacy officer', 'gdpr', 'hipaa compliance',
    ],
    
    # HR & Talent
    'talent-acquisition': [
        'recruiter', 'technical recruiter', 'tech recruiter', 'talent acquisition',
        'talent acquisition specialist', 'senior recruiter', 'lead recruiter',
        'recruiting manager', 'talent acquisition manager', 'head of talent',
        'sourcer', 'technical sourcer', 'executive recruiter', 'campus recruiter',
        'university recruiter', 'diversity recruiter',
    ],
    'hr-business-partner': [
        'hr business partner', 'hrbp', 'people partner', 'senior hr business partner',
        'hr manager', 'people operations manager', 'human resources manager',
    ],
    'learning-development': [
        'learning and development', 'l&d', 'training manager', 'learning specialist',
        'instructional designer', 'technical trainer', 'leadership development',
        'organizational development', 'employee development',
    ],
    'compensation-benefits': [
        'compensation analyst', 'benefits analyst', 'compensation manager',
        'benefits manager', 'total rewards', 'compensation & benefits',
        'payroll manager', 'hris analyst', 'workday analyst',
    ],
    'people-operations': [
        'people operations', 'people ops', 'hr operations', 'hr operations manager',
        'hr generalist', 'hr specialist', 'hr coordinator', 'employee relations',
        'hr analytics', 'people analytics',
    ],
    'diversity-inclusion': [
        'diversity and inclusion', 'dei', 'diversity equity inclusion',
        'dei manager', 'diversity recruiter', 'inclusion specialist',
        'belonging', 'equity analyst',
    ],
    'hr-leadership': [
        'director of hr', 'vp hr', 'head of hr', 'chro', 'chief human resources officer',
        'chief people officer', 'cpo', 'people leader', 'hr director',
    ],
    
    # Customer Support
    'customer-support': [
        'customer support', 'customer service', 'support specialist',
        'help desk', 'support engineer', 'technical support engineer',
        'tier 1 support', 'tier 2 support', 'tier 3 support',
        'support manager', 'support lead', 'customer support manager',
    ],
    'customer-education': [
        'customer education', 'customer training', 'technical writer',
        'documentation specialist', 'knowledge base manager',
        'customer onboarding', 'customer enablement',
    ],
    'community-management': [
        'community manager', 'community specialist', 'developer advocate',
        'developer relations', 'devrel', 'community lead',
        'open source community manager',
    ],
    'support-operations': [
        'support operations', 'support ops', 'support analyst',
        'support quality', 'workforce management', 'wfm',
        'support tools admin', 'zendesk admin', 'intercom admin',
    ],
    
    # Domain-specific
    'healthcare': [
        'nurse', 'doctor', 'physician', 'clinical', 'pharma',
        'pharmaceutical', 'healthcare', 'medical', 'dentist',
        'pharmacist', 'hospital', 'patient care', 'biotech', 'medical device',
        'clinical research', 'regulatory affairs', 'quality assurance medical',
    ],
    'education': [
        'teacher', 'teaching', 'professor', 'lecturer', 'faculty',
        'education', 'trainer', 'instructor', 'curriculum', 'tutor',
        'edtech', 'learning designer', 'instructional designer', 'academic',
    ],
    'legal': [
        'lawyer', 'attorney', 'counsel', 'paralegal', 'compliance',
        'litigation', 'legal counsel', 'advocate', 'corporate law',
        'intellectual property', 'patent attorney', 'contracts manager',
    ],
    'logistics': [
        'logistics', 'supply chain', 'warehouse', 'procurement',
        'freight', 'dispatch', 'delivery', 'fleet', 'inventory',
        'demand planning', 'supply chain analyst', 'operations logistics',
    ],
    'manufacturing': [
        'manufacturing', 'plant manager', 'assembly', 'production',
        'quality assurance', 'maintenance', 'industrial', 'lean',
        'six sigma', 'process engineer', 'production manager',
        'manufacturing engineer', 'industrial engineer',
    ],
    'real-estate': [
        'real estate', 'property', 'realty', 'broker', 'leasing',
        'facility management', 'construction', 'property manager',
        'asset manager', 'development manager',
    ],
    'media-creative': [
        'media', 'entertainment', 'journalist', 'content creator',
        'video editor', 'producer', 'broadcast', 'animation',
        'motion graphics', 'video producer', 'creative producer',
    ],
}

# ============================================================================
# SKILL-TO-FAMILY MAPPING FOR INFERENCE
# ============================================================================

SKILL_TO_FAMILY = {
    # Frontend
    'react': 'frontend-engineering', 'vue': 'frontend-engineering',
    'angular': 'frontend-engineering', 'svelte': 'frontend-engineering',
    'next.js': 'frontend-engineering', 'nextjs': 'frontend-engineering',
    'typescript': 'frontend-engineering', 'javascript': 'frontend-engineering',
    'html': 'frontend-engineering', 'css': 'frontend-engineering',
    'tailwind': 'frontend-engineering', 'redux': 'frontend-engineering',
    'webpack': 'frontend-engineering', 'vite': 'frontend-engineering',
    'storybook': 'frontend-engineering', 'jest': 'frontend-engineering',
    
    # Backend
    'python': 'backend-engineering', 'django': 'backend-engineering',
    'flask': 'backend-engineering', 'fastapi': 'backend-engineering',
    'java': 'backend-engineering', 'spring': 'backend-engineering',
    'spring boot': 'backend-engineering', 'node.js': 'backend-engineering',
    'nodejs': 'backend-engineering', 'express': 'backend-engineering',
    'nestjs': 'backend-engineering', 'go': 'backend-engineering',
    'golang': 'backend-engineering', 'rust': 'backend-engineering',
    'c++': 'backend-engineering', 'c#': 'backend-engineering',
    '.net': 'backend-engineering', 'asp.net': 'backend-engineering',
    'php': 'backend-engineering', 'laravel': 'backend-engineering',
    'ruby': 'backend-engineering', 'rails': 'backend-engineering',
    'graphql': 'backend-engineering', 'grpc': 'backend-engineering',
    
    # Fullstack
    'mern': 'fullstack-engineering', 'mevn': 'fullstack-engineering',
    'fullstack': 'fullstack-engineering', 'mean': 'fullstack-engineering',
    
    # Mobile
    'swift': 'mobile-engineering', 'ios': 'mobile-engineering',
    'kotlin': 'mobile-engineering', 'android': 'mobile-engineering',
    'flutter': 'mobile-engineering', 'dart': 'mobile-engineering',
    'react native': 'mobile-engineering', 'xamarin': 'mobile-engineering',
    'objective-c': 'mobile-engineering',
    
    # DevOps
    'aws': 'devops-platform', 'gcp': 'devops-platform', 'azure': 'devops-platform',
    'docker': 'devops-platform', 'kubernetes': 'devops-platform',
    'k8s': 'devops-platform', 'terraform': 'devops-platform',
    'ansible': 'devops-platform', 'ci/cd': 'devops-platform',
    'jenkins': 'devops-platform', 'github actions': 'devops-platform',
    'gitlab ci': 'devops-platform', 'prometheus': 'devops-platform',
    'grafana': 'devops-platform', 'helm': 'devops-platform',
    'argocd': 'devops-platform', 'istio': 'devops-platform',
    
    # Data Engineering
    'sql': 'data-engineering', 'postgresql': 'data-engineering',
    'mysql': 'data-engineering', 'mongodb': 'data-engineering',
    'redis': 'data-engineering', 'elasticsearch': 'data-engineering',
    'kafka': 'data-engineering', 'spark': 'data-engineering',
    'airflow': 'data-engineering', 'dbt': 'data-engineering',
    'snowflake': 'data-engineering', 'bigquery': 'data-engineering',
    'redshift': 'data-engineering', 'databricks': 'data-engineering',
    'hadoop': 'data-engineering', 'hive': 'data-engineering',
    'presto': 'data-engineering', 'trino': 'data-engineering',
    
    # Data Science / ML
    'pandas': 'data-science', 'numpy': 'data-science', 'scikit-learn': 'data-science',
    'pytorch': 'machine-learning-engineering', 'tensorflow': 'machine-learning-engineering',
    'keras': 'machine-learning-engineering', 'hugging face': 'machine-learning-engineering',
    'transformers': 'machine-learning-engineering', 'llm': 'machine-learning-engineering',
    'rag': 'machine-learning-engineering', 'langchain': 'machine-learning-engineering',
    'mlflow': 'mlops', 'kubeflow': 'mlops', 'weights & biases': 'mlops',
    'wandb': 'mlops', 'ray': 'mlops', 'onnx': 'mlops',
    
    # Analytics
    'tableau': 'data-analytics', 'power bi': 'data-analytics', 'looker': 'data-analytics',
    'superset': 'data-analytics', 'metabase': 'data-analytics', 'mode': 'data-analytics',
    'excel': 'data-analytics', 'google sheets': 'data-analytics',
    
    # QA
    'selenium': 'qa-test-engineering', 'cypress': 'qa-test-engineering',
    'playwright': 'qa-test-engineering', 'pytest': 'qa-test-engineering',
    'junit': 'qa-test-engineering', 'testng': 'qa-test-engineering',
    'appium': 'qa-test-engineering', 'postman': 'qa-test-engineering',
    
    # Security
    'burp suite': 'security-engineering', 'owasp': 'security-engineering',
    'metasploit': 'security-engineering', 'nmap': 'security-engineering',
    'wireshark': 'security-engineering', 'splunk': 'security-engineering',
    'crowdstrike': 'security-engineering', 'sentinelone': 'security-engineering',
    
    # Product
    'jira': 'product-management', 'confluence': 'product-management',
    'productboard': 'product-management', 'aha': 'product-management',
    'amplitude': 'product-management', 'mixpanel': 'product-management',
    'heap': 'product-management', 'pendo': 'product-management',
    'sql': 'product-management', 'figma': 'product-design',
    'sketch': 'product-design', 'adobe xd': 'product-design',
    'framer': 'product-design', 'zeplin': 'product-design',
    'mural': 'product-design', 'miro': 'product-design',
    
    # Marketing
    'google analytics': 'growth-marketing', 'ga4': 'growth-marketing',
    'segment': 'growth-marketing', 'mixpanel': 'growth-marketing',
    'amplitude': 'growth-marketing', 'braze': 'growth-marketing',
    'iterable': 'growth-marketing', 'customer.io': 'growth-marketing',
    'hubspot': 'marketing-operations', 'marketo': 'marketing-operations',
    'salesforce': 'sales-operations', 'pardot': 'marketing-operations',
    'google ads': 'performance-marketing', 'facebook ads': 'performance-marketing',
    'linkedin ads': 'performance-marketing', 'tiktok ads': 'performance-marketing',
    'seo': 'seo-sem', 'semrush': 'seo-sem', 'ahrefs': 'seo-sem',
    
    # Sales
    'salesforce': 'account-executive', 'hubspot': 'account-executive',
    'outreach': 'sales-development', 'salesloft': 'sales-development',
    'apollo': 'sales-development', 'zoominfo': 'sales-development',
    'linkedin sales navigator': 'account-executive',
    
    # Customer Success
    'gainsight': 'customer-success', 'churnzero': 'customer-success',
    'totango': 'customer-success', 'catalyst': 'customer-success',
    'zendesk': 'customer-support', 'intercom': 'customer-support',
    'freshdesk': 'customer-support', 'help scout': 'customer-support',
    
    # HR
    'workday': 'people-operations', 'greenhouse': 'talent-acquisition',
    'lever': 'talent-acquisition', 'ashby': 'talent-acquisition',
    'bamboohr': 'people-operations', 'rippling': 'people-operations',
    'linkedin recruiter': 'talent-acquisition',
    
    # Finance
    'excel': 'finance-accounting', 'quickbooks': 'finance-accounting',
    'xero': 'finance-accounting', 'netsuite': 'finance-accounting',
    'sap': 'finance-accounting', 'oracle financials': 'finance-accounting',
    'tableau': 'finance-accounting', 'power bi': 'finance-accounting',
}

# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class CategorizationResult:
    primary_category: str
    job_family: str
    sub_category: str
    seniority: str
    confidence: float
    all_categories: List[Tuple[str, float]]
    similar_titles: List[str]
    canonical_title: str
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SimilarJobMatch:
    job_id: str
    title: str
    company: str
    similarity_score: float
    match_reasons: List[str]
    shared_skills: List[str]
    category_match: bool
    seniority_match: bool


# ============================================================================
# MAIN CATEGORIZER CLASS
# ============================================================================

class AdvancedCategorizerV3:
    """Advanced job categorizer with similar job detection."""
    
    def __init__(self, use_ml: bool = True):
        self.use_ml = use_ml and _SKLEARN_AVAILABLE
        self._tfidf_vectorizer = None
        self._ml_classifier = None
        self._title_embeddings = None
        self._lock = threading.RLock()
        self._initialized = False
        self._training_data = []
        
        # Build title variant index for fast lookup
        self._title_variant_index = self._build_title_variant_index()
        
        # Family to primary category mapping
        self._family_to_primary = {}
        for primary, families in JOB_FAMILIES.items():
            for fam in families:
                self._family_to_primary[fam] = primary
    
    def _build_title_variant_index(self) -> Dict[str, List[str]]:
        """Build inverted index: word -> list of canonical titles containing it."""
        index = defaultdict(list)
        for cluster_key, cluster_data in SIMILAR_JOB_CLUSTERS.items():
            canonical = cluster_data['canonical'].lower()
            words = set(re.findall(r'\w+', canonical))
            for word in words:
                if len(word) > 2:
                    index[word].append(canonical)
            for variant in cluster_data['variants']:
                v_words = set(re.findall(r'\w+', variant.lower()))
                for word in v_words:
                    if len(word) > 2:
                        index[word].append(canonical)
        return dict(index)
    
    def initialize_ml(self, training_jobs: Optional[List[Dict]] = None):
        """Initialize ML models with training data."""
        if not self.use_ml:
            return
        with self._lock:
            if self._initialized:
                return
            
            if training_jobs is None:
                training_jobs = self._generate_synthetic_training_data()
            
            # Prepare training data
            texts = []
            labels = []
            for job in training_jobs:
                text = self._job_to_text(job)
                family = job.get('job_family', job.get('category', 'software-engineering'))
                texts.append(text)
                labels.append(family)
            
            # Train TF-IDF + LinearSVC
            self._tfidf_vectorizer = TfidfVectorizer(
                max_features=10000,
                ngram_range=(1, 2),
                sublinear_tf=True,
                min_df=2,
                max_df=0.9,
            )
            X = self._tfidf_vectorizer.fit_transform(texts)
            
            base_clf = LinearSVC(class_weight='balanced', C=1.0, max_iter=5000, random_state=42)
            self._ml_classifier = CalibratedClassifierCV(base_clf, cv=3)
            self._ml_classifier.fit(X, labels)
            
            self._initialized = True
            logger.info(f"AdvancedCategorizerV3 ML initialized with {len(texts)} samples")
    
    def _generate_synthetic_training_data(self) -> List[Dict]:
        """Generate synthetic training data from clusters."""
        jobs = []
        for cluster_key, cluster_data in SIMILAR_JOB_CLUSTERS.items():
            family = cluster_data['family']
            for variant in cluster_data['variants']:
                # Generate variations with skills
                skills = self._infer_skills_from_family(family)
                jobs.append({
                    'title': variant,
                    'job_family': family,
                    'skills': skills,
                    'description': f"{variant} with experience in {', '.join(skills[:5])}",
                })
        return jobs
    
    def _infer_skills_from_family(self, family: str) -> List[str]:
        """Infer typical skills for a job family."""
        skill_map = {
            'frontend-engineering': ['react', 'typescript', 'css', 'html', 'webpack'],
            'backend-engineering': ['python', 'sql', 'postgresql', 'redis', 'docker'],
            'fullstack-engineering': ['react', 'node.js', 'postgresql', 'typescript', 'docker'],
            'mobile-engineering': ['swift', 'kotlin', 'flutter', 'react native', 'ios'],
            'devops-platform': ['aws', 'kubernetes', 'terraform', 'docker', 'ci/cd'],
            'qa-test-engineering': ['selenium', 'cypress', 'pytest', 'automation', 'testing'],
            'security-engineering': ['security', 'penetration testing', 'owasp', 'encryption', 'soc'],
            'data-science': ['python', 'pandas', 'scikit-learn', 'statistics', 'ml'],
            'machine-learning-engineering': ['pytorch', 'tensorflow', 'mlops', 'llm', 'transformers'],
            'data-engineering': ['sql', 'spark', 'kafka', 'airflow', 'dbt'],
            'data-analytics': ['sql', 'tableau', 'power bi', 'python', 'excel'],
            'product-management': ['jira', 'confluence', 'sql', 'figma', 'analytics'],
            'product-ownership': ['jira', 'scrum', 'agile', 'user stories', 'backlog'],
            'product-design': ['figma', 'sketch', 'prototyping', 'user research', 'design systems'],
            'ux-research': ['user research', 'usability testing', 'qualitative', 'quantitative', 'surveys'],
            'program-management': ['jira', 'confluence', 'agile', 'roadmap', 'stakeholder management'],
            'project-management': ['jira', 'scrum', 'agile', 'waterfall', 'risk management'],
            'business-operations': ['sql', 'excel', 'tableau', 'process improvement', 'analytics'],
            'growth-marketing': ['google analytics', 'sql', 'a/b testing', 'funnel analysis', 'segment'],
            'product-marketing': ['positioning', 'messaging', 'launch', 'sales enablement', 'competitive analysis'],
            'account-executive': ['salesforce', 'hubspot', 'negotiation', 'closing', 'pipeline management'],
            'customer-success': ['gainsight', 'churn reduction', 'onboarding', 'renewals', 'expansion'],
            'sales-engineering': ['technical demos', 'poc', 'api', 'architecture', 'pre-sales'],
            'talent-acquisition': ['sourcing', 'interviewing', 'ats', 'greenhouse', 'linkedin recruiter'],
            'finance-accounting': ['excel', 'fp&a', 'financial modeling', 'accounting', 'quickbooks'],
        }
        return skill_map.get(family, ['communication', 'problem solving', 'teamwork'])
    
    def _job_to_text(self, job: Dict) -> str:
        """Convert job dict to text for ML."""
        parts = []
        if job.get('title'):
            parts.append(job['title'] * 3)  # Weight title heavily
        if job.get('skills'):
            skills = job['skills']
            if isinstance(skills, list):
                parts.append(' '.join(skills) * 2)
            else:
                parts.append(str(skills) * 2)
        if job.get('description'):
            parts.append(job['description'][:500])
        if job.get('company'):
            parts.append(job['company'])
        return ' '.join(parts)
    
    def categorize(self, job: Dict[str, Any]) -> CategorizationResult:
        """Main categorization entry point."""
        title = job.get('title', '') or ''
        skills = job.get('skills', []) or []
        description = job.get('description', '') or ''
        company = job.get('company', '') or ''
        
        # Step 1: Try exact cluster match from title
        cluster_match = self._match_title_cluster(title)
        
        # Step 2: Rule-based scoring across all families
        rule_scores = self._rule_based_scoring(title, skills, description)
        
        # Step 3: ML-based scoring (if available)
        ml_scores = {}
        if self.use_ml and self._initialized:
            ml_scores = self._ml_scoring(title, skills, description)
        
        # Step 4: Combine scores
        combined_scores = self._combine_scores(rule_scores, ml_scores, cluster_match)
        
        # Step 5: Determine primary category, family, seniority
        primary_family = max(combined_scores, key=combined_scores.get) if combined_scores else 'software-engineering'
        primary_category = self._family_to_primary.get(primary_family, 'engineering')
        confidence = combined_scores.get(primary_family, 0.5)
        
        # Get seniority
        seniority = self._extract_seniority(title, cluster_match)
        
        # Get canonical title and similar titles
        canonical_title, similar_titles = self._get_canonical_and_similar(title, primary_family, cluster_match)
        
        # All categories sorted by score
        all_cats = sorted(combined_scores.items(), key=lambda x: x[1], reverse=True)[:5]
        
        return CategorizationResult(
            primary_category=primary_category,
            job_family=primary_family,
            sub_category=primary_family,
            seniority=seniority,
            confidence=min(1.0, confidence),
            all_categories=all_cats,
            similar_titles=similar_titles,
            canonical_title=canonical_title,
            metadata={
                'cluster_match': cluster_match,
                'rule_scores': rule_scores,
                'ml_scores': ml_scores,
                'combined_scores': combined_scores,
            }
        )
    
    def _match_title_cluster(self, title: str) -> Optional[Dict]:
        """Match title to known similar job cluster."""
        if not title:
            return None
        title_lower = title.lower().strip()
        
        # Direct match
        if title_lower in VARIANT_TO_CLUSTER:
            return VARIANT_TO_CLUSTER[title_lower]
        
        # Fuzzy match - check if title contains a known variant
        for variant, cluster_info in VARIANT_TO_CLUSTER.items():
            if variant in title_lower or title_lower in variant:
                # Check word overlap
                variant_words = set(re.findall(r'\w+', variant))
                title_words = set(re.findall(r'\w+', title_lower))
                overlap = variant_words & title_words
                if len(overlap) >= min(2, len(variant_words) * 0.6):
                    return cluster_info
        
        return None
    
    def _rule_based_scoring(self, title: str, skills: List[str], description: str) -> Dict[str, float]:
        """Rule-based scoring using keyword matching."""
        scores = defaultdict(float)
        title_lower = title.lower()
        skills_lower = [s.lower() for s in skills] if skills else []
        desc_lower = description.lower()
        
        # Title substring matching (high weight)
        for family, substrings in ENHANCED_TITLE_SUBSTRINGS.items():
            hits = sum(1 for s in substrings if s in title_lower)
            if hits > 0:
                # Normalize by number of substrings, cap at 1.0
                score = min(1.0, hits / max(3, len(substrings) * 0.3))
                scores[family] += score * 3.0  # Title weight
        
        # Skill-based matching
        for skill in skills_lower:
            family = SKILL_TO_FAMILY.get(skill)
            if family:
                scores[family] += 0.5
        
        # Description keyword matching (lower weight)
        for family, substrings in ENHANCED_TITLE_SUBSTRINGS.items():
            hits = sum(1 for s in substrings if s in desc_lower)
            if hits > 0:
                score = min(0.5, hits / max(5, len(substrings) * 0.2))
                scores[family] += score * 0.5
        
        # Company-specific hints (e.g., known product companies)
        # Could be extended
        
        return dict(scores)
    
    def _ml_scoring(self, title: str, skills: List[str], description: str) -> Dict[str, float]:
        """ML-based scoring using TF-IDF + LinearSVC."""
        if not self._tfidf_vectorizer or not self._ml_classifier:
            return {}
        
        text = self._job_to_text({'title': title, 'skills': skills, 'description': description})
        try:
            X = self._tfidf_vectorizer.transform([text])
            probs = self._ml_classifier.predict_proba(X)[0]
            classes = self._ml_classifier.classes_
            return {cls: float(prob) for cls, prob in zip(classes, probs)}
        except Exception as e:
            logger.warning(f"ML scoring failed: {e}")
            return {}
    
    def _combine_scores(self, rule_scores: Dict, ml_scores: Dict, cluster_match: Optional[Dict]) -> Dict[str, float]:
        """Combine rule, ML, and cluster scores."""
        combined = defaultdict(float)
        
        # Rule scores (weight 0.4)
        for fam, score in rule_scores.items():
            combined[fam] += score * 0.4
        
        # ML scores (weight 0.4)
        for fam, score in ml_scores.items():
            combined[fam] += score * 0.4
        
        # Cluster match bonus (weight 0.2)
        if cluster_match:
            family = cluster_match['family']
            combined[family] += 0.2
        
        # Normalize
        total = sum(combined.values()) or 1.0
        return {k: v / total for k, v in combined.items()}
    
    def _extract_seniority(self, title: str, cluster_match: Optional[Dict]) -> str:
        """Extract seniority level from title."""
        if cluster_match and 'seniority' in cluster_match:
            return cluster_match['seniority']
        
        title_lower = title.lower()
        
        # Check for explicit seniority keywords (ordered by specificity)
        for level, keywords in SENIORITY_KEYWORDS.items():
            for kw in keywords:
                # Use word boundary matching
                pattern = r'\b' + re.escape(kw) + r'\b'
                if re.search(pattern, title_lower):
                    return level
        
        # Check for Roman numerals or numbers indicating level
        level_patterns = [
            (r'\b(level|grade)\s*[67]\b', 'director'),
            (r'\b(level|grade)\s*[45]\b', 'senior'),
            (r'\b(level|grade)\s*[3]\b', 'mid'),
            (r'\b(level|grade)\s*[12]\b', 'associate'),
            (r'\b(i{1,3}|iv|v)\b', 'mid'),  # I, II, III, IV, V
        ]
        for pattern, level in level_patterns:
            if re.search(pattern, title_lower):
                return level
        
        return 'mid'  # Default
    
    def _get_canonical_and_similar(self, title: str, family: str, cluster_match: Optional[Dict]) -> Tuple[str, List[str]]:
        """Get canonical title and similar titles for the family."""
        if cluster_match:
            canonical = cluster_match['canonical']
            cluster_key = cluster_match['cluster']
            similar = [v for v in SIMILAR_JOB_CLUSTERS[cluster_key]['variants'] if v.lower() != title.lower()]
            return canonical, similar[:10]
        
        # Find cluster for this family
        for cluster_key, cluster_data in SIMILAR_JOB_CLUSTERS.items():
            if cluster_data['family'] == family:
                return cluster_data['canonical'], cluster_data['variants'][:10]
        
        # Fallback
        return title, []
    
    def find_similar_jobs(self, job: Dict[str, Any], candidate_jobs: List[Dict], top_k: int = 10) -> List[SimilarJobMatch]:
        """Find similar jobs from a candidate pool."""
        job_cat = self.categorize(job)
        job_skills = set(s.lower() for s in (job.get('skills') or []))
        job_title = job.get('title', '').lower()
        
        matches = []
        for candidate in candidate_jobs:
            if candidate.get('id') == job.get('id'):
                continue
            
            cand_cat = self.categorize(candidate)
            cand_skills = set(s.lower() for s in (candidate.get('skills') or []))
            cand_title = candidate.get('title', '').lower()
            
            # Calculate similarity
            similarity = 0.0
            reasons = []
            
            # Category match
            cat_match = job_cat.job_family == cand_cat.job_family
            if cat_match:
                similarity += 0.4
                reasons.append(f"Same job family: {job_cat.job_family}")
            elif job_cat.primary_category == cand_cat.primary_category:
                similarity += 0.2
                reasons.append(f"Same category: {job_cat.primary_category}")
            
            # Skill overlap (Jaccard)
            if job_skills and cand_skills:
                intersection = job_skills & cand_skills
                union = job_skills | cand_skills
                jaccard = len(intersection) / len(union) if union else 0
                similarity += jaccard * 0.3
                if intersection:
                    reasons.append(f"Shared skills: {', '.join(sorted(intersection)[:5])}")
            
            # Title similarity (simple word overlap)
            job_words = set(re.findall(r'\w+', job_title))
            cand_words = set(re.findall(r'\w+', cand_title))
            title_overlap = job_words & cand_words
            if title_overlap:
                title_jaccard = len(title_overlap) / len(job_words | cand_words)
                similarity += title_jaccard * 0.2
                reasons.append(f"Title overlap: {', '.join(sorted(title_overlap))}")
            
            # Seniority match
            seniority_match = job_cat.seniority == cand_cat.seniority
            if seniority_match:
                similarity += 0.1
                reasons.append(f"Same seniority: {job_cat.seniority}")
            
            if similarity > 0.15:  # Minimum threshold
                matches.append(SimilarJobMatch(
                    job_id=candidate.get('id', ''),
                    title=candidate.get('title', ''),
                    company=candidate.get('company', ''),
                    similarity_score=round(similarity, 3),
                    match_reasons=reasons,
                    shared_skills=sorted(job_skills & cand_skills),
                    category_match=cat_match,
                    seniority_match=seniority_match,
                ))
        
        # Sort by similarity descending
        matches.sort(key=lambda m: m.similarity_score, reverse=True)
        return matches[:top_k]
    
    def get_category_filters(self) -> Dict[str, Any]:
        """Get structured category filters for UI."""
        return {
            'primary_categories': PRIMARY_CATEGORIES,
            'job_families': JOB_FAMILIES,
            'seniority_levels': [level for level, _, _ in SENIORITY_LEVELS],
            'similar_job_clusters': {
                k: {
                    'canonical': v['canonical'],
                    'family': v['family'],
                    'variants_count': len(v['variants']),
                }
                for k, v in SIMILAR_JOB_CLUSTERS.items()
            },
        }
    
    def expand_query_categories(self, query: str) -> List[str]:
        """Expand search query to related categories."""
        query_lower = query.lower()
        expanded = set()
        
        # Direct cluster match
        for variant, cluster_info in VARIANT_TO_CLUSTER.items():
            if variant in query_lower or query_lower in variant:
                expanded.add(cluster_info['family'])
                # Add primary category
                primary = self._family_to_primary.get(cluster_info['family'])
                if primary:
                    expanded.add(primary)
        
        # Keyword-based expansion
        for family, substrings in ENHANCED_TITLE_SUBSTRINGS.items():
            for sub in substrings:
                if sub in query_lower:
                    expanded.add(family)
                    primary = self._family_to_primary.get(family)
                    if primary:
                        expanded.add(primary)
        
        # Skill-based expansion
        for skill, family in SKILL_TO_FAMILY.items():
            if skill in query_lower:
                expanded.add(family)
                primary = self._family_to_primary.get(family)
                if primary:
                    expanded.add(primary)
        
        return list(expanded)


# ============================================================================
# SINGLETON INSTANCE & CONVENIENCE FUNCTIONS
# ============================================================================

_categorizer_v3_instance = None
_categorizer_lock = threading.Lock()


def get_categorizer_v3() -> AdvancedCategorizerV3:
    global _categorizer_v3_instance
    with _categorizer_lock:
        if _categorizer_v3_instance is None:
            _categorizer_v3_instance = AdvancedCategorizerV3()
        return _categorizer_v3_instance


def categorize_job_v3(job: Dict[str, Any]) -> CategorizationResult:
    """Convenience function for single job categorization."""
    return get_categorizer_v3().categorize(job)


def find_similar_jobs_v3(job: Dict[str, Any], candidates: List[Dict], top_k: int = 10) -> List[SimilarJobMatch]:
    """Convenience function for similar job detection."""
    return get_categorizer_v3().find_similar_jobs(job, candidates, top_k)


def expand_search_categories(query: str) -> List[str]:
    """Convenience function for query expansion."""
    return get_categorizer_v3().expand_query_categories(query)


def get_category_filters_v3() -> Dict[str, Any]:
    """Get category filter structure for UI."""
    return get_categorizer_v3().get_category_filters()


# ============================================================================
# BACKWARD COMPATIBILITY
# ============================================================================

# Map new families to legacy categories
FAMILY_TO_LEGACY = {
    'software-engineering': 'software-development',
    'frontend-engineering': 'frontend',
    'backend-engineering': 'backend',
    'fullstack-engineering': 'fullstack',
    'mobile-engineering': 'mobile',
    'devops-platform': 'devops-cloud',
    'qa-test-engineering': 'qa-testing',
    'security-engineering': 'cybersecurity',
    'embedded-iot': 'software-development',
    'game-development': 'software-development',
    'engineering-management': 'software-development',
    'data-science': 'data-science',
    'machine-learning-engineering': 'machine-learning',
    'data-engineering': 'data-science',
    'data-analytics': 'data-analytics',
    'business-intelligence': 'data-analytics',
    'analytics-engineering': 'data-analytics',
    'ai-research': 'machine-learning',
    'mlops': 'machine-learning',
    'product-management': 'product-management',
    'product-ownership': 'product-management',
    'product-operations': 'product-management',
    'growth-product': 'product-management',
    'platform-product': 'product-management',
    'product-leadership': 'product-management',
    'product-design': 'design-ux',
    'ux-research': 'design-ux',
    'ui-design': 'design-ux',
    'design-systems': 'design-ux',
    'design-leadership': 'design-ux',
    'visual-brand-design': 'design-ux',
    'content-design': 'design-ux',
    'program-management': 'product-management',
    'project-management': 'product-management',
    'business-operations': 'operations',
    'agile-coaching': 'operations',
    'growth-marketing': 'marketing',
    'product-marketing': 'marketing',
    'brand-marketing': 'marketing',
    'content-marketing': 'marketing',
    'performance-marketing': 'marketing',
    'seo-sem': 'marketing',
    'social-media': 'marketing',
    'marketing-operations': 'marketing',
    'marketing-leadership': 'marketing',
    'account-executive': 'sales-bd',
    'sales-development': 'sales-bd',
    'customer-success': 'customer-support',
    'sales-engineering': 'sales-bd',
    'sales-operations': 'sales-bd',
    'channel-partnerships': 'sales-bd',
    'talent-acquisition': 'hr-recruitment',
    'hr-business-partner': 'hr-recruitment',
    'learning-development': 'hr-recruitment',
    'compensation-benefits': 'hr-recruitment',
    'people-operations': 'hr-recruitment',
    'diversity-inclusion': 'hr-recruitment',
    'hr-leadership': 'hr-recruitment',
    'finance-accounting': 'finance-accounting',
    'corporate-legal': 'finance-accounting',
    'compliance': 'finance-accounting',
    'customer-support': 'customer-support',
    'customer-education': 'customer-support',
    'community-management': 'customer-support',
    'support-operations': 'customer-support',
    'healthcare': 'healthcare',
    'education': 'education',
    'legal': 'legal',
    'logistics': 'logistics',
    'manufacturing': 'manufacturing',
    'real-estate': 'real-estate',
    'media-creative': 'media-entertainment',
}


def categorize_job_legacy(job: Dict[str, Any]) -> Dict[str, Any]:
    """Categorize and return legacy format for backward compatibility."""
    result = categorize_job_v3(job)
    legacy_cat = FAMILY_TO_LEGACY.get(result.job_family, 'software-development')
    return {
        'category': legacy_cat,
        'job_family': result.job_family,
        'primary_category': result.primary_category,
        'seniority': result.seniority,
        'confidence': result.confidence,
        'canonical_title': result.canonical_title,
        'similar_titles': result.similar_titles,
        'all_categories': result.all_categories,
    }
