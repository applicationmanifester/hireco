"""Vector embedding utilities for semantic job search.

Provides lightweight embedding generation and similarity search
using sentence-transformers (CPU-optimized) or fallback to TF-IDF.
"""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
import threading
from functools import lru_cache
from typing import List, Dict, Any, Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)

# Model configuration - use small, fast model for CPU inference
EMBEDDING_MODEL_NAME = os.environ.get("HIRECO_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = 384  # all-MiniLM-L6-v2 dimension
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "embeddings_cache")

os.makedirs(CACHE_DIR, exist_ok=True)

_model = None
_model_lock = threading.Lock()
_tokenizer = None


def _get_model():
    """Lazy-load the sentence transformer model."""
    global _model, _tokenizer
    if _model is not None:
        return _model, _tokenizer
    
    with _model_lock:
        if _model is not None:
            return _model, _tokenizer
        
        try:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(EMBEDDING_MODEL_NAME)
            _model.max_seq_length = 256
            logger.info(f"Loaded embedding model: {EMBEDDING_MODEL_NAME}")
        except Exception as e:
            logger.warning(f"Could not load sentence-transformers: {e}. Using TF-IDF fallback.")
            _model = None
            _tokenizer = None
        return _model, _tokenizer


def _get_tfidf_vectorizer():
    """Get or create TF-IDF vectorizer as fallback."""
    global _tfidf_vectorizer, _tfidf_fitted
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
    except Exception:
        return None
    
    if not hasattr(_get_tfidf_vectorizer, '_vectorizer'):
        _get_tfidf_vectorizer._vectorizer = TfidfVectorizer(
            max_features=5000,
            ngram_range=(1, 2),
            stop_words='english',
            lowercase=True,
            sublinear_tf=True
        )
        _get_tfidf_vectorizer._fitted = False
    return _get_tfidf_vectorizer._vectorizer, _get_tfidf_vectorizer._fitted


def _cache_key(text: str) -> str:
    """Generate cache key for text."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _load_cached_embedding(key: str) -> Optional[np.ndarray]:
    """Load embedding from disk cache."""
    path = os.path.join(CACHE_DIR, f"{key}.npy")
    if os.path.exists(path):
        try:
            return np.load(path)
        except Exception:
            pass
    return None


def _save_cached_embedding(key: str, embedding: np.ndarray) -> None:
    """Save embedding to disk cache."""
    path = os.path.join(CACHE_DIR, f"{key}.npy")
    try:
        np.save(path, embedding)
    except Exception:
        pass


def embed_text(text: str) -> np.ndarray:
    """Generate embedding for a single text."""
    if not text or not text.strip():
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)
    
    key = _cache_key(text)
    cached = _load_cached_embedding(key)
    if cached is not None:
        return cached
    
    model, _ = _get_model()
    if model is not None:
        embedding = model.encode(text, convert_to_numpy=True, normalize_embeddings=True)
        _save_cached_embedding(key, embedding)
        return embedding
    
    # TF-IDF fallback
    vectorizer, fitted = _get_tfidf_vectorizer()
    if vectorizer is None:
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)
    
    if not fitted:
        # Fit on a dummy corpus to initialize vocabulary
        vectorizer.fit([text])
        _get_tfidf_vectorizer._fitted = True
    
    tfidf_vec = vectorizer.transform([text]).toarray()[0]
    # Pad or truncate to EMBEDDING_DIM
    if len(tfidf_vec) < EMBEDDING_DIM:
        tfidf_vec = np.pad(tfidf_vec, (0, EMBEDDING_DIM - len(tfidf_vec)))
    else:
        tfidf_vec = tfidf_vec[:EMBEDDING_DIM]
    
    # Normalize
    norm = np.linalg.norm(tfidf_vec)
    if norm > 0:
        tfidf_vec = tfidf_vec / norm
    
    _save_cached_embedding(key, tfidf_vec.astype(np.float32))
    return tfidf_vec.astype(np.float32)


def embed_batch(texts: List[str], batch_size: int = 32) -> List[np.ndarray]:
    """Generate embeddings for multiple texts efficiently."""
    if not texts:
        return []
    
    model, _ = _get_model()
    if model is not None:
        embeddings = model.encode(texts, batch_size=batch_size, 
                                   convert_to_numpy=True, normalize_embeddings=True,
                                   show_progress_bar=False)
        # Cache each
        for text, emb in zip(texts, embeddings):
            _save_cached_embedding(_cache_key(text), emb)
        return list(embeddings)
    
    # TF-IDF fallback - process one by one
    return [embed_text(t) for t in texts]


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Compute cosine similarity between two normalized vectors."""
    return float(np.dot(a, b))


