"""Role taxonomy for Hireco.

Provides a unified vocabulary for job roles, seniority levels, and role
families, plus inference helpers that extract seniority and role family from
raw job titles. Used by the categorizer, sorter, and UI filters so that
"Senior Backend Engineer" is consistently understood across all sources.

Role levels (seniority) are ordered from most junior to most senior:

    intern < entry < junior < mid < senior < lead < staff < principal <
    director < vp < head

Role families group related categories:

    engineering   -> software-development, frontend, backend, fullstack,
                     mobile, devops-cloud, qa-testing
    data          -> data-science, data-analytics, machine-learning
    product       -> product-management
    design        -> design-ux
    sales         -> sales-bd
    marketing     -> marketing
    finance       -> finance-accounting
    hr            -> hr-recruitment
    operations    -> operations
    customer-support -> customer-support
    legal         -> legal
    healthcare    -> healthcare
    education     -> education
    logistics     -> logistics
    manufacturing -> manufacturing
    consulting    -> consulting
    other         -> other
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# Ordered seniority levels (index = rank)
SENIORITY_LEVELS: List[str] = [
    "intern",
    "entry",
    "junior",
    "mid",
    "senior",
    "lead",
    "staff",
    "principal",
    "director",
    "vp",
    "head",
]

SENIORITY_RANK: Dict[str, int] = {level: i for i, level in enumerate(SENIORITY_LEVELS)}

# Human-readable labels for each seniority level
SENIORITY_LABELS: Dict[str, str] = {
    "intern": "Internship",
    "entry": "Entry Level",
    "junior": "Junior",
    "mid": "Mid Level",
    "senior": "Senior",
    "lead": "Lead",
    "staff": "Staff",
    "principal": "Principal",
    "director": "Director",
    "vp": "Vice President",
    "head": "Head of",
}

# Role family -> list of granular categories
ROLE_FAMILIES: Dict[str, List[str]] = {
    "engineering": [
        "software-development", "frontend", "backend", "fullstack",
        "mobile", "devops-cloud", "qa-testing",
    ],
    "data": ["data-science", "data-analytics", "machine-learning"],
    "product": ["product-management"],
    "design": ["design-ux"],
    "sales": ["sales-bd"],
    "marketing": ["marketing"],
    "finance": ["finance-accounting"],
    "hr": ["hr-recruitment"],
    "operations": ["operations"],
    "customer-support": ["customer-support"],
    "legal": ["legal"],
    "healthcare": ["healthcare"],
    "education": ["education"],
    "logistics": ["logistics"],
    "manufacturing": ["manufacturing"],
    "consulting": ["consulting"],
    "web3-crypto": ["web3-crypto"],
    "devrel-sales": ["devrel-sales"],
    "customer-success": ["customer-success"],
    "research-science": ["research-science"],
    "other": ["other"],
}

# Reverse map: granular category -> role family
CATEGORY_TO_FAMILY: Dict[str, str] = {}
for _family, _cats in ROLE_FAMILIES.items():
    for _cat in _cats:
        CATEGORY_TO_FAMILY[_cat] = _family

# Broad UI categories (aggregator) -> granular categories (categorizer) mapping.
# This lets the UI expose broad filters while the categorizer assigns fine-grained
# labels internally.
BROAD_TO_GRANULAR: Dict[str, List[str]] = {
    "engineering": ["software-development", "frontend", "backend", "fullstack",
                    "mobile", "devops-cloud", "qa-testing"],
    "data": ["data-science", "data-analytics", "machine-learning"],
    "product": ["product-management"],
    "design": ["design-ux"],
    "marketing": ["marketing"],
    "sales": ["sales-bd"],
    "finance": ["finance-accounting"],
    "hr": ["hr-recruitment"],
    "operations": ["operations"],
    "customer support": ["customer-support"],
    "healthcare": ["healthcare"],
    "legal": ["legal"],
    "education": ["education"],
    "logistics": ["logistics"],
    "manufacturing": ["manufacturing"],
    "consulting": ["consulting"],
    "web3-crypto": ["web3-crypto"],
    "devrel-sales": ["devrel-sales"],
    "customer-success": ["customer-success"],
    "research-science": ["research-science"],
    "other": ["other"],
}

# Reverse map: granular -> broad
GRANULAR_TO_BROAD: Dict[str, str] = {}
for _broad, _gran_list in BROAD_TO_GRANULAR.items():
    for _g in _gran_list:
        GRANULAR_TO_BROAD[_g] = _broad

# Seniority keyword patterns matched against job titles (lowercased).
# Each pattern maps to a seniority level. More specific patterns listed first.
SENIORITY_PATTERNS: List[Tuple[str, str, re.Pattern]] = [
    ("director", "director", re.compile(r"\bdirector\b", re.I)),
    ("head", "head", re.compile(r"\bhead of\b|\bhead\b", re.I)),
    ("vp", "vp", re.compile(r"\bvp\b|\bvice president\b", re.I)),
    ("principal", "principal", re.compile(r"\bprincipal\b", re.I)),
    ("staff", "staff", re.compile(r"\bstaff\b", re.I)),
    ("lead", "lead", re.compile(r"\blead\b", re.I)),
    ("senior", "senior", re.compile(r"\bsenior\b|\bsr\b|\bsr\.\b", re.I)),
    ("mid", "mid", re.compile(r"\bmid.level\b|\bmid\b|\bintermediate\b", re.I)),
    ("junior", "junior", re.compile(r"\bjunior\b|\bjr\b|\bjr\.\b", re.I)),
    ("entry", "entry", re.compile(r"\bentry.level\b|\bassociate\b", re.I)),
    ("intern", "intern", re.compile(r"\bintern\b|\binternship\b", re.I)),
]


def infer_seniority(title: str, description: str = "") -> str:
    """Infer seniority level from a job title (and optional description).

    Returns one of SENIORITY_LEVELS, defaulting to "mid" when no signal is
    found.
    """
    text = " ".join([title or "", description or ""]).lower()
    for _level, _label, _pat in SENIORITY_PATTERNS:
        if _pat.search(text):
            return _level
    return "mid"


def seniority_label(level: str) -> str:
    """Return the human-readable label for a seniority level."""
    return SENIORITY_LABELS.get(level, level.title())


def infer_role_family(category: str) -> str:
    """Return the role family for a granular category."""
    return CATEGORY_TO_FAMILY.get(category, "other")


def broad_category(granular: str) -> str:
    """Map a granular categorizer category to a broad aggregator category."""
    return GRANULAR_TO_BROAD.get(granular, "other")


def granular_categories_for(broad: str) -> List[str]:
    """Return all granular categories under a broad category."""
    return list(BROAD_TO_GRANULAR.get(broad, ["other"]))


def all_seniority_levels() -> List[Dict[str, str]]:
    """Return all seniority levels with labels, ordered junior -> senior."""
    return [
        {"level": level, "label": SENIORITY_LABELS.get(level, level.title())}
        for level in SENIORITY_LEVELS
    ]


def all_role_families() -> List[Dict[str, Any]]:
    """Return all role families with their granular categories."""
    return [
        {"family": family, "categories": cats}
        for family, cats in ROLE_FAMILIES.items()
    ]


__all__ = [
    "SENIORITY_LEVELS", "SENIORITY_RANK", "SENIORITY_LABELS",
    "ROLE_FAMILIES", "CATEGORY_TO_FAMILY", "BROAD_TO_GRANULAR",
    "GRANULAR_TO_BROAD",
    "infer_seniority", "seniority_label", "infer_role_family",
    "broad_category", "granular_categories_for",
    "all_seniority_levels", "all_role_families",
]
