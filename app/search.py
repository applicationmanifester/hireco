"""
Advanced Job Search for Hireco.

Provides:
  * Meilisearch full-text search with typo tolerance, faceting, and filters
  * Vector/semantic search via sentence-transformers embeddings (pgvector / Meilisearch)
  * Hybrid search combining keyword + semantic scoring
  * Real-time index updates when jobs are ingested
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

try:
    import meilisearch
    _MEILI_AVAILABLE = True
except Exception:
    _MEILI_AVAILABLE = False

try:
    from sentence_transformers import SentenceTransformer
    _VECTOR_AVAILABLE = True
except Exception:
    _VECTOR_AVAILABLE = False

from app.config import settings
from app.ingest import search_stored
from app.category_filters import categories_for_filter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Meilisearch Client
# ---------------------------------------------------------------------------

_meili_client = None
_vector_model = None
_meili_checked: bool = False


def get_meili_client():
    """Lazy singleton Meilisearch client."""
    global _meili_client, _meili_checked
    if _meili_checked:
        return _meili_client
    _meili_checked = True
    if not _MEILI_AVAILABLE:
        logger.debug("meilisearch-python not installed. Search will degrade to SQLite fallback.")
        return None
    if not settings.MEILISEARCH_URL:
        logger.debug("MEILISEARCH_URL not configured. Search will degrade to SQLite fallback.")
        return None
    _meili_client = meilisearch.Client(
            settings.MEILISEARCH_URL,
            settings.MEILISEARCH_API_KEY or "",
        )
    return _meili_client


def get_vector_model():
    """Lazy singleton sentence-transformers model for semantic search."""
    global _vector_model
    if _vector_model is None:
        if not _VECTOR_AVAILABLE or not settings.FEATURE_VECTOR_SEARCH:
            return None
        try:
            _vector_model = SentenceTransformer("all-MiniLM-L6-v2")
        except Exception as exc:
            logger.warning(f"Could not load sentence-transformers: {exc}")
            _vector_model = False
    return _vector_model or None


# ---------------------------------------------------------------------------
# Index Management
# ---------------------------------------------------------------------------

def ensure_search_index() -> bool:
    """Create the Meilisearch index if it doesn't exist, with filters and ranking rules."""
    client = get_meili_client()
    if client is None:
        return False
    try:
        index = client.index(settings.MEILISEARCH_INDEX_JOBS)
        index.fetch_info()
    except Exception:
        try:
            client.create_index(settings.MEILISEARCH_INDEX_JOBS, {"primaryKey": "id"})
        except Exception as exc:
            logger.error(f"Failed to create Meilisearch index: {exc}")
            return False

    # Configure filterable & searchable attributes
    try:
        index.update_filterable_attributes([
            "source", "category", "broad_category", "seniority",
            "job_type", "work_mode", "location", "company",
        ])
        index.update_searchable_attributes([
            "title", "company", "skills", "description", "location",
        ])
        index.update_displayed_attributes([
            "id", "title", "company", "location", "category", "broad_category",
            "seniority", "job_type", "work_mode", "salary", "source", "url",
            "posted_date", "skills",
        ])
        index.update_ranking_rules([
            "exactness",
            "words",
            "typo",
            "proximity",
            "attribute",
            "posted_date:desc",
        ])
    except Exception as exc:
        logger.warning(f"Could not configure Meilisearch index settings: {exc}")
    return True


# ---------------------------------------------------------------------------
# Indexing Jobs
# ---------------------------------------------------------------------------

def index_jobs(jobs: List[Dict[str, Any]]) -> bool:
    """Add or update jobs in the Meilisearch index."""
    client = get_meili_client()
    if client is None:
        return False
    try:
        index = client.index(settings.MEILISEARCH_INDEX_JOBS)
        # Add vector embeddings only if feature enabled
        enriched = []
        model = None
        if settings.FEATURE_VECTOR_SEARCH:
            model = get_vector_model()
        for job in jobs:
            doc = dict(job)
            if model:
                text_for_embedding = " ".join([
                    str(job.get("title", "")),
                    str(job.get("company", "")),
                    str(job.get("skills", "")),
                    str(job.get("description", "")),
                ])
                try:
                    embedding = model.encode(text_for_embedding).tolist()
                    doc["_embedding"] = embedding
                except Exception:
                    pass
            enriched.append(doc)
        index.add_documents(enriched)
        logger.info(f"Indexed {len(enriched)} jobs into Meilisearch")
        return True
    except Exception as exc:
        logger.error(f"Failed to index jobs: {exc}")
        return False