def embed_job(job: Dict[str, Any]) -> np.ndarray:
    """Create a composite embedding for a job posting."""
    # Weighted combination of fields
    title = job.get('title', '')
    company = job.get('company', '')
    skills = job.get('skills', '')
    description = job.get('description', '')[:500]  # truncate
    location = job.get('location', '')
    
    # Build composite text with field weights via repetition
    parts = []
    parts.extend([title] * 3)      # title weight: 3
    parts.extend([skills] * 2)     # skills weight: 2
    parts.append(description)      # description weight: 1
    parts.append(company)          # company weight: 1
    parts.append(location)         # location weight: 1
    
    composite = ' '.join(filter(None, parts))
    return embed_text(composite)


def embed_query(query: str) -> np.ndarray:
    """Embed a search query."""
    return embed_text(query)


def semantic_similarity(job: Dict[str, Any], query: str) -> float:
    """Compute semantic similarity between job and query."""
    job_emb = embed_job(job)
    query_emb = embed_query(query)
    return cosine_similarity(job_emb, query_emb)


def rank_by_semantic_similarity(jobs: List[Dict[str, Any]], query: str, top_k: int = None) -> List[Tuple[Dict[str, Any], float]]:
    """Rank jobs by semantic similarity to query."""
    if not jobs or not query:
        return [(j, 0.0) for j in jobs]
    
    query_emb = embed_query(query)
    job_embeddings = [embed_job(j) for j in jobs]
    
    scores = [cosine_similarity(job_emb, query_emb) for job_emb in job_embeddings]
    
    ranked = list(zip(jobs, scores))
    ranked.sort(key=lambda x: x[1], reverse=True)
    
    if top_k:
        ranked = ranked[:top_k]
    return ranked


class EmbeddingIndex:
    """Simple in-memory vector index for fast similarity search."""
    
    def __init__(self):
        self.embeddings: Dict[str, np.ndarray] = {}
        self.metadata: Dict[str, Dict] = {}
        self._lock = threading.Lock()
    
    def add(self, job_id: str, embedding: np.ndarray, metadata: Dict = None):
        with self._lock:
            self.embeddings[job_id] = embedding
            self.metadata[job_id] = metadata or {}
    
    def search(self, query_embedding: np.ndarray, top_k: int = 10, 
               filter_fn=None) -> List[Tuple[str, float, Dict]]:
        """Search for most similar embeddings."""
        with self._lock:
            if not self.embeddings:
                return []
            
            job_ids = list(self.embeddings.keys())
            embeddings = np.stack([self.embeddings[jid] for jid in job_ids])
            
            # Compute all similarities at once
            similarities = embeddings @ query_embedding
            
            # Get top-k indices
            top_indices = np.argpartition(similarities, -top_k)[-top_k:]
            top_indices = top_indices[np.argsort(similarities[top_indices])[::-1]]
            
            results = []
            for idx in top_indices:
                job_id = job_ids[idx]
                score = float(similarities[idx])
                meta = self.metadata.get(job_id, {})
                if filter_fn and not filter_fn(meta):
                    continue
                results.append((job_id, score, meta))
            
            return results
    
    def remove(self, job_id: str):
        with self._lock:
            self.embeddings.pop(job_id, None)
            self.metadata.pop(job_id, None)
    
    def clear(self):
        with self._lock:
            self.embeddings.clear()
            self.metadata.clear()
    
    def __len__(self):
        return len(self.embeddings)


# Global index instance
_global_index = EmbeddingIndex()

def get_global_index() -> EmbeddingIndex:
    return _global_index


def index_jobs(jobs: List[Dict[str, Any]]) -> int:
    """Index a batch of jobs into the global embedding index."""
    count = 0
    for job in jobs:
        job_id = job.get('id') or job.get('uid')
        if not job_id:
            continue
        embedding = embed_job(job)
        _global_index.add(job_id, embedding, {
            'title': job.get('title', ''),
            'company': job.get('company', ''),
            'source': job.get('source', ''),
        })
        count += 1
    return count


def semantic_search(query: str, top_k: int = 20, filter_fn=None) -> List[Dict[str, Any]]:
    """Search indexed jobs semantically."""
    query_emb = embed_query(query)
    results = _global_index.search(query_emb, top_k=top_k, filter_fn=filter_fn)
    return [{'id': jid, 'score': score, **meta} for jid, score, meta in results]
