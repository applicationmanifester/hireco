"""Tests for deduplication service."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.scrapers.dedup_service import is_duplicate, normalize_job_key


def test_normalize_job_key():
    key1 = normalize_job_key("Python Dev", "Acme Corp", "Bangalore")
    key2 = normalize_job_key("python dev", "acme corp", "bangalore")
    assert key1 == key2


def test_is_duplicate_true():
    seen = {"abc123"}
    assert is_duplicate("ABC123", seen) is True


def test_is_duplicate_false():
    seen = {"abc123"}
    assert is_duplicate("xyz789", seen) is False
