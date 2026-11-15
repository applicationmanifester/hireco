"""Multi-label job categorizer - Hireco.

Weighted keyword scoring across title/skills/tags/description with
strong title-pattern boosts and margin-based confidence.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

CATEGORIES: List[str] = [
    "software-development", "frontend", "backend", "fullstack",
    "mobile", "devops-cloud", "data-science", "data-analytics",
    "machine-learning", "cybersecurity", "qa-testing",
    "product-management", "design-ux", "marketing", "sales-bd",
    "finance-accounting", "hr-recruitment", "customer-support", "other",
]

_TITLE_PATTERNS: List[tuple] = [
    (r"software\s+(engineer|developer|architect)|developer|programmer|software\s+development|application\s+developer|web\s+developer|systems?\s+engineer", "software-development", 6.5),
    (r"front[\s\-]?end|\bui\s+engineer\b|\breact\b|\bvue\b|\bangular\b|\bnext\.?js\b", "frontend", 6.5),
    (r"back[\s\-]?end|\bdjango\b|\bflask\b|\bfastapi\b|\bspring\b|\blaravel\b|\bnode\.?js\b|\bgolang\b|\brust\b", "backend", 6.5),
    (r"full[\s\-]?stack|fullstack|\bmern\b|\bmevn\b", "fullstack", 6.5),
    (r"\bandroid\b|\bios\b|\bflutter\b|react native|mobile developer|\bswift\b|\bkotlin\b", "mobile", 6.5),
    (r"devops|site reliability|\bsre\b|platform engineer|kubernetes|terraform|cloud engineer|cloud architect", "devops-cloud", 6.5),
    (r"\bqa\b|quality assurance|\bsdet\b|test automation|software test|test engineer", "qa-testing", 6.5),
    (r"cybersecurity|infosec|security engineer|penetration test|soc analyst|information security", "cybersecurity", 6.5),
    (r"data scientist|machine learning|deep learning|\bai\s+engineer\b|nlp engineer|\bml\s+engineer\b", "machine-learning", 6.5),
    (r"data engineer|big data|etl developer|analytics engineer", "data-science", 6.5),
    (r"data analyst|business intelligence|\bbi\s+developer\b|bi analyst|tableau developer|power bi", "data-analytics", 6.5),
    (r"product manager|product owner|\btpm\b|technical program manager|head of product|director of product", "product-management", 6.5),
    (r"ui[\/\s]?ux|product designer|ux designer|ui designer|visual designer|interaction designer|graphic designer", "design-ux", 6.5),
    (r"digital marketing|seo specialist|growth marketing|marketing manager|content marketing|social media manager", "marketing", 6.5),
    (r"sales (executive|manager|rep)|account executive|\bsdr\b|\bbdr\b|business development", "sales-bd", 6.5),
    (r"recruiter|talent acquisition|hr executive|hr manager|people operations|human resources", "hr-recruitment", 6.5),
    (r"financial analyst|accountant|finance manager|controller|\bfp&a\b|audit executive", "finance-accounting", 6.5),
    (r"customer support|customer success|technical support|helpdesk|support engineer", "customer-support", 6.5),
]

_KEYWORDS: Dict[str, List[tuple]] = {
    "frontend": [("javascript", 3), ("typescript", 3), ("html", 2), ("css", 2),
                 ("tailwind", 3), ("sass", 2), ("webpack", 2), ("figma handoff", 2)],
    "backend": [("rest api", 3), ("graphql", 3), ("microservices", 3),
                ("postgresql", 2), ("mongodb", 2), ("redis", 2), ("java", 2),
                ("golang", 2), ("rust", 2), ("c#", 2)],
    "fullstack": [("mern", 4), ("mean stack", 4), ("full stack", 4)],
    "mobile": [("mobile app", 3), ("play store", 3), ("app store", 3)],
    "devops-cloud": [("aws", 3), ("azure", 3), ("gcp", 3), ("docker", 3),
                     ("kubernetes", 3), ("ci/cd", 3), ("jenkins", 2),
                     ("linux", 2), ("ansible", 2)],
    "data-science": [("data science", 4), ("pandas", 3), ("numpy", 3),
                     ("statistics", 3), ("jupyter", 2)],
    "machine-learning": [("machine learning", 4), ("pytorch", 4),
                         ("tensorflow", 4), ("scikit-learn", 3),
                         ("llm", 3), ("computer vision", 3)],
    "data-analytics": [("data analyst", 4), ("power bi", 4), ("tableau", 4),
                       ("sql dashboard", 3), ("excel", 2), ("reporting", 2)],
    "cybersecurity": [("security analyst", 4), ("penetration testing", 4),
                      (" SOC ", 3), ("vulnerability", 3), ("cybersecurity", 4)],
    "qa-testing": [("qa engineer", 4), ("test automation", 4),
                    ("selenium", 3), ("cypress", 3), ("pytest", 3)],
    "product-management": [("product manager", 4), ("product owner", 4),
                           ("roadmap", 3), ("stakeholder", 2)],
    "design-ux": [("ux designer", 4), ("ui designer", 4),
                  ("product designer", 4), ("figma", 3),
                  ("design system", 3), ("wireframe", 3)],
    "marketing": [("digital marketing", 4), ("seo", 3), ("content marketing", 3),
                  ("social media manager", 4), ("growth marketing", 4)],
    "sales-bd": [("sales executive", 4), ("business development", 4),
                 ("account manager", 3), ("lead generation", 3)],
    "finance-accounting": [("accountant", 4), ("financial analyst", 4),
                           ("bookkeeping", 3), ("gst", 3), ("audit", 3)],
    "hr-recruitment": [("hr executive", 4), ("recruiter", 4),
                       ("talent acquisition", 4), ("payroll", 3)],
    "customer-support": [("customer support", 4), ("customer success", 4),
                         ("technical support", 4), ("helpdesk", 3)],
}

_TITLE_MATCHERS: List[tuple] = [
    (re.compile(pattern, re.IGNORECASE), label, float(weight))
    for pattern, label, weight in _TITLE_PATTERNS
]

_FIELD_WEIGHTS: List[tuple] = [
    ("skills", 2.0),
    ("tags", 2.0),
    ("description", 1.0),
]


def _field_text(job: Dict[str, Any], field_name: str) -> str:
    value = job.get(field_name)
    if isinstance(value, (list, tuple)):
        value = ' '.join(str(item) for item in value)
    if not value:
        return ''
    return str(value).lower()


def _title_boosts(title):
    boosts = []
    for matcher, label, weight in _TITLE_MATCHERS:
        if matcher.search(title):
            boosts.append((label, weight))
    return boosts


def score_job(job: Dict[str, Any]) -> Dict[str, float]:
    title = str(job.get('title', '')).lower()
    scores: Dict[str, float] = {}
    for label, weight in _title_boosts(title):
        scores[label] = scores.get(label, 0.0) + weight * 3.0
    for field_name, field_weight in _FIELD_WEIGHTS:
        text = _field_text(job, field_name)
        if not text:
            continue
        for category_label, keyword_pairs in _KEYWORDS.items():
            for keyword, weight in keyword_pairs:
                if keyword in text:
                    scores[category_label] = (
                        scores.get(category_label, 0.0)
                        + weight * field_weight)
    return scores


def classify_job(job: Dict[str, Any]):
    '''Returns a (category, confidence) tuple in app-canonical form.'''
    scores = score_job_app(job)
    if not scores:
        return ('other', 0.10)
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    top_label, top_score = ordered[0]
    second_score = ordered[1][1] if len(ordered) > 1 else 0.0
    margin = ((top_score - second_score) / top_score
              if top_score > 0 else 0.0)
    base = min(1.0, top_score / 25.0)
    confidence = max(0.15, min(0.99, (0.65 * base) + (0.35 * margin)))
    app_label = to_app_category(top_label)
    if top_score < 4.0:
        return ('other', round(confidence * 0.5, 2))
    return (app_label, round(confidence, 2))


def top_matches(job: Dict[str, Any], n: int = 3):
    '''Returns up to n (category, share) pairs for multi-label display.'''
    scores = score_job(job)
    if not scores:
        return [('other', 1.0)]
    ordered = sorted(scores.items(), key=lambda item: item[1],
                     reverse=True)[:max(1, n)]
    total = sum(score for _, score in ordered) or 1.0
    return [(label, round(score / total, 2)) for label, score in ordered]


def categorize_job(job: Dict[str, Any]) -> Dict[str, Any]:
    enriched = dict(job)
    label, confidence = classify_job(job)
    enriched['category'] = label
    enriched['category_confidence'] = confidence
    enriched['category_alternatives'] = [
        pair for pair in top_matches(job) if pair[0] != label]
    return enriched


def categorize_jobs(jobs):
    '''Adds category + confidence + alternatives to every job.'''
    return [categorize_job(job) for job in (jobs or [])]


def get_categories():
    return list(CATEGORIES)


__all__ = ['CATEGORIES', 'score_job', 'classify_job', 'categorize_job',
           'categorize_jobs', 'top_matches', 'get_categories']


APP_CATEGORIES = ['engineering', 'design', 'data', 'marketing',
                  'sales', 'hr', 'operations', 'customer support',
                  'product', 'finance', 'healthcare', 'legal',
                  'education', 'logistics', 'manufacturing',
                  'consulting', 'other']

FINE_TO_APP = {
    'software-development': 'engineering',
    'frontend': 'engineering',
    'backend': 'engineering',
    'fullstack': 'engineering',
    'mobile': 'engineering',
    'devops-cloud': 'engineering',
    'cybersecurity': 'engineering',
    'qa-testing': 'engineering',
    'data-science': 'data',
    'data-analytics': 'data',
    'machine-learning': 'data',
    'design-ux': 'design',
    'product-management': 'product',
    'marketing': 'marketing',
    'sales-bd': 'sales',
    'finance-accounting': 'finance',
    'hr-recruitment': 'hr',
    'customer-support': 'customer support',
    'operations': 'operations',
    'other': 'other',
}

_APP_KEYWORDS = {
    'operations': [('operations manager', 4), ('operations executive', 4),
                   ('business operations', 4), ('process improvement', 3)],
    'healthcare': [('nurse', 4), ('medical', 3), ('clinical', 3),
                   ('pharma', 3), ('healthcare', 4), ('mbbs', 4)],
    'legal': [('advocate', 4), ('paralegal', 4), ('legal counsel', 4),
              ('attorney', 4), ('compliance officer', 3)],
    'education': [('teacher', 4), ('professor', 4), ('tutor', 3),
                  ('faculty', 3), ('curriculum', 3), ('lecturer', 4)],
    'logistics': [('supply chain', 4), ('warehouse', 3), ('fleet', 3),
                  ('delivery executive', 3)],
    'manufacturing': [('production engineer', 4), ('plant manager', 3),
                      ('quality control', 3), ('factory', 3)],
    'consulting': [('consultant', 4), ('consulting analyst', 4)],
}


def to_app_category(fine_label):
    '''Map an internal fine-grained label to the app taxonomy.'''
    key = str(fine_label or '').strip().lower()
    return FINE_TO_APP.get(key, 'other')


def score_job_app(job):
    '''Fine-grained scores plus coverage for coarse-only categories.'''
    scores = dict(score_job(job))
    for field_name, field_weight in _FIELD_WEIGHTS:
        text = _field_text(job, field_name)
        if not text:
            continue
        for label, pairs in _APP_KEYWORDS.items():
            for keyword, weight in pairs:
                if keyword in text:
                    scores[label] = (scores.get(label, 0.0)
                                     + weight * field_weight)
    return scores


def get_app_categories():
    return list(APP_CATEGORIES)
