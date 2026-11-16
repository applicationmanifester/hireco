"""
Company Reviews & Ratings for Hireco.
"""
import os
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/reviews", tags=["reviews"])

_DB_PATH_RV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "hireco.db",
)


@contextmanager
def _db_conn_rv():
    conn = sqlite3.connect(_DB_PATH_RV)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_reviews_tables():
    with _db_conn_rv() as conn:
        conn.executescript(
            """
CREATE TABLE IF NOT EXISTS company_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    rating REAL NOT NULL CHECK(rating >= 1 AND rating <= 5),
    title TEXT,
    pros TEXT,
    cons TEXT,
    advice_to_management TEXT,
    job_title TEXT,
    employment_status TEXT,
    is_anonymous INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    is_verified INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reviews_company ON company_reviews(company_name);
CREATE TABLE IF NOT EXISTS review_helpful_votes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(review_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_votes_review ON review_helpful_votes(review_id);
"""
        )
        conn.commit()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReviewCreate(BaseModel):
    company_name: str
    rating: float = Field(ge=1, le=5)
    title: Optional[str] = None
    pros: Optional[str] = None
    cons: Optional[str] = None
    advice_to_management: Optional[str] = None
    job_title: Optional[str] = None
    employment_status: Optional[str] = None
    is_anonymous: bool = False


class ReviewResponse(BaseModel):
    id: int
    company_name: str
    rating: float
    title: Optional[str] = None
    pros: Optional[str] = None
    cons: Optional[str] = None
    created_at: str
    is_anonymous: bool


@router.post("")
async def create_review(rev: ReviewCreate):
    now = _utcnow()
    with _db_conn_rv() as conn:
        cur = conn.execute(
            "INSERT INTO company_reviews (company_name,user_id,rating,title,pros,cons,advice_to_management,job_title,employment_status,is_anonymous,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                rev.company_name,
                1,
                rev.rating,
                rev.title,
                rev.pros,
                rev.cons,
                rev.advice_to_management,
                rev.job_title,
                rev.employment_status,
                1 if rev.is_anonymous else 0,
                now,
                now,
            ),
        )
        rid = cur.lastrowid
        conn.commit()
        return {
            "id": rid,
            "company_name": rev.company_name,
            "rating": rev.rating,
            "title": rev.title,
            "pros": rev.pros,
            "cons": rev.cons,
            "created_at": now,
            "is_anonymous": rev.is_anonymous,
        }