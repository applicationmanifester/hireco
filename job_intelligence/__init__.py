"""
Job Intelligence Platform - Enterprise Job Scraping & Intelligence

A production-grade platform for scraping, processing, and analyzing job listings
from company career portals with AI-powered extraction, real-time streaming,
and distributed architecture.

Features:
- Multi-ATS support (Greenhouse, Lever, Workday, 20+ platforms)
- AI-powered extraction & classification (GPT-4, Claude)
- Distributed scraping with proxy rotation & CAPTCHA solving
- Real-time event streaming (Kafka, Redis Streams)
- Vector search & semantic similarity
- GraphQL & REST APIs
- Horizontal scaling with Kubernetes
"""

from .config import (
    Settings, get_settings, Environment, LogLevel,
    DatabaseConfig, RedisConfig, KafkaConfig,
    BrowserConfig, ProxyConfig, CaptchaConfig,
    RateLimitConfig, ScrapingConfig, AIConfig,
    StorageConfig, MonitoringConfig, APIConfig,
    SchedulerConfig,
)
from .models import (
    Job, Company, Location, Salary, CompensationPackage,
    JobSource, JobType, ExperienceLevel, RemotePolicy,
    CompanySize, FundingStage, Industry,
    ScrapingStatus, ProcessingStatus,
    JobEvent, CompanyEvent, MetricEvent,
    ScrapingJob, ScrapingRun,
    AIExtractionResult, AIClassificationResult, SkillTaxonomy,
    JobSearchFilters, JobSearchResult,
    PaginatedResponse, APIResponse, HealthCheck,
)
from .orchestrator import JobOrchestrator, ScrapingScheduler, OrchestratorMode, get_orchestrator, get_scheduler
from .scrapers import (
    BaseScraper, ScraperFactory, get_scraper_for_company,
    GreenhouseScraper, LeverScraper, WorkdayScraper, GenericScraper,
    ProxyManager, CaptchaSolver, RateLimiter,
)
from .ai.extraction import (
    ExtractionPipeline, SkillExtractor, CompanyEnricher,
    get_extraction_pipeline, get_skill_extractor, get_company_enricher,
)
from .infrastructure.database import get_database, DatabaseManager, CompanyRepository, JobRepository, ScrapingRepository
from .infrastructure.cache import get_cache, get_job_cache, MultiTierCache, JobCache, RateLimitCache
from .infrastructure.queue import get_event_bus, get_kafka_queue, get_redis_stream_queue, EventBus, DeadLetterQueue, PriorityQueue

__version__ = "2.0.0"
__all__ = [
    # Config
    "Settings", "get_settings", "Environment", "LogLevel",
    "DatabaseConfig", "RedisConfig", "KafkaConfig",
    "BrowserConfig", "ProxyConfig", "CaptchaConfig",
    "RateLimitConfig", "ScrapingConfig", "AIConfig",
    "StorageConfig", "MonitoringConfig", "APIConfig",
    "SchedulerConfig",
    # Models
    "Job", "Company", "Location", "Salary", "CompensationPackage",
    "JobSource", "JobType", "ExperienceLevel", "RemotePolicy",
    "CompanySize", "FundingStage", "Industry",
    "ScrapingStatus", "ProcessingStatus",
    "JobEvent", "CompanyEvent", "MetricEvent",
    "ScrapingJob", "ScrapingRun",
    "AIExtractionResult", "AIClassificationResult", "SkillTaxonomy",
    "JobSearchFilters", "JobSearchResult",
    "PaginatedResponse", "APIResponse", "HealthCheck",
    # Orchestration
    "JobOrchestrator", "ScrapingScheduler", "OrchestratorMode",
    "get_orchestrator", "get_scheduler",
    # Scrapers
    "BaseScraper", "ScraperFactory", "get_scraper_for_company",
    "GreenhouseScraper", "LeverScraper", "WorkdayScraper", "GenericScraper",
    "ProxyManager", "CaptchaSolver", "RateLimiter",
    # AI
    "ExtractionPipeline", "SkillExtractor", "CompanyEnricher",
    "get_extraction_pipeline", "get_skill_extractor", "get_company_enricher",
    # Infrastructure
    "get_database", "DatabaseManager", "CompanyRepository", "JobRepository", "ScrapingRepository",
    "get_cache", "get_job_cache", "MultiTierCache", "JobCache", "RateLimitCache",
    "get_event_bus", "get_kafka_queue", "get_redis_stream_queue",
    "EventBus", "DeadLetterQueue", "PriorityQueue",
]