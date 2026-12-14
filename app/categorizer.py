'''Multi-label job categorizer - Hireco.

Weighted keyword scoring across title/skills/tags/description with strong
title-substring boosts and margin-based confidence. Uses the unified role
taxonomy from app/scrapers/roles.py so that broad UI categories (engineering,
data, design, ...) and granular sub-categories (frontend, backend,
machine-learning, ...) stay consistent across the whole app.

Also infers seniority level (intern, entry, junior, mid, senior, lead, staff,
principal, director, vp, head) from job titles.
'''

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.scrapers.roles import (
    SENIORITY_PATTERNS, SENIORITY_LEVELS, infer_seniority,
    BROAD_TO_GRANULAR, GRANULAR_TO_BROAD,
)
from app.scrapers.aggregator import CATEGORY_SUBCATEGORIES

logger = __import__("logging").getLogger(__name__)

# Granular categories (the fine-grained labels the categorizer assigns).
# These are the same set used by app/scrapers/roles.py BROAD_TO_GRANULAR.
CATEGORIES: List[str] = sorted(
    {sub for subs in BROAD_TO_GRANULAR.values() for sub in subs}
)

_WORD_RE = re.compile(r'[a-z0-9]+')
_SPECIALTY_TITLE_CATEGORIES = (
    ('web3-crypto', re.compile(r'\b(?:blockchain|web3|crypto(?:currency)?|bitcoin|ethereum|solidity|defi|smart contract|digital assets?)\b', re.I)),
    ('devrel-sales', re.compile(r'\b(?:developer advocate|developer relations|devrel|developer evangelist|developer community (?:manager|lead)|developer experience advocate)\b', re.I)),
    ('customer-success', re.compile(r'\b(?:customer success|client success)\b', re.I)),
    ('research-science', re.compile(r'\b(?:researcher|research scientist|research associate|research engineer|research analyst|research fellow)\b', re.I)),
)


def _stem_words(text: str) -> List[str]:
    if not text:
        return []
    return [_light_stem(w) for w in _WORD_RE.findall(text.lower())]


def _light_stem(word: str) -> str:
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def _title_match(title: str, substrings: List[str]) -> float:
    if not title:
        return 0.0
    title_l = title.lower()
    hits = sum(1 for s in substrings if s in title_l)
    return min(1.0, hits / max(1, len(substrings)))


def _keyword_match(text: str, keywords: List[str]) -> float:
    if not text:
        return 0.0
    text_l = text.lower()
    hits = sum(1 for kw in keywords if kw in text_l)
    return min(1.0, hits / max(1, len(keywords)))


# Keyword lists per granular category (expanded for better coverage).
_KEYWORD_LISTS: Dict[str, List[str]] = {
    'software-development': ['code', 'programming', 'software', 'developer', 'engineering'],
    'frontend': ['html', 'css', 'javascript', 'react', 'vue', 'ui', 'typescript', 'next.js'],
    'backend': ['api', 'server', 'database', 'django', 'flask', 'node', 'spring', 'golang', 'ruby'],
    'fullstack': ['full stack', 'fullstack', 'mern', 'mevn'],
    'mobile': ['android', 'ios', 'flutter', 'swift', 'kotlin', 'react native'],
    'devops-cloud': ['kubernetes', 'docker', 'terraform', 'aws', 'gcp', 'azure', 'ci/cd'],
    'data-science': ['data engineer', 'big data', 'etl', 'analytics engineer', 'data modeling'],
    'data-analytics': ['data analyst', 'bi', 'tableau', 'power bi', 'business intelligence'],
    'machine-learning': ['machine learning', 'deep learning', 'ai engineer', 'ml engineer', 'llm', 'nlp'],
    'cybersecurity': ['security', 'infosec', 'penetration', 'soc', 'application security', 'appsec'],
    'qa-testing': ['qa', 'quality assurance', 'sdet', 'test automation', 'test engineer'],
    'product-management': ['product manager', 'product owner', 'tpm', 'technical program manager'],
    'design-ux': ['ui ux', 'product designer', 'ux designer', 'ui designer', 'visual designer', 'figma'],
    'marketing': ['digital marketing', 'seo', 'sem', 'content marketing', 'growth marketer', 'brand manager'],
    'sales-bd': ['sales', 'business development', 'account executive', 'account manager', 'bd manager'],
    'finance-accounting': ['finance', 'accounting', 'accountant', 'financial analyst', 'bookkeeper', 'audit'],
    'hr-recruitment': ['hr', 'human resources', 'recruiter', 'talent acquisition', 'people manager'],
    'customer-support': ['customer support', 'customer service', 'support specialist', 'help desk', 'customer success'],
    'healthcare': ['nurse', 'doctor', 'physician', 'clinical', 'pharma', 'healthcare', 'medical'],
    'legal': ['lawyer', 'attorney', 'counsel', 'paralegal', 'compliance', 'legal counsel'],
    'education': ['teacher', 'teaching', 'professor', 'lecturer', 'faculty', 'trainer', 'instructor'],
    'logistics': ['logistics', 'supply chain', 'warehouse', 'procurement', 'freight', 'delivery'],
    'manufacturing': ['manufacturing', 'plant manager', 'assembly', 'production line', 'industrial'],
    'consulting': ['consultant', 'consulting', 'advisory'],
    'operations': ['operations', 'project manager', 'program manager', 'scrum master', 'operations manager'],
    'other': [],
}


