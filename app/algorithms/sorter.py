"""Re-export sort_jobs from app.sorter for backward-compatible imports.

tests import `from app.algorithms.sorter import sort_jobs`; this module
re-exports the implementation from app.sorter so both paths work.
"""

from app.sorter import sort_jobs, compute_scores, SOURCE_QUALITY  # noqa: F401

__all__ = ["sort_jobs", "compute_scores", "SOURCE_QUALITY"]
