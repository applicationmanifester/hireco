"""
Tests for AI extraction module.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from job_intelligence.ai.extraction import (
    AIClientManager,
    ExtractionPipeline,
    SkillExtractor,
    CompanyEnricher,
    ExtractionOutput,
    ClassificationOutput,
    EnrichmentOutput,
)
from job_intelligence.models import Job, Company, Location, Salary, JobType, ExperienceLevel, RemotePolicy, JobSource
from job_intelligence.config import AIConfig, Settings


class TestExtractionOutput:
    """Tests for ExtractionOutput model."""

    def test_valid_output(self):
        output = ExtractionOutput(
            title="Senior Software Engineer",
            company="Stripe",
            description="Build payment systems",
            requirements="5+ years Python",
            responsibilities="Design APIs",
            location={"city": "San Francisco", "state": "CA", "country": "USA", "remote": False},
            job_type="full_time",
            experience_level="senior",
            remote_policy="onsite",
            salary={"min_amount": 180000, "max_amount": 250000, "currency": "USD", "period": "yearly"},
            skills=["Python", "Go", "PostgreSQL"],
            technologies=["Kubernetes", "Kafka"],
            categories=["engineering", "backend"],
            keywords=["payments", "distributed systems"],
            confidence=0.9,
        )
        assert output.title == "Senior Software Engineer"
        assert output.confidence == 0.9


class TestClassificationOutput:
    """Tests for ClassificationOutput model."""

    def test_valid_output(self):
        output = ClassificationOutput(
            categories=[{"category": "engineering", "confidence": 0.95}],
            experience_level={"senior": 0.8, "lead": 0.15},
            job_type={"full_time": 0.9},
            remote_policy={"remote": 0.7, "hybrid": 0.2},
            industry=[{"category": "fintech", "confidence": 0.85}],
            seniority_score=0.75,
            skill_tags=["python", "go", "kubernetes"],
            confidence=0.85,
        )
        assert len(output.categories) == 1
        assert output.seniority_score == 0.75


class TestEnrichmentOutput:
    """Tests for EnrichmentOutput model."""

    def test_valid_output(self):
        output = EnrichmentOutput(
            estimated_salary_range={"min": 150000, "max": 200000, "confidence": 0.8},
            remote_friendly_score=0.9,
            visa_sponsorship_likelihood=0.8,
            relocation_assistance_likelihood=0.6,
            company_culture_signals=["learning", "work_life_balance"],
            growth_indicators=["career_growth", "team_growth"],
            tech_stack_modernity=0.85,
            role_clarity=0.9,
        )
        assert output.remote_friendly_score == 0.9
        assert len(output.company_culture_signals) == 2


class TestAIClientManager:
    """Tests for AIClientManager."""

    @pytest.fixture
    def ai_config(self):
        return AIConfig(
            openai_api_key="test-key",
            anthropic_api_key="test-key-2",
            extraction_model="gpt-4-turbo-preview",
            classification_model="gpt-3.5-turbo",
        )

    @pytest.mark.asyncio
    async def test_fallback_classification(self, ai_config):
        manager = AIClientManager(ai_config)
        job_data = {
            "title": "Senior Software Engineer",
            "description": "Build scalable systems with Python and Go",
            "skills": ["Python", "Go", "Kubernetes"],
            "technologies": ["AWS", "Kubernetes"],
        }
        
        result, meta = manager._fallback_classification(job_data)
        
        assert isinstance(result.categories, list)
        assert result.seniority_score > 0
        assert "python" in result.skill_tags or "go" in result.skill_tags
        assert meta["model"] == "fallback"

    @pytest.mark.asyncio
    async def test_heuristic_enrichment(self, ai_config):
        manager = AIClientManager(ai_config)
        job_data = {
            "description": "Remote work from anywhere with flexible hours. Learning budget available.",
            "salary": {},
            "location": {},
            "technologies": ["kubernetes", "docker", "aws", "python"],
            "skills": ["python", "kubernetes", "aws"],
        }
        
        result, meta = manager._heuristic_enrichment(job_data)
        
        assert result.remote_friendly_score > 0.5
        assert "work_life_balance" in result.company_culture_signals
        assert "learning" in result.company_culture_signals
        assert result.tech_stack_modernity > 0.5
        assert meta["model"] == "heuristic"

    def test_calculate_cost(self, ai_config):
        manager = AIClientManager(ai_config)
        
        # Mock usage object
        class MockUsage:
            prompt_tokens = 1000
            completion_tokens = 500
        
        usage = MockUsage()
        cost = manager._calculate_cost("gpt-4-turbo-preview", usage)
        
        # gpt-4-turbo: $0.01/1K input, $0.03/1K output
        # (1000 * 0.01 + 500 * 0.03) / 1000 = 0.01 + 0.015 = 0.025
        expected = (1000 * 0.01 + 500 * 0.03) / 1000
        assert abs(cost - expected) < 0.001


class TestExtractionPipeline:
    """Tests for ExtractionPipeline."""

    @pytest.fixture
    def mock_ai_manager(self):
        manager = MagicMock()
        manager.extract = AsyncMock(return_value=(
            MagicMock(
                title="Software Engineer",
                company="Test Corp",
                description="Build stuff",
                requirements="Python",
                responsibilities="Code",
                qualifications="BS CS",
                benefits="Health",
                location=MagicMock(city="SF", state="CA", country="USA", remote=False, hybrid=False, remote_policy="onsite"),
                job_type="full_time",
                experience_level="mid",
                remote_policy="onsite",
                salary=MagicMock(min_amount=100000, max_amount=150000, currency="USD", period="yearly", equity_min=None, equity_max=None, equity_type="", bonus_min=None, bonus_max=None, raw=""),
                skills=["Python"],
                technologies=["AWS"],
                categories=["engineering"],
                keywords=["backend"],
                confidence=0.9,
            ),
            {"model": "gpt-4", "tokens": 100, "cost": 0.01}
        ))
        manager.classify = AsyncMock(return_value=(
            MagicMock(
                categories=[{"category": "engineering", "confidence": 0.9}],
                experience_level={"mid": 0.8},
                job_type={"full_time": 0.9},
                remote_policy={"onsite": 0.8},
                industry=[],
                seniority_score=0.5,
                skill_tags=["python"],
                confidence=0.8,
            ),
            {"model": "gpt-4"}
        ))
        manager.enrich = AsyncMock(return_value=(
            MagicMock(
                estimated_salary_range=None,
                remote_friendly_score=0.5,
                visa_sponsorship_likelihood=0.0,
                relocation_assistance_likelihood=0.0,
                company_culture_signals=[],
                growth_indicators=[],
                tech_stack_modernity=0.5,
                role_clarity=0.5,
            ),
            {"model": "heuristic"}
        ))
        return manager

    @pytest.mark.asyncio
    async def test_prepare_job_text(self, mock_ai_manager):
        from job_intelligence.ai.extraction import ExtractionPipeline
        pipeline = ExtractionPipeline(mock_ai_manager)
        
        job = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source="greenhouse",
            external_id="12345",
            description="Build scalable systems",
            requirements="Python, Go",
            responsibilities="Design APIs",
            qualifications="BS CS",
            benefits="Health insurance",
            location=Location(raw="San Francisco, CA"),
            salary=Salary(min_amount=100000, max_amount=150000),
            skills=["Python", "Go"],
        )
        
        text = pipeline._prepare_job_text(job)
        
        assert "Software Engineer" in text
        assert "Test Corp" in text
        assert "Build scalable systems" in text
        assert "Python, Go" in text
        assert "Design APIs" in text
        assert "San Francisco, CA" in text
        assert "$100,000 - $150,000 yearly" in text
        assert "Python, Go" in text


class TestSkillExtractor:
    """Tests for SkillExtractor."""

    @pytest.fixture
    def skill_extractor(self):
        from job_intelligence.ai.extraction import SkillExtractor, SkillTaxonomy
        taxonomy = SkillTaxonomy(
            skills={
                "python": {"category": "programming_languages", "aliases": ["py"]},
                "javascript": {"category": "programming_languages", "aliases": ["js"]},
                "postgresql": {"category": "databases", "aliases": ["postgres"]},
                "kubernetes": {"category": "devops", "aliases": ["k8s"]},
            },
            categories=["programming_languages", "databases", "devops"],
        )
        extractor = SkillExtractor()
        return extractor, taxonomy

    @pytest.mark.asyncio
    async def test_load_taxonomy(self, skill_extractor):
        extractor, taxonomy = skill_extractor
        await extractor.load_taxonomy(taxonomy)
        assert extractor.taxonomy is not None

    def test_extract_skills(self, skill_extractor):
        extractor, taxonomy = skill_extractor
        extractor.taxonomy = taxonomy
        extractor._build_patterns()
        
        text = "We use Python and PostgreSQL with Kubernetes for our backend services."
        skills = extractor.extract_skills(text)
        
        assert "python" in skills
        assert "postgresql" in skills
        assert "kubernetes" in skills

    def test_normalize_skills(self, skill_extractor):
        extractor, taxonomy = skill_extractor
        extractor.taxonomy = taxonomy
        
        skills = ["py", "js", "postgres", "k8s", "unknown_skill"]
        normalized = extractor.normalize_skills(skills)
        
        assert "python" in normalized
        assert "javascript" in normalized
        assert "postgresql" in normalized
        assert "kubernetes" in normalized
        assert "unknown_skill" in normalized


class TestCompanyEnricher:
    """Tests for CompanyEnricher."""

    @pytest.mark.asyncio
    async def test_infer_missing_fields(self):
        from job_intelligence.ai.extraction import CompanyEnricher, AIClientManager
        from job_intelligence.config import AIConfig
        
        ai_config = AIConfig()
        ai_manager = AIClientManager(ai_config)
        enricher = CompanyEnricher(ai_manager)
        
        company = Company(
            name="Test Corp",
            domain="test.com",
            description="We build AI-powered developer tools.",
        )
        
        # This would call AI in real implementation
        # For now, just verify it returns the company
        result = await enricher.infer_missing_fields(company)
        assert result.name == "Test Corp"


class TestMockingHelpers:
    """Helper tests for mocking."""

    @pytest.mark.asyncio
    async def test_extraction_pipeline_with_mock(self):
        """Test extraction pipeline with mocked AI."""
        from job_intelligence.ai.extraction import ExtractionPipeline
        from job_intelligence.ai.extraction import ExtractionOutput
        
        mock_ai = AsyncMock()
        mock_ai.extract.return_value = (
            ExtractionOutput(
                title="Software Engineer",
                company="Test Corp",
                description="Build stuff",
                requirements="Python",
                responsibilities="Code",
                location=MagicMock(city="SF", state="CA", country="USA", remote=False, hybrid=False, remote_policy="onsite"),
                job_type="full_time",
                experience_level="mid",
                remote_policy="onsite",
                salary=MagicMock(min_amount=100000, max_amount=150000, currency="USD", period="yearly"),
                skills=["Python"],
                technologies=["AWS"],
                categories=["engineering"],
                keywords=["backend"],
                confidence=0.9,
            ),
            {"model": "gpt-4", "tokens": 100, "cost": 0.01}
        )
        
        pipeline = ExtractionPipeline(mock_ai)
        
        job = Job(
            title="Software Engineer",
            company="Test Corp",
            company_domain="test.com",
            source="greenhouse",
            external_id="12345",
        )
        
        result = await pipeline.extract_job(job)
        
        assert result.title == "Software Engineer"
        assert result.confidence == 0.9
        mock_ai.extract.assert_called_once()


# Need to import MagicMock
from unittest.mock import MagicMock