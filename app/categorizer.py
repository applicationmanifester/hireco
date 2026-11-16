'''Multi-label job categorizer - Hireco.

Weighted keyword scoring across title/skills/tags/description with strong title-substring boosts and margin-based confidence.

Expanded keyword lists for better coverage of modern stacks and India-relevant job titles.
'''

from __future__ import annotations

from typing import Any, Dict, List

CATEGORIES: List[str] = [
	'software-development',
	'frontend',
	'backend',
	'fullstack',
	'mobile',
	'devops-cloud',
	'data-science',
	'data-analytics',
	'machine-learning',
	'cybersecurity',
	'qa-testing',
	'product-management',
	'design-ux',
	'marketing',
	'sales-bd',
	'finance-accounting',
	'hr-recruitment',
	'customer-support'
]

_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
	'software-development': [
		'developer'
		,'engineer'
		,'programmer'
		,'software development'
		,'application developer'
		,'web developer'
		,'system engineer'
		,'systems engineer'
		,'full stack developer'
	],
	'frontend': [
		'front end'
		,'frontend'
		,'ui engineer'
		,'react'
		,'vue'
		,'angular'
		,'next.js'
		,'nextjs'
	],
	'backend': [
		'back end'
		,'backend'
		,'django'
		,'flask'
		,'fastapi'
		,'spring'
		,'laravel'
		,'node.js'
		,'nodejs'
		,'golang'
		,'rust'
	],
	'fullstack': [
		'full stack'
		,'fullstack'
		,'mern'
		,'mevn'
	],
	'mobile': [
		'android'
		,'ios'
		,'flutter'
		,'react native'
		,'mobile developer'
		,'swift'
		,'kotlin'
	],
	'devops-cloud': [
		'devops'
		,'site reliability'
		,'sre'
		,'platform engineer'
		,'kubernetes'
		,'terraform'
		,'cloud engineer'
		,'cloud architect'
	],
	'qa-testing': [
		'qa'
		,'quality assurance'
		,'sdet'
		,'test automation'
		,'software test'
		,'test engineer'
	],
	'cybersecurity': [
		'cybersecurity'
		,'infosec'
		,'security engineer'
		,'penetration test'
		,'soc analyst'
		,'information security'
	],
	'machine-learning': [
		'machine learning'
		,'deep learning'
		,'ai engineer'
		,'nlp engineer'
		,'ml engineer'
	],
	'data-science': [
		'data engineer'
		,'big data'
		,'etl developer'
		,'analytics engineer'
	],
	'data-analytics': [
		'data analyst'
		,'business intelligence'
		,'bi developer'
		,'bi analyst'
		,'tableau developer'
		,'power bi'
	],
	'product-management': [
		'product manager'
		,'product owner'
		,'tpm'
		,'technical program manager'
		,'head of product'
		,'director of product'
	],
	'design-ux': [
		'ui ux'
		,'product designer'
		,'ux designer'
		,'ui designer'
		,'visual designer'
		,'interaction designer'
		,'graphic designer'
	],
	'marketing': [
		'digital marketing'
		,'marketing manager'
		,'growth marketer'
		,'seo'
		,'sem'
		,'content marketing'
		,'performance marketing'
		,'brand manager'
		,'social media manager'
	],
	'sales-bd': [
		'sales'
		,'business development'
		,'account executive'
		,'account manager'
		,'sales representative'
		,'bd manager'
		,'business developer'
	],
	'finance-accounting': [
		'finance'
		,'accounting'
		,'accountant'
		,'financial analyst'
		,'bookkeeper'
		,'payroll'
		,'audit'
	],
	'hr-recruitment': [
		'hr'
		,'human resources'
		,'recruiter'
		,'recruitment'
		,'talent acquisition'
		,'people manager'
	],
	'customer-support': [
		'customer support'
		,'customer service'
		,'support specialist'
		,'help desk'
		,'customer success'
	],
}

_TITLE_SUBSTRING_MAP = _TITLE_SUBSTRINGS

