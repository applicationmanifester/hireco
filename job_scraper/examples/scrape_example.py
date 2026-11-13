"""
Example: Scrape jobs from a few well-known companies.
Run with: python examples/scrape_example.py
"""
import asyncio
import json
from pathlib import Path

from job_scraper import JobScraperOrchestrator, ScraperConfig, Job


async def main():
    # Configure scraper
    config = ScraperConfig(
        max_concurrent=3,
        requests_per_second=1.0,
        request_timeout=30,
        use_browser=False,  # Set True for JS-heavy sites
        headless=True,
        output_dir="data/example",
    )
    
    # Companies to scrape (using known ATS configurations)
    companies = [
        {
            "name": "Stripe",
            "domain": "stripe.com",
            "career_url": "https://boards.greenhouse.io/stripe",
            "ats_platform": "greenhouse",
            "ats_config": {"board_token": "stripe"},
        },
        {
            "name": "GitLab",
            "domain": "gitlab.com",
            "career_url": "https://boards.greenhouse.io/gitlab",
            "ats_platform": "greenhouse",
            "ats_config": {"board_token": "gitlab"},
        },
        {
            "name": "Airbnb",
            "domain": "airbnb.com",
            "career_url": "https://jobs.lever.co/airbnb",
            "ats_platform": "lever",
            "ats_config": {"company_slug": "airbnb"},
        },
        {
            "name": "Vercel",
            "domain": "vercel.com",
            "career_url": "https://boards.greenhouse.io/vercel",
            "ats_platform": "greenhouse",
            "ats_config": {"board_token": "vercel"},
        },
    ]
    
    print("🚀 Starting job scraper example")
    print(f"📋 Target companies: {len(companies)}")
    print()
    
    # Track all jobs found
    all_jobs = []
    
    def on_job(job: Job):
        all_jobs.append(job)
        location_str = job.location.raw or ("Remote" if job.location.remote else "On-site")
        print(f"  📋 {job.title}")
        print(f"     Company: {job.company} | Location: {location_str} | Type: {job.job_type.value}")
        if job.salary.min_amount or job.salary.max_amount:
            salary_str = f"${job.salary.min_amount:,.0f} - ${job.salary.max_amount:,.0f}" if job.salary.max_amount else f"${job.salary.min_amount:,.0f}+"
            print(f"     Salary: {salary_str} {job.salary.period}")
        print()
    
    def on_result(result):
        status = "✅" if result.success else "❌"
        print(f"{status} {result.company.name}: {len(result.jobs)} jobs")
        if result.errors:
            for err in result.errors:
                print(f"   ⚠️  {err}")
    
    # Run scraper
    async with JobScraperOrchestrator(config) as orchestrator:
        orchestrator.set_job_callback(on_job)
        orchestrator.set_result_callback(on_result)
        
        company_objects = orchestrator.load_companies(companies)
        results = await orchestrator.scrape_companies(company_objects)
        
        # Save results
        await orchestrator.save_results(results)
    
    # Summary
    print("=" * 50)
    print("📊 SUMMARY")
    print("=" * 50)
    print(f"Total jobs found: {len(all_jobs)}")
    
    # Group by company
    by_company = {}
    for job in all_jobs:
        by_company.setdefault(job.company, []).append(job)
    
    for company, jobs in sorted(by_company.items(), key=lambda x: len(x[1]), reverse=True):
        print(f"  {company}: {len(jobs)} jobs")
    
    # Group by experience level
    by_level = {}
    for job in all_jobs:
        by_level[job.experience_level.value] = by_level.get(job.experience_level.value, 0) + 1
    
    print("\nBy experience level:")
    for level, count in sorted(by_level.items()):
        print(f"  {level}: {count}")
    
    # Group by job type
    by_type = {}
    for job in all_jobs:
        by_type[job.job_type.value] = by_type.get(job.job_type.value, 0) + 1
    
    print("\nBy job type:")
    for jtype, count in sorted(by_type.items()):
        print(f"  {jtype}: {count}")
    
    # Remote vs on-site
    remote = sum(1 for j in all_jobs if j.location.remote)
    hybrid = sum(1 for j in all_jobs if j.location.hybrid)
    onsite = len(all_jobs) - remote - hybrid
    
    print(f"\nLocation:")
    print(f"  Remote: {remote}")
    print(f"  Hybrid: {hybrid}")
    print(f"  On-site: {onsite}")
    
    print(f"\n💾 Results saved to: {config.output_dir}")


if __name__ == "__main__":
    asyncio.run(main())