"""
Unit tests for Hireco Googlebot, Open Indexing Standard, and Salary Normalization.
"""
import pytest
from app.indexing.schema_parser import parse_jobposting_jsonld
from app.indexing.referral import add_referral_attribution
from app.utils.salary import parse_salary_to_lpa, format_salary


def test_referral_attribution():
    canonical = "https://jobs.example.com/posting/456"
    attributed = add_referral_attribution(canonical)
    assert "utm_source=hireco" in attributed
    assert "utm_medium=job_search" in attributed
    assert "utm_campaign=hireco_open_indexing" in attributed


def test_schema_org_jsonld_parser():
    raw_jsonld = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": "Principal AI Architect",
        "description": "Leading multimodal LLM deployment and reasoning engines.",
        "hiringOrganization": {
            "@type": "Organization",
            "name": "Google Partner Network"
        },
        "jobLocation": {
            "@type": "Place",
            "address": {
                "@type": "PostalAddress",
                "addressLocality": "Hyderabad, India"
            }
        },
        "employmentType": "FULL_TIME",
        "jobLocationType": "TELECOMMUTE",
        "baseSalary": {
            "@type": "MonetaryAmount",
            "currency": "INR",
            "value": {
                "@type": "QuantitativeValue",
                "minValue": 5000000,
                "maxValue": 8000000,
                "unitText": "YEAR"
            }
        }
    }
    parsed_list = parse_jobposting_jsonld(raw_jsonld, "https://jobs.example.com/posting/456")
    assert len(parsed_list) == 1
    parsed = parsed_list[0]
    assert parsed["title"] == "Principal AI Architect"
    assert parsed["company"] == "Google Partner Network"
    assert parsed["location"] == "Hyderabad, India"
    assert parsed["work_mode"] == "remote"
    assert "50" in parsed["salary"] and "80" in parsed["salary"]


def test_salary_normalization_lpa():
    # Foreign currency conversion to LPA
    low, high = parse_salary_to_lpa("USD 95000 - 105000 / annual")
    assert 50.0 <= low <= 100.0
    assert 70.0 <= high <= 120.0

    # Hourly rate conversion
    low_hr, high_hr = parse_salary_to_lpa("$50/hr")
    assert low_hr > 50.0

    # Raw annual INR conversion
    low_inr, high_inr = parse_salary_to_lpa("₹12,00,000 - ₹18,00,000")
    assert low_inr == 12.0
    assert high_inr == 18.0

    # Already LPA format
    low_lpa, high_lpa = parse_salary_to_lpa("20 - 32 LPA")
    assert low_lpa == 20.0
    assert high_lpa == 32.0


def test_format_salary_display():
    assert format_salary((20.0, 32.0)) == "₹20–₹32 LPA"
    assert format_salary(25.0) == "₹25 LPA"
