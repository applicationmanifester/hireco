"""
Core data models for Job Intelligence Platform.
Using Pydantic v2 for validation, serialization, and OpenAPI docs.
"""
from __future__ import annotations
import uuid
import hashlib
import json
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Literal, Set, Union
from enum import Enum
from dataclasses import dataclass, field
from pydantic import (
    BaseModel, Field, field_validator, model_validator, 
    computed_field, ConfigDict, JsonValue
)
from pydantic.types import SecretStr
from pydantic_extra_types.color import Color
from pydantic_extra_types.coordinate import Coordinate


# ============================================================================
# ENUMS
# ============================================================================

class JobSource(str, Enum):
    """Source of the job listing."""
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    WORKDAY = "workday"
    ICIMs = "icims"
    SMARTRECRUITERS = "smartrecruiters"
    BAMBOOHR = "bamboohr"
    JOBVITE = "jobvite"
    TALEO = "taleo"
    BRASSRING = "brassring"
    EIGHTFOLD = "eightfold"
    PHENOM = "phenom"
    CUSTOM = "custom"
    UNKNOWN = "unknown"
    LINKEDIN = "linkedin"
    INDEED = "indeed"
    GLASSDOOR = "glassdoor"
    ZIPRECRUITER = "ziprecruiter"
    WELLFOUND = "wellfound"
    OTTO = "otto"
    JOIN = "join"
    PERSONIO = "personio"
    RECRUITEE = "recruitee"
    TEAMTAILOR = "teamtailor"
    HOMERUN = "homerun"
    ASHBY = "ashby"
    FRESHWORKS = "freshworks"
    WORKABLE = "workable"
    COMEET = "comeet"
    JOBS2CAREERS = "jobs2careers"
    ADZUNA = "adzuna"
    JOBSCH = "jobsch"
    CAREERBUILDER = "careerbuilder"
    MONSTER = "monster"
    DICE = "dice"
    HIRINGTHING = "hiringthing"
    BREEZY = "breezy"
    JAZZHR = "jazzhr"
    RECRUITING = "recruiting"
    MANUAL = "manual"
    API = "api"
    PARTNER = "partner"
    RSS = "rss"
    EMAIL = "email"


class JobType(str, Enum):
    """Type of employment."""
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    FREELANCE = "freelance"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    SEASONAL = "seasonal"
    VOLUNTEER = "volunteer"
    APPRENTICESHIP = "apprenticeship"
    CO_OP = "co_op"
    PER_DIEM = "per_diem"
    UNKNOWN = "unknown"


class ExperienceLevel(str, Enum):
    """Experience level required."""
    INTERN = "intern"
    ENTRY = "entry"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    PRINCIPAL = "principal"
    STAFF = "staff"
    DISTINGUISHED = "distinguished"
    FELLOW = "fellow"
    EXECUTIVE = "executive"
    VP = "vp"
    DIRECTOR = "director"
    MANAGER = "manager"
    UNKNOWN = "unknown"


class RemotePolicy(str, Enum):
    """Remote work policy."""
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    REMOTE_FIRST = "remote_first"
    DISTRIBUTED = "distributed"
    FLEXIBLE = "flexible"
    UNSPECIFIED = "unspecified"


class CompanySize(str, Enum):
    """Company size categories."""
    STARTUP_1_10 = "1-10"
    STARTUP_11_50 = "11-50"
    STARTUP_51_200 = "51-200"
    MEDIUM_201_500 = "201-500"
    MEDIUM_501_1000 = "501-1000"
    LARGE_1001_5000 = "1001-5000"
    LARGE_5001_10000 = "5001-10000"
    ENTERPRISE_10000_PLUS = "10000+"
    UNKNOWN = "unknown"


class FundingStage(str, Enum):
    """Company funding stage."""
    PRE_SEED = "pre_seed"
    SEED = "seed"
    SERIES_A = "series_a"
    SERIES_B = "series_b"
    SERIES_C = "series_c"
    SERIES_D = "series_d"
    SERIES_E = "series_e"
    SERIES_F = "series_f"
    IPO = "ipo"
    ACQUIRED = "acquired"
    BOOTSTRAPPED = "bootstrapped"
    NON_PROFIT = "non_profit"
    GOVERNMENT = "government"
    UNKNOWN = "unknown"


