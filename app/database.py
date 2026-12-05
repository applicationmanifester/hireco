"""
Hireco Unified Database Layer
=============================

Single source of truth for all data access.
Re-exports everything from app.dependencies so that legacy imports
`from app.database import ...` continue to work.
"""
from __future__ import annotations

from app.dependencies import (
    Base,
    engine,
    SessionLocal,
    get_db,
    get_db_context,
    init_db,
)

__all__ = ["Base", "engine", "SessionLocal", "get_db", "get_db_context", "init_db"]
