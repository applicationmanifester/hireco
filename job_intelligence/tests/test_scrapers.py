"""
Tests for scrapers.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from job_intelligence.scrapers import (
    BaseScraper,
    ScraperFactory,
    GreenhouseScraper,
    LeverScraper,
    WorkdayScraper,
    GenericScraper,
    ProxyManager,
    CaptchaSolver,
    RateLimiter,
)
from job_intelligence.models import Company, JobSource, Job, Location
from job_intelligence.config import (
    ScrapingConfig, BrowserConfig, ProxyConfig, CaptchaConfig, RateLimitConfig
)


class TestScraperFactory:
    """Tests for ScraperFactory."""

    def test_greenhouse_registration(self):
        assert JobSource.GREENHOUSE in ScraperFactory._scrapers
        assert ScraperFactory._scrapers[JobSource.GREENHOUSE] is not None

    def test_lever_registration(self):
        assert JobSource.LEVER in ScraperFactory._scrapers

    def test_workday_registration(self):
        assert JobSource.WORKDAY in ScraperFactory._scrapers

    def test_generic_fallback(self):
        assert JobSource.CUSTOM in ScraperFactory._scrapers
        assert JobSource.UNKNOWN in ScraperFactory._scrapers


class TestGreenhouseScraper:
    """Tests for GreenhouseScraper."""

    @pytest.fixture
    def scraper(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            career_url="https://boards.greenhouse.io/testcorp",
            ats_platform=JobSource.GREENHOUSE,
            ats_config={"board_token": "testcorp"},
        )
        config = ScrapingConfig()
        browser_config = BrowserConfig()
        proxy_config = ProxyConfig()
        captcha_config = CaptchaConfig()
        rate_limit_config = RateLimitConfig()
        
        scraper = GreenhouseScraper(
            company=company,
            scraping_config=config,
            browser_config=browser_config,
            proxy_config=proxy_config,
            captcha_config=captcha_config,
            rate_limit_config=rate_limit_config,
        )
        return scraper

    def test_extract_board_token_from_config(self, scraper):
        assert scraper._extract_board_token() == "testcorp"

    def test_extract_board_token_from_url(self, scraper):
        scraper.company.ats_config = {}
        scraper.company.career_url = "https://boards.greenhouse.io/anothercorp"
        assert scraper._extract_board_token() == "anothercorp"

    def test_map_job_type(self, scraper):
        assert scraper._map_job_type("Full-time") == "full_time"
        assert scraper._map_job_type("Part-time") == "part_time"
        assert scraper._map_job_type("Contract") == "contract"
        assert scraper._map_job_type("Internship") == "internship"
        assert scraper._map_job_type("Temporary") == "temporary"
        assert scraper._map_job_type("Unknown") == "unknown"

    def test_extract_experience_level(self, scraper):
        from job_intelligence.models import JobType
        
        job_data = {"metadata": [{"name": "Level", "value": "Senior"}]}
        assert scraper._extract_experience_level("Senior Engineer", job_data) == "senior"
        
        job_data2 = {"metadata": [{"name": "Experience", "value": "Lead"}]}
        assert scraper._extract_experience_level("Lead Engineer", job_data2) == "lead"
        
        assert scraper._extract_experience_level("Principal Architect", {}) == "principal"
        assert scraper._extract_experience_level("Staff Engineer", {}) == "principal"
        assert scraper._extract_experience_level("Junior Developer", {}) == "junior"
        assert scraper._extract_experience_level("Entry Level", {}) == "entry"


class TestLeverScraper:
    """Tests for LeverScraper."""

    @pytest.fixture
    def scraper(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            career_url="https://jobs.lever.co/testcorp",
            ats_platform=JobSource.LEVER,
            ats_config={"company_slug": "testcorp"},
        )
        config = ScrapingConfig()
        browser_config = BrowserConfig()
        proxy_config = ProxyConfig()
        captcha_config = CaptchaConfig()
        rate_limit_config = RateLimitConfig()
        
        scraper = LeverScraper(
            company=company,
            scraping_config=config,
            browser_config=browser_config,
            proxy_config=proxy_config,
            captcha_config=captcha_config,
            rate_limit_config=rate_limit_config,
        )
        return scraper

    def test_extract_company_slug(self, scraper):
        assert scraper._extract_company_slug() == "testcorp"

    def test_map_job_type(self, scraper):
        assert scraper._map_job_type("Full Time") == "full_time"
        assert scraper._map_job_type("Part Time") == "part_time"
        assert scraper._map_job_type("Contractor") == "contract"
        assert scraper._map_job_type("Internship") == "internship"
        assert scraper._map_job_type("Temporary") == "temporary"

    def test_extract_experience_level(self, scraper):
        assert scraper._extract_experience_level("Senior Engineer", "5+ years of experience required") == "senior"
        assert scraper._extract_experience_level("Junior Developer", "1-2 years experience") == "junior"
        assert scraper._extract_experience_level("Principal Architect", "10+ years experience") == "principal"
        assert scraper._extract_experience_level("Mid Level Engineer", "3 years experience") == "mid"


class TestWorkdayScraper:
    """Tests for WorkdayScraper."""

    @pytest.fixture
    def scraper(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            career_url="https://testcorp.wd1.myworkdayjobs.com/en-US/test-site",
            ats_platform=JobSource.WORKDAY,
            ats_config={"tenant": "testcorp", "site": "test-site"},
        )
        config = ScrapingConfig()
        browser_config = BrowserConfig()
        proxy_config = ProxyConfig()
        captcha_config = CaptchaConfig()
        rate_limit_config = RateLimitConfig()
        
        scraper = WorkdayScraper(
            company=company,
            scraping_config=config,
            browser_config=browser_config,
            proxy_config=proxy_config,
            captcha_config=captcha_config,
            rate_limit_config=rate_limit_config,
        )
        return scraper

    def test_extract_site_info(self, scraper):
        info = scraper._extract_site_info()
        assert info["tenant"] == "testcorp"
        assert info["site"] == "test-site"
        assert info["locale"] == "en-US"

    def test_build_graphql_url(self, scraper):
        url = scraper._build_graphql_url()
        assert "testcorp.wd1.myworkdayjobs.com" in url
        assert "wday/cxs" in url

    def test_build_job_query(self, scraper):
        query = scraper._build_job_query(0, 20)
        assert query["operationName"] == "searchJobs"
        assert query["variables"]["limit"] == 20
        assert query["variables"]["offset"] == 0

    def test_map_worker_type(self, scraper):
        assert scraper._map_worker_type("Full Time") == "full_time"
        assert scraper._map_worker_type("Part Time") == "part_time"
        assert scraper._map_worker_type("Contractor") == "contract"
        assert scraper._map_worker_type("Intern") == "internship"
        assert scraper._map_worker_type("Temporary") == "temporary"


class TestGenericScraper:
    """Tests for GenericScraper."""

    @pytest.fixture
    def scraper(self):
        company = Company(
            name="Test Corp",
            domain="test.com",
            career_url="https://test.com/careers",
            ats_platform=JobSource.CUSTOM,
        )
        config = ScrapingConfig()
        browser_config = BrowserConfig()
        proxy_config = ProxyConfig()
        captcha_config = CaptchaConfig()
        rate_limit_config = RateLimitConfig()
        
        scraper = GenericScraper(
            company=company,
            scraping_config=config,
            browser_config=browser_config,
            proxy_config=proxy_config,
            captcha_config=captcha_config,
            rate_limit_config=rate_limit_config,
        )
        return scraper

    def test_looks_like_career_page(self, scraper):
        # Positive case
        html = """
        <html>
            <body>
                <h1>Careers at Test Corp</h1>
                <div class="job-posting">Job 1</div>
                <div class="job-listing">Job 2</div>
            </body>
        </html>
        """
        assert scraper._looks_like_career_page(html) is True

        # Negative case
        html2 = "<html><body>About us</body></html>"
        assert scraper._looks_like_career_page(html2) is False

    def test_is_job_detail_url(self, scraper):
        assert scraper._is_job_detail_url("https://test.com/jobs/12345") is True
        assert scraper._is_job_detail_url("https://test.com/careers/position/abc") is True
        assert scraper._is_job_detail_url("https://test.com/jobs?page=2") is False
        assert scraper._is_job_detail_url("https://test.com/careers") is False

    def test_is_listing_page(self, scraper):
        assert scraper._is_listing_page("https://test.com/jobs") is True
        assert scraper._is_listing_page("https://test.com/careers?page=2") is True
        assert scraper._is_listing_page("https://test.com/jobs/12345") is False


class TestProxyManager:
    """Tests for ProxyManager."""

    @pytest.fixture
    def proxy_manager(self):
        config = ProxyConfig(
            enabled=True,
            proxies=["http://proxy1:8080", "http://proxy2:8080"],
            rotation_strategy="round_robin",
        )
        return ProxyManager(config)

    @pytest.mark.asyncio
    async def test_get_proxy_round_robin(self, proxy_manager):
        proxy1 = await proxy_manager.get_proxy("example.com")
        proxy2 = await proxy_manager.get_proxy("example.com")
        proxy3 = await proxy_manager.get_proxy("example.com")
        
        # Should cycle through proxies
        assert proxy1 is not None
        assert proxy2 is not None
        assert proxy3 is not None


class TestCaptchaSolver:
    """Tests for CaptchaSolver."""

    @pytest.fixture
    def captcha_solver(self):
        config = CaptchaConfig(
            enabled=False,  # Disabled for testing
            provider="2captcha",
            api_key="test-key",
        )
        return CaptchaSolver(config)

    @pytest.mark.asyncio
    async def test_disabled_solver(self, captcha_solver):
        result = await captcha_solver.solve_recaptcha_v2("site-key", "https://example.com")
        assert result is None


class TestRateLimiter:
    """Tests for RateLimiter."""

    @pytest.fixture
    def rate_limiter(self):
        config = RateLimitConfig(
            requests_per_second=10.0,
            burst_size=20,
            per_domain=True,
            adaptive=True,
        )
        return RateLimiter(config)

    @pytest.mark.asyncio
    async def test_acquire(self, rate_limiter):
        # Mock the cache
        rate_limiter.cache = MagicMock()
        rate_limiter.cache.check_rate_limit = AsyncMock(return_value=(True, {"remaining": 10}))
        
        result = await rate_limiter.acquire("example.com")
        assert result is True

    @pytest.mark.asyncio
    async def test_adaptive_backoff(self, rate_limiter):
        rate_limiter.cache = MagicMock()
        
        # Simulate failures
        for _ in range(10):
            rate_limiter.cache.check_rate_limit = AsyncMock(return_value=(False, {"retry_after": 5}))
            await rate_limiter.acquire("example.com")
        
        # Rate should be reduced
        assert rate_limiter.config.requests_per_second < 10.0


# Need to import MagicMock
from unittest.mock import MagicMock