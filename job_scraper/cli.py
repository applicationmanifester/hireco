"""
CLI entry point for the job scraper.
"""
import asyncio
import json
import argparse
import sys
from pathlib import Path
from typing import List, Dict
import logging

from .config import get_config, ScraperConfig
from .orchestrator import JobScraperOrchestrator, run_scraper
from .models import Company, Job, JobSource

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def load_companies_from_file(filepath: str) -> List[Dict]:
    """Load companies from JSON or CSV file."""
    path = Path(filepath)
    
    if path.suffix == ".json":
        with open(path) as f:
            return json.load(f)
    
    elif path.suffix == ".csv":
        import csv
        companies = []
        with open(path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                companies.append(row)
        return companies
    
    else:
        raise ValueError(f"Unsupported file format: {path.suffix}")


def create_sample_companies_file(filepath: str):
    """Create a sample companies file."""
    sample = [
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
        {
            "name": "Netflix",
            "domain": "netflix.com",
            "career_url": "https://jobs.netflix.com/search",
            "ats_platform": "custom",
        },
        {
            "name": "Shopify",
            "domain": "shopify.com",
            "career_url": "https://www.shopify.com/careers/search",
            "ats_platform": "workday",
            "ats_config": {"tenant": "shopify", "site": "shopify-careers"},
        },
        {
            "name": "GitLab",
            "domain": "gitlab.com",
            "career_url": "https://about.gitlab.com/jobs/",
            "ats_platform": "greenhouse",
            "ats_config": {"board_token": "gitlab"},
        },
    ]
    
    with open(filepath, "w") as f:
        json.dump(sample, f, indent=2)
    
    print(f"Created sample companies file at {filepath}")


async def job_printer(job: Job):
    """Callback to print jobs as they're found."""
    print(f"  📋 {job.title} at {job.company} ({job.location.raw or 'Remote'})")


async def result_printer(result):
    """Callback to print company results."""
    status = "✅" if result.success else "❌"
    print(f"{status} {result.company.name}: {len(result.jobs)} jobs")
    if result.errors:
        for err in result.errors:
            print(f"   Error: {err}")


async def main():
    parser = argparse.ArgumentParser(description="Job Scraper - Scrape company career portals")
    parser.add_argument("companies", nargs="?", help="Path to companies JSON/CSV file")
    parser.add_argument("--create-sample", action="store_true", help="Create sample companies file")
    parser.add_argument("--output-dir", default="data", help="Output directory")
    parser.add_argument("--max-concurrent", type=int, default=3, help="Max concurrent requests")
    parser.add_argument("--rps", type=float, default=1.0, help="Requests per second")
    parser.add_argument("--no-browser", action="store_true", help="Disable browser automation")
    parser.add_argument("--headless", action="store_true", default=True, help="Run browser headless")
    parser.add_argument("--timeout", type=int, default=30, help="Request timeout")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    
    args = parser.parse_args()
    
    logging.getLogger().setLevel(args.log_level)
    
    if args.create_sample:
        create_sample_companies_file("companies.json")
        return
    
    if not args.companies:
        parser.error("Companies file required (or use --create-sample)")
        return
    
    # Load companies
    companies = load_companies_from_file(args.companies)
    logger.info(f"Loaded {len(companies)} companies")
    
    # Create config
    config = ScraperConfig(
        output_dir=args.output_dir,
        max_concurrent=args.max_concurrent,
        requests_per_second=args.rps,
        request_timeout=args.timeout,
        use_browser=not args.no_browser,
        headless=args.headless,
    )
    
    # Run scraper
    print(f"\n🚀 Starting scraper for {len(companies)} companies...")
    print(f"   Output: {args.output_dir}")
    print(f"   Concurrency: {args.max_concurrent}")
    print(f"   Rate limit: {args.rps} req/s\n")
    
    results = await run_scraper(
        companies,
        config=config,
        job_callback=job_printer,
        result_callback=result_printer,
    )
    
    # Print summary
    successful = sum(1 for r in results if r.success)
    total_jobs = sum(len(r.jobs) for r in results)
    
    print(f"\n{'='*50}")
    print(f"📊 SCRAPING COMPLETE")
    print(f"{'='*50}")
    print(f"Companies: {successful}/{len(companies)} successful")
    print(f"Total jobs found: {total_jobs}")
    
    # Show top companies by job count
    company_jobs = [(r.company.name, len(r.jobs)) for r in results if r.success]
    company_jobs.sort(key=lambda x: x[1], reverse=True)
    
    print(f"\nTop companies by job count:")
    for name, count in company_jobs[:10]:
        print(f"  {name}: {count} jobs")


if __name__ == "__main__":
    asyncio.run(main())