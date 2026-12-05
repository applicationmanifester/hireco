"""
Hireco Advanced Configuration - Pydantic Settings.

Centralized, environment-driven configuration for all advanced features:
  * Database (SQLite dev / PostgreSQL prod)
  * Redis (caching, sessions, Celery broker, WebSocket pub/sub)
  * Meilisearch / Elasticsearch (full-text + vector search)
  * WebAuthn / OAuth2 / JWT rotation (advanced auth)
  * Celery (distributed scraping & ingestion tasks)
  * S3 / R2 (file attachments, resumes)
  * WebSocket (real-time messaging, presence, typing)
"""
from __future__ import annotations

import secrets
from typing import List, Optional, Any
from pydantic import Field, field_validator, model_validator, ConfigDict
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    model_config = ConfigDict(extra='allow', env_file='.env', env_file_encoding='utf-8')
    # ------------------------------------------------------------------ App
    APP_NAME: str = "Hireco"
    APP_ENV: str = Field("development", env="APP_ENV")  # development, staging, production
    DEBUG: bool = Field(False, env="DEBUG")

    @field_validator("DEBUG", mode="before")
    @classmethod
    def parse_debug_flag(cls, v: Any) -> bool:
        if isinstance(v, str):
            return v.lower() in ("true", "1", "yes", "t", "debug", "dev")
        return bool(v)
    SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(32), env="SECRET_KEY")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(30, env="ACCESS_TOKEN_EXPIRE_MINUTES")
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(7, env="REFRESH_TOKEN_EXPIRE_DAYS")

    # ------------------------------------------------------------------ Database
    DATABASE_URL: str = Field("sqlite:///hireco.db", env="DATABASE_URL")
    DATABASE_POOL_SIZE: int = Field(20, env="DATABASE_POOL_SIZE")
    DATABASE_MAX_OVERFLOW: int = Field(40, env="DATABASE_MAX_OVERFLOW")

    # ------------------------------------------------------------------ Redis
    REDIS_URL: str = Field("redis://localhost:6379/0", env="REDIS_URL")
    REDIS_CACHE_TTL: int = Field(300, env="REDIS_CACHE_TTL")
    REDIS_SESSION_TTL: int = Field(86400, env="REDIS_SESSION_TTL")

    # ------------------------------------------------------------------ Search
    MEILISEARCH_URL: Optional[str] = Field(None, env="MEILISEARCH_URL")
    MEILISEARCH_API_KEY: Optional[str] = Field(None, env="MEILISEARCH_API_KEY")
    MEILISEARCH_INDEX_JOBS: str = "hireco_jobs"
    VECTOR_DIMENSION: int = Field(384, env="VECTOR_DIMENSION")  # sentence-transformers default

    # ------------------------------------------------------------------ WebSocket / Real-time
    WS_HEARTBEAT_INTERVAL: int = Field(30, env="WS_HEARTBEAT_INTERVAL")
    WS_MAX_CONNECTIONS: int = Field(10000, env="WS_MAX_CONNECTIONS")
    PRESENCE_TTL_SECONDS: int = Field(300, env="PRESENCE_TTL_SECONDS")

    # ------------------------------------------------------------------ Push Notifications (VAPID)
    VAPID_PRIVATE_KEY: Optional[str] = Field(None, env="HIRECO_VAPID_PRIVATE_KEY")
    VAPID_PUBLIC_KEY: Optional[str] = Field(None, env="HIRECO_VAPID_PUBLIC_KEY")

    # ------------------------------------------------------------------ Celery (Distributed Tasks)
    CELERY_BROKER_URL: Optional[str] = Field(None, env="CELERY_BROKER_URL")
    CELERY_RESULT_BACKEND: Optional[str] = Field(None, env="CELERY_RESULT_BACKEND")
    CELERY_TASK_SERIALIZER: str = "json"
    CELERY_RESULT_SERIALIZER: str = "json"
    CELERY_ACCEPT_CONTENT: List[str] = ["json"]
    CELERY_TIMEZONE: str = "UTC"
    CELERY_WORKER_CONCURRENCY: int = Field(4, env="CELERY_WORKER_CONCURRENCY")
    CELERY_TASK_ACKS_LATE: bool = True
    CELERY_TASK_REJECT_ON_WORKER_LOST: bool = True

    # ------------------------------------------------------------------ File Storage (S3 / R2 / Device)
    STORAGE_LOCATION: str = Field("device", env="STORAGE_LOCATION")  # "device" (local host device), "hybrid", or "cloud"
    DEVICE_STORAGE_PATH: str = Field("uploads", env="DEVICE_STORAGE_PATH")
    HEAVY_FILE_THRESHOLD_BYTES: int = Field(150_000, env="HEAVY_FILE_THRESHOLD_BYTES")  # >= 150KB kept strictly on device
    MAX_RESUME_VERSIONS: int = Field(2, env="MAX_RESUME_VERSIONS")  # Keep latest N resumes per user, prune older
    PURGE_RAW_RESUME_AFTER_PARSE: bool = Field(False, env="PURGE_RAW_RESUME_AFTER_PARSE")  # If True, discard heavy raw PDF after parsing
    MAX_ATTACHMENT_SIZE_MB: int = Field(5, env="MAX_ATTACHMENT_SIZE_MB")

    S3_ENDPOINT_URL: Optional[str] = Field(None, env="S3_ENDPOINT_URL")  # R2 custom endpoint
    S3_ACCESS_KEY_ID: Optional[str] = Field(None, env="S3_ACCESS_KEY_ID")
    S3_SECRET_ACCESS_KEY: Optional[str] = Field(None, env="S3_SECRET_ACCESS_KEY")
    S3_BUCKET_NAME: Optional[str] = Field(None, env="S3_BUCKET_NAME")
    S3_REGION: str = Field("auto", env="S3_REGION")
    S3_PUBLIC_URL: Optional[str] = Field(None, env="S3_PUBLIC_URL")

    # ------------------------------------------------------------------ Auth Providers
    GOOGLE_CLIENT_ID: Optional[str] = Field(None, env="GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET: Optional[str] = Field(None, env="GOOGLE_CLIENT_SECRET")
    APPLE_CLIENT_ID: Optional[str] = Field(None, env="APPLE_CLIENT_ID")
    APPLE_TEAM_ID: Optional[str] = Field(None, env="APPLE_TEAM_ID")
    APPLE_KEY_ID: Optional[str] = Field(None, env="APPLE_KEY_ID")
    APPLE_PRIVATE_KEY: Optional[str] = Field(None, env="APPLE_PRIVATE_KEY")
    GITHUB_CLIENT_ID: Optional[str] = Field(None, env="GITHUB_CLIENT_ID")
    GITHUB_CLIENT_SECRET: Optional[str] = Field(None, env="GITHUB_CLIENT_SECRET")

    # ------------------------------------------------------------------ Email / SMTP
    SMTP_HOST: Optional[str] = Field(None, env="SMTP_HOST")
    SMTP_PORT: int = Field(587, env="SMTP_PORT")
    SMTP_USER: Optional[str] = Field(None, env="SMTP_USER")
    SMTP_PASSWORD: Optional[str] = Field(None, env="SMTP_PASSWORD")
    SMTP_FROM: Optional[str] = Field(None, env="SMTP_FROM")

    # ------------------------------------------------------------------ Enrichment APIs
    CLEARBIT_API_KEY: Optional[str] = Field(None, env="CLEARBIT_API_KEY")
    LINKEDIN_API_KEY: Optional[str] = Field(None, env="LINKEDIN_API_KEY")
    PROXY_URL: Optional[str] = Field(None, env="PROXY_URL")

    # ------------------------------------------------------------------ Scraping & Ingestion
    MAX_STORED_JOBS: int = Field(150000, env="MAX_STORED_JOBS")
    SCRAPER_MAX_CONCURRENT: int = Field(50, env="SCRAPER_MAX_CONCURRENT")
    SCRAPER_REQUEST_TIMEOUT: int = Field(30, env="SCRAPER_REQUEST_TIMEOUT")
    SCRAPER_USER_AGENT: str = Field(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        env="SCRAPER_USER_AGENT",
    )
    PLAYWRIGHT_BROWSER: str = Field("chromium", env="PLAYWRIGHT_BROWSER")

    # ------------------------------------------------------------------ Feature Flags
    FEATURE_WEBSOCKET_MESSAGING: bool = Field(True, env="FEATURE_WEBSOCKET_MESSAGING")
    FEATURE_VECTOR_SEARCH: bool = Field(False, env="FEATURE_VECTOR_SEARCH")
    FEATURE_DISTRIBUTED_SCRAPING: bool = Field(False, env="FEATURE_DISTRIBUTED_SCRAPING")
    FEATURE_WEBAUTHN: bool = Field(False, env="FEATURE_WEBAUTHN")
    FEATURE_EMAIL_ALERTS: bool = Field(False, env="FEATURE_EMAIL_ALERTS")

    @model_validator(mode="after")
    def require_persistent_production_secret(self) -> "Settings":
        if self.APP_ENV.lower() in {"production", "prod"} and "SECRET_KEY" not in self.model_fields_set:
            raise ValueError("SECRET_KEY must be configured in production")
        return self


# Singleton instance
settings = Settings()

__all__ = ["settings", "Settings"]
