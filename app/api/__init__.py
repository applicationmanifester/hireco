"""API router package for Hireco.

Exposes modular FastAPI routers:
- jobs: Job search, detail, posting, export
- admin: Platform admin telemetry and moderation
- ingest: Scraper orchestration and status
- companies: Company profiles and members
- search: Full-text search via Meilisearch
"""

from fastapi import APIRouter

# Each sub-router is registered in main.py via include_router()
__all__ = [
    "jobs_router",
    "admin_router",
    "ingest_router",
    "companies_router",
    "search_router",
]