class Industry(str, Enum):
    """Industry categories."""
    TECHNOLOGY = "technology"
    FINTECH = "fintech"
    HEALTHCARE = "healthcare"
    EDUCATION = "education"
    ECOMMERCE = "ecommerce"
    FINANCIAL_SERVICES = "financial_services"
    REAL_ESTATE = "real_estate"
    MANUFACTURING = "manufacturing"
    RETAIL = "retail"
    MEDIA = "media"
    TRANSPORTATION = "transportation"
    ENERGY = "energy"
    TELECOMMUNICATIONS = "telecommunications"
    CONSULTING = "consulting"
    NON_PROFIT = "non_profit"
    GOVERNMENT = "government"
    CRYPTO_BLOCKCHAIN = "crypto_blockchain"
    AI_ML = "ai_ml"
    BIOTECH = "biotech"
    AEROSPACE = "aerospace"
    AUTOMOTIVE = "automotive"
    GAMING = "gaming"
    FOOD_DELIVERY = "food_delivery"
    TRAVEL = "travel"
    HR_TECH = "hr_tech"
    DEVOPS = "devops"
    SECURITY = "security"
    DATA = "data"
    OTHER = "other"


class ScrapingStatus(str, Enum):
    """Status of a scraping job."""
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    RETRYING = "retrying"


class ProcessingStatus(str, Enum):
    """Status of job processing pipeline."""
    RAW = "raw"
    PARSED = "parsed"
    ENRICHED = "enriched"
    CLASSIFIED = "classified"
    DEDUPLICATED = "deduplicated"
    INDEXED = "indexed"
    ARCHIVED = "archived"
    ERROR = "error"


# ============================================================================
# BASE MODELS
# ============================================================================

class TimestampMixin(BaseModel):
    """Mixin for created/updated timestamps."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IDMixin(BaseModel):
    """Mixin for UUID primary key."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))


# ============================================================================
# LOCATION & GEO
# ============================================================================

class Location(BaseModel):
    """Structured location information."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    raw: str = ""
    city: str = ""
    state: str = ""
    state_code: str = ""
    country: str = ""
    country_code: str = ""
    postal_code: str = ""
    metro_area: str = ""
    region: str = ""
    timezone: str = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    remote: bool = False
    hybrid: bool = False
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED
    office_address: str = ""
    requires_relocation: bool = False
    relocation_assistance: bool = False
    
    @computed_field
    @property
    def display_name(self) -> str:
        parts = [self.city, self.state, self.country]
        if self.remote:
            parts.append("(Remote)")
        elif self.hybrid:
            parts.append("(Hybrid)")
        return ", ".join(filter(None, parts))
    
    @classmethod
    def parse(cls, raw: str) -> "Location":
        """Parse location string into structured data."""
        loc = cls(raw=raw)
        raw_lower = raw.lower()
        
        # Remote detection
        remote_keywords = ["remote", "anywhere", "work from home", "wfh", "distributed", "fully remote"]
        hybrid_keywords = ["hybrid", "flexible", "partially remote"]
        
        if any(kw in raw_lower for kw in remote_keywords):
            loc.remote = True
            loc.remote_policy = RemotePolicy.REMOTE
        elif any(kw in raw_lower for kw in hybrid_keywords):
            loc.hybrid = True
            loc.remote_policy = RemotePolicy.HYBRID
        
        # Simple parsing
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) >= 1:
            loc.city = parts[0]
        if len(parts) >= 2:
            loc.state = parts[1]
        if len(parts) >= 3:
            loc.country = parts[2]
        
        return loc
    
    def to_coordinate(self) -> Optional[Coordinate]:
        """Convert to Pydantic coordinate if lat/lon available."""
        if self.latitude is not None and self.longitude is not None:
            return Coordinate(latitude=self.latitude, longitude=self.longitude)
        return None


# ============================================================================
# COMPENSATION
# ============================================================================

class Salary(BaseModel):
    """Salary/compensation information."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    median_amount: Optional[float] = None
    currency: str = "USD"
    period: Literal["hourly", "daily", "weekly", "monthly", "yearly", "annually"] = "yearly"
    raw: str = ""
    equity_min: Optional[str] = None
    equity_max: Optional[str] = None
    equity_type: str = ""  # "RSU", "ISO", "NSO", "options", "shares"
    bonus_min: Optional[float] = None
    bonus_max: Optional[float] = None
    bonus_type: str = ""  # "annual", "signing", "performance", "quarterly"
    benefits_value: Optional[float] = None
    total_comp_min: Optional[float] = None
    total_comp_max: Optional[float] = None
    source: str = ""  # "posted", "estimated", "glassdoor", "levels_fyi"
    confidence: float = 0.0  # 0-1
    
    @computed_field
    @property
    def yearly_min(self) -> Optional[float]:
        if self.min_amount is None:
            return None
        multipliers = {"hourly": 2080, "daily": 260, "weekly": 52, "monthly": 12, "yearly": 1, "annually": 1}
        return self.min_amount * multipliers.get(self.period, 1)
    
    @computed_field
    @property
    def yearly_max(self) -> Optional[float]:
        if self.max_amount is None:
            return None
        multipliers = {"hourly": 2080, "daily": 260, "weekly": 52, "monthly": 12, "yearly": 1, "annually": 1}
        return self.max_amount * multipliers.get(self.period, 1)
    
    @computed_field
    @property
    def formatted(self) -> str:
        if self.min_amount and self.max_amount:
            return f"${self.min_amount:,.0f} - ${self.max_amount:,.0f} {self.period}"
        elif self.min_amount:
            return f"${self.min_amount:,.0f}+ {self.period}"
        elif self.max_amount:
            return f"Up to ${self.max_amount:,.0f} {self.period}"
        return self.raw or "Not specified"


