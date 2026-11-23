"""
Advanced SQLAlchemy models for Hireco enterprise features.

These models complement the existing SQLite db.py and are designed to work
with PostgreSQL + pgvector in production. In development they fall back to
SQLite where vector columns degrade to TEXT.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, List
import uuid

from sqlalchemy import (
    String, Text, Integer, Boolean, DateTime, ForeignKey, Index,
    UniqueConstraint, CheckConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Advanced Messaging Models
# ---------------------------------------------------------------------------

class MessagingPresence(Base):
    """Real-time user presence for WebSocket messaging."""
    __tablename__ = "messaging_presence"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="online", nullable=False)  # online, away, busy, offline
    last_seen: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, nullable=False)
    socket_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, onupdate=utcnow)


class MessageAttachment(Base):
    """File attachments for direct messages (resumes, portfolios, etc.)."""
    __tablename__ = "message_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id: Mapped[str] = mapped_column(String(36), ForeignKey("direct_messages.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_url: Mapped[str] = mapped_column(Text, nullable=False)  # S3 / R2 URL
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)


class MessageReceipt(Base):
    """Read / delivered receipts for messages."""
    __tablename__ = "message_receipts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id: Mapped[str] = mapped_column(String(36), ForeignKey("direct_messages.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    receipt_type: Mapped[str] = mapped_column(String(20), nullable=False)  # delivered, read
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)

    __table_args__ = (
        UniqueConstraint("message_id", "user_id", "receipt_type", name="uq_message_user_receipt"),
        Index("idx_msg_receipts_user_type", "user_id", "receipt_type"),
    )


# ---------------------------------------------------------------------------
# Advanced Auth Models
# ---------------------------------------------------------------------------

class RefreshToken(Base):
    """JWT refresh tokens with rotation support."""
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)
    device_info: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)

    __table_args__ = (
        Index("idx_refresh_tokens_user", "user_id"),
        Index("idx_refresh_tokens_hash", "token_hash"),
    )


class UserSession(Base):
    """Active user sessions for revocation and audit."""
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    access_token_jti: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    refresh_token_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)
    last_activity: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, onupdate=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class WebAuthnCredential(Base):
    """WebAuthn / passkey credentials for passwordless auth."""
    __tablename__ = "webauthn_credentials"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_used: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)
    device_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index("idx_webauthn_user", "user_id"),
    )


# ---------------------------------------------------------------------------
# Job Search & Vector Models
# ---------------------------------------------------------------------------

class JobSearchIndex(Base):
    """Materialized search index for full-text + vector search."""
    __tablename__ = "job_search_index"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    job_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    broad_category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    seniority: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    skills_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # pgvector column for semantic search (degrades to TEXT on SQLite)
    embedding: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    posted_date: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        Index("idx_job_search_source", "source"),
        Index("idx_job_search_category", "category"),
        Index("idx_job_search_seniority", "seniority"),
        Index("idx_job_search_posted", "posted_date"),
    )


class UserEmbedding(Base):
    """Cached user profile embeddings for semantic matching."""
    __tablename__ = "user_embeddings"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    embedding: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    skills_vector: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# Distributed Scraping Task Models
# ---------------------------------------------------------------------------

class ScrapeTask(Base):
    """Distributed scrape task tracking (Celery)."""
    __tablename__ = "scrape_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    task_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending, running, completed, failed
    jobs_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_new: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)

    __table_args__ = (
        Index("idx_scrape_tasks_source_status", "source", "status"),
        Index("idx_scrape_tasks_created", "created_at"),
    )


# ---------------------------------------------------------------------------
# Employer API Models
# ---------------------------------------------------------------------------

class EmployerAPIKey(Base):
    """Employer API keys for direct job posting."""
    __tablename__ = "employer_api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rate_limit_per_hour: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    rate_limit_per_day: Mapped[int] = mapped_column(Integer, default=1000, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)

    __table_args__ = (
        Index("idx_employer_api_keys_hash", "key_hash"),
        Index("idx_employer_api_keys_active", "is_active"),
    )


class EmployerAPIRequest(Base):
    """Rate limit tracking for employer API requests."""
    __tablename__ = "employer_api_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employer_api_keys.id", ondelete="CASCADE"), index=True, nullable=False)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=utcnow, index=True)

    __table_args__ = (
        Index("idx_employer_api_requests_employer_time", "employer_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# Engine & Session Factory
# ---------------------------------------------------------------------------

_engine = None
_SessionLocal = None


def get_engine():
    """Get or create the SQLAlchemy engine."""
    global _engine
    if _engine is None:
        connect_args = {}
        if settings.DATABASE_URL.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
        _engine = create_engine(
            settings.DATABASE_URL,
            pool_size=settings.DATABASE_POOL_SIZE,
            max_overflow=settings.DATABASE_MAX_OVERFLOW,
            connect_args=connect_args,
            pool_pre_ping=True,
        )
    return _engine


def get_session_local():
    """Get or create the session factory."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=get_engine(),
        )
    return _SessionLocal


def init_advanced_db():
    """Create all advanced tables (idempotent)."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)


__all__ = [
    "Base", "utcnow", "get_engine", "get_session_local", "init_advanced_db",
    "MessagingPresence", "MessageAttachment", "MessageReceipt",
    "RefreshToken", "UserSession", "WebAuthnCredential",
    "JobSearchIndex", "UserEmbedding", "ScrapeTask",
    "EmployerAPIKey", "EmployerAPIRequest",
]
