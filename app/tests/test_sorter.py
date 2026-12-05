"""Tests for the multi-objective sorter (app/algorithms/sorter.py)."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.algorithms.sorter import sort_jobs


def test_sort_jobs_recency_first():
    jobs = [
        {"id": "1", "title": "Old Job", "posted_days_ago": 30, "salary_raw": "10 LPA"},
        {"id": "2", "title": "New Job", "posted_days_ago": 1, "salary_raw": "5 LPA"},
    ]
    sorted_jobs = sort_jobs(jobs, sort_by="recency")
    assert sorted_jobs[0]["id"] == "2"


def test_sort_jobs_salary_first():
    jobs = [
        {"id": "1", "title": "Low Pay", "posted_days_ago": 5, "salary_raw": "5 LPA"},
        {"id": "2", "title": "High Pay", "posted_days_ago": 5, "salary_raw": "25 LPA"},
    ]
    sorted_jobs = sort_jobs(jobs, sort_by="salary")
    assert sorted_jobs[0]["id"] == "2"


def test_sort_jobs_empty():
    assert sort_jobs([], sort_by="recency") == []
