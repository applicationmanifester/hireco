"""
AI-powered job extraction, classification, and enrichment pipeline.
Uses LLMs for intelligent parsing and structured output.
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union
from enum import Enum

from pydantic import BaseModel, Field, field_validator
from openai import AsyncOpenAI
from anthropic import AsyncAnthropic
import instructor
from instructor import Mode

from ..config import get_settings, AIConfig
from ..models import (
    Job, Company, Location, Salary, CompensationPackage,
    JobType, ExperienceLevel, RemotePolicy, JobSource,
    AIExtractionResult, AIClassificationResult, SkillTaxonomy,
    CompanySize, FundingStage, Industry
)
from ..infrastructure.cache import get_job_cache, get_cache

logger = logging.getLogger(__name__)


# ============================================================================
# PROMPTS
# ============================================================================

EXTRACTION_PROMPT = """
You are an expert job posting parser. Extract structured information from the job posting text.

Return ONLY valid JSON matching the exact schema provided. Do not include any explanations or markdown.

Job Posting:
---
{job_text}
---

Company Context:
- Company: {company_name}
- Domain: {company_domain}
- Industry: {company_industry}
- Size: {company_size}

Extract the following fields:
- title: Exact job title as written
- company: Company name
- description: Full job description (clean, no HTML)
- requirements: Required qualifications, skills, experience
- responsibilities: Day-to-day responsibilities
- qualifications: Preferred/nice-to-have qualifications
- benefits: Benefits, perks, compensation details
- location: Structured location (city, state, country, remote policy)
- job_type: full_time, part_time, contract, freelance, internship, temporary
- experience_level: intern, entry, junior, mid, senior, lead, principal, executive
- remote_policy: onsite, hybrid, remote, remote_first, distributed, flexible
- salary: min_amount, max_amount, currency, period, equity info
- skills: Technical skills mentioned (Python, React, AWS, etc.)
- technologies: Specific technologies/tools mentioned
- categories: Job categories (engineering, sales, marketing, etc.)
- keywords: Important keywords for search
"""

CLASSIFICATION_PROMPT = """
Classify the job posting into categories with confidence scores.

Job Data:
- Title: {title}
- Company: {company}
- Description: {description}
- Requirements: {requirements}
- Skills: {skills}
- Technologies: {technologies}

Return JSON with:
- categories: [{"category": "engineering", "confidence": 0.95}, ...]
- experience_level: {{"senior": 0.8, "lead": 0.15}}
- job_type: {{"full_time": 0.9}}
- remote_policy: {{"remote": 0.7, "hybrid": 0.2}}
- industry: [{"category": "fintech", "confidence": 0.85}]
- seniority_score: 0.0-1.0 (0=intern, 1=executive)
- skill_tags: ["python", "aws", "kubernetes", ...]
"""

ENRICHMENT_PROMPT = """
Enrich the job posting with additional inferred information.

Job Data:
- Title: {title}
- Company: {company}
- Description: {description}
- Location: {location}
- Skills: {skills}
- Salary: {salary}