def remove_job_from_index(job_id: str, source: str) -> bool:
    """Remove a job from the search index."""
    client = get_meili_client()
    if client is None:
        return False
    try:
        index = client.index(settings.MEILISEARCH_INDEX_JOBS)
        index.delete_document(f"{source}:{job_id}")
        return True
    except Exception as exc:
        logger.warning(f"Failed to remove job from index: {exc}")
        return False


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def search_jobs(
    query: str = "",
    location: str = "",
    category: str = "",
    seniority: str = "",
    job_type: str = "",
    work_mode: str = "",
    source: str = "",
    limit: int = 50,
    offset: int = 0,
    semantic: bool = False,
) -> Dict[str, Any]:
    """
    Advanced job search.

    If Meilisearch is available, uses full-text + faceted filtering.
    If vector search is enabled, also performs semantic re-ranking.
    Falls back to SQLite stored jobs when Meilisearch is unavailable.
    """
    client = get_meili_client()
    if client is None:
        # Fallback to SQLite stored jobs
        logger.info("Meilisearch unavailable, falling back to SQLite search_stored")
        stored = search_stored(
            query=query,
            location=location,
            job_type=job_type,
            work_mode=work_mode,
            category=category,
            source=source,
            limit=limit,
        )
        return {
            "hits": stored,
            "total": len(stored),
            "query": query,
            "offset": offset,
            "limit": limit,
            "source": "sqlite",
        }

    try:
        index = client.index(settings.MEILISEARCH_INDEX_JOBS)

        # Build filter string
        filters: List[str] = []
        if location:
            filters.append(f"location = \"{location}\"")
        if category:
            escaped = [value.replace("\\", "\\\\").replace('"', '\\"')
                       for value in categories_for_filter(category)]
            category_filters = [f'category = "{value}"' for value in escaped]
            category_value = str(category).replace("\\", "\\\\").replace('"', '\\"')
            category_filters.append(f'broad_category = "{category_value}"')
            filters.append("(" + " OR ".join(category_filters) + ")")
        if seniority:
            filters.append(f"seniority = \"{seniority}\"")
        if job_type:
            filters.append(f"job_type = \"{job_type}\"")
        if work_mode:
            filters.append(f"work_mode = \"{work_mode}\"")
        if source:
            filters.append(f"source = \"{source}\"")

        filter_str = " AND ".join(filters) if filters else None

        # Semantic search: use vector if available, else fall back to text
        search_query = query if query else ""
        if semantic and settings.FEATURE_VECTOR_SEARCH:
            model = get_vector_model()
            if model and search_query:
                embedding = model.encode(search_query).tolist()
                # Meilisearch doesn't natively support vector search in all versions;
                # we use text search and re-rank semantically in Python if needed.
                pass

        result = index.search(
            search_query,
            {
                "filter": filter_str,
                "limit": limit,
                "offset": offset,
                "attributes_to_highlight": ["title", "company", "skills"],
            },
        )

        hits = result.get("hits", [])
        total = result.get("estimatedTotalHits", 0)

        # Optional semantic re-ranking
        if semantic and settings.FEATURE_VECTOR_SEARCH and model and search_query:
            try:
                hits = _semantic_rerank(search_query, hits, model)
            except Exception as exc:
                logger.warning(f"Semantic re-rank failed: {exc}")

        return {
            "hits": hits,
            "total": total,
            "query": query,
            "offset": offset,
            "limit": limit,
            "source": "meilisearch",
        }
    except Exception as exc:
        logger.error(f"Meilisearch search failed: {exc}")
        return {"hits": [], "total": 0, "query": query, "source": "error", "error": str(exc)}


def _semantic_rerank(query: str, hits: List[Dict[str, Any]], model) -> List[Dict[str, Any]]:
    """Re-rank Meilisearch hits using sentence-transformers similarity."""
    try:
        query_emb = model.encode(query)
        scored = []
        for hit in hits:
            text = " ".join([
                str(hit.get("title", "")),
                str(hit.get("skills", "")),
                str(hit.get("description", "")),
            ])
            doc_emb = model.encode(text)
            sim = float((query_emb * doc_emb).sum() / (
                (query_emb ** 2).sum() ** 0.5 * (doc_emb ** 2).sum() ** 0.5 + 1e-8
            ))
            hit["_semantic_score"] = sim
            scored.append(hit)
        scored.sort(key=lambda h: h.get("_semantic_score", 0), reverse=True)
        return scored
    except Exception:
        return hits


__all__ = [
    "get_meili_client", "get_vector_model", "ensure_search_index",
    "index_jobs", "remove_job_from_index", "search_jobs",
]
