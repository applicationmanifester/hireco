"""SQLAlchemy models for Alembic migrations.

All models are registered on the shared Base from app.dependencies
so that init_db() and Alembic can create tables consistently.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (  # noqa: F401
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.dependencies import Base


class User(Base):
    """Application user account."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=True)
    role = Column(String(50), default="jobseeker", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    avatar_url = Column(String(500), nullable=True)
    provider = Column(String(50), default="email", nullable=False)
    headline = Column(String(255), nullable=True)
    skills = Column(Text, nullable=True)
    location = Column(String(255), nullable=True)
    bio = Column(Text, nullable=True)
    github_url = Column(String(500), nullable=True)
    linkedin_url = Column(String(500), nullable=True)
    twitter_url = Column(String(500), nullable=True)
    portfolio_url = Column(String(500), nullable=True)
    availability = Column(String(50), default="open", nullable=True)
    salary_min = Column(Integer, default=0, nullable=True)
    salary_max = Column(Integer, default=0, nullable=True)
    salary_currency = Column(String(10), default="INR", nullable=True)
    preferred_locations = Column(Text, nullable=True)
    preferred_job_types = Column(Text, nullable=True)
    preferred_work_modes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_login_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class Job(Base):
    """Job listing."""
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    location = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    skills = Column(Text, nullable=True)
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    salary_currency = Column(String(10), default="INR", nullable=True)
    job_type = Column(String(50), default="full-time", nullable=True)
    work_mode = Column(String(50), default="onsite", nullable=True)
    seniority_level = Column(String(50), nullable=True)
    category = Column(String(100), nullable=True)
    source = Column(String(100), nullable=True)
    source_url = Column(String(500), nullable=True)
    status = Column(String(50), default="active", nullable=False)
    posted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