CATEGORY_HIERARCHY = {
	'software-development': ['frontend', 'backend', 'fullstack', 'mobile', 'devops-cloud'],
	'frontend': [],
	'backend': [],
	'fullstack': ['frontend', 'backend'],
	'mobile': [],
	'devops-cloud': [],
	'data-science': ['data-analytics', 'machine-learning'],
	'data-analytics': [],
	'machine-learning': ['data-science'],
	'cybersecurity': [],
	'qa-testing': [],
	'product-management': [],
	'design-ux': [],
	'marketing': [],
	'sales-bd': [],
	'finance-accounting': [],
	'hr-recruitment': [],
	'customer-support': [],
}


def _stem_words(text: str) -> List[str]:
    if not text:
        return []
    return [_light_stem(w) for w in _WORD_RE.findall(text.lower())]


def _light_stem(word: str) -> str:
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def _WORD_RE():
    import re
    return re.compile(r'[a-z0-9]+')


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


def categorize_jobs(jobs: List[Dict[str, Any]], context: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Assign categories to each job.

    Returns a new list with a 'category' key added (or 'categories' for multi-label).
    Uses title substrings first for strong signal, then keyword scoring.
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

        scores: Dict[str, float] = {}
        for cat in CATEGORIES:
            title_score = _title_match(title, _TITLE_SUBSTRINGS.get(cat, []))
            keyword_score = 0.0
            # Simple keyword lists per category (can be expanded)
            keyword_lists = {
                'software-development': ['code', 'programming', 'software', 'developer', 'engineering'],
                'frontend': ['html', 'css', 'javascript', 'react', 'vue', 'ui'],
                'backend': ['api', 'server', 'database', 'django', 'flask', 'node'],
                'fullstack': ['full stack', 'fullstack', 'mern', 'mevn'],
                'mobile': ['android', 'ios', 'flutter', 'swift', 'kotlin'],
                'devops-cloud': ['kubernetes', 'docker', 'terraform', 'aws', 'gcp', 'azure'],
                'data-science': ['data engineer', 'big data', 'etl', 'analytics engineer'],
                'data-analytics': ['data analyst', 'bi', 'tableau', 'power bi'],
                'machine-learning': ['machine learning', 'deep learning', 'ai engineer', 'ml engineer'],
                'cybersecurity': ['security', 'infosec', 'penetration', 'soc'],
                'qa-testing': ['qa', 'quality assurance', 'sdet', 'test automation'],
                'product-management': ['product manager', 'product owner', 'tpm'],
                'design-ux': ['ui ux', 'product designer', 'ux designer'],
                'marketing': ['digital marketing', 'seo', 'sem', 'content marketing'],
                'sales-bd': ['sales', 'business development', 'account executive'],
                'finance-accounting': ['finance', 'accounting', 'accountant'],
                'hr-recruitment': ['hr', 'human resources', 'recruiter'],
                'customer-support': ['customer support', 'customer service'],
            }
            keyword_score = _keyword_match(title + ' ' + skills + ' ' + description, keyword_lists.get(cat, []))
            combined = 0.6 * title_score + 0.4 * keyword_score
            if combined > 0:
                scores[cat] = combined

        # Apply hierarchy boosts
        hierarchy = CATEGORY_HIERARCHY
        for cat in list(scores.keys()):
            for parent, children in hierarchy.items():
                if cat in children and parent in scores:
                    scores[parent] = min(1.0, scores[parent] + 0.1 * scores[cat])

        # Sort by score desc
        sorted_cats = sorted(scores.items(), key=lambda x: x[1], reverse=True)

        if sorted_cats and sorted_cats[0][1] >= min_confidence:
            best_cat, best_score = sorted_cats[0]
            new_job = dict(job)
            new_job['category'] = best_cat
            new_job['category_confidence'] = round(best_score, 3)
            if multi_label:
                new_job['categories'] = [c for c, s in sorted_cats if s >= min_confidence]
            result.append(new_job)
        else:
            new_job = dict(job)
            new_job['category'] = None
            new_job['category_confidence'] = 0.0
            if multi_label:
                new_job['categories'] = []
            result.append(new_job)

    return result
""