class CompensationPackage(BaseModel):
    """Complete compensation package."""
    base_salary: Salary = Field(default_factory=Salary)
    equity: Salary = Field(default_factory=Salary)
    bonus: Salary = Field(default_factory=Salary)
    benefits: List[str] = Field(default_factory=list)
    perks: List[str] = Field(default_factory=list)
    total_estimated: Optional[float] = None
    currency: str = "USD"


# ============================================================================
# COMPANY
# ============================================================================

class Company(BaseModel, TimestampMixin, IDMixin):
    """Company/employer information."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    # Core identity
    name: str
    domain: str = ""
    logo_url: str = ""
    favicon_url: str = ""
    
    # Description
    description: str = ""
    mission: str = ""
    values: List[str] = Field(default_factory=list)
    
    # Classification
    industry: List[Industry] = Field(default_factory=list)
    size: CompanySize = CompanySize.UNKNOWN
    employee_count: Optional[int] = None
    funding_stage: FundingStage = FundingStage.UNKNOWN
    total_funding: Optional[float] = None
    last_funding_date: Optional[datetime] = None
    investors: List[str] = Field(default_factory=list)
    
    # Location
    headquarters: Location = Field(default_factory=Location)
    offices: List[Location] = Field(default_factory=list)
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED
    
    # Career
    career_url: str = ""
    ats_platform: JobSource = JobSource.UNKNOWN
    ats_config: Dict[str, Any] = Field(default_factory=dict)
    job_board_url: str = ""
    
    # Social & web
    website: str = ""
    linkedin_url: str = ""
    twitter_url: str = ""
    github_url: str = ""
    crunchbase_url: str = ""
    angellist_url: str = ""
    glassdoor_url: str = ""
    levels_fyi_url: str = ""
    
    # Metrics
    founded_year: Optional[int] = None
    revenue_range: str = ""
    valuation: Optional[float] = None
    stock_symbol: str = ""
    
    # Tags & categorization
    tags: List[str] = Field(default_factory=list)
    tech_stack: List[str] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    
    # Scraping metadata
    last_scraped_at: Optional[datetime] = None
    scrape_frequency_hours: int = 24
    scrape_priority: int = 1
    active: bool = True
    scrape_errors: int = 0
    last_scrape_status: ScrapingStatus = ScrapingStatus.PENDING
    
    # Enrichment
    enriched_at: Optional[datetime] = None
    enrichment_source: str = ""
    enrichment_data: Dict[str, Any] = Field(default_factory=dict)
    
    # Fingerprint for deduplication
    fingerprint: str = ""
    
    @model_validator(mode="after")
    def generate_fingerprint(self) -> "Company":
        content = f"{self.name.lower()}|{self.domain.lower()}"
        self.fingerprint = hashlib.sha256(content.encode()).hexdigest()[:16]
        return self


# ============================================================================
# JOB
# ============================================================================

class JobBase(BaseModel):
    """Base job fields shared across all job models."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    # Core identity
    external_id: str = ""
    source: JobSource = JobSource.UNKNOWN
    source_url: str = ""
    apply_url: str = ""
    
    # Basic info
    title: str = ""
    company: str = ""
    company_domain: str = ""
    department: str = ""
    team: str = ""
    division: str = ""
    
    # Details
    description: str = ""
    description_html: str = ""
    description_raw: str = ""  # Original unprocessed
    requirements: str = ""
    responsibilities: str = ""
    qualifications: str = ""
    nice_to_have: str = ""
    benefits: str = ""
    perks: str = ""
    
    # Location & type
    location: Location = Field(default_factory=Location)
    job_type: JobType = JobType.UNKNOWN
    experience_level: ExperienceLevel = ExperienceLevel.UNKNOWN
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED
    
    # Compensation
    salary: Salary = Field(default_factory=Salary)
    compensation_package: CompensationPackage = Field(default_factory=CompensationPackage)
    
    # Dates
    posted_date: Optional[datetime] = None
    updated_date: Optional[datetime] = None
    expires_date: Optional[datetime] = None
    filled_date: Optional[datetime] = None
    scraped_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    
    # Tags & categorization
    tags: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    
    # Metadata
    raw_data: Dict[str, Any] = Field(default_factory=dict)
    raw_html: str = ""
    page_metadata: Dict[str, Any] = Field(default_factory=dict)
    
    # Company reference
    company_logo_url: str = ""
    company_description: str = ""
    company_size: CompanySize = CompanySize.UNKNOWN
    company_industry: List[Industry] = Field(default_factory=list)
    
    # Processing
    processing_status: ProcessingStatus = ProcessingStatus.RAW
    processing_errors: List[str] = Field(default_factory=list)
    processing_warnings: List[str] = Field(default_factory=list)
    enriched_at: Optional[datetime] = None
    classification_confidence: float = 0.0
    
    # Search & analytics
    search_vector: str = ""
    embedding: List[float] = Field(default_factory=list)
    fingerprint: str = ""
    content_hash: str = ""


