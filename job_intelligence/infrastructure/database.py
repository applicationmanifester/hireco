"""
Async database layer with connection pooling, migrations, and repositories.
"""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, AsyncGenerator, TypeVar, Generic, Type
from dataclasses import dataclass

import asyncpg
from asyncpg import Pool, Connection
from asyncpg.transaction import Transaction
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine, AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY, TSVECTOR
from sqlalchemy import (
    String, Text, DateTime, Boolean, Integer, Float, Enum, ForeignKey,
    Index, UniqueConstraint, CheckConstraint, func, select, update, delete
)
from sqlalchemy.sql import text

from ..config import get_settings, DatabaseConfig
from ..models import (
    Job, Company, JobSource, JobType, ExperienceLevel, RemotePolicy,
    CompanySize, FundingStage, Industry, ScrapingStatus, ProcessingStatus,
    Location, Salary, CompensationPackage, SkillTaxonomy,
    ScrapingJob, ScrapingRun, JobEvent, WebhookConfig
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# ============================================================================
# SQLALCHEMY MODELS
# ============================================================================

class Base(DeclarativeBase):
    pass


class CompanyTable(Base):
    __tablename__ = "companies"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    logo_url: Mapped[str] = mapped_column(Text, default="")
    favicon_url: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    mission: Mapped[str] = mapped_column(Text, default="")
    values: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    industry: Mapped[List[str]] = mapped_column(ARRAY(String(100)), default=list)
    size: Mapped[str] = mapped_column(Enum(CompanySize), default=CompanySize.UNKNOWN, index=True)
    employee_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    funding_stage: Mapped[str] = mapped_column(Enum(FundingStage), default=FundingStage.UNKNOWN)
    total_funding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_funding_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    investors: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    headquarters: Mapped[Dict] = mapped_column(JSONB, default=dict)
    offices: Mapped[List[Dict]] = mapped_column(ARRAY(JSONB), default=list)
    remote_policy: Mapped[str] = mapped_column(Enum(RemotePolicy), default=RemotePolicy.UNSPECIFIED)
    career_url: Mapped[str] = mapped_column(Text, default="")
    ats_platform: Mapped[str] = mapped_column(Enum(JobSource), default=JobSource.UNKNOWN, index=True)
    ats_config: Mapped[Dict] = mapped_column(JSONB, default=dict)
    job_board_url: Mapped[str] = mapped_column(Text, default="")
    website: Mapped[str] = mapped_column(Text, default="")
    linkedin_url: Mapped[str] = mapped_column(Text, default="")
    twitter_url: Mapped[str] = mapped_column(Text, default="")
    github_url: Mapped[str] = mapped_column(Text, default="")
    crunchbase_url: Mapped[str] = mapped_column(Text, default="")
    angellist_url: Mapped[str] = mapped_column(Text, default="")
    glassdoor_url: Mapped[str] = mapped_column(Text, default="")
    levels_fyi_url: Mapped[str] = mapped_column(Text, default="")
    founded_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    revenue_range: Mapped[str] = mapped_column(String(100), default="")
    valuation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stock_symbol: Mapped[str] = mapped_column(String(20), default="")
    tags: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    tech_stack: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    categories: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    last_scraped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scrape_frequency_hours: Mapped[int] = mapped_column(Integer, default=24)
    scrape_priority: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    scrape_errors: Mapped[int] = mapped_column(Integer, default=0)
    last_scrape_status: Mapped[str] = mapped_column(Enum(ScrapingStatus), default=ScrapingStatus.PENDING)
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    enrichment_source: Mapped[str] = mapped_column(String(100), default="")
    enrichment_data: Mapped[Dict] = mapped_column(JSONB, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    __table_args__ = (
        Index("ix_companies_domain_active", "domain", "active"),
        Index("ix_companies_ats_active", "ats_platform", "active"),
        Index("ix_companies_scrape_priority", "scrape_priority", "last_scraped_at"),
    )


class JobTable(Base):
    __tablename__ = "jobs"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(Enum(JobSource), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    apply_url: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    company: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    company_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    department: Mapped[str] = mapped_column(String(255), default="", index=True)
    team: Mapped[str] = mapped_column(String(255), default="")
    division: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    description_html: Mapped[str] = mapped_column(Text, default="")
    description_raw: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[str] = mapped_column(Text, default="")
    responsibilities: Mapped[str] = mapped_column(Text, default="")
    qualifications: Mapped[str] = mapped_column(Text, default="")
    nice_to_have: Mapped[str] = mapped_column(Text, default="")
    benefits: Mapped[str] = mapped_column(Text, default="")
    perks: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[Dict] = mapped_column(JSONB, default=dict)
    job_type: Mapped[str] = mapped_column(Enum(JobType), default=JobType.UNKNOWN, index=True)
    experience_level: Mapped[str] = mapped_column(Enum(ExperienceLevel), default=ExperienceLevel.UNKNOWN, index=True)
    remote_policy: Mapped[str] = mapped_column(Enum(RemotePolicy), default=RemotePolicy.UNSPECIFIED, index=True)
    salary: Mapped[Dict] = mapped_column(JSONB, default=dict)
    compensation_package: Mapped[Dict] = mapped_column(JSONB, default=dict)
    posted_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    updated_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    filled_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scraped_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    tags: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    skills: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    technologies: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    categories: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    keywords: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    raw_data: Mapped[Dict] = mapped_column(JSONB, default=dict)
    raw_html: Mapped[str] = mapped_column(Text, default="")
    page_metadata: Mapped[Dict] = mapped_column(JSONB, default=dict)
    company_logo_url: Mapped[str] = mapped_column(Text, default="")
    company_description: Mapped[str] = mapped_column(Text, default="")
    company_size: Mapped[str] = mapped_column(Enum(CompanySize), default=CompanySize.UNKNOWN)
    company_industry: Mapped[List[str]] = mapped_column(ARRAY(String(100)), default=list)
    processing_status: Mapped[str] = mapped_column(Enum(ProcessingStatus), default=ProcessingStatus.RAW, index=True)
    processing_errors: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    processing_warnings: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    search_vector: Mapped[str] = mapped_column(TSVECTOR, default="")
    embedding: Mapped[List[float]] = mapped_column(ARRAY(Float), default=list)
    fingerprint: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_job_source_external"),
        Index("ix_jobs_company_domain_posted", "company_domain", "posted_date"),
        Index("ix_jobs_active_posted", "expires_date", "posted_date"),
        Index("ix_jobs_search", "search_vector", postgresql_using="gin"),
        Index("ix_jobs_skills", "skills", postgresql_using="gin"),
        Index("ix_jobs_tags", "tags", postgresql_using="gin"),
        Index("ix_jobs_embedding", "embedding", postgresql_using="ivfflat", postgresql_with={"lists": 100}),
    )


class ScrapingJobTable(Base):
    __tablename__ = "scraping_jobs"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    company_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("companies.id"), nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(500), nullable=False)
    company_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    career_url: Mapped[str] = mapped_column(Text, default="")
    ats_platform: Mapped[str] = mapped_column(Enum(JobSource), default=JobSource.UNKNOWN)
    status: Mapped[str] = mapped_column(Enum(ScrapingStatus), default=ScrapingStatus.PENDING, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    pages_scraped: Mapped[int] = mapped_column(Integer, default=0)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)
    jobs_new: Mapped[int] = mapped_column(Integer, default=0)
    jobs_updated: Mapped[int] = mapped_column(Integer, default=0)
    jobs_failed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    warnings: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    stats: Mapped[Dict] = mapped_column(JSONB, default=dict)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    parent_job_id: Mapped[Optional[str]] = mapped_column(UUID(as_uuid=False), ForeignKey("scraping_jobs.id"), nullable=True)
    worker_id: Mapped[str] = mapped_column(String(100), default="")
    worker_hostname: Mapped[str] = mapped_column(String(255), default="")
    config_snapshot: Mapped[Dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class ScrapingRunTable(Base):
    __tablename__ = "scraping_runs"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    trigger: Mapped[str] = mapped_column(String(50), default="manual")
    status: Mapped[str] = mapped_column(Enum(ScrapingStatus), default=ScrapingStatus.PENDING, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    companies_total: Mapped[int] = mapped_column(Integer, default=0)
    companies_queued: Mapped[int] = mapped_column(Integer, default=0)
    companies_running: Mapped[int] = mapped_column(Integer, default=0)
    companies_completed: Mapped[int] = mapped_column(Integer, default=0)
    companies_failed: Mapped[int] = mapped_column(Integer, default=0)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)
    jobs_new: Mapped[int] = mapped_column(Integer, default=0)
    jobs_updated: Mapped[int] = mapped_column(Integer, default=0)
    jobs_failed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    config: Mapped[Dict] = mapped_column(JSONB, default=dict)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    avg_jobs_per_company: Mapped[float] = mapped_column(Float, default=0.0)
    success_rate: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class SkillTaxonomyTable(Base):
    __tablename__ = "skill_taxonomy"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    version: Mapped[str] = mapped_column(String(50), default="1.0")
    skills: Mapped[Dict] = mapped_column(JSONB, default=dict)
    categories: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WebhookConfigTable(Base):
    __tablename__ = "webhook_configs"
    
    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    events: Mapped[List[str]] = mapped_column(ARRAY(Text), default=list)
    secret: Mapped[str] = mapped_column(String(255), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=3)
    timeout: Mapped[int] = mapped_column(Integer, default=30)
    headers: Mapped[Dict] = mapped_column(JSONB, default=dict)
    filter: Mapped[Dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


# ============================================================================
# DATABASE MANAGER
# ============================================================================

class DatabaseManager:
    """Async database manager with connection pooling and health checks."""
    
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.engine: Optional[AsyncEngine] = None
        self.session_factory: Optional[async_sessionmaker] = None
        self.pool: Optional[Pool] = None
    
    async def connect(self):
        """Initialize database connections."""
        # SQLAlchemy async engine
        self.engine = create_async_engine(
            self.config.async_dsn,
            pool_size=self.config.pool_min,
            max_overflow=self.config.pool_max - self.config.pool_min,
            pool_timeout=self.config.pool_timeout,
            pool_pre_ping=True,
            pool_recycle=3600,
            echo=get_settings().debug,
        )
        
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        
        # AsyncPG pool for raw queries
        self.pool = await asyncpg.create_pool(
            dsn=self.config.dsn,
            min_size=self.config.pool_min,
            max_size=self.config.pool_max,
            timeout=self.config.pool_timeout,
            command_timeout=self.config.command_timeout,
        )
        
        logger.info(f"Database connected: {self.config.host}:{self.config.port}/{self.config.database}")
    
    async def disconnect(self):
        """Close database connections."""
        if self.engine:
            await self.engine.dispose()
        if self.pool:
            await self.pool.close()
        logger.info("Database disconnected")
    
    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """Get database session with automatic commit/rollback."""
        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
    
    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[Transaction, None]:
        """Get raw asyncpg transaction."""
        async with self.pool.acquire() as conn:
            async with conn.transaction() as tx:
                yield tx
    
    async def execute_raw(self, query: str, *args) -> str:
        """Execute raw SQL query."""
        async with self.pool.acquire() as conn:
            return await conn.execute(query, *args)
    
    async def fetch_raw(self, query: str, *args) -> List[Dict]:
        """Fetch raw SQL query results."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(query, *args)
            return [dict(row) for row in rows]
    
    async def fetch_one_raw(self, query: str, *args) -> Optional[Dict]:
        """Fetch single raw SQL query result."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(query, *args)
            return dict(row) if row else None
    
    async def health_check(self) -> Dict[str, Any]:
        """Check database health."""
        try:
            async with self.pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return {"status": "healthy", "latency_ms": 0}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
    
    async def create_tables(self):
        """Create all tables."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    
    async def drop_tables(self):
        """Drop all tables."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)


# ============================================================================
# REPOSITORIES
# ============================================================================

class BaseRepository(Generic[T]):
    """Base repository with common CRUD operations."""
    
    def __init__(self, db: DatabaseManager, table: Type[Base], model: Type[T]):
        self.db = db
        self.table = table
        self.model = model
    
    async def create(self, obj: T) -> T:
        async with self.db.session() as session:
            # Convert Pydantic model to dict, excluding computed fields
            data = obj.model_dump(exclude={"id", "created_at", "updated_at"})
            # Generate ID if not present
            if "id" not in data or not data["id"]:
                import uuid
                data["id"] = str(uuid.uuid4())
            
            stmt = sa.insert(self.table).values(**data).returning(self.table)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row)
    
    async def get_by_id(self, id: str) -> Optional[T]:
        async with self.db.session() as session:
            stmt = select(self.table).where(self.table.id == id)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def update(self, id: str, data: Dict[str, Any]) -> Optional[T]:
        async with self.db.session() as session:
            data["updated_at"] = datetime.now(timezone.utc)
            stmt = (
                update(self.table)
                .where(self.table.id == id)
                .values(**data)
                .returning(self.table)
            )
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def delete(self, id: str) -> bool:
        async with self.db.session() as session:
            stmt = delete(self.table).where(self.table.id == id)
            result = await session.execute(stmt)
            return result.rowcount > 0
    
    async def list(
        self,
        filters: Dict[str, Any] = None,
        order_by: str = "created_at",
        order_desc: bool = True,
        limit: int = 100,
        offset: int = 0
    ) -> List[T]:
        async with self.db.session() as session:
            stmt = select(self.table)
            
            if filters:
                for key, value in filters.items():
                    if hasattr(self.table, key):
                        stmt = stmt.where(getattr(self.table, key) == value)
            
            order_col = getattr(self.table, order_by, self.table.created_at)
            if order_desc:
                stmt = stmt.order_by(order_col.desc())
            else:
                stmt = stmt.order_by(order_col.asc())
            
            stmt = stmt.limit(limit).offset(offset)
            result = await session.execute(stmt)
            return [self._row_to_model(row) for row in result.scalars().all()]
    
    async def count(self, filters: Dict[str, Any] = None) -> int:
        async with self.db.session() as session:
            stmt = select(func.count()).select_from(self.table)
            if filters:
                for key, value in filters.items():
                    if hasattr(self.table, key):
                        stmt = stmt.where(getattr(self.table, key) == value)
            result = await session.execute(stmt)
            return result.scalar() or 0
    
    def _row_to_model(self, row) -> T:
        if row is None:
            return None
        # Convert SQLAlchemy row to dict
        data = {col.name: getattr(row, col.name) for col in row.__table__.columns}
        return self.model(**data)


class CompanyRepository(BaseRepository[Company]):
    """Company-specific repository methods."""
    
    def __init__(self, db: DatabaseManager):
        super().__init__(db, CompanyTable, Company)
    
    async def get_by_domain(self, domain: str) -> Optional[Company]:
        async with self.db.session() as session:
            stmt = select(CompanyTable).where(CompanyTable.domain == domain)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def get_by_fingerprint(self, fingerprint: str) -> Optional[Company]:
        async with self.db.session() as session:
            stmt = select(CompanyTable).where(CompanyTable.fingerprint == fingerprint)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def get_active_companies(
        self,
        ats_platform: Optional[JobSource] = None,
        limit: int = 1000
    ) -> List[Company]:
        async with self.db.session() as session:
            stmt = select(CompanyTable).where(CompanyTable.active == True)
            if ats_platform:
                stmt = stmt.where(CompanyTable.ats_platform == ats_platform)
            stmt = stmt.order_by(CompanyTable.scrape_priority.desc(), CompanyTable.last_scraped_at.asc().nulls_first())
            stmt = stmt.limit(limit)
            result = await session.execute(stmt)
            return [self._row_to_model(row) for row in result.scalars().all()]
    
    async def get_due_for_scrape(self, limit: int = 100) -> List[Company]:
        """Get companies due for scraping based on frequency."""
        async with self.db.session() as session:
            stmt = select(CompanyTable).where(
                CompanyTable.active == True,
                sa.or_(
                    CompanyTable.last_scraped_at.is_(None),
                    CompanyTable.last_scraped_at < func.now() - sa.text(f"INTERVAL '{CompanyTable.scrape_frequency_hours} hours'")
                )
            ).order_by(
                CompanyTable.scrape_priority.desc(),
                CompanyTable.last_scraped_at.asc().nulls_first()
            ).limit(limit)
            result = await session.execute(stmt)
            return [self._row_to_model(row) for row in result.scalars().all()]
    
    async def update_scrape_status(
        self,
        company_id: str,
        status: ScrapingStatus,
        error: str = None
    ):
        async with self.db.session() as session:
            data = {
                "last_scrape_status": status,
                "last_scraped_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }
            if error:
                data["scrape_errors"] = CompanyTable.scrape_errors + 1
            stmt = (
                update(CompanyTable)
                .where(CompanyTable.id == company_id)
                .values(**data)
            )
            await session.execute(stmt)
    
    async def search(
        self,
        query: str = "",
        industry: Optional[List[Industry]] = None,
        size: Optional[CompanySize] = None,
        funding_stage: Optional[FundingStage] = None,
        remote_policy: Optional[RemotePolicy] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Company]:
        async with self.db.session() as session:
            stmt = select(CompanyTable).where(CompanyTable.active == True)
            
            if query:
                stmt = stmt.where(
                    sa.or_(
                        CompanyTable.name.ilike(f"%{query}%"),
                        CompanyTable.domain.ilike(f"%{query}%"),
                        CompanyTable.description.ilike(f"%{query}%")
                    )
                )
            
            if industry:
                stmt = stmt.where(CompanyTable.industry.overlap([i.value for i in industry]))
            
            if size:
                stmt = stmt.where(CompanyTable.size == size)
            
            if funding_stage:
                stmt = stmt.where(CompanyTable.funding_stage == funding_stage)
            
            if remote_policy:
                stmt = stmt.where(CompanyTable.remote_policy == remote_policy)
            
            stmt = stmt.order_by(CompanyTable.name).limit(limit).offset(offset)
            result = await session.execute(stmt)
            return [self._row_to_model(row) for row in result.scalars().all()]


class JobRepository(BaseRepository[Job]):
    """Job-specific repository methods."""
    
    def __init__(self, db: DatabaseManager):
        super().__init__(db, JobTable, Job)
    
    async def get_by_fingerprint(self, fingerprint: str) -> Optional[Job]:
        async with self.db.session() as session:
            stmt = select(JobTable).where(JobTable.fingerprint == fingerprint)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def get_by_content_hash(self, content_hash: str) -> Optional[Job]:
        async with self.db.session() as session:
            stmt = select(JobTable).where(JobTable.content_hash == content_hash)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def get_by_source_external(self, source: JobSource, external_id: str) -> Optional[Job]:
        async with self.db.session() as session:
            stmt = select(JobTable).where(
                JobTable.source == source,
                JobTable.external_id == external_id
            )
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._row_to_model(row) if row else None
    
    async def upsert(self, job: Job) -> tuple[Job, bool]:
        """Insert or update job. Returns (job, is_new)."""
        async with self.db.session() as session:
            # Check if exists by source + external_id
            existing = await self.get_by_source_external(job.source, job.external_id)
            
            if existing:
                # Update existing
                data = job.model_dump(exclude={"id", "created_at"})
                data["updated_at"] = datetime.now(timezone.utc)
                stmt = (
                    update(JobTable)
                    .where(JobTable.source == job.source, JobTable.external_id == job.external_id)
                    .values(**data)
                    .returning(JobTable)
                )
                result = await session.execute(stmt)
                row = result.fetchone()
                return self._row_to_model(row), False
            else:
                # Insert new
                data = job.model_dump(exclude={"created_at", "updated_at"})
                if not data.get("id"):
                    import uuid
                    data["id"] = str(uuid.uuid4())
                stmt = sa.insert(JobTable).values(**data).returning(JobTable)
                result = await session.execute(stmt)
                row = result.fetchone()
                return self._row_to_model(row), True
    
    async def search(
        self,
        filters: Dict[str, Any],
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "posted_date",
        sort_order: str = "desc"
    ) -> tuple[List[Job], int]:
        async with self.db.session() as session:
            stmt = select(JobTable)
            count_stmt = select(func.count()).select_from(JobTable)
            
            # Apply filters
            if filters.get("query"):
                q = filters["query"]
                stmt = stmt.where(
                    sa.or_(
                        JobTable.title.ilike(f"%{q}%"),
                        JobTable.company.ilike(f"%{q}%"),
                        JobTable.description.ilike(f"%{q}%"),
                        JobTable.search_vector.op("@@")(func.plainto_tsquery("english", q))
                    )
                )
                count_stmt = count_stmt.where(
                    sa.or_(
                        JobTable.title.ilike(f"%{q}%"),
                        JobTable.company.ilike(f"%{q}%"),
                        JobTable.description.ilike(f"%{q}%"),
                        JobTable.search_vector.op("@@")(func.plainto_tsquery("english", q))
                    )
                )
            
            if filters.get("company"):
                stmt = stmt.where(JobTable.company.ilike(f"%{filters['company']}%"))
                count_stmt = count_stmt.where(JobTable.company.ilike(f"%{filters['company']}%"))
            
            if filters.get("company_domain"):
                stmt = stmt.where(JobTable.company_domain == filters["company_domain"])
                count_stmt = count_stmt.where(JobTable.company_domain == filters["company_domain"])
            
            if filters.get("remote_policy"):
                stmt = stmt.where(JobTable.remote_policy == filters["remote_policy"])
                count_stmt = count_stmt.where(JobTable.remote_policy == filters["remote_policy"])
            
            if filters.get("job_type"):
                stmt = stmt.where(JobTable.job_type == filters["job_type"])
                count_stmt = count_stmt.where(JobTable.job_type == filters["job_type"])
            
            if filters.get("experience_level"):
                stmt = stmt.where(JobTable.experience_level == filters["experience_level"])
                count_stmt = count_stmt.where(JobTable.experience_level == filters["experience_level"])
            
            if filters.get("source"):
                stmt = stmt.where(JobTable.source == filters["source"])
                count_stmt = count_stmt.where(JobTable.source == filters["source"])
            
            if filters.get("skills"):
                stmt = stmt.where(JobTable.skills.overlap(filters["skills"]))
                count_stmt = count_stmt.where(JobTable.skills.overlap(filters["skills"]))
            
            if filters.get("tags"):
                stmt = stmt.where(JobTable.tags.overlap(filters["tags"]))
                count_stmt = count_stmt.where(JobTable.tags.overlap(filters["tags"]))
            
            if filters.get("posted_after"):
                stmt = stmt.where(JobTable.posted_date >= filters["posted_after"])
                count_stmt = count_stmt.where(JobTable.posted_date >= filters["posted_after"])
            
            if filters.get("posted_before"):
                stmt = stmt.where(JobTable.posted_date <= filters["posted_before"])
                count_stmt = count_stmt.where(JobTable.posted_date <= filters["posted_before"])
            
            if filters.get("is_active", True):
                stmt = stmt.where(
                    sa.or_(
                        JobTable.expires_date.is_(None),
                        JobTable.expires_date > func.now()
                    )
                )
                count_stmt = count_stmt.where(
                    sa.or_(
                        JobTable.expires_date.is_(None),
                        JobTable.expires_date > func.now()
                    )
                )
            
            if filters.get("has_salary"):
                stmt = stmt.where(
                    sa.or_(
                        JobTable.salary["min_amount"].astext.cast(Float).isnot(None),
                        JobTable.salary["max_amount"].astext.cast(Float).isnot(None)
                    )
                )
                count_stmt = count_stmt.where(
                    sa.or_(
                        JobTable.salary["min_amount"].astext.cast(Float).isnot(None),
                        JobTable.salary["max_amount"].astext.cast(Float).isnot(None)
                    )
                )
            
            if filters.get("min_salary"):
                stmt = stmt.where(JobTable.salary["min_amount"].astext.cast(Float) >= filters["min_salary"])
                count_stmt = count_stmt.where(JobTable.salary["min_amount"].astext.cast(Float) >= filters["min_salary"])
            
            if filters.get("max_salary"):
                stmt = stmt.where(JobTable.salary["max_amount"].astext.cast(Float) <= filters["max_salary"])
                count_stmt = count_stmt.where(JobTable.salary["max_amount"].astext.cast(Float) <= filters["max_salary"])
            
            # Get total count
            total_result = await session.execute(count_stmt)
            total = total_result.scalar() or 0
            
            # Apply sorting
            order_col = getattr(JobTable, sort_by, JobTable.posted_date)
            if sort_order == "desc":
                stmt = stmt.order_by(order_col.desc().nulls_last())
            else:
                stmt = stmt.order_by(order_col.asc().nulls_last())
            
            # Pagination
            offset = (page - 1) * page_size
            stmt = stmt.limit(page_size).offset(offset)
            
            result = await session.execute(stmt)
            jobs = [self._row_to_model(row) for row in result.scalars().all()]
            
            return jobs, total
    
    async def get_stats(self) -> Dict[str, Any]:
        async with self.db.session() as session:
            stats = {}
            
            # Total jobs
            stats["total_jobs"] = await session.scalar(select(func.count()).select_from(JobTable))
            
            # Active jobs
            stats["active_jobs"] = await session.scalar(
                select(func.count()).select_from(JobTable).where(
                    sa.or_(
                        JobTable.expires_date.is_(None),
                        JobTable.expires_date > func.now()
                    )
                )
            )
            
            # By source
            result = await session.execute(
                select(JobTable.source, func.count())
                .group_by(JobTable.source)
                .order_by(func.count().desc())
            )
            stats["by_source"] = {row[0]: row[1] for row in result}
            
            # By company
            result = await session.execute(
                select(JobTable.company, func.count())
                .group_by(JobTable.company)
                .order_by(func.count().desc())
                .limit(20)
            )
            stats["by_company"] = {row[0]: row[1] for row in result}
            
            # By job type
            result = await session.execute(
                select(JobTable.job_type, func.count())
                .group_by(JobTable.job_type)
                .order_by(func.count().desc())
            )
            stats["by_job_type"] = {row[0]: row[1] for row in result}
            
            # By experience level
            result = await session.execute(
                select(JobTable.experience_level, func.count())
                .group_by(JobTable.experience_level)
                .order_by(func.count().desc())
            )
            stats["by_experience_level"] = {row[0]: row[1] for row in result}
            
            # By remote policy
            result = await session.execute(
                select(JobTable.remote_policy, func.count())
                .group_by(JobTable.remote_policy)
                .order_by(func.count().desc())
            )
            stats["by_remote_policy"] = {row[0]: row[1] for row in result}
            
            # Remote jobs count
            stats["remote_jobs"] = await session.scalar(
                select(func.count()).select_from(JobTable).where(JobTable.remote_policy == RemotePolicy.REMOTE)
            )
            
            # Hybrid jobs count
            stats["hybrid_jobs"] = await session.scalar(
                select(func.count()).select_from(JobTable).where(JobTable.remote_policy == RemotePolicy.HYBRID)
            )
            
            # Jobs with salary
            stats["jobs_with_salary"] = await session.scalar(
                select(func.count()).select_from(JobTable).where(
                    sa.or_(
                        JobTable.salary["min_amount"].astext.cast(Float).isnot(None),
                        JobTable.salary["max_amount"].astext.cast(Float).isnot(None)
                    )
                )
            )
            
            # Recent jobs (last 7 days)
            stats["recent_jobs_7d"] = await session.scalar(
                select(func.count()).select_from(JobTable).where(
                    JobTable.posted_date >= func.now() - sa.text("INTERVAL '7 days'")
                )
            )
            
            return stats
    
    async def get_facets(self, filters: Dict[str, Any] = None) -> Dict[str, Dict[str, int]]:
        """Get facet counts for search UI."""
        async with self.db.session() as session:
            facets = {}
            
            base_stmt = select(JobTable)
            if filters:
                # Apply same filters as search
                pass  # Simplified for brevity
            
            # Company facet
            result = await session.execute(
                select(JobTable.company, func.count())
                .group_by(JobTable.company)
                .order_by(func.count().desc())
                .limit(50)
            )
            facets["company"] = {row[0]: row[1] for row in result}
            
            # Location facet
            result = await session.execute(
                select(JobTable.location["city"].astext, func.count())
                .where(JobTable.location["city"].astext != "")
                .group_by(JobTable.location["city"].astext)
                .order_by(func.count().desc())
                .limit(50)
            )
            facets["city"] = {row[0]: row[1] for row in result}
            
            # Skills facet
            result = await session.execute(
                select(func.unnest(JobTable.skills), func.count())
                .group_by(func.unnest(JobTable.skills))
                .order_by(func.count().desc())
                .limit(100)
            )
            facets["skills"] = {row[0]: row[1] for row in result}
            
            return facets


class ScrapingRepository:
    """Repository for scraping jobs and runs."""
    
    def __init__(self, db: DatabaseManager):
        self.db = db
    
    async def create_job(self, job: ScrapingJob) -> ScrapingJob:
        async with self.db.session() as session:
            data = job.model_dump(exclude={"id", "created_at", "updated_at"})
            if not data.get("id"):
                import uuid
                data["id"] = str(uuid.uuid4())
            stmt = sa.insert(ScrapingJobTable).values(**data).returning(ScrapingJobTable)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._job_row_to_model(row)
    
    async def create_run(self, run: ScrapingRun) -> ScrapingRun:
        async with self.db.session() as session:
            data = run.model_dump(exclude={"id", "created_at", "updated_at"})
            if not data.get("id"):
                import uuid
                data["id"] = str(uuid.uuid4())
            stmt = sa.insert(ScrapingRunTable).values(**data).returning(ScrapingRunTable)
            result = await session.execute(stmt)
            row = result.fetchone()
            return self._run_row_to_model(row)
    
    async def update_job_status(self, job_id: str, status: ScrapingStatus, **kwargs):
        async with self.db.session() as session:
            data = {"status": status, "updated_at": datetime.now(timezone.utc), **kwargs}
            if status == ScrapingStatus.RUNNING:
                data["started_at"] = datetime.now(timezone.utc)
            elif status in (ScrapingStatus.COMPLETED, ScrapingStatus.FAILED, ScrapingStatus.PARTIAL):
                data["completed_at"] = datetime.now(timezone.utc)
            stmt = update(ScrapingJobTable).where(ScrapingJobTable.id == job_id).values(**data)
            await session.execute(stmt)
    
    async def update_run_status(self, run_id: str, status: ScrapingStatus, **kwargs):
        async with self.db.session() as session:
            data = {"status": status, "updated_at": datetime.now(timezone.utc), **kwargs}
            if status == ScrapingStatus.RUNNING:
                data["started_at"] = datetime.now(timezone.utc)
            elif status in (ScrapingStatus.COMPLETED, ScrapingStatus.FAILED):
                data["completed_at"] = datetime.now(timezone.utc)
            stmt = update(ScrapingRunTable).where(ScrapingRunTable.id == run_id).values(**data)
            await session.execute(stmt)
    
    async def get_pending_jobs(self, limit: int = 100) -> List[ScrapingJob]:
        async with self.db.session() as session:
            stmt = select(ScrapingJobTable).where(
                ScrapingJobTable.status.in_([ScrapingStatus.PENDING, ScrapingStatus.QUEUED, ScrapingStatus.RETRYING])
            ).order_by(
                ScrapingJobTable.priority.desc(),
                ScrapingJobTable.scheduled_at.asc().nulls_first()
            ).limit(limit)
            result = await session.execute(stmt)
            return [self._job_row_to_model(row) for row in result.scalars().all()]
    
    def _job_row_to_model(self, row) -> ScrapingJob:
        if row is None:
            return None
        data = {col.name: getattr(row, col.name) for col in row.__table__.columns}
        return ScrapingJob(**data)
    
    def _run_row_to_model(self, row) -> ScrapingRun:
        if row is None:
            return None
        data = {col.name: getattr(row, col.name) for col in row.__table__.columns}
        return ScrapingRun(**data)


# ============================================================================
# GLOBAL INSTANCE
# ============================================================================

_db_manager: Optional[DatabaseManager] = None


async def get_database() -> DatabaseManager:
    """Get global database manager instance."""
    global _db_manager
    if _db_manager is None:
        settings = get_settings()
        _db_manager = DatabaseManager(settings.storage.postgres)
        await _db_manager.connect()
    return _db_manager


async def close_database():
    """Close global database manager."""
    global _db_manager
    if _db_manager:
        await _db_manager.disconnect()
        _db_manager = None