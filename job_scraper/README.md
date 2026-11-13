# Job Scraper

A production-ready, modular job listing scraper that extracts jobs directly from company career portals. Supports major ATS platforms via their APIs and falls back to HTML scraping for custom sites.

## Features

- **Multi-ATS Support**: Greenhouse, Lever, Workday (GraphQL), iCIMS, SmartRecruiters, BambooHR, Jobvite, Taleo, Eightfold, Phenom, and generic HTML
- **Async Architecture**: High-performance concurrent scraping with rate limiting
- **Auto-Detection**: Automatically detects ATS platform from career URLs
- **Deduplication**: Fingerprint-based deduplication across companies
- **Extensible**: Clean adapter pattern for adding new ATS platforms
- **Multiple Outputs**: JSON, database (PostgreSQL), or real-time callbacks
- **Resilient**: Retry logic, timeout handling, graceful degradation

## Quick Start

### Installation

```bash
pip install -r requirements.txt

# For browser automation (optional)
playwright install chromium
```

### Basic Usage

```bash
# Create sample companies file
python -m job_scraper.cli --create-sample

# Run scraper
python -m job_scraper.cli companies.json
```

### Programmatic Usage

```python
import asyncio
from job_scraper import run_scraper, JobScraperOrchestrator, ScraperConfig

companies = [
    {
        "name": "Stripe",
        "domain": "stripe.com",
        "career_url": "https://stripe.com/jobs/search",
        "ats_platform": "greenhouse",
        "ats_config": {"board_token": "stripe"},
    },
    {
        "name": "Airbnb",
        "domain": "airbnb.com",
        "career_url": "https://careers.airbnb.com/positions/",
        "ats_platform": "lever",
        "ats_config": {"company_slug": "airbnb"},
    },
]

async def main():
    results = await run_scraper(
        companies,
        config=ScraperConfig(max_concurrent=5, requests_per_second=2.0),
        job_callback=lambda job: print(f"Found: {job.title} at {job.company}"),
    )

asyncio.run(main())
```

### Advanced Usage with Orchestrator

```python
import asyncio
from job_scraper import JobScraperOrchestrator, ScraperConfig, Job

async def main():
    config = ScraperConfig(
        max_concurrent=3,
        requests_per_second=1.0,
        use_browser=True,  # For JS-heavy sites
        output_dir="data",
    )
    
    async with JobScraperOrchestrator(config) as orchestrator:
        # Load companies
        companies = orchestrator.load_companies(companies_data)
        
        # Set callbacks for real-time processing
        def on_job(job: Job):
            # Save to database, send to queue, etc.
            db.save(job)
        
        def on_result(result):
            print(f"{result.company.name}: {len(result.jobs)} jobs")
        
        orchestrator.set_job_callback(on_job)
        orchestrator.set_result_callback(on_result)
        
        # Run
        results = await orchestrator.scrape_companies(companies)
        
        # Save results
        await orchestrator.save_results(results)

asyncio.run(main())
```

## Company Configuration

Each company can be configured with:

```json
{
  "name": "Company Name",
  "domain": "company.com",
  "career_url": "https://company.com/careers",
  "ats_platform": "greenhouse|lever|workday|custom|unknown",
  "ats_config": {
    "board_token": "greenhouse_board_token",
    "company_slug": "lever_company_slug",
    "tenant": "workday_tenant",
    "site": "workday_site_name"
  },
  "tags": ["fintech", "series-c", "remote-friendly"]
}
```

### ATS-Specific Configuration

| Platform | Required Config | Example |
|----------|----------------|---------|
| Greenhouse | `board_token` | `"stripe"` from `boards.greenhouse.io/stripe` |
| Lever | `company_slug` | `"airbnb"` from `jobs.lever.co/airbnb` |
| Workday | `tenant`, `site` | `"shopify"`, `"shopify-careers"` |
| Generic | None | Auto-discovers career page |

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
                    JobScraperOrchestrator