class Job(JobBase, IDMixin, TimestampMixin):
    """Complete job model with all fields."""
    
    @model_validator(mode="after")
    def generate_fingerprints(self) -> "Job":
        # Content hash for exact duplicate detection
        content = f"{self.title}|{self.description}|{self.requirements}"
        self.content_hash = hashlib.sha256(content.encode()).hexdigest()[:32]
        
        # Fingerprint for fuzzy duplicate detection
        fp_content = f"{self.company.lower()}|{self.title.lower()}|{self.location.raw.lower()}"
        self.fingerprint = hashlib.sha256(fp_content.encode()).hexdigest()[:16]
        
        # Search vector for full-text search
        search_parts = [
            self.title, self.company, self.description,
            self.requirements, self.location.raw,
            " ".join(self.skills), " ".join(self.tags)
        ]
        self.search_vector = " ".join(filter(None, search_parts)).lower()
        
        return self
    
    @computed_field
    @property
    def is_active(self) -> bool:
        if self.expires_date and self.expires_date < datetime.now(timezone.utc):
            return False
        if self.filled_date:
            return False
        return True
    
    @computed_field
    @property
    def age_days(self) -> int:
        if self.posted_date:
            return (datetime.now(timezone.utc) - self.posted_date).days
        return 0
    
    @computed_field
    @property
    def is_remote(self) -> bool:
        return self.remote_policy == RemotePolicy.REMOTE or self.location.remote
    
    @computed_field
    @property
    def salary_range(self) -> str:
        return self.salary.formatted


