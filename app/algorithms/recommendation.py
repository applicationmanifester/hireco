"""
Hybrid job recommendation engine.

Combines:
  * Content-based filtering (user skills/seniority/location vs job features)
  * Collaborative filtering (item-item similarity from user-job interactions:
    saves, applies, views, saves)
  * Popularity boost (trending jobs)

Designed for cold-start: new users get content-based; active users get
collaborative boost. Falls back gracefully without scikit-learn.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# Interaction weights (higher = stronger signal)
INTERACTION_WEIGHTS = {
    "apply": 5.0,
    "save": 3.0,
    "track": 2.0,
    "view": 1.0,
    "share": 2.0,
}


class HybridRecommender:
    """
    Hybrid job recommender.

    Maintains a user-item interaction matrix in memory. For production,
    persist interactions to a database and rebuild the matrix periodically.
    """

    def __init__(self, interaction_weights: Optional[Dict[str, float]] = None):
        self.interaction_weights = dict(INTERACTION_WEIGHTS)
        if interaction_weights:
            self.interaction_weights.update(interaction_weights)

        # user_id -> {job_id -> weight}
        self.user_interactions: Dict[str, Dict[str, float]] = defaultdict(dict)
        # job_id -> set of user_ids who interacted
        self.job_users: Dict[str, Set[str]] = defaultdict(set)
        # job_id -> interaction count (for popularity)
        self.job_popularity: Dict[str, float] = defaultdict(float)
        # item-item similarity cache
        self._item_similarity: Dict[str, Dict[str, float]] = {}
        self._sim_dirty = True

    # ------------------------------------------------------------------
    # Interaction recording
    # ------------------------------------------------------------------

    def record_interaction(
        self,
        user_id: str,
        job_id: str,
        action: str = "view",
        weight: Optional[float] = None,
    ) -> None:
        """Record a user-job interaction."""
        w = weight if weight is not None else self.interaction_weights.get(action, 1.0)
        self.user_interactions[user_id][job_id] = (
            self.user_interactions[user_id].get(job_id, 0.0) + w
        )
        self.job_users[job_id].add(user_id)
        self.job_popularity[job_id] += w
        self._sim_dirty = True

    def record_batch(
        self, interactions: List[Tuple[str, str, str, Optional[float]]]
    ) -> None:
        """Bulk record interactions: [(user_id, job_id, action, weight?), ...]."""
        for user_id, job_id, action, weight in interactions:
            self.record_interaction(user_id, job_id, action, weight)

    # ------------------------------------------------------------------
    # Item-item similarity (cosine on interaction vectors)
    # ------------------------------------------------------------------

    def _compute_item_similarity(self) -> None:
        """Build cosine similarity matrix between jobs based on shared users."""
        if not self._sim_dirty and self._item_similarity:
            return
        # Build user->set of jobs for inverse index
        user_jobs: Dict[str, Set[str]] = defaultdict(set)
        for user_id, jobs in self.user_interactions.items():
            for job_id in jobs:
                user_jobs[user_id].add(job_id)

        job_ids = list(self.job_users.keys())
        sim: Dict[str, Dict[str, float]] = defaultdict(dict)

        for i, j1 in enumerate(job_ids):
            users_j1 = self.job_users[j1]
            sim[j1][j1] = 1.0
            for j2 in job_ids[i + 1 :]:
                users_j2 = self.job_users[j2]
                if not users_j1 or not users_j2:
                    continue
                intersection = len(users_j1 & users_j2)
                union = len(users_j1 | users_j2)
                if union == 0:
                    continue
                cosine = intersection / math.sqrt(len(users_j1) * len(users_j2))
                if cosine > 0.05:  # threshold to keep matrix sparse
                    sim[j1][j2] = cosine
                    sim[j2][j1] = cosine
        self._item_similarity = dict(sim)
        self._sim_dirty = False

    # ------------------------------------------------------------------
    # Recommendation
    # ------------------------------------------------------------------

    def recommend_for_user(
        self,
        user_id: str,
        candidate_jobs: List[Dict[str, Any]],
        content_scores: Optional[Dict[str, float]] = None,
        collab_weight: float = 0.4,
        content_weight: float = 0.4,
        popularity_weight: float = 0.2,
        top_k: Optional[int] = None,
        exclude_interacted: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Recommend jobs for a user.

        Args:
            user_id: target user
            candidate_jobs: jobs to rank
            content_scores: precomputed content-based scores {job_id: 0-1}
            collab_weight: weight for collaborative filtering
            content_weight: weight for content-based score
            popularity_weight: weight for popularity
            top_k: return top N
            exclude_interacted: hide jobs the user already interacted with
        """
        if not candidate_jobs:
            return []

        self._compute_item_similarity()

        # Normalize popularity
        max_pop = max(self.job_popularity.values()) if self.job_popularity else 1.0
        user_jobs = self.user_interactions.get(user_id, {})
        interacted = set(user_jobs.keys())

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for job in candidate_jobs:
            job_id = str(job.get("id", ""))
            if exclude_interacted and job_id in interacted:
                continue

            # Content score
            c_score = content_scores.get(job_id, 0.5) if content_scores else 0.5

            # Collaborative score: weighted average of similarities to jobs
            # the user has interacted with
            collab_score = 0.0
            if user_jobs and self._item_similarity:
                total_w = 0.0
                sim_sum = 0.0
                for interacted_job_id, interaction_w in user_jobs.items():
                    sim = self._item_similarity.get(job_id, {}).get(interacted_job_id, 0.0)
                    if sim > 0:
                        sim_sum += sim * interaction_w
                        total_w += interaction_w
                if total_w > 0:
                    collab_score = sim_sum / total_w

            # Popularity score
            pop_score = self.job_popularity.get(job_id, 0.0) / max_pop

            composite = (
                collab_weight * collab_score
                + content_weight * c_score
                + popularity_weight * pop_score
            )
            job = dict(job)
            job["_rec_score"] = round(composite, 4)
            job["_rec_breakdown"] = {
                "collaborative": round(collab_score, 4),
                "content": round(c_score, 4),
                "popularity": round(pop_score, 4),
            }
            scored.append((composite, job))

        scored.sort(key=lambda x: x[0], reverse=True)
        ranked = [item[1] for item in scored]
        if top_k is not None:
            ranked = ranked[:top_k]
        return ranked

    def similar_jobs(
        self, job_id: str, top_k: int = 10
    ) -> List[Tuple[str, float]]:
        """Return similar job IDs with similarity scores."""
        self._compute_item_similarity()
        sims = self._item_similarity.get(job_id, {})
        sorted_sims = sorted(sims.items(), key=lambda x: x[1], reverse=True)
        return sorted_sims[:top_k]


# Module-level singleton
_default_recommender: Optional[HybridRecommender] = None


def get_default_recommender() -> HybridRecommender:
    global _default_recommender
    if _default_recommender is None:
        _default_recommender = HybridRecommender()
    return _default_recommender


def recommend_jobs(
    user_id: str,
    candidate_jobs: List[Dict[str, Any]],
    content_scores: Optional[Dict[str, float]] = None,
    top_k: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Convenience: recommend using default recommender."""
    rec = get_default_recommender()
    return rec.recommend_for_user(
        user_id=user_id,
        candidate_jobs=candidate_jobs,
        content_scores=content_scores,
        top_k=top_k,
    )


__all__ = [
    "HybridRecommender",
    "INTERACTION_WEIGHTS",
    "get_default_recommender",
    "recommend_jobs",
]