Infer and return:
- estimated_salary_range: {{min, max, currency, confidence}} if not provided
- remote_friendly_score: 0-1 (how remote-friendly based on description)
- visa_sponsorship_likelihood: 0-1
- relocation_assistance_likelihood: 0-1
- company_culture_signals: List of culture indicators found
- growth_indicators: List of growth/career development signals
- tech_stack_modernity: 0-1 (how modern the tech stack is)
- role_clarity: 0-1 (how well-defined the role is)
"""


# ============================================================================
# STRUCTURED OUTPUT MODELS
# ============================================================================

class ExtractedLocation(BaseModel):
    city: str = ""
    state: str = ""
    state_code: str = ""
    country: str = ""
    country_code: str = ""
    postal_code: str = ""
    remote: bool = False
    hybrid: bool = False
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED


class ExtractedSalary(BaseModel):
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    currency: str = "USD"
    period: str = "yearly"
    equity_min: Optional[str] = None
    equity_max: Optional[str] = None
    equity_type: str = ""
    bonus_min: Optional[float] = None
    bonus_max: Optional[float] = None
    raw: str = ""


class ExtractionOutput(BaseModel):
    title: str = ""
    company: str = ""
    description: str = ""
    requirements: str = ""
    responsibilities: str = ""
    qualifications: str = ""
    benefits: str = ""
    location: ExtractedLocation = Field(default_factory=ExtractedLocation)
    job_type: JobType = JobType.UNKNOWN
    experience_level: ExperienceLevel = ExperienceLevel.UNKNOWN
    remote_policy: RemotePolicy = RemotePolicy.UNSPECIFIED
    salary: ExtractedSalary = Field(default_factory=ExtractedSalary)
    skills: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    confidence: float = 0.0


class ClassificationOutput(BaseModel):
    categories: List[Dict[str, float]] = Field(default_factory=list)
    experience_level: Dict[str, float] = Field(default_factory=dict)
    job_type: Dict[str, float] = Field(default_factory=dict)
    remote_policy: Dict[str, float] = Field(default_factory=dict)
    industry: List[Dict[str, float]] = Field(default_factory=list)
    seniority_score: float = 0.0
    skill_tags: List[str] = Field(default_factory=list)
    confidence: float = 0.0


class EnrichmentOutput(BaseModel):
    estimated_salary_range: Optional[Dict] = None
    remote_friendly_score: float = 0.5
    visa_sponsorship_likelihood: float = 0.0
    relocation_assistance_likelihood: float = 0.0
    company_culture_signals: List[str] = Field(default_factory=list)
    growth_indicators: List[str] = Field(default_factory=list)
    tech_stack_modernity: float = 0.5
    role_clarity: float = 0.5


# ============================================================================
# AI CLIENTS
# ============================================================================

class AIClientManager:
    """Manages AI model clients with fallback and cost tracking."""
    
    def __init__(self, config: AIConfig):
        self.config = config
        self.openai_client: Optional[instructor.AsyncInstructor] = None
        self.anthropic_client: Optional[instructor.AsyncInstructor] = None
        self._total_tokens = 0
        self._total_cost = 0.0
    
    async def initialize(self):
        """Initialize AI clients."""
        if self.config.openai_api_key:
            openai_client = AsyncOpenAI(api_key=self.config.openai_api_key)
            self.openai_client = instructor.from_openai(
                openai_client,
                mode=Mode.TOOLS,
            )
        
        if self.config.anthropic_api_key:
            anthropic_client = AsyncAnthropic(api_key=self.config.anthropic_api_key)
            self.anthropic_client = instructor.from_anthropic(anthropic_client)
        
        logger.info("AI clients initialized")
    
    async def extract(
        self,
        job_text: str,
        company_context: Dict[str, Any],
        model: str = None,
    ) -> Tuple[ExtractionOutput, Dict[str, Any]]:
        """Extract structured data from job text."""
        model = model or self.config.extraction_model
        
        prompt = EXTRACTION_PROMPT.format(
            job_text=job_text[:15000],  # Limit context
            company_name=company_context.get("name", ""),
            company_domain=company_context.get("domain", ""),
            company_industry=", ".join(company_context.get("industry", [])),
            company_size=company_context.get("size", ""),
        )
        
        if self.openai_client and ("gpt" in model.lower() or "o1" in model.lower()):
            return await self._extract_openai(prompt, model)
        elif self.anthropic_client and "claude" in model.lower():
            return await self._extract_anthropic(prompt, model)
        else:
            # Fallback to available client
            if self.openai_client:
                return await self._extract_openai(prompt, self.config.extraction_model)
            elif self.anthropic_client:
                return await self._extract_anthropic(prompt, self.config.anthropic_model)
            else:
                raise RuntimeError("No AI client available")
    
    async def _extract_openai(self, prompt: str, model: str) -> Tuple[ExtractionOutput, Dict]:
        response = await self.openai_client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "You are an expert job posting parser. Return only valid JSON."},
                {"role": "user", "content": prompt},
            ],
            response_model=ExtractionOutput,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            timeout=self.config.timeout,
        )
        
        # Track usage
        usage = response._raw_response.usage if hasattr(response, '_raw_response') else None
        meta = {
            "model": model,
            "tokens": usage.total_tokens if usage else 0,
            "cost": self._calculate_cost(model, usage) if usage else 0,
        }
        self._total_tokens += meta["tokens"]
        self._total_cost += meta["cost"]
        
        return response, meta
    
    async def _extract_anthropic(self, prompt: str, model: str) -> Tuple[ExtractionOutput, Dict]:
        response = await self.anthropic_client.messages.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            response_model=ExtractionOutput,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        
        meta = {
            "model": model,
            "tokens": 0,  # Anthropic doesn't return usage in instructor
            "cost": 0,
        }
        
        return response, meta
    
    async def classify(
        self,
        job_data: Dict[str, Any],
        model: str = None,
    ) -> Tuple[ClassificationOutput, Dict[str, Any]]:
        """Classify job into categories."""
        model = model or self.config.classification_model
        
        prompt = CLASSIFICATION_PROMPT.format(**job_data)
        
        if self.openai_client and ("gpt" in model.lower() or "o1" in model.lower()):
            response = await self.openai_client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "Classify job postings. Return only valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                response_model=ClassificationOutput,
                temperature=0.1,
                max_tokens=2000,
            )
            meta = {"model": model, "tokens": 0, "cost": 0}
            return response, meta
        else:
            # Fallback classification
            return self._fallback_classification(job_data), {"model": "fallback", "tokens": 0, "cost": 0}
    
    def _fallback_classification(self, job_data: Dict) -> ClassificationOutput:
        """Rule-based fallback classification."""
        title = job_data.get("title", "").lower()
        desc = job_data.get("description", "").lower()
        skills = job_data.get("skills", [])
        tech = job_data.get("technologies", [])
        
        categories = []
        exp_level = {}
        job_type = {}
        remote = {}
        industry = []
        
        # Experience level from title
        if any(kw in title for kw in ["intern", "apprentice"]):
            exp_level["intern"] = 0.9
        elif any(kw in title for kw in ["junior", "jr.", "entry"]):
            exp_level["junior"] = 0.8
        elif "senior" in title or "sr." in title:
            exp_level["senior"] = 0.85
        elif any(kw in title for kw in ["lead", "principal", "staff", "architect"]):
            exp_level["lead"] = 0.8
        elif any(kw in title for kw in ["manager", "director", "vp", "head of"]):
            exp_level["executive"] = 0.7
        else:
            exp_level["mid"] = 0.5
        
        # Job type
        if "contract" in title or "freelance" in title:
            job_type["contract"] = 0.9
        elif "part.time" in title or "part-time" in title:
            job_type["part_time"] = 0.9
        elif "intern" in title:
            job_type["internship"] = 0.9
        else:
            job_type["full_time"] = 0.7
        
        # Remote
        if "remote" in title or "remote" in desc:
            remote["remote"] = 0.8
        elif "hybrid" in title or "hybrid" in desc:
            remote["hybrid"] = 0.8
        else:
            remote["onsite"] = 0.5
        
        # Categories from skills/tech
        all_skills = set(skills + tech)
        category_keywords = {
            "engineering": ["python", "java", "javascript", "react", "node", "go", "rust", "cpp", "software", "backend", "frontend", "fullstack", "devops", "sre", "platform"],
            "data_science": ["python", "r", "sql", "spark", "kafka", "airflow", "ml", "machine learning", "data", "analytics", "pandas", "numpy", "tensorflow", "pytorch"],
            "product": ["product manager", "product owner", "product", "roadmap", "strategy", "metrics", "user research"],
            "design": ["design", "ui", "ux", "figma", "sketch", "user experience", "interface", "visual", "graphic"],
            "sales": ["sales", "account executive", "business development", "quota", "pipeline", "crm", "outreach"],
            "marketing": ["marketing", "seo", "sem", "content", "social media", "brand", "growth", "campaign"],
            "security": ["security", "infosec", "penetration", "vulnerability", "compliance", "soc", "incident response"],
        }
        
        for cat, keywords in category_keywords.items():
            score = sum(1 for kw in keywords if kw in all_skills or kw in desc) / len(keywords)
            if score > 0.1:
                categories.append({"category": cat, "confidence": min(score * 2, 1.0)})
        
        # Seniority score
        seniority_map = {"intern": 0.0, "entry": 0.1, "junior": 0.2, "mid": 0.4, "senior": 0.6, "lead": 0.8, "principal": 0.9, "executive": 1.0}
        max_exp = max(exp_level.items(), key=lambda x: x[1]) if exp_level else ("mid", 0.5)
        seniority_score = seniority_map.get(max_exp[0], 0.5)
        
        return ClassificationOutput(
            categories=categories,
            experience_level=exp_level,
            job_type=job_type,
            remote_policy=remote,
            industry=industry,
            seniority_score=seniority_score,
            skill_tags=list(all_skills)[:20],
            confidence=0.6,
        )
    
    async def enrich(
        self,
        job_data: Dict[str, Any],
        model: str = None,
    ) -> Tuple[EnrichmentOutput, Dict[str, Any]]:
        """Enrich job with inferred information."""
        # For now, return heuristic enrichment
        return self._heuristic_enrichment(job_data), {"model": "heuristic", "tokens": 0, "cost": 0}
    
    def _heuristic_enrichment(self, job_data: Dict) -> EnrichmentOutput:
        """Heuristic-based enrichment."""
        desc = job_data.get("description", "").lower()
        salary = job_data.get("salary", {})
        location = job_data.get("location", {})
        
        # Remote friendly score
        remote_keywords = ["remote", "work from home", "distributed", "anywhere", "flexible location"]
        remote_score = sum(1 for kw in remote_keywords if kw in desc) / len(remote_keywords)
        remote_score = min(remote_score * 2, 1.0)
        
        # Visa sponsorship
        visa_keywords = ["visa", "sponsor", "h1b", "immigration", "work authorization"]
        visa_score = sum(1 for kw in visa_keywords if kw in desc) / len(visa_keywords)
        
        # Relocation
        reloc_keywords = ["relocat", "moving", "relocation package", "signing bonus"]
        reloc_score = sum(1 for kw in reloc_keywords if kw in desc) / len(reloc_keywords)
        
        # Culture signals
        culture_signals = []
        culture_keywords = {
            "work_life_balance": ["work life balance", "wlb", "flexible hours", "unlimited pto"],
            "learning": ["learning budget", "conference", "training", "mentor", "growth"],
            "engineering_culture": ["code review", "testing", "ci/cd", "documentation", "best practices"],
            "transparency": ["transparent", "open source", "public roadmap", "all hands"],
            "autonomy": ["autonomy", "ownership", "independent", "self-directed"],
        }
        
        for signal, keywords in culture_keywords.items():
            if any(kw in desc for kw in keywords):
                culture_signals.append(signal)
        
        # Growth indicators
        growth_indicators = []
        growth_keywords = {
            "career_growth": ["career growth", "promotion", "career path", "advancement"],
            "team_growth": ["growing team", "scaling", "expanding", "new hires"],
            "technical_growth": ["new technologies", "modern stack", "refactoring", "architecture"],
        }
        
        for indicator, keywords in growth_keywords.items():
            if any(kw in desc for kw in keywords):
                growth_indicators.append(indicator)
        
        # Tech stack modernity
        modern_tech = ["kubernetes", "docker", "aws", "gcp", "azure", "terraform", "kafka", "redis", "postgresql", "mongodb", "graphql", "grpc", "react", "vue", "nextjs", "typescript", "go", "rust"]
        legacy_tech = ["jquery", "angularjs", "php", "perl", "vb.net", "asp.net", "j2ee", "struts", "hibernate"]
        
        tech = job_data.get("technologies", []) + job_data.get("skills", [])
        tech_lower = [t.lower() for t in tech]
        modern_count = sum(1 for t in modern_tech if t in tech_lower)
        legacy_count = sum(1 for t in legacy_tech if t in tech_lower)
        
        if modern_count + legacy_count > 0:
            modernity = modern_count / (modern_count + legacy_count)
        else:
            modernity = 0.5
        
        # Role clarity
        clarity_indicators = ["responsibilities", "requirements", "qualifications", "day to day", "you will", "expected to"]
        clarity = sum(1 for kw in clarity_indicators if kw in desc) / len(clarity_indicators)
        clarity = min(clarity * 2, 1.0)
        
        return EnrichmentOutput(
            estimated_salary_range=None,  # Would need market data
            remote_friendly_score=remote_score,
            visa_sponsorship_likelihood=min(visa_score * 2, 1.0),
            relocation_assistance_likelihood=min(reloc_score * 2, 1.0),
            company_culture_signals=culture_signals,
            growth_indicators=growth_indicators,
            tech_stack_modernity=modernity,
            role_clarity=clarity,
        )
    
    def _calculate_cost(self, model: str, usage) -> float:
        """Calculate approximate cost in USD."""
        # Rough pricing per 1K tokens (input/output)
        pricing = {
            "gpt-4-turbo-preview": (0.01, 0.03),
            "gpt-4": (0.03, 0.06),
            "gpt-3.5-turbo": (0.0005, 0.0015),
            "gpt-4o": (0.005, 0.015),
            "gpt-4o-mini": (0.00015, 0.0006),
        }
        
        input_price, output_price = pricing.get(model, (0.001, 0.002))
        input_tokens = usage.prompt_tokens if hasattr(usage, 'prompt_tokens') else 0
        output_tokens = usage.completion_tokens if hasattr(usage, 'completion_tokens') else 0
        
        return (input_tokens * input_price + output_tokens * output_price) / 1000
    
    def get_usage_stats(self) -> Dict[str, Any]:
        return {
            "total_tokens": self._total_tokens,
            "total_cost_usd": round(self._total_cost, 4),
        }


# ============================================================================
# EXTRACTION PIPELINE
# ============================================================================

class ExtractionPipeline:
    """Complete AI extraction pipeline with caching and batching."""
    
    def __init__(self, ai_manager: AIClientManager):
        self.ai = ai_manager
        self.cache = None
        self.job_cache = None
        self._batch_queue: List[Tuple[Job, asyncio.Future]] = []
        self._batch_task: Optional[asyncio.Task] = None
    
    async def initialize(self):
        """Initialize pipeline."""
        self.cache = await get_cache()
        self.job_cache = await get_job_cache()
        await self.ai.initialize()
        logger.info("Extraction pipeline initialized")
    
    async def extract_job(self, job: Job, force: bool = False) -> AIExtractionResult:
        """Extract structured data from a job."""
        # Check cache first
        if not force and job.content_hash:
            cached = await self.cache.get(f"extraction:{job.content_hash}")
            if cached:
                return AIExtractionResult(**cached)
        
        # Prepare job text for extraction
        job_text = self._prepare_job_text(job)
        
        # Company context
        company_context = {
            "name": job.company,
            "domain": job.company_domain,
            "industry": job.company_industry,
            "size": job.company_size.value if job.company_size else "",
        }
        
        # Run extraction
        start_time = datetime.now(timezone.utc)
        output, meta = await self.ai.extract(job_text, company_context)
        elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
        
        # Build result
        result = AIExtractionResult(
            title=output.title,
            company=output.company,
            description=output.description,
            requirements=output.requirements,
            responsibilities=output.responsibilities,
            qualifications=output.qualifications,
            benefits=output.benefits,
            location=Location(
                city=output.location.city,
                state=output.location.state,
                country=output.location.country,
                remote=output.location.remote,
                hybrid=output.location.hybrid,
                remote_policy=output.location.remote_policy,
            ),
            job_type=output.job_type,
            experience_level=output.experience_level,
            remote_policy=output.remote_policy,
            salary=Salary(
                min_amount=output.salary.min_amount,
                max_amount=output.salary.max_amount,
                currency=output.salary.currency,
                period=output.salary.period,
                equity_min=output.salary.equity_min,
                equity_max=output.salary.equity_max,
                equity_type=output.salary.equity_type,
                bonus_min=output.salary.bonus_min,
                bonus_max=output.salary.bonus_max,
                raw=output.salary.raw,
            ),
            skills=output.skills,
            technologies=output.technologies,
            categories=output.categories,
            keywords=output.keywords,
            confidence=output.confidence,
            raw_response="",  # Could store raw LLM response
            model_used=meta.get("model", ""),
            tokens_used=meta.get("tokens", 0),
            cost_usd=meta.get("cost", 0.0),
        )
        
        # Cache result
        if job.content_hash:
            await self.cache.set(f"extraction:{job.content_hash}", result.model_dump(), ttl=86400)
        
        return result
    
    async def classify_job(self, job: Job) -> AIClassificationResult:
        """Classify job into categories."""
        job_data = {
            "title": job.title,
            "company": job.company,
            "description": job.description,
            "requirements": job.requirements,
            "skills": job.skills,
            "technologies": job.technologies,
        }
        
        output, meta = await self.ai.classify(job_data)
        
        return AIClassificationResult(
            categories=output.categories,
            experience_level=output.experience_level,
            job_type=output.job_type,
            remote_policy=output.remote_policy,
            industry=output.industry,
            seniority_score=output.seniority_score,
            skill_tags=output.skill_tags,
            model_used=meta.get("model", ""),
            confidence=output.confidence,
        )
    
    async def enrich_job(self, job: Job) -> EnrichmentOutput:
        """Enrich job with inferred data."""
        job_data = {
            "title": job.title,
            "company": job.company,
            "description": job.description,
            "location": job.location.model_dump() if job.location else {},
            "skills": job.skills,
            "salary": job.salary.model_dump() if job.salary else {},
        }
        
        output, meta = await self.ai.enrich(job_data)
        return output
    
    async def process_batch(self, jobs: List[Job]) -> List[AIExtractionResult]:
        """Process multiple jobs in batch."""
        # For now, process sequentially with concurrency control
        semaphore = asyncio.Semaphore(get_settings().ai.max_concurrent_requests)
        
        async def process_one(job: Job) -> AIExtractionResult:
            async with semaphore:
                return await self.extract_job(job)
        
        tasks = [process_one(job) for job in jobs]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Handle exceptions
        final_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Batch extraction failed for job {jobs[i].id}: {result}")
                # Return empty result
                final_results.append(AIExtractionResult(
                    title=jobs[i].title,
                    company=jobs[i].company,
                    confidence=0.0,
                ))
            else:
                final_results.append(result)
        
        return final_results
    
    def _prepare_job_text(self, job: Job) -> str:
        """Prepare job text for LLM extraction."""
        parts = []
        
        if job.title:
            parts.append(f"Title: {job.title}")
        if job.company:
            parts.append(f"Company: {job.company}")
        if job.description:
            parts.append(f"Description: {job.description[:5000]}")
        if job.requirements:
            parts.append(f"Requirements: {job.requirements[:3000]}")
        if job.responsibilities:
            parts.append(f"Responsibilities: {job.responsibilities[:3000]}")
        if job.qualifications:
            parts.append(f"Qualifications: {job.qualifications[:3000]}")
        if job.benefits:
            parts.append(f"Benefits: {job.benefits[:2000]}")
        if job.location and job.location.raw:
            parts.append(f"Location: {job.location.raw}")
        if job.salary and (job.salary.min_amount or job.salary.max_amount):
            parts.append(f"Salary: {job.salary.formatted}")
        if job.skills:
            parts.append(f"Skills: {', '.join(job.skills[:30])}")
        
        return "\n\n".join(parts)


# ============================================================================
# SKILL EXTRACTION & NORMALIZATION
# ============================================================================

class SkillExtractor:
    """Extract and normalize skills from job text."""
    
    def __init__(self):
        self.taxonomy: Optional[SkillTaxonomy] = None
        self._skill_patterns: Dict[str, List[str]] = {}
    
    async def load_taxonomy(self, taxonomy: SkillTaxonomy):
        """Load skill taxonomy."""
        self.taxonomy = taxonomy
        self._build_patterns()
    
    def _build_patterns(self):
        """Build regex patterns for skill matching."""
        if not self.taxonomy:
            return
        
        for skill, info in self.taxonomy.skills.items():
            aliases = info.get("aliases", []) + [skill]
            pattern = r"\b(" + "|".join(re.escape(a) for a in aliases) + r")\b"
            self._skill_patterns[skill] = [pattern]
    
    def extract_skills(self, text: str) -> List[str]:
        """Extract skills from text using taxonomy."""
        if not self.taxonomy:
            return self._extract_skills_heuristic(text)
        
        found_skills = set()
        text_lower = text.lower()
        
        for skill, patterns in self._skill_patterns.items():
            for pattern in patterns:
                if re.search(pattern, text_lower, re.IGNORECASE):
                    found_skills.add(skill)
                    break
        
        # Also check categories
        for category in self.taxonomy.categories:
            if category.lower() in text_lower:
                found_skills.add(category)
        
        return list(found_skills)
    
    def _extract_skills_heuristic(self, text: str) -> List[str]:
        """Heuristic skill extraction without taxonomy."""
        # Common tech skills
        skill_keywords = [
            # Languages
            "python", "javascript", "typescript", "java", "go", "rust", "c++", "c#", "ruby", "php", "swift", "kotlin", "scala", "r", "sql", "nosql",
            # Frameworks
            "react", "vue", "angular", "nextjs", "nuxt", "svelte", "django", "flask", "fastapi", "spring", "express", "nestjs", "rails", "laravel",
            # Cloud/DevOps
            "aws", "gcp", "azure", "kubernetes", "docker", "terraform", "ansible", "jenkins", "gitlab", "github actions", "ci/cd", "helm", "istio",
            # Data
            "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "kafka", "spark", "airflow", "snowflake", "bigquery", "databricks",
            # ML/AI
            "machine learning", "deep learning", "tensorflow", "pytorch", "scikit-learn", "pandas", "numpy", "huggingface", "llm", "nlp", "computer vision",
            # Tools
            "git", "jira", "confluence", "slack", "notion", "figma", "sketch", "adobe", "photoshop", "illustrator",
            # Methodologies
            "agile", "scrum", "kanban", "tdd", "bdd", "microservices", "serverless", "event-driven", "rest", "graphql", "grpc",
        ]
        
        found = set()
        text_lower = text.lower()
        
        for skill in skill_keywords:
            if skill in text_lower:
                found.add(skill)
        
        return list(found)
    
    def normalize_skills(self, skills: List[str]) -> List[str]:
        """Normalize skills using taxonomy."""
        if not self.taxonomy:
            return skills
        
        normalized = set()
        for skill in skills:
            skill_lower = skill.lower()
            # Find canonical skill name
            for canonical, info in self.taxonomy.skills.items():
                aliases = [canonical] + info.get("aliases", [])
                if skill_lower in [a.lower() for a in aliases]:
                    normalized.add(canonical)
                    break
            else:
                normalized.add(skill)
        
        return list(normalized)


# ============================================================================
# COMPANY ENRICHMENT
# ============================================================================

class CompanyEnricher:
    """Enrich company data from external sources."""
    
    def __init__(self, ai_manager: AIClientManager):
        self.ai = ai_manager
    
    async def enrich_from_website(self, company: Company) -> Company:
        """Enrich company from website content."""
        # Would fetch and parse company website
        # For now, return as-is
        return company
    
    async def enrich_from_linkedin(self, company: Company) -> Company:
        """Enrich from LinkedIn (requires API access)."""
        return company
    
    async def enrich_from_crunchbase(self, company: Company) -> Company:
        """Enrich from Crunchbase (requires API access)."""
        return company
    
    async def infer_missing_fields(self, company: Company) -> Company:
        """Use AI to infer missing company fields."""
        # Build prompt from available data
        prompt = f"""
        Given this company information, infer missing fields:
        Name: {company.name}
        Domain: {company.domain}
        Description: {company.description}
        Industry: {[i.value for i in company.industry]}
        Size: {company.size.value if company.size else 'unknown'}
        
        Return JSON with inferred:
        - industry (if missing)
        - size (if missing)
        - founded_year (estimate)
        - tech_stack (likely technologies)
        - remote_policy (likely)
        """
        
        # Would call AI here
        return company


# ============================================================================
# GLOBAL INSTANCES
# ============================================================================

_ai_manager: Optional[AIClientManager] = None
_extraction_pipeline: Optional[ExtractionPipeline] = None
_skill_extractor: Optional[SkillExtractor] = None
_company_enricher: Optional[CompanyEnricher] = None


async def get_ai_manager() -> AIClientManager:
    global _ai_manager
    if _ai_manager is None:
        settings = get_settings()
        _ai_manager = AIClientManager(settings.ai)
        await _ai_manager.initialize()
    return _ai_manager


async def get_extraction_pipeline() -> ExtractionPipeline:
    global _extraction_pipeline
    if _extraction_pipeline is None:
        ai_manager = await get_ai_manager()
        _extraction_pipeline = ExtractionPipeline(ai_manager)
        await _extraction_pipeline.initialize()
    return _extraction_pipeline


async def get_skill_extractor() -> SkillExtractor:
    global _skill_extractor
    if _skill_extractor is None:
        _skill_extractor = SkillExtractor()
        # Load default taxonomy
        taxonomy = SkillTaxonomy(skills={}, categories=[])
        await _skill_extractor.load_taxonomy(taxonomy)
    return _skill_extractor


async def get_company_enricher() -> CompanyEnricher:
    global _company_enricher
    if _company_enricher is None:
        ai_manager = await get_ai_manager()
        _company_enricher = CompanyEnricher(ai_manager)
    return _company_enricher


async def close_ai():
    global _ai_manager, _extraction_pipeline, _skill_extractor, _company_enricher
    _ai_manager = None
    _extraction_pipeline = None
    _skill_extractor = None
    _company_enricher = None