class JobCreate(JobBase):
    """Model for creating new jobs."""
    pass


class JobUpdate(BaseModel):
    """Model for updating jobs."""
    title: Optional[str] = None
    description: Optional[str] = None
    location: Optional[Location] = None
    salary: Optional[Salary] = None
    job_type: Optional[JobType] = None
    experience_level: Optional[ExperienceLevel] = None
    tags: Optional[List[str]] = None
    skills: Optional[List[str]] = None
    status: Optional[ProcessingStatus] = None
    expires_date: Optional[datetime] = None
    filled_date: Optional[datetime] = None


class JobSearchFilters(BaseModel):
    """Filters for job search."""
    query: str = ""
    company: Optional[str] = None
    company_domain: Optional[str] = None
    location: Optional[str] = None
    remote_policy: Optional[RemotePolicy] = None
    job_type: Optional[JobType] = None
    experience_level: Optional[ExperienceLevel] = None
    min_salary: Optional[float] = None
    max_salary: Optional[float] = None
    currency: str = "USD"
    skills: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    source: Optional[JobSource] = None
    posted_after: Optional[datetime] = None
    posted_before: Optional[datetime] = None
    is_active: bool = True
    has_salary: bool = False
    page: int = 1
    page_size: int = 20
    sort_by: str = "posted_date"
    sort_order: str = "desc"


class JobSearchResult(BaseModel):
    """Paginated job search results."""
    jobs: List[Job] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 0
    facets: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    took_ms: int = 0


# ============================================================================
# SCRAPING
# ============================================================================

class ScrapingJob(BaseModel, TimestampMixin, IDMixin):
    """Represents a scraping job/task."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    company_id: str = ""
    company_name: str = ""
    company_domain: str = ""
    career_url: str = ""
    ats_platform: JobSource = JobSource.UNKNOWN
    
    status: ScrapingStatus = ScrapingStatus.PENDING
    priority: int = 1
    scheduled_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    pages_scraped: int = 0
    jobs_found: int = 0
    jobs_new: int = 0
    jobs_updated: int = 0
    jobs_failed: int = 0
    
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    stats: Dict[str, Any] = Field(default_factory=dict)
    
    retry_count: int = 0
    max_retries: int = 3
    parent_job_id: Optional[str] = None
    
    worker_id: str = ""
    worker_hostname: str = ""
    
    config_snapshot: Dict[str, Any] = Field(default_factory=dict)


class ScrapingRun(BaseModel, TimestampMixin, IDMixin):
    """Represents a complete scraping run across multiple companies."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    name: str = ""
    description: str = ""
    trigger: str = "manual"  # "manual", "scheduled", "api", "webhook", "incremental"
    
    status: ScrapingStatus = ScrapingStatus.PENDING
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    companies_total: int = 0
    companies_queued: int = 0
    companies_running: int = 0
    companies_completed: int = 0
    companies_failed: int = 0
    
    jobs_found: int = 0
    jobs_new: int = 0
    jobs_updated: int = 0
    jobs_failed: int = 0
    
    errors: List[str] = Field(default_factory=list)
    config: Dict[str, Any] = Field(default_factory=dict)
    
    # Metrics
    duration_seconds: float = 0.0
    avg_jobs_per_company: float = 0.0
    success_rate: float = 0.0


# ============================================================================
# AI/ML
# ============================================================================

class AIExtractionResult(BaseModel):
    """Result of AI-powered job extraction."""
    title: str = ""
    company: str = ""
    description: str = ""
    requirements: str = ""
    responsibilities: str = ""
    qualifications: str = ""
    benefits: str = ""
    location: Location = Field(default_factory=Location)
    job_type: JobType = JobType.UNKNOWN
    experience_level: ExperienceLevel = ExperienceLevel.UNKNOWN
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED
    salary: Salary = Field(default_factory=Salary)
    skills: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    confidence: float = 0.0
    raw_response: str = ""
    model_used: str = ""
    tokens_used: int = 0
    cost_usd: float = 0.0


