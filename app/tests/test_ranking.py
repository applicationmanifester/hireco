"""Tests for the ranking engine (app/algorithms/ranking_v2.py)."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.algorithms.ranking_v2 import (
    compute_relevance_score,
    compute_composite_score,
    normalize_salary,
)


def test_compute_relevance_score_basic():
    job = {
        "title": "Python Developer",
        "description": "We are hiring a Python developer with Django experience.",
        "skills": ["python", "django"],
    }
    query = "python developer"
    score = compute_relevance_score(job, query)
    assert 0.0 <= score <= 1.0
    assert score > 0.5, f"Expected high relevance for matching query, got {score}"


def test_compute_relevance_score_no_match():
    job = {
        "title": "Accountant",
        "description": "Looking for an experienced accountant.",
        "skills": ["excel", "quickbooks"],
    }
    query = "python developer"
    score = compute_relevance_score(job, query)
    assert 0.0 <= score <= 1.0
    assert score < 0.5, f"Expected low relevance for non-matching query, got {score}"


def test_normalize_salary_lpa():
    """India LPA salary normalization."""
    assert normalize_salary("12 LPA") == 1200000
    assert normalize_salary("5.5 LPA") == 550000
    assert normalize_salary("1 LPA") == 100000


def test_normalize_salary_usd():
    assert normalize_salary("$120,000") == 120000
    assert normalize_salary("85000") == 85000


def test_composite_score_structure():
    job = {
        "title": "Software Engineer",
        "description": "Python and React developer needed.",
        "skills": ["python", "react"],
        "salary_raw": "15 LPA",
        "posted_days_ago": 2,
        "source": "indeed",
    }
    result = compute_composite_score(job, query="python")
    assert "relevance" in result
    assert "composite" in result
    assert 0.0 <= result["composite"] <= 1.0