└──────────────────────────┬──────────────────────────────────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
┌───────────────┐  ┌───────────────┐  ┌───────────────┐
│ Greenhouse    │  │ Lever         │  │ Workday       │
│ Scraper (API) │  │ Scraper (API) │  │ Scraper (GQL) │
└───────────────┘  └───────────────┘  └───────────────┘
        │                  │                  │
        └──────────────────┼──────────────────┘
                           ▼
                  ┌───────────────┐
                  │ Generic       │
                  │ Scraper (HTML)│
                  └───────────────┘
```

## Output Format

Jobs are normalized to a common schema:

```json
{
  "id": "abc123...",
  "external_id": "12345",
  "source": "greenhouse",
  "source_url": "https://boards.greenhouse.io/stripe/jobs/12345",
  "title": "Senior Software Engineer",
  "company": "Stripe",
  "company_domain": "stripe.com",
  "department": "Engineering",
  "location": {
    "raw": "San Francisco, CA, USA",
    "city": "San Francisco",
    "state": "CA",
    "country": "USA",
    "remote": false
  },
  "job_type": "full_time",
  "experience_level": "senior",
  "salary": {
    "min_amount": 180000,
    "max_amount": 250000,
    "currency": "USD",
    "period": "yearly"
  },
  "description": "...",
  "requirements": "...",
  "posted_date": "2024-01-15T00:00:00",
  "scraped_date": "2024-01-16T10:30:00",
  "tags": ["engineering", "backend", "distributed-systems"],
  "skills": ["Python", "Go", "Kubernetes"]
}
```

## Legal & Ethical Considerations

⚠️ **Important**: Before scraping, ensure you:

1. **Check `robots.txt`** - Respect crawl delays and disallowed paths
2. **Review Terms of Service** - Some sites prohibit scraping
3. **Rate Limit** - Default 1 req/sec, be respectful
4. **Identify Yourself** - Set a descriptive User-Agent with contact info
5. **Consider Official APIs** - Many ATS platforms offer partner APIs

The scraper includes:
- Configurable rate limiting (`requests_per_second`)
- Respectful User-Agent with project URL
- Retry logic with exponential backoff
- Graceful handling of 429 responses

## Extending with New Scrapers

```python
from job_scraper.scrapers import APIScraper, JobSource
from job_scraper.models import Job, Company, ScraperContext

class MyATSScraper(APIScraper):
    @property
    def source(self) -> JobSource:
        return JobSource.CUSTOM  # Or add new enum value
    
    @property
    def name(self) -> str:
        return "MyATS"
    
    async def validate_company(self, company: Company) -> bool:
        return "myats.com" in (company.career_url or "")
    
    def _build_api_url(self, company: Company) -> str:
        return f"https://api.myats.com/v1/companies/{company.domain}/jobs"
    
    def _parse_api_response(self, data: dict, company: Company) -> list[Job]:
        # Parse and return Job objects
        pass

# Register
from job_scraper.scrapers.base import get_scraper_for_company
# Add to factory function
```

## Configuration Options

```python
ScraperConfig(
    requests_per_second=1.0,      # Rate limit
    max_concurrent=3,             # Concurrent companies
    request_timeout=30,           # Seconds
    max_retries=3,                # Retry attempts
    retry_backoff=2.0,            # Exponential backoff
    use_browser=True,             # Enable Playwright
    headless=True,                # Headless browser
    output_dir="data",            # Output directory
    database_url="postgresql://", # Optional DB
    proxy_url="http://...",       # Optional proxy
    user_agent="MyBot/1.0 (+url)",
)
```

## Running at Scale

For production use:

1. **Use a queue** (Redis/RabbitMQ) for company distribution
2. **Persist state** - Save progress to resume after failures
3. **Monitor** - Track success rates, errors, latency
4. **Rotate proxies** - For large-scale scraping
5. **Schedule** - Run incrementally (daily/weekly)

## Testing

```bash
# Run tests
pytest job_scraper/tests/

# Test specific scraper
pytest job_scraper/tests/test_greenhouse.py -v
```

## License

MIT License - See LICENSE file for details.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a PR

## Support

- Issues: GitHub Issues
- Questions: Discussions tab
- Security: security@example.com