"""Embedding utilities for semantic matching."""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
import threading
from functools import lru_cache
from typing import List

import numpy as np

logger = logging.getLogger(__name__)

# Embedding dimension (using sentence-transformers compatible size)
EMBEDDING_DIM = 384

# Cache directory
CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "embedding_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

# Simple deterministic hash-based embeddings for offline/testing
# In production, replace with sentence-transformers or OpenAI embeddings
_embedding_cache: dict = {}
_cache_lock = threading.Lock()


def _deterministic_embedding(text: str) -> np.ndarray:
    """Generate deterministic pseudo-embedding from text hash.
    Used for testing/offline. Replace with real model in production."""
    # Create multiple hash seeds for dimensionality
    hashes = []
    for i in range(EMBEDDING_DIM // 8):
        h = hashlib.md5(f"{text}|{i}".encode()).digest()
        hashes.extend(h)
    
    # Normalize to unit sphere
    vec = np.array(hashes[:EMBEDDING_DIM], dtype=np.float32) / 255.0 - 0.5
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec = vec / norm
    return vec


def embed_text(text: str) -> np.ndarray:
    """Get embedding for a single text."""
    if not text or not text.strip():
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)
    
    text = text.strip()
    
    with _cache_lock:
        if text in _embedding_cache:
            return _embedding_cache[text].copy()
        
        emb = _deterministic_embedding(text)
        _embedding_cache[text] = emb.copy()
        return emb


def embed_batch(texts: List[str]) -> List[np.ndarray]:
    """Get embeddings for multiple texts."""
    return [embed_text(t) for t in texts]


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Compute cosine similarity between two vectors."""
    if a.shape != b.shape:
        return 0.0
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def embed_job(job: dict) -> np.ndarray:
    """Create unified embedding for a job posting."""
    parts = []
    if job.get('title'):
        parts.append(job['title'])
    if job.get('company'):
        parts.append(job['company'])
    if job.get('skills'):
        skills = job['skills']
        if isinstance(skills, str):
            parts.append(skills)
        elif isinstance(skills, (list, set)):
            parts.append(' '.join(str(s) for s in skills))
    if job.get('description'):
        parts.append(job['description'][:500])
    
    text = ' '.join(parts)
    return embed_text(text)


def save_cache():
    """Persist embedding cache to disk."""
    cache_path = os.path.join(CACHE_DIR, "embeddings.pkl")
    with _cache_lock:
        with open(cache_path, 'wb') as f:
            pickle.dump(_embedding_cache, f)


def load_cache():
    """Load embedding cache from disk."""
    global _embedding_cache
    cache_path = os.path.join(CACHE_DIR, "embeddings.pkl")
    if os.path.exists(cache_path):
        with open(cache_path, 'rb') as f:
            _embedding_cache = pickle.load(f)
        logger.info(f"Loaded {len(_embedding_cache)} cached embeddings")

# Load on import
load_cache()
