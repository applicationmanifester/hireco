"""Regression coverage for specialist categories used by the job feed."""

from app.categorizer import categorize_jobs
from app.scrapers.aggregator import CATEGORIES, broad_category, granular_categories_for
from app.scrapers.base import BaseScraper


def test_specialist_categories_are_registered_in_taxonomy():
    for category in ("web3-crypto", "devrel-sales"):
        assert category in CATEGORIES
        assert granular_categories_for(category) == [category]
        assert broad_category(category) == category


def test_scraper_inference_recognizes_specialist_roles():
    assert BaseScraper._infer_category("Senior Solidity Engineer") == "web3-crypto"
    assert BaseScraper._infer_category("Developer Relations Manager") == "devrel-sales"


def test_job_categorizer_assigns_specialist_titles():
    jobs = categorize_jobs(
        [
            {"title": "Quantitative DeFi Specialist"},
            {"title": "Senior Developer Advocate"},
        ]
    )

    assert [job["category"] for job in jobs] == ["web3-crypto", "devrel-sales"]
    assert [job["broad_category"] for job in jobs] == ["web3-crypto", "devrel-sales"]
