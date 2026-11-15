"""
Enterprise configuration for Job Intelligence Platform.
Supports multi-environment, secrets management, feature flags.
"""
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from enum import Enum
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator
import yaml


class Environment(str, Enum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TESTING = "testing"


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass
class DatabaseConfig:
    """PostgreSQL configuration with connection pooling."""
    host: str = "localhost"
    port: int = 5432
    database: str = "job_intelligence"
    username: str = "postgres"
    password: str = "postgres"
    pool_min: int = 10
    pool_max: int = 50
    pool_timeout: int = 30
    command_timeout: int = 60
    ssl_mode: str = "prefer"
    
    @property
    def dsn(self) -> str:
        return f"postgresql://{self.username}:{self.password}@{self.host}:{self.port}/{self.database}?sslmode={self.ssl_mode}"
    
    @property
    def async_dsn(self) -> str:
        return f"postgresql+asyncpg://{self.username}:{self.password}@{self.host}:{self.port}/{self.database}?sslmode={self.ssl_mode}"


@dataclass
class RedisConfig:
    """Redis configuration for caching, queues, pub/sub."""
    host: str = "localhost"
    port: int = 6379
    password: Optional[str] = None
    db: int = 0
    max_connections: int = 100
    socket_timeout: int = 5
    socket_connect_timeout: int = 5
    decode_responses: bool = True
    
    @property
    def url(self) -> str:
        auth = f":{self.password}@" if self.password else ""
        return f"redis://{auth}{self.host}:{self.port}/{self.db}"


@dataclass
class KafkaConfig:
    """Kafka configuration for event streaming."""
    bootstrap_servers: List[str] = field(default_factory=lambda: ["localhost:9092"])
    client_id: str = "job-intelligence"
    group_id: str = "job-processors"
    topics: Dict[str, str] = field(default_factory=lambda: {
        "jobs.raw": "jobs.raw",
        "jobs.enriched": "jobs.enriched",
        "jobs.classified": "jobs.classified",
        "jobs.deduplicated": "jobs.deduplicated",
        "jobs.indexed": "jobs.indexed",
        "companies.discovered": "companies.discovered",
        "metrics.scraping": "metrics.scraping",
        "alerts.scraping": "alerts.scraping",
    })
    producer_config: Dict[str, Any] = field(default_factory=lambda: {
        "acks": "all",
        "retries": 3,
        "max_in_flight_requests_per_connection": 5,
        "compression_type": "snappy",
        "linger_ms": 10,
        "batch_size": 16384,
    })
    consumer_config: Dict[str, Any] = field(default_factory=lambda: {
        "auto_offset_reset": "latest",
        "enable_auto_commit": True,
        "auto_commit_interval_ms": 5000,
        "max_poll_records": 500,
        "session_timeout_ms": 30000,
        "heartbeat_interval_ms": 10000,
    })


@dataclass
class BrowserConfig:
    """Playwright/Chrome configuration with anti-detection."""
    enabled: bool = True
    headless: bool = True
    viewport_width: int = 1920
    viewport_height: int = 1080
    user_agent: str = ""
    locale: str = "en-US"
    timezone: str = "America/Los_Angeles"
    args: List[str] = field(default_factory=lambda: [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-web-security",
        "--disable-features=IsolateOrigins,site-per-process",
        "--disable-site-isolation-trials",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-plugins",
        "--disable-background-networking",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-ipc-flooding-protection",
    ])
    stealth_scripts: List[str] = field(default_factory=list)
    proxy: Optional[str] = None
    proxy_auth: Optional[Dict[str, str]] = None
    timeout: int = 60000
    navigation_timeout: int = 60000
    wait_for_network_idle: bool = True
    block_resources: List[str] = field(default_factory=lambda: ["image", "font", "media"])
    
    # Fingerprint rotation
    rotate_fingerprint: bool = True
    fingerprint_pool_size: int = 100


@dataclass
class ProxyConfig:
    """Proxy configuration with rotation and health checks."""
    enabled: bool = False
    providers: List[str] = field(default_factory=list)  # "brightdata", "oxylabs", "smartproxy", "custom"
    rotation_strategy: str = "round_robin"  # "round_robin", "random", "sticky_session"
    health_check_interval: int = 300
    max_failures: int = 3
    timeout: int = 30
    country_codes: List[str] = field(default_factory=lambda: ["US", "CA", "GB", "DE", "AU"])
    
    # Residential proxies
    residential_enabled: bool = False
    residential_provider: str = ""
    residential_username: str = ""
    residential_password: str = ""
    
    # Datacenter proxies
    datacenter_enabled: bool = False
    datacenter_ips: List[str] = field(default_factory=list)


@dataclass
class CaptchaConfig:
    """CAPTCHA solving configuration."""
    enabled: bool = False
    provider: str = "2captcha"  # "2captcha", "capsolver", "anticaptcha", "custom"
    api_key: str = ""
    timeout: int = 120
    polling_interval: int = 5
    max_retries: int = 3
    
    # Site-specific configs
    site_configs: Dict[str, Dict] = field(default_factory=dict)


@dataclass
class RateLimitConfig:
    """Advanced rate limiting with token bucket and adaptive scaling."""
    requests_per_second: float = 10.0
    burst_size: int = 20
    per_domain: bool = True
    per_ip: bool = True
    
    # Adaptive rate limiting
    adaptive: bool = True
    min_rps: float = 0.5
    max_rps: float = 100.0
    backoff_factor: float = 0.5
    success_threshold: float = 0.95
    error_threshold: float = 0.05
    window_size: int = 60  # seconds
    
    # Respect robots.txt
    respect_robots_txt: bool = True
    robots_txt_cache_ttl: int = 3600


@dataclass
class ScrapingConfig:
    """Scraping behavior configuration."""
    max_concurrent_companies: int = 50
    max_concurrent_pages_per_company: int = 5
    max_pages_per_company: int = 1000
    max_jobs_per_company: int = 5000
    
    # Retry logic
    max_retries: int = 3
    retry_backoff_base: float = 2.0
    retry_backoff_max: float = 60.0
    retry_on_status: List[int] = field(default_factory=lambda: [429, 500, 502, 503, 504])
    
    # Timeouts
    request_timeout: int = 30
    page_load_timeout: int = 60
    script_timeout: int = 30
    
    # Behavior
    follow_redirects: bool = True
    max_redirects: int = 10
    verify_ssl: bool = True
    
    # Content handling
    max_content_size: int = 50 * 1024 * 1024  # 50MB
    decompress: bool = True
    
    # Deduplication
    dedupe_enabled: bool = True
    dedupe_window_hours: int = 24
    fingerprint_fields: List[str] = field(default_factory=lambda: [
        "company", "title", "location_raw", "description_hash"
    ])


@dataclass
class AIConfig:
    """AI/ML configuration for extraction, classification, enrichment."""
    enabled: bool = True
    
    # LLM providers
    openai_api_key: str = ""
    openai_org_id: str = ""
    anthropic_api_key: str = ""
    
    # Models
    extraction_model: str = "gpt-4-turbo-preview"
    classification_model: str = "gpt-3.5-turbo"
    embedding_model: str = "text-embedding-3-small"
    local_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    
    # Parameters
    temperature: float = 0.1
    max_tokens: int = 4000
    timeout: int = 60
    
    # Batch processing
    batch_size: int = 10
    max_concurrent_requests: int = 5
    
    # Classification
    job_categories: List[str] = field(default_factory=lambda: [
        "engineering", "data_science", "product", "design", "sales",
        "marketing", "operations", "finance", "hr", "legal",
        "customer_success", "security", "devops", "management",
        "healthcare", "education", "finance_fintech", "crypto_blockchain"
    ])
    
    experience_levels: List[str] = field(default_factory=lambda: [
        "intern", "entry", "junior", "mid", "senior", "lead", "principal", "executive"
    ])
    
    job_types: List[str] = field(default_factory=lambda: [
        "full_time", "part_time", "contract", "freelance", "internship", "temporary"
    ])
    
    # Skill extraction
    skill_taxonomy_path: str = "data/skills_taxonomy.json"
    extract_skills: bool = True
    extract_salary: bool = True
    extract_benefits: bool = True
    extract_remote_policy: bool = True
    
    # Enrichment
    enrich_company: bool = True
    enrich_with_linkedin: bool = False
    enrich_with_crunchbase: bool = False


@dataclass
class StorageConfig:
    """Multi-storage configuration."""
    # PostgreSQL
    postgres: DatabaseConfig = field(default_factory=DatabaseConfig)
    
    # Elasticsearch
    elasticsearch_hosts: List[str] = field(default_factory=lambda: ["http://localhost:9200"])
    elasticsearch_username: str = ""
    elasticsearch_password: str = ""
    elasticsearch_index_prefix: str = "jobs"
    elasticsearch_number_of_shards: int = 5
    elasticsearch_number_of_replicas: int = 1
    
    # Vector DB
    vector_db: str = "qdrant"  # "qdrant", "pinecone", "weaviate", "pgvector"
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_api_key: str = ""
    pinecone_api_key: str = ""
    pinecone_environment: str = ""
    pinecone_index: str = "jobs"
    weaviate_host: str = "localhost"
    weaviate_port: int = 8080
    
    # Object storage
    s3_enabled: bool = False
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_endpoint_url: str = ""
    
    # Redis cache
    redis: RedisConfig = field(default_factory=RedisConfig)
    cache_ttl: int = 3600
    cache_prefix: str = "ji:"


@dataclass
class MonitoringConfig:
    """Observability configuration."""
    # Prometheus
    prometheus_enabled: bool = True
    prometheus_port: int = 9090
    prometheus_path: str = "/metrics"
    
    # OpenTelemetry
    otel_enabled: bool = True
    otel_endpoint: str = "http://localhost:4317"
    otel_service_name: str = "job-intelligence"
    otel_sample_rate: float = 0.1
    
    # Logging
    log_level: LogLevel = LogLevel.INFO
    log_format: str = "json"  # "json", "console"
    log_file: str = ""
    
    # Sentry
    sentry_dsn: str = ""
    sentry_environment: str = ""
    sentry_traces_sample_rate: float = 0.1
    
    # Health checks
    health_check_interval: int = 30
    health_check_timeout: int = 10


@dataclass
class APIConfig:
    """API server configuration."""
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 4
    reload: bool = False
    
    # Auth
    auth_enabled: bool = True
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 60
    api_key_header: str = "X-API-Key"
    
    # Rate limiting
    rate_limit_requests: int = 1000
    rate_limit_window: int = 60
    
    # CORS
    cors_origins: List[str] = field(default_factory=lambda: ["*"])
    cors_allow_credentials: bool = True
    
    # Docs
    docs_enabled: bool = True
    docs_url: str = "/docs"
    redoc_url: str = "/redoc"


@dataclass
class SchedulerConfig:
    """Job scheduling configuration."""
    enabled: bool = True
    timezone: str = "UTC"
    
    # Default schedules
    full_scrape_cron: str = "0 2 * * *"  # Daily at 2 AM
    incremental_scrape_cron: str = "*/15 * * * *"  # Every 15 min
    discovery_cron: str = "0 3 * * 0"  # Weekly on Sunday
    enrichment_cron: str = "0 4 * * *"  # Daily at 4 AM
    cleanup_cron: str = "0 5 * * *"  # Daily at 5 AM
    
    # Job defaults
    max_instances: int = 1
    coalesce: bool = True
    misfire_grace_time: int = 300


class Settings(BaseSettings):
    """Main settings class with environment variable support."""
    model_config = SettingsConfigDict(
        env_file = ".env",
        env_file_encoding = "utf-8",
        case_sensitive = False,
        extra = "ignore",
    )
    
    # Environment
    environment: Environment = Environment.DEVELOPMENT
    debug: bool = False
    testing: bool = False
    
    # Project info
    project_name: str = "Job Intelligence Platform"
    version: str = "2.0.0"
    api_prefix: str = "/api/v1"
    
    # Component configs
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)
    kafka: KafkaConfig = field(default_factory=KafkaConfig)
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    proxy: ProxyConfig = field(default_factory=ProxyConfig)
    captcha: CaptchaConfig = field(default_factory=CaptchaConfig)
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    scraping: ScrapingConfig = field(default_factory=ScrapingConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    monitoring: MonitoringConfig = field(default_factory=MonitoringConfig)
    api: APIConfig = field(default_factory=APIConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    
    # Feature flags
    features: Dict[str, bool] = field(default_factory=lambda: {
        "ai_extraction": True,
        "ai_classification": True,
        "ai_enrichment": True,
        "vector_search": True,
        "real_time_streaming": True,
        "distributed_scraping": True,
        "proxy_rotation": False,
        "captcha_solving": False,
        "browser_automation": True,
        "incremental_scraping": True,
        "company_discovery": True,
        "skill_extraction": True,
        "salary_estimation": True,
        "remote_detection": True,
        "duplicate_detection": True,
        "data_validation": True,
        "webhook_notifications": True,
        "graphql_api": True,
        "rest_api": True,
        "admin_dashboard": False,
    })
    
    @field_validator("environment", mode="before")
    @classmethod
    def parse_environment(cls, v: str) -> Environment:
        if isinstance(v, str):
            return Environment(v.lower())
        return v
    
    def is_production(self) -> bool:
        return self.environment == Environment.PRODUCTION
    
    def is_development(self) -> bool:
        return self.environment == Environment.DEVELOPMENT


# Global settings instance
_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Get global settings instance (singleton)."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def load_settings_from_yaml(path: str) -> Settings:
    """Load settings from YAML file."""
    with open(path, 'r') as f:
        data = yaml.safe_load(f)
    return Settings(**data)


def reset_settings():
    """Reset global settings (for testing)."""
    global _settings
    _settings = None