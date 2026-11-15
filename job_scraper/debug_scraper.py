"""
Debug script to diagnose low job counts.
Run: python debug_scraper.py
"""
import asyncio
import json
from job_scraper import JobScraperOrchestrator, ScraperConfig
from job_scraper.config import detect_ats_platform, KNOWN_CAREER_URLS
from job_scraper.scrapers import get_scraper_for_company
from job_scraper.models import Company, JobSource


async def diagnose_companies(companies_data: list):
    """Diagnose why companies aren't yielding jobs."""
    
    config = ScraperConfig(
        max_concurrent=5,
        requests_per_second=2.0,
        request_timeout=30,
        use_browser=False,
    )
    
    async with JobScraperOrchestrator(config) as orchestrator:
        companies = orchestrator.load_companies(companies_data)
        
        print(f"🔍 Diagnosing {len(companies)} companies...\n")
        
        for company in companies[:20]:  # Check first 20
            print(f"{'='*60}")
            print(f"📋 {company.name} ({company.domain})")
            print(f"   Career URL: {company.career_url or 'NOT SET'}")
            print(f"   ATS Platform: {company.ats_platform.value}")
            print(f"   ATS Config: {company.ats_config}")
            
            # Test career URL accessibility
            if company.career_url:
                html = await orchestrator._fetch_sample(company.career_url)
                if html:
                    detected = detect_ats_platform(company.career_url, html)
                    print(f"   Detected ATS: {detected.value}")
                    if detected != company.ats_platform:
                        print(f"   ⚠️  MISMATCH! Configured: {company.ats_platform.value}, Detected: {detected.value}")
                    
                    # Check for job listings in HTML
                    job_indicators = [
                        'job', 'career', 'position', 'opening', 'vacancy',
                        'greenhouse', 'lever', 'workday', 'icims'
                    ]
                    found = [kw for kw in job_indicators if kw in html.lower()]
                    print(f"   Job keywords found: {found[:10]}")
                    
                    # Check for Cloudflare/anti-bot
                    if any(x in html.lower() for x in ['cloudflare', 'cf-ray', 'challenge', 'captcha', 'access denied']):
                        print(f"   🚫 ANTI-BOT DETECTED!")
                else:
                    print(f"   ❌ Career URL unreachable")
            else:
                # Check known URLs
                known = KNOWN_CAREER_URLS.get(company.domain)
                if known:
                    print(f"   Known URL available: {known}")
                else:
                    print(f"   ❓ No career URL configured")
            
            # Test scraper validation
            scraper = get_scraper_for_company(company, config)
            await scraper.setup(orchestrator.session)
            valid = await scraper.validate_company(company)
            print(f"   Scraper: {scraper.name} | Valid: {valid}")
            await scraper.teardown()
            
            print()


async def test_single_company(company_data: dict):
    """Deep test a single company."""
    config = ScraperConfig(max_concurrent=1, requests_per_second=1.0, use_browser=True)
    
    async with JobScraperOrchestrator(config) as orchestrator:
        company = orchestrator.load_companies([company_data])[0]
        scraper = get_scraper_for_company(company, config)
        await scraper.setup(orchestrator.session)
        
        print(f"\n🧪 Deep testing {company.name} with {scraper.name}")
        
        context = orchestrator._create_context(company)  # We'll need to expose this
        jobs = []
        async for job in scraper.discover_jobs(context):
            jobs.append(job)
            print(f"   Found: {job.title} | {job.location.raw}")
        
        print(f"\n   Total jobs found: {len(jobs)}")
        await scraper.teardown()


if __name__ == "__main__":
    # Load your companies file
    with open("companies.json") as f:
        companies = json.load(f)
    
    asyncio.run(diagnose_companies(companies))