"""
FastAPI REST API and GraphQL API for Job Intelligence Platform.
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, HTTPException, Depends, Query, BackgroundTasks, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

import strawberry
from strawberry.fastapi import GraphQLRouter

from ..config import get_settings, Settings
from ..models import (
    Job, Company, JobSearchFilters, JobSearchResult, PaginatedResponse,
    JobSource, JobType, ExperienceLevel, RemotePolicy, CompanySize,
    FundingStage, Industry, ScrapingStatus, HealthCheck,
    ScrapingRun, ScrapingJob, WebhookConfig, ExportJob
)
from ..orchestrator import get_orchestrator, get_scheduler, JobOrchestrator, OrchestratorMode
from ..infrastructure.database import get_database, CompanyRepository, JobRepository, ScrapingRepository

logger = logging.getLogger(__name__)

settings = get_settings()
security = HTTPBearer(auto_error=False)


# ============================================================================
# AUTH
# ============================================================================

async def verify_api_key(credentials: HTTPAuthorizationCredentials = Depends(security)) -> bool:
    """Verify API key if auth enabled."""
    if not settings.api.auth_enabled:
        return True
    
    if not credentials:
        raise HTTPException(status_code=401, detail="Missing API key")
    
    # In production, validate against stored keys
    # For now, accept any key
    return True


# ============================================================================
# LIFESPAN
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting Job Intelligence API")
    
    # Initialize orchestrator
    orchestrator = await get_orchestrator()
    
    # Start scheduler if enabled
    if settings.scheduler.enabled:
        scheduler = await get_scheduler()
    
    yield
    
    # Shutdown
    logger.info("Shutting down Job Intelligence API")
    from ..orchestrator import close_orchestrator
    await close_orchestrator()


# ============================================================================
# FASTAPI APP
# ============================================================================

app = FastAPI(
    title="Job Intelligence Platform API",
    description="Enterprise job scraping, search, and analytics API",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=settings.api.docs_url if settings.api.docs_enabled else None,
    redoc_url=settings.api.redoc_url if settings.api.docs_enabled else None,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.api.cors_origins,
    allow_credentials=settings.api.cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# REQUEST/RESPONSE MODELS
# ============================================================================

class JobSearchRequest(BaseModel):
    query: str = ""
    company: Optional[str] = None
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
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    sort_by: str = "posted_date"
    sort_order: str = "desc"


class CompanyCreateRequest(BaseModel):
    name: str
    domain: str
    career_url: Optional[str] = None
    ats_platform: Optional[JobSource] = None
    ats_config: Dict[str, Any] = Field(default_factory=dict)
    industry: List[Industry] = Field(default_factory=list)
    size: CompanySize = CompanySize.UNKNOWN
    funding_stage: FundingStage = FundingStage.UNKNOWN
    tags: List[str] = Field(default_factory=list)
    description: str = ""


class CompanyUpdateRequest(BaseModel):
    career_url: Optional[str] = None
    ats_platform: Optional[JobSource] = None
    ats_config: Optional[Dict[str, Any]] = None
    industry: Optional[List[Industry]] = None
    size: Optional[CompanySize] = None
    funding_stage: Optional[FundingStage] = None
    tags: Optional[List[str]] = None
    description: Optional[str] = None
    active: Optional[bool] = None


class ScrapingRunRequest(BaseModel):
    mode: OrchestratorMode = OrchestratorMode.FULL
    company_limit: Optional[int] = None


class WebhookCreateRequest(BaseModel):
    url: str
    events: List[str] = Field(default_factory=list)
    secret: str = ""
    filter: Dict[str, Any] = Field(default_factory=dict)


# ============================================================================
# DEPENDENCIES
# ============================================================================

async def get_company_repo() -> CompanyRepository:
    db = await get_database()
    return CompanyRepository(db)


async def get_job_repo() -> JobRepository:
    db = await get_database()
    return JobRepository(db)


async def get_scraping_repo() -> ScrapingRepository:
    db = await get_database()
    return ScrapingRepository(db)


async def get_orchestrator_dep() -> JobOrchestrator:
    return await get_orchestrator()


# ============================================================================
# HEALTH CHECK
# ============================================================================

@app.get("/health", response_model=HealthCheck)
async def health_check():
    """Health check endpoint."""
    db = await get_database()
    db_health = await db.health_check()
    
    # Check other components
    checks = {
        "database": db_health,
        "api": {"status": "healthy"},
    }
    
    # Overall status
    statuses = [c.get("status", "unhealthy") for c in checks.values()]
    overall = "healthy" if all(s == "healthy" for s in statuses) else "degraded"
    if any(s == "unhealthy" for s in statuses):
        overall = "unhealthy"
    
    return HealthCheck(
        status=overall,
        version=settings.version,
        checks=checks,
    )


# ============================================================================
# JOB ENDPOINTS
# ============================================================================

@app.get("/api/v1/jobs", response_model=PaginatedResponse)
async def search_jobs(
    request: JobSearchRequest = Depends(),
    job_repo: JobRepository = Depends(get_job_repo),
    _: bool = Depends(verify_api_key),
):
    """Search jobs with filters and pagination."""
    filters = request.model_dump(exclude={"page", "page_size", "sort_by", "sort_order"})
    
    jobs, total = await job_repo.search(
        filters=filters,
        page=request.page,
        page_size=request.page_size,
        sort_by=request.sort_by,
        sort_order=request.sort_order,
    )
    
    return PaginatedResponse(
        items=[job.model_dump() for job in jobs],
        total=total,
        page=request.page,
        page_size=request.page_size,
        total_pages=(total + request.page_size - 1) // request.page_size,
        has_next=request.page * request.page_size < total,
        has_prev=request.page > 1,
    )


@app.get("/api/v1/jobs/{job_id}", response_model=Job)
async def get_job(
    job_id: str,
    job_repo: JobRepository = Depends(get_job_repo),
    _: bool = Depends(verify_api_key),
):
    """Get job by ID."""
    job = await job_repo.get_by_id(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/v1/jobs/fingerprint/{fingerprint}", response_model=Job)
async def get_job_by_fingerprint(
    fingerprint: str,
    job_repo: JobRepository = Depends(get_job_repo),
    _: bool = Depends(verify_api_key),
):
    """Get job by fingerprint."""
    job = await job_repo.get_by_fingerprint(fingerprint)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/v1/jobs/stats/summary")
async def get_job_stats(
    job_repo: JobRepository = Depends(get_job_repo),
    _: bool = Depends(verify_api_key),
):
    """Get job statistics."""
    return await job_repo.get_stats()


@app.get("/api/v1/jobs/stats/facets")
async def get_job_facets(
    job_repo: JobRepository = Depends(get_job_repo),
    _: bool = Depends(verify_api_key),
):
    """Get facet counts for search UI."""
    return await job_repo.get_facets()


# ============================================================================
# COMPANY ENDPOINTS
# ============================================================================

@app.get("/api/v1/companies", response_model=PaginatedResponse)
async def list_companies(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    active_only: bool = True,
    industry: Optional[Industry] = None,
    size: Optional[CompanySize] = None,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """List companies with pagination."""
    companies = await company_repo.get_active_companies() if active_only else []
    
    # Filter
    if industry:
        companies = [c for c in companies if industry in c.industry]
    if size:
        companies = [c for c in companies if c.size == size]
    
    # Paginate
    start = (page - 1) * page_size
    end = start + page_size
    paginated = companies[start:end]
    
    return PaginatedResponse(
        items=[c.model_dump() for c in paginated],
        total=len(companies),
        page=page,
        page_size=page_size,
        total_pages=(len(companies) + page_size - 1) // page_size,
        has_next=end < len(companies),
        has_prev=page > 1,
    )


@app.get("/api/v1/companies/{company_id}", response_model=Company)
async def get_company(
    company_id: str,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """Get company by ID."""
    company = await company_repo.get_by_id(company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@app.get("/api/v1/companies/domain/{domain}", response_model=Company)
async def get_company_by_domain(
    domain: str,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """Get company by domain."""
    company = await company_repo.get_by_domain(domain)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@app.post("/api/v1/companies", response_model=Company, status_code=status.HTTP_201_CREATED)
async def create_company(
    request: CompanyCreateRequest,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """Create new company."""
    # Check if domain exists
    existing = await company_repo.get_by_domain(request.domain)
    if existing:
        raise HTTPException(status_code=409, detail="Company with this domain already exists")
    
    company = Company(
        name=request.name,
        domain=request.domain,
        career_url=request.career_url or "",
        ats_platform=request.ats_platform or JobSource.UNKNOWN,
        ats_config=request.ats_config,
        industry=request.industry,
        size=request.size,
        funding_stage=request.funding_stage,
        tags=request.tags,
        description=request.description,
    )
    
    await company_repo.create(company)
    return company


@app.patch("/api/v1/companies/{company_id}", response_model=Company)
async def update_company(
    company_id: str,
    request: CompanyUpdateRequest,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """Update company."""
    company = await company_repo.get_by_id(company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    
    update_data = request.model_dump(exclude_unset=True)
    updated = await company_repo.update(company_id, update_data)
    return updated


@app.delete("/api/v1/companies/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_company(
    company_id: str,
    company_repo: CompanyRepository = Depends(get_company_repo),
    _: bool = Depends(verify_api_key),
):
    """Delete company (soft delete - mark inactive)."""
    await company_repo.update(company_id, {"active": False})


# ============================================================================
# SCRAPING ENDPOINTS
# ============================================================================

@app.post("/api/v1/scraping/runs", response_model=ScrapingRun)
async def create_scraping_run(
    request: ScrapingRunRequest,
    background_tasks: BackgroundTasks,
    orchestrator: JobOrchestrator = Depends(get_orchestrator_dep),
    _: bool = Depends(verify_api_key),
):
    """Start a new scraping run."""
    if request.mode == OrchestratorMode.FULL:
        background_tasks.add_task(orchestrator.run_full_scrape, request.company_limit)
    elif request.mode == OrchestratorMode.INCREMENTAL:
        background_tasks.add_task(orchestrator.run_incremental_scrape)
    elif request.mode == OrchestratorMode.DISCOVERY:
        background_tasks.add_task(orchestrator.run_discovery, [])
    elif request.mode == OrchestratorMode.ENRICHMENT:
        background_tasks.add_task(orchestrator.run_enrichment)
    
    # Return a placeholder run (actual run created in background)
    return ScrapingRun(
        name=f"{request.mode.value} scrape",
        trigger="api",
        status=ScrapingStatus.QUEUED,
    )


@app.get("/api/v1/scraping/runs", response_model=PaginatedResponse)
async def list_scraping_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    scraping_repo: ScrapingRepository = Depends(get_scraping_repo),
    _: bool = Depends(verify_api_key),
):
    """List scraping runs."""
    # This would query the database
    return PaginatedResponse(items=[], total=0, page=page, page_size=page_size)


@app.get("/api/v1/scraping/runs/{run_id}", response_model=ScrapingRun)
async def get_scraping_run(
    run_id: str,
    scraping_repo: ScrapingRepository = Depends(get_scraping_repo),
    _: bool = Depends(verify_api_key),
):
    """Get scraping run by ID."""
    # Query database
    raise HTTPException(status_code=404, detail="Not implemented")


@app.get("/api/v1/scraping/status")
async def get_scraping_status(
    orchestrator: JobOrchestrator = Depends(get_orchestrator_dep),
    _: bool = Depends(verify_api_key),
):
    """Get current scraping status."""
    return orchestrator.get_stats()


# ============================================================================
# WEBHOOK ENDPOINTS
# ============================================================================

@app.post("/api/v1/webhooks", response_model=WebhookConfig)
async def create_webhook(
    request: WebhookCreateRequest,
    _: bool = Depends(verify_api_key),
):
    """Create webhook subscription."""
    # Store in database
    return WebhookConfig(
        url=request.url,
        events=request.events,
        secret=request.secret,
        filter=request.filter,
    )


@app.get("/api/v1/webhooks", response_model=List[WebhookConfig])
async def list_webhooks(
    _: bool = Depends(verify_api_key),
):
    """List webhooks."""
    return []


@app.delete("/api/v1/webhooks/{webhook_id}")
async def delete_webhook(
    webhook_id: str,
    _: bool = Depends(verify_api_key),
):
    """Delete webhook."""
    return {"deleted": True}


# ============================================================================
# EXPORT ENDPOINTS
# ============================================================================

@app.post("/api/v1/export/jobs", response_model=ExportJob)
async def export_jobs(
    request: JobSearchRequest,
    background_tasks: BackgroundTasks,
    _: bool = Depends(verify_api_key),
):
    """Export jobs to file."""
    export = ExportJob(
        name=f"export-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        format="json",
        filters=request,
        status=ScrapingStatus.QUEUED,
    )
    
    # background_tasks.add_task(run_export, export)
    
    return export


# ============================================================================
# GRAPHQL SCHEMA
# ============================================================================

@strawberry.type
class GraphQLJob:
    id: str
    title: str
    company: str
    company_domain: str
    location: str
    job_type: str
    experience_level: str
    remote_policy: str
    posted_date: Optional[datetime]
    salary_min: Optional[float]
    salary_max: Optional[float]
    salary_currency: str
    skills: List[str]
    tags: List[str]


@strawberry.type
class GraphQLCompany:
    id: str
    name: str
    domain: str
    industry: List[str]
    size: str
    career_url: str
    ats_platform: str
    active: bool


@strawberry.input
class JobSearchInput:
    query: str = ""
    company: Optional[str] = None
    location: Optional[str] = None
    remote_policy: Optional[str] = None
    job_type: Optional[str] = None
    experience_level: Optional[str] = None
    min_salary: Optional[float] = None
    max_salary: Optional[float] = None
    skills: List[str] = strawberry.UNSET
    page: int = 1
    page_size: int = 20


@strawberry.type
class JobSearchResultGraphQL:
    jobs: List[GraphQLJob]
    total: int
    page: int
    page_size: int
    total_pages: int


@strawberry.type
class Query:
    @strawberry.field
    async def jobs(self, input: JobSearchInput = None) -> JobSearchResultGraphQL:
        if input is None:
            input = JobSearchInput()
        
        job_repo = await get_job_repo()
        filters = {
            "query": input.query,
            "company": input.company,
            "location": input.location,
            "remote_policy": input.remote_policy,
            "job_type": input.job_type,
            "experience_level": input.experience_level,
            "min_salary": input.min_salary,
            "max_salary": input.max_salary,
        }
        
        if input.skills != strawberry.UNSET:
            filters["skills"] = input.skills
        
        jobs, total = await job_repo.search(
            filters=filters,
            page=input.page,
            page_size=input.page_size,
        )
        
        return JobSearchResultGraphQL(
            jobs=[GraphQLJob(
                id=j.id,
                title=j.title,
                company=j.company,
                company_domain=j.company_domain,
                location=j.location.raw,
                job_type=j.job_type.value,
                experience_level=j.experience_level.value,
                remote_policy=j.remote_policy.value,
                posted_date=j.posted_date,
                salary_min=j.salary.min_amount,
                salary_max=j.salary.max_amount,
                salary_currency=j.salary.currency,
                skills=j.skills,
                tags=j.tags,
            ) for j in jobs],
            total=total,
            page=input.page,
            page_size=input.page_size,
            total_pages=(total + input.page_size - 1) // input.page_size,
        )
    
    @strawberry.field
    async def job(self, id: str) -> Optional[GraphQLJob]:
        job_repo = await get_job_repo()
        job = await job_repo.get_by_id(id)
        if not job:
            return None
        return GraphQLJob(
            id=job.id,
            title=job.title,
            company=job.company,
            company_domain=job.company_domain,
            location=job.location.raw,
            job_type=job.job_type.value,
            experience_level=job.experience_level.value,
            remote_policy=job.remote_policy.value,
            posted_date=job.posted_date,
            salary_min=job.salary.min_amount,
            salary_max=job.salary.max_amount,
            salary_currency=job.salary.currency,
            skills=job.skills,
            tags=job.tags,
        )
    
    @strawberry.field
    async def companies(self, active_only: bool = True) -> List[GraphQLCompany]:
        company_repo = await get_company_repo()
        companies = await company_repo.get_active_companies() if active_only else []
        return [GraphQLCompany(
            id=c.id,
            name=c.name,
            domain=c.domain,
            industry=[i.value for i in c.industry],
            size=c.size.value,
            career_url=c.career_url,
            ats_platform=c.ats_platform.value,
            active=c.active,
        ) for c in companies]
    
    @strawberry.field
    async def company(self, id: str) -> Optional[GraphQLCompany]:
        company_repo = await get_company_repo()
        company = await company_repo.get_by_id(id)
        if not company:
            return None
        return GraphQLCompany(
            id=company.id,
            name=company.name,
            domain=company.domain,
            industry=[i.value for i in company.industry],
            size=company.size.value,
            career_url=company.career_url,
            ats_platform=company.ats_platform.value,
            active=company.active,
        )


schema = strawberry.Schema(query=Query)
graphql_app = GraphQLRouter(schema)

app.include_router(graphql_app, prefix="/graphql")


# ============================================================================
# ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "job_intelligence.api.main:app",
        host=settings.api.host,
        port=settings.api.port,
        workers=settings.api.workers,
        reload=settings.api.reload,
    )