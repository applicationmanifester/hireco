"""
Schema.org JSON-LD Job Parser

Extracts structured job data from Schema.org JobPosting markup found on
company career pages. This is a consent-based, ethical approach to job
aggregation - sites explicitly publish structured data that we can consume.

Schema.org JobPosting specification:
https://schema.org/JobPosting
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def extract_schema_jobs(html: str, base_url: str) -> List[Dict[str, Any]]:
    """
    Extract JobPosting structured data from a career page HTML.

    Looks for <script type="application/ld+json"> tags containing
    JobPosting or Organization with hasOfferCatalog.

    Args:
        html: Raw HTML content of the career page
        base_url: Base URL of the page (for resolving relative URLs)

    Returns:
        List of job dictionaries with standardized fields
    """
    jobs: List[Dict[str, Any]] = []

    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception as exc:
        logger.warning(f"Failed to parse HTML: {exc}")
        return jobs

    # Find all JSON-LD script tags
    scripts = soup.find_all("script", type="application/ld+json")

    for script in scripts:
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (json.JSONDecodeError, TypeError, AttributeError):
            continue

        # Schema.org data can be a single object or an array
        items = data if isinstance(data, list) else [data]

        for item in items:
            if not isinstance(item, dict):
                continue

            job = _extract_single_job(item, base_url)
            if job:
                jobs.append(job)

    return jobs


def _extract_single_job(item: Dict[str, Any], base_url: str) -> Optional[Dict[str, Any]]:
    """Extract a single job from a Schema.org item."""

    item_type = item.get("@type", "")

    # Handle @type being a list
    if isinstance(item_type, list):
        if "JobPosting" not in item_type:
            return None
    elif item_type != "JobPosting":
        # Check if this is an organization with job postings embedded
        if item_type == "Organization":
            return _extract_organization_jobs(item, base_url)
        return None

    # Extract job fields
    title = _get_text_field(item, "title")
    if not title:
        return None

    # Company information
    hiring_org = item.get("hiringOrganization", {})
    if isinstance(hiring_org, dict):
        company = hiring_org.get("name", "")
        company_url = hiring_org.get("url", "")
        company_logo = hiring_org.get("logo", "")
    else:
        company = str(hiring_org) if hiring_org else ""
        company_url = ""
        company_logo = ""

    # Location
    job_location = item.get("jobLocation", {})
    location_parts = []
    if isinstance(job_location, dict):
        address = job_location.get("address", {})
        if isinstance(address, dict):
            for key in ["streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry"]:
                val = address.get(key, "")
                if val:
                    location_parts.append(val)
    location = ", ".join(location_parts) if location_parts else ""

    # Description
    description = _get_text_field(item, "description", max_length=5000)

    # Employment type
    employment_type = item.get("employmentType", "")
    if isinstance(employment_type, list):
        employment_type = ", ".join(employment_type)

    # Salary
    salary = ""
    salary_info = item.get("salary", {})
    if isinstance(salary_info, dict):
        salary_min = salary_info.get("minValue", "")
        salary_max = salary_info.get("maxValue", "")
        currency = salary_info.get("priceCurrency", "")
        unit = salary_info.get("unitText", "")
        if salary_min and salary_max:
            salary = f"{currency} {salary_min}-{salary_max} {unit}"
        elif salary_min:
            salary = f"{currency} {salary_min} {unit}"
    elif isinstance(salary_info, str):
        salary = salary_info

    # Posted date
    posted_date = item.get("datePosted", "")
    valid_through = item.get("validThrough", "")

    # Apply URL
    apply_url = item.get("url", base_url)

    # Build the job record
    job = {
        "title": title.strip(),
        "company": company.strip(),
        "location": location.strip(),
        "job_type": employment_type.strip() if employment_type else "",
        "work_mode": "",  # Not typically in Schema.org
        "category": "",  # Not typically in Schema.org
        "salary": salary.strip(),
        "description": description.strip(),
        "url": apply_url.strip(),
        "source": "schema_org",
        "source_url": base_url,
        "posted_date": posted_date,
        "expires_at": valid_through,
        "schema_json_ld": json.dumps(item),
        "company_logo": company_logo,
        "company_website": company_url,
        "consent_verified": False,  # Will be set by caller based on consent check
        "robots_txt_ok": False,  # Will be set by caller
        "snippet_only": True,
        "deep_link_only": True,
    }

    return job


def _get_text_field(item: Dict[str, Any], field: str, max_length: int = 5000) -> str:
    """Extract a text field from a Schema.org item, handling various formats."""
    value = item.get(field, "")

    if value is None:
        return ""

    if isinstance(value, str):
        text = value
    elif isinstance(value, dict):
        # Sometimes text is nested in an object
        text = value.get("text", "") or value.get("name", "") or str(value)
    elif isinstance(value, list):
        # Take the first non-empty string
        parts = []
        for v in value:
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, dict):
                parts.append(v.get("text", "") or v.get("name", ""))
        text = " ".join(parts)
    else:
        text = str(value)

    # Clean up whitespace
    text = re.sub(r"\s+", " ", text).strip()

    # Truncate if needed
    if len(text) > max_length:
        text = text[:max_length].rsplit(" ", 1)[0] + "..."

    return text


def _extract_organization_jobs(item: Dict[str, Any], base_url: str) -> Optional[Dict[str, Any]]:
    """
    Extract job postings from an Organization item that has hasOfferCatalog
    or similar nested structures.

    Returns None if no jobs found (organization-level extraction is complex
    and usually handled by individual JobPosting items).
    """
    # Organization-level job extraction is complex and rare.
    # Most Schema.org implementations use individual JobPosting items.
    # Return None to let individual items be processed.
    return None


def extract_all_schema_jobs(html: str, base_url: str) -> List[Dict[str, Any]]:
    """
    Public API to extract all Schema.org jobs from HTML.

    This is the main entry point for extracting structured job data
    from company career pages that publish Schema.org markup.
    """
    return extract_schema_jobs(html, base_url)


__all__ = [
    "extract_schema_jobs",
    "extract_all_schema_jobs",
    "_extract_single_job",
]
