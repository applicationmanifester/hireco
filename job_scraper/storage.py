"""
Database storage layer for job scraper.
Supports PostgreSQL with asyncpg.
"""
import asyncio
import json
from typing import List, Optional, Dict, Any
from datetime import datetime
from contextlib import asynccontextmanager
import asyncpg
from dataclasses import dataclass

from .models import Job, Company, ScrapingResult
from .config import ScraperConfig


@dataclass
class DatabaseConfig:
    host: str = "localhost"
    port: int = 5432
    database: str = "jobs"
    user: str = "postgres"
    password: str = "postgres"
    min_size: int = 2
    max_size: int = 10
    
    @property
    def dsn(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"
    
    @classmethod
    def from_url(cls, url: str) -> "DatabaseConfig":
        """Parse DATABASE_URL."""
        # postgresql://user:pass@host:port/dbname
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        return cls(
            host=parsed.hostname or "localhost",
            port=parsed.port or 5432,
            database=parsed.path.lstrip("/") if parsed.path else "jobs",
            user=parsed.username or "postgres",
            password=parsed.password or "postgres",
        )


class JobDatabase:
    """Async database operations for jobs and companies."""
    
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.pool: Optional[asyncpg.Pool] = None
    
    async def connect(self):
        """Create connection pool."""
        self.pool = await asyncpg.create_pool(
            dsn=self.config.dsn,
            min_size=self.config.min_size,
            max_size=self.config.max_size,
        )
        print(f"Connected to database: {self.config.database}")
    
    async def close(self):
        """Close connection pool."""
        if self.pool:
            await self.pool.close()
    
    @asynccontextmanager
    async def acquire(self):
        """Acquire a connection from the pool."""
        async with self.pool.acquire() as conn:
            yield conn
    
    # Company operations
    async def upsert_company(self, company: Company) -> str:
        """Insert or update company, return company ID."""
        async with self.acquire() as conn:
            row = await conn.fetchrow("""
                INSERT INTO companies (
                    name, domain, career_url, ats_platform, ats_config,
                    logo_url, description, size, industry, headquarters, tags
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                ON CONFLICT (domain) DO UPDATE SET
                    name = EXCLUDED.name,
                    career_url = EXCLUDED.career_url,
                    ats_platform = EXCLUDED.ats_platform,
                    ats_config = EXCLUDED.ats_config,
                    logo_url = EXCLUDED.logo_url,
                    description = EXCLUDED.description,
                    size = EXCLUDED.size,
                    industry = EXCLUDED.industry,
                    headquarters = EXCLUDED.headquarters,
                    tags = EXCLUDED.tags,
                    updated_at = NOW(),
                    last_scraped_at = NOW()
                RETURNING id
            """, 
                company.name,
                company.domain,
                company.career_url,
                company.ats_platform.value,
                json.dumps(company.ats_config),
                company.logo_url,
                company.description,
                company.size,
                company.industry,
                json.dumps(company.headquarters.to_dict()) if company.headquarters else None,
                company.tags,
            )
            return str(row["id"])
    
    async def get_company(self, domain: str) -> Optional[Company]:
        """Get company by domain."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM companies WHERE domain = $1", domain
            )
            if row:
                return self._row_to_company(row)
            return None
    
    async def get_active_companies(self) -> List[Company]:
        """Get all active companies."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM companies WHERE active = TRUE ORDER BY name"
            )
            return [self._row_to_company(row) for row in rows]
    
    def _row_to_company(self, row) -> Company:
        import json
        return Company(
            name=row["name"],
            domain=row["domain"],
            career_url=row["career_url"] or "",
            ats_platform=row["ats_platform"] or "unknown",
            ats_config=json.loads(row["ats_config"]) if row["ats_config"] else {},
            logo_url=row["logo_url"] or "",
            description=row["description"] or "",
            size=row["size"] or "",
            industry=row["industry"] or "",
            tags=list(row["tags"]) if row["tags"] else [],
        )
    
    # Job operations
    async def upsert_job(self, job: Job) -> bool:
        """Insert or update job. Returns True if new, False if updated."""
        async with self.acquire() as conn:
            # Check if exists
            existing = await conn.fetchrow(
                "SELECT id FROM jobs WHERE source = $1 AND external_id = $2",
                job.source.value, job.external_id
            )
            
            is_new = existing is None
            
            await conn.execute("""
                INSERT INTO jobs (
                    id, external_id, source, source_url, title, company, company_domain,
                    department, team, description, description_html, requirements,
                    responsibilities, benefits, location, job_type, experience_level,
                    salary, equity, posted_date, updated_date, expires_date,
                    apply_url, company_logo_url, tags, skills, categories,
                    raw_data, fingerprint
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25, $26, $27, $28, $29)
                ON CONFLICT (source, external_id) DO UPDATE SET
                    source_url = EXCLUDED.source_url,
                    title = EXCLUDED.title,
                    company = EXCLUDED.company,
                    company_domain = EXCLUDED.company_domain,
                    department = EXCLUDED.department,
                    team = EXCLUDED.team,
                    description = EXCLUDED.description,
                    description_html = EXCLUDED.description_html,
                    requirements = EXCLUDED.requirements,
                    responsibilities = EXCLUDED.responsibilities,
                    benefits = EXCLUDED.benefits,
                    location = EXCLUDED.location,
                    job_type = EXCLUDED.job_type,
                    experience_level = EXCLUDED.experience_level,
                    salary = EXCLUDED.salary,
                    equity = EXCLUDED.equity,
                    posted_date = EXCLUDED.posted_date,
                    updated_date = EXCLUDED.updated_date,
                    expires_date = EXCLUDED.expires_date,
                    apply_url = EXCLUDED.apply_url,
                    company_logo_url = EXCLUDED.company_logo_url,
                    tags = EXCLUDED.tags,
                    skills = EXCLUDED.skills,
                    categories = EXCLUDED.categories,
                    raw_data = EXCLUDED.raw_data,
                    fingerprint = EXCLUDED.fingerprint,
                    scraped_date = NOW()
            """,
                job.id,
                job.external_id,
                job.source.value,
                job.source_url,
                job.title,
                job.company,
                job.company_domain,
                job.department,
                job.team,
                job.description,
                job.description_html,
                job.requirements,
                job.responsibilities,
                job.benefits,
                json.dumps(job.location.to_dict()),
                job.job_type.value,
                job.experience_level.value,
                json.dumps(job.salary.to_dict()),
                job.equity,
                job.posted_date,
                job.updated_date,
                job.expires_date,
                job.apply_url,
                job.company_logo_url,
                job.tags,
                job.skills,
                job.categories,
                json.dumps(job.raw_data),
                job.fingerprint(),
            )
            
            return is_new
    
    async def upsert_jobs_batch(self, jobs: List[Job]) -> Dict[str, int]:
        """Batch upsert jobs. Returns counts of new/updated."""
        new_count = 0
        updated_count = 0
        
        async with self.acquire() as conn:
            async with conn.transaction():
                for job in jobs:
                    existing = await conn.fetchrow(
                        "SELECT id FROM jobs WHERE source = $1 AND external_id = $2",
                        job.source.value, job.external_id
                    )
                    
                    if existing is None:
                        new_count += 1
                    else:
                        updated_count += 1
                    
                    await conn.execute("""
                        INSERT INTO jobs (
                            id, external_id, source, source_url, title, company, company_domain,
                            department, team, description, description_html, requirements,
                            responsibilities, benefits, location, job_type, experience_level,
                            salary, equity, posted_date, updated_date, expires_date,
                            apply_url, company_logo_url, tags, skills, categories,
                            raw_data, fingerprint
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25, $26, $27, $28, $29)
                        ON CONFLICT (source, external_id) DO UPDATE SET
                            source_url = EXCLUDED.source_url,
                            title = EXCLUDED.title,
                            company = EXCLUDED.company,
                            company_domain = EXCLUDED.company_domain,
                            department = EXCLUDED.department,
                            team = EXCLUDED.team,
                            description = EXCLUDED.description,
                            description_html = EXCLUDED.description_html,
                            requirements = EXCLUDED.requirements,
                            responsibilities = EXCLUDED.responsibilities,
                            benefits = EXCLUDED.benefits,
                            location = EXCLUDED.location,
                            job_type = EXCLUDED.job_type,
                            experience_level = EXCLUDED.experience_level,
                            salary = EXCLUDED.salary,
                            equity = EXCLUDED.equity,
                            posted_date = EXCLUDED.posted_date,
                            updated_date = EXCLUDED.updated_date,
                            expires_date = EXCLUDED.expires_date,
                            apply_url = EXCLUDED.apply_url,
                            company_logo_url = EXCLUDED.company_logo_url,
                            tags = EXCLUDED.tags,
                            skills = EXCLUDED.skills,
                            categories = EXCLUDED.categories,
                            raw_data = EXCLUDED.raw_data,
                            fingerprint = EXCLUDED.fingerprint,
                            scraped_date = NOW()
                    """,
                        job.id,
                        job.external_id,
                        job.source.value,
                        job.source_url,
                        job.title,
                        job.company,
                        job.company_domain,
                        job.department,
                        job.team,
                        job.description,
                        job.description_html,
                        job.requirements,
                        job.responsibilities,
                        job.benefits,
                        json.dumps(job.location.to_dict()),
                        job.job_type.value,
                        job.experience_level.value,
                        json.dumps(job.salary.to_dict()),
                        job.equity,
                        job.posted_date,
                        job.updated_date,
                        job.expires_date,
                        job.apply_url,
                        job.company_logo_url,
                        job.tags,
                        job.skills,
                        job.categories,
                        json.dumps(job.raw_data),
                        job.fingerprint(),
                    )
        
        return {"new": new_count, "updated": updated_count}
    
    async def search_jobs(
        self,
        query: str = "",
        company: str = None,
        location: str = None,
        job_type: str = None,
        experience_level: str = None,
        remote_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Job]:
        """Search jobs with filters."""
        conditions = ["1=1"]
        params = []
        param_idx = 1
        
        if query:
            conditions.append(f"search_vector @@ plainto_tsquery('english', ${param_idx})")
            params.append(query)
            param_idx += 1
        
        if company:
            conditions.append(f"company ILIKE ${param_idx}")
            params.append(f"%{company}%")
            param_idx += 1
        
        if location:
            conditions.append(f"location->>'raw' ILIKE ${param_idx}")
            params.append(f"%{location}%")
            param_idx += 1
        
        if job_type:
            conditions.append(f"job_type = ${param_idx}")
            params.append(job_type)
            param_idx += 1
        
        if experience_level:
            conditions.append(f"experience_level = ${param_idx}")
            params.append(experience_level)
            param_idx += 1
        
        if remote_only:
            conditions.append("(location->>'remote')::boolean = TRUE")
        
        # Add expiration filter
        conditions.append("(expires_date IS NULL OR expires_date > NOW())")
        
        where_clause = " AND ".join(conditions)
        
        sql = f"""
            SELECT * FROM jobs
            WHERE {where_clause}
            ORDER BY posted_date DESC NULLS LAST
            LIMIT ${param_idx} OFFSET ${param_idx + 1}
        """
        params.extend([limit, offset])
        
        async with self.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [self._row_to_job(row) for row in rows]
    
    async def get_job_stats(self) -> Dict[str, Any]:
        """Get job statistics."""
        async with self.acquire() as conn:
            stats = {}
            
            stats["total_jobs"] = await conn.fetchval("SELECT COUNT(*) FROM jobs")
            stats["active_jobs"] = await conn.fetchval(
                "SELECT COUNT(*) FROM jobs WHERE expires_date IS NULL OR expires_date > NOW()"
            )
            
            stats["by_source"] = await conn.fetch("""
                SELECT source, COUNT(*) as count
                FROM jobs
                GROUP BY source
                ORDER BY count DESC
            """)
            
            stats["by_company"] = await conn.fetch("""
                SELECT company, COUNT(*) as count
                FROM jobs
                GROUP BY company
                ORDER BY count DESC
                LIMIT 20
            """)
            
            stats["by_job_type"] = await conn.fetch("""
                SELECT job_type, COUNT(*) as count
                FROM jobs
                GROUP BY job_type
                ORDER BY count DESC
            """)
            
            stats["by_experience_level"] = await conn.fetch("""
                SELECT experience_level, COUNT(*) as count
                FROM jobs
                GROUP BY experience_level
                ORDER BY count DESC
            """)
            
            stats["remote_jobs"] = await conn.fetchval(
                "SELECT COUNT(*) FROM jobs WHERE (location->>'remote')::boolean = TRUE"
            )
            
            return stats
    
    def _row_to_job(self, row) -> Job:
        import json
        return Job(
            id=row["id"],
            external_id=row["external_id"],
            source=row["source"],
            source_url=row["source_url"] or "",
            title=row["title"],
            company=row["company"],
            company_domain=row["company_domain"],
            department=row["department"] or "",
            team=row["team"] or "",
            description=row["description"] or "",
            description_html=row["description_html"] or "",
            requirements=row["requirements"] or "",
            responsibilities=row["responsibilities"] or "",
            benefits=row["benefits"] or "",
            location=Location.from_dict(json.loads(row["location"])) if row["location"] else Location(),
            job_type=row["job_type"],
            experience_level=row["experience_level"],
            salary=Salary.from_dict(json.loads(row["salary"])) if row["salary"] else Salary(),
            equity=row["equity"] or "",
            posted_date=row["posted_date"],
            updated_date=row["updated_date"],
            expires_date=row["expires_date"],
            scraped_date=row["scraped_date"],
            apply_url=row["apply_url"] or "",
            company_logo_url=row["company_logo_url"] or "",
            tags=list(row["tags"]) if row["tags"] else [],
            skills=list(row["skills"]) if row["skills"] else [],
            categories=list(row["categories"]) if row["categories"] else [],
            raw_data=json.loads(row["raw_data"]) if row["raw_data"] else {},
        )
    
    # Scraping run tracking
    async def create_scraping_run(self, config: Dict) -> str:
        """Create a new scraping run record."""
        async with self.acquire() as conn:
            row = await conn.fetchrow("""
                INSERT INTO scraping_runs (config, companies_total)
                VALUES ($1, $2)
                RETURNING id
            """, json.dumps(config), 0)
            return str(row["id"])
    
    async def update_scraping_run(
        self,
        run_id: str,
        companies_total: int = None,
        companies_success: int = None,
        companies_failed: int = None,
        jobs_found: int = None,
        jobs_new: int = None,
        jobs_updated: int = None,
        errors: List[str] = None,
        status: str = None,
    ):
        """Update scraping run with progress."""
        updates = []
        params = [run_id]
        param_idx = 2
        
        if companies_total is not None:
            updates.append(f"companies_total = ${param_idx}")
            params.append(companies_total)
            param_idx += 1
        
        if companies_success is not None:
            updates.append(f"companies_success = ${param_idx}")
            params.append(companies_success)
            param_idx += 1
        
        if companies_failed is not None:
            updates.append(f"companies_failed = ${param_idx}")
            params.append(companies_failed)
            param_idx += 1
        
        if jobs_found is not None:
            updates.append(f"jobs_found = ${param_idx}")
            params.append(jobs_found)
            param_idx += 1
        
        if jobs_new is not None:
            updates.append(f"jobs_new = ${param_idx}")
            params.append(jobs_new)
            param_idx += 1
        
        if jobs_updated is not None:
            updates.append(f"jobs_updated = ${param_idx}")
            params.append(jobs_updated)
            param_idx += 1
        
        if errors is not None:
            updates.append(f"errors = ${param_idx}")
            params.append(json.dumps(errors))
            param_idx += 1
        
        if status is not None:
            updates.append(f"status = ${param_idx}")
            params.append(status)
            param_idx += 1
            
            if status in ("completed", "failed"):
                updates.append("completed_at = NOW()")
        
        if updates:
            sql = f"UPDATE scraping_runs SET {', '.join(updates)} WHERE id = $1"
            async with self.acquire() as conn:
                await conn.execute(sql, *params)
    
    async def record_company_result(
        self,
        run_id: str,
        company_domain: str,
        success: bool,
        jobs_found: int,
        errors: List[str],
        stats: Dict,
    ):
        """Record result for a single company."""
        async with self.acquire() as conn:
            # Get company ID
            company_row = await conn.fetchrow(
                "SELECT id FROM companies WHERE domain = $1", company_domain
            )
            company_id = company_row["id"] if company_row else None
            
            await conn.execute("""
                INSERT INTO company_scraping_results (
                    run_id, company_id, success, jobs_found, errors, stats
                ) VALUES ($1, $2, $3, $4, $5, $6)
            """, run_id, company_id, success, jobs_found, json.dumps(errors), json.dumps(stats))


# Import models needed for type hints
from .models import Location, Salary