class AIClassificationResult(BaseModel):
    """Result of AI classification."""
    categories: List[Dict[str, float]] = Field(default_factory=list)  # [{"category": "engineering", "confidence": 0.95}]
    experience_level: Dict[str, float] = Field(default_factory=dict)
    job_type: Dict[str, float] = Field(default_factory=dict)
    remote_policy: Dict[str, float] = Field(default_factory=dict)
    industry: Dict[str, float] = Field(default_factory=list)
    seniority_score: float = 0.0  # 0-1
    skill_tags: List[str] = Field(default_factory=list)
    model_used: str = ""
    confidence: float = 0.0


class SkillTaxonomy(BaseModel):
    """Skill taxonomy for normalization."""
    skills: Dict[str, Dict] = Field(default_factory=dict)  # skill -> {category, aliases, related}
    categories: List[str] = Field(default_factory=list)
    version: str = "1.0"
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ============================================================================
# EVENTS / STREAMING
# ============================================================================

class JobEvent(BaseModel):
    """Event for job changes (Kafka/Redis streams)."""
    event_type: Literal["created", "updated", "deleted", "expired", "filled", "reposted"]
    job_id: str
    job: Optional[Job] = None
    previous_job: Optional[Job] = None
    changed_fields: List[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = ""
    correlation_id: str = ""


class CompanyEvent(BaseModel):
    """Event for company changes."""
    event_type: Literal["created", "updated", "deleted", "discovered", "enriched"]
    company_id: str
    company: Optional[Company] = None
    previous_company: Optional[Company] = None
    changed_fields: List[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = ""


class MetricEvent(BaseModel):
    """Metric event for monitoring."""
    metric_name: str
    value: float
    labels: Dict[str, str] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    unit: str = ""


# ============================================================================
# WEBHOOKS
# ============================================================================

class WebhookEvent(BaseModel):
    """Webhook payload for external notifications."""
    event: str
    payload: Dict[str, Any]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    webhook_id: str = ""
    signature: str = ""


class WebhookConfig(BaseModel):
    """Webhook configuration."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    url: str
    events: List[str] = Field(default_factory=list)
    secret: str = ""
    active: bool = True
    retry_count: int = 3
    timeout: int = 30
    headers: Dict[str, str] = Field(default_factory=dict)
    filter: Dict[str, Any] = Field(default_factory=dict)


# ============================================================================
# API RESPONSES
# ============================================================================

class APIResponse(BaseModel):
    """Standard API response wrapper."""
    success: bool = True
    data: Any = None
    error: Optional[str] = None
    message: str = ""
    meta: Dict[str, Any] = Field(default_factory=dict)


class PaginatedResponse(BaseModel):
    """Paginated response wrapper."""
    items: List[Any] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 0
    has_next: bool = False
    has_prev: bool = False


class HealthCheck(BaseModel):
    """Health check response."""
    status: Literal["healthy", "degraded", "unhealthy"]
    version: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    checks: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    uptime_seconds: float = 0.0


# ============================================================================
# EXPORT / IMPORT
# ============================================================================

class ExportJob(BaseModel, TimestampMixin, IDMixin):
    """Job export task."""
    name: str = ""
    format: Literal["json", "csv", "parquet", "excel", "ndjson"] = "json"
    filters: JobSearchFilters = Field(default_factory=JobSearchFilters)
    status: ScrapingStatus = ScrapingStatus.PENDING
    file_path: str = ""
    file_size: int = 0
    record_count: int = 0
    download_url: str = ""
    expires_at: Optional[datetime] = None


class ImportJob(BaseModel, TimestampMixin, IDMixin):
    """Job import task."""
    name: str = ""
    source: str = ""  # "file", "api", "partner", "s3"
    file_path: str = ""
    format: str = ""
    status: ScrapingStatus = ScrapingStatus.PENDING
    total_records: int = 0
    processed_records: int = 0
    successful_records: int = 0
    failed_records: int = 0
    errors: List[str] = Field(default_factory=list)
    mapping: Dict[str, str] = Field(default_factory=dict)