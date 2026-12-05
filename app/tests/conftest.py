"""Pytest configuration and shared fixtures."""

import os

# Ensure test environment variables are set before app imports
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_hireco.db")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MEILISEARCH_URL", "http://localhost:7700")
os.environ.setdefault("MEILISEARCH_API_KEY", "masterKey")

pytest_plugins = []