def categorize_jobs(jobs: List[Dict[str, Any]], context: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Assign categories and seniority to each job.

    Each job gets:
      - 'category': the single best granular category (or None)
      - 'broad_category': the mapped broad UI category (or 'other')
      - 'category_confidence': confidence score 0-1
      - 'categories': multi-label list if multi_label=True in context
      - 'seniority': inferred seniority level
      - 'seniority_label': human-readable seniority label
    """
    ctx = context or {}
    min_confidence = ctx.get('min_confidence', 0.3)
    multi_label = ctx.get('multi_label', False)

    result = []
    for job in jobs:
        title = job.get('title', '') or ''
        skills = ' '.join(job.get('skills', [])) if isinstance(job.get('skills'), list) else str(job.get('skills', '') or '')
        tags = ' '.join(job.get('tags', [])) if isinstance(job.get('tags'), list) else str(job.get('tags', '') or '')
        description = job.get('description', '') or ''

        specialty_category = next(
            (category for category, pattern in _SPECIALTY_TITLE_CATEGORIES if pattern.search(title)),
            None,
        )
        scores: Dict[str, float] = {}
        if specialty_category:
            scores[specialty_category] = 1.0
        else:
            for cat in CATEGORIES:
                title_score = _title_match(title, _TITLE_SUBSTRINGS.get(cat, []))
                keyword_score = _keyword_match(
                    title + ' ' + skills + ' ' + description,
                    _KEYWORD_LISTS.get(cat, []),
                )
                combined = 0.6 * title_score + 0.4 * keyword_score
                if combined > 0:
                    scores[cat] = combined

        # Apply hierarchy boosts: child category scores boost parent.
        # We use BROAD_TO_GRANULAR reversed: granular -> broad.
        for cat in list(scores.keys()):
            broad = GRANULAR_TO_BROAD.get(cat)
            if broad and broad in scores:
                scores[broad] = min(1.0, scores[broad] + 0.1 * scores[cat])

        # Sort by score desc
        sorted_cats = sorted(scores.items(), key=lambda x: x[1], reverse=True)

        if sorted_cats and sorted_cats[0][1] >= min_confidence:
            best_cat, best_score = sorted_cats[0]
            new_job = dict(job)
            new_job['category'] = best_cat
            new_job['broad_category'] = GRANULAR_TO_BROAD.get(best_cat, 'other')
            new_job['category_confidence'] = round(best_score, 3)
            if multi_label:
                new_job['categories'] = [c for c, s in sorted_cats if s >= min_confidence]
        else:
            new_job = dict(job)
            new_job['category'] = None
            new_job['broad_category'] = 'other'
            new_job['category_confidence'] = 0.0
            if multi_label:
                new_job['categories'] = []

        # Infer seniority from title (+ description as fallback)
        new_job['seniority'] = infer_seniority(title, description)
        new_job['seniority_label'] = __import__('app.scrapers.roles', fromlist=['seniority_label']).seniority_label(new_job['seniority'])

        result.append(new_job)

    return result


# Title substrings per granular category (strongest signal).
_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
    'software-development': [
        'developer', 'engineer', 'programmer', 'software development',
        'application developer', 'web developer', 'system engineer',
        'systems engineer', 'full stack developer', 'sde', 'swe',
    ],
    'frontend': [
        'front end', 'frontend', 'ui engineer', 'react', 'vue',
        'angular', 'next.js', 'nextjs', 'ui developer', 'frontend engineer',
    ],
    'backend': [
        'back end', 'backend', 'django', 'flask', 'fastapi', 'spring',
        'laravel', 'node.js', 'nodejs', 'golang', 'rust', 'backend engineer',
    ],
    'fullstack': [
        'full stack', 'fullstack', 'mern', 'mevn', 'full stack developer',
    ],
    'mobile': [
        'android', 'ios', 'flutter', 'react native', 'mobile developer',
        'swift', 'kotlin', 'mobile engineer',
    ],
    'devops-cloud': [
        'devops', 'site reliability', 'sre', 'platform engineer',
        'kubernetes', 'terraform', 'cloud engineer', 'cloud architect',
        'devops engineer', 'platform',
    ],
    'qa-testing': [
        'qa', 'quality assurance', 'sdet', 'test automation',
        'software test', 'test engineer', 'automation engineer',
    ],
    'cybersecurity': [
        'cybersecurity', 'infosec', 'security engineer', 'penetration test',
        'soc analyst', 'information security', 'appsec', 'security analyst',
    ],
    'machine-learning': [
        'machine learning', 'deep learning', 'ai engineer', 'nlp engineer',
        'ml engineer', 'llm engineer', 'ai researcher', 'ml scientist',
    ],
    'data-science': [
        'data engineer', 'big data', 'etl developer', 'analytics engineer',
        'data modeling', 'data platform',
    ],
    'data-analytics': [
        'data analyst', 'business intelligence', 'bi developer', 'bi analyst',
        'tableau developer', 'power bi', 'data analyst',
    ],
    'product-management': [
        'product manager', 'product owner', 'tpm',
        'technical program manager', 'head of product', 'director of product',
    ],
    'design-ux': [
        'ui ux', 'product designer', 'ux designer', 'ui designer',
        'visual designer', 'interaction designer', 'graphic designer',
    ],
    'marketing': [
        'digital marketing', 'marketing manager', 'growth marketer', 'seo',
        'sem', 'content marketing', 'performance marketing', 'brand manager',
        'social media manager',
    ],
    'sales-bd': [
        'sales', 'business development', 'account executive', 'account manager',
        'sales representative', 'bd manager', 'business developer',
    ],
    'finance-accounting': [
        'finance', 'accounting', 'accountant', 'financial analyst',
        'bookkeeper', 'payroll', 'audit', 'finance manager',
    ],
    'hr-recruitment': [
        'hr', 'human resources', 'recruiter', 'recruitment',
        'talent acquisition', 'people manager', 'hr manager',
    ],
    'customer-support': [
        'customer support', 'customer service', 'support specialist',
        'help desk', 'customer success', 'client support',
    ],
    'healthcare': [
        'nurse', 'doctor', 'physician', 'clinical', 'pharma',
        'pharmaceutical', 'healthcare', 'medical', 'dentist', 'pharmacist',
    ],
    'legal': [
        'lawyer', 'attorney', 'counsel', 'paralegal', 'compliance officer',
        'litigation', 'legal counsel', 'advocate',
    ],
    'education': [
        'teacher', 'teaching', 'professor', 'lecturer', 'faculty',
        'education', 'trainer', 'instructor', 'curriculum', 'tutor',
    ],
    'logistics': [
        'logistics', 'supply chain', 'warehouse', 'procurement', 'freight',
        'dispatch', 'delivery', 'fleet',
    ],
    'manufacturing': [
        'manufacturing', 'plant manager', 'assembly', 'production line',
        'shop floor', 'quality assurance', 'maintenance technician',
        'production supervisor', 'industrial',
    ],
    'consulting': [
        'consultant', 'consulting', 'advisory',
    ],
    'operations': [
        'operations', 'project manager', 'program manager', 'scrum master',
        'agile coach', 'chief of staff', 'operations manager',
    ],
    'other': [],
}

_TITLE_SUBSTRING_MAP = _TITLE_SUBSTRINGS

__all__ = [
    'categorize_jobs', 'CATEGORIES', 'infer_seniority',
]
