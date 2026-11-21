"""Schema.org JobPosting JSON-LD extractor and normalizer.

Enables Hireco to index structured job postings following the same open web
standard used by Google for Jobs.
"""
import json
import logging
import re
from html import unescape
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

logger = logging.getLogger(__name__)

_STRIP_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean_text(html_or_text: str) -> str:
    if not html_or_text:
        return ""
    clean = _STRIP_TAGS.sub(" ", unescape(str(html_or_text)))
    return _WS.sub(" ", clean).strip()


def parse_jobposting_jsonld(html_content: str, source_url: str = "") -> List[Dict[str, Any]]:
    """Extract and normalize Schema.org JobPosting entries from HTML.

    Handles single objects, lists, and @graph structures.
    """
    if not html_content:
        return []

    if isinstance(html_content, (dict, list)):
        html_content = f'<script type="application/ld+json">{json.dumps(html_content)}</script>'

    # Find all <script type="application/ld+json">...</script> tags
    pattern = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE)
    matches = pattern.findall(str(html_content))

    extracted_jobs: List[Dict[str, Any]] = []

    for block in matches:
        block = block.strip()
        if not block:
            continue
        try:
            data = json.loads(block)
        except Exception:
            continue

        items = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            if "@graph" in data and isinstance(data["@graph"], list):
                items = data["@graph"]
            else:
                items = [data]

        for item in items:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("@type", "")).lower()
            if "jobposting" in item_type:
                job = _normalize_jobposting(item, source_url)
                if job:
                    extracted_jobs.append(job)

    return extracted_jobs


def _normalize_jobposting(data: Dict[str, Any], source_url: str = "") -> Optional[Dict[str, Any]]:
    """Normalize a Schema.org JobPosting object to Hireco internal job format."""
    title = str(data.get("title") or "").strip()
    if not title:
        return None

    # Organization / Company
    company = "Unknown"
    hiring_org = data.get("hiringOrganization")
    if isinstance(hiring_org, dict):
        company = hiring_org.get("name") or company
    elif isinstance(hiring_org, str):
        company = hiring_org

    # Description
    raw_desc = str(data.get("description") or "")
    description = _clean_text(raw_desc)

    # Location
    location = "Remote / Flexible"
    job_loc = data.get("jobLocation")
    if isinstance(job_loc, dict):
        addr = job_loc.get("address")
        if isinstance(addr, dict):
            parts = [
                addr.get("addressLocality"),
                addr.get("addressRegion"),
                addr.get("addressCountry"),
            ]
            loc_str = ", ".join(p for p in parts if p)
            if loc_str:
                location = loc_str
        elif isinstance(addr, str):
            location = addr
    elif isinstance(job_loc, list) and job_loc:
        first = job_loc[0]
        if isinstance(first, dict):
            addr = first.get("address")
            if isinstance(addr, dict):
                location = addr.get("addressLocality") or addr.get("addressCountry") or location

    # Work Mode
    work_mode = "onsite"
    job_location_type = str(data.get("jobLocationType") or "").lower()
    if "telecommute" in job_location_type or "remote" in title.lower() or "remote" in location.lower():
        work_mode = "remote"
    elif "hybrid" in title.lower() or "hybrid" in description.lower()[:300]:
        work_mode = "hybrid"

    # Job Type
    raw_type = str(data.get("employmentType") or "").upper()
    job_type = "full-time"
    if "PART_TIME" in raw_type or "PART TIME" in raw_type:
        job_type = "part-time"
    elif "CONTRACT" in raw_type or "TEMPORARY" in raw_type:
        job_type = "contract"
    elif "INTERN" in raw_type:
        job_type = "internship"

    # Salary
    salary_str = ""
    base_sal = data.get("baseSalary")
    if isinstance(base_sal, dict):
        currency = base_sal.get("currency") or "INR"
        val = base_sal.get("value")
        if isinstance(val, dict):
            min_v = val.get("minValue")
            max_v = val.get("maxValue") or min_v
            unit = val.get("unitText") or "YEAR"
            if min_v and max_v:
                if str(currency).upper() == "INR" and str(unit).upper() == "YEAR" and min_v >= 50000:
                    salary_str = f"₹{min_v/100000:.0f}–{max_v/100000:.0f} LPA"
                else:
                    salary_str = f"{currency} {int(min_v):,} - {int(max_v):,} / {unit.lower()}"
            elif min_v:
                if str(currency).upper() == "INR" and str(unit).upper() == "YEAR" and min_v >= 50000:
                    salary_str = f"₹{min_v/100000:.0f} LPA"
                else:
                    salary_str = f"{currency} {int(min_v):,} / {unit.lower()}"
        elif isinstance(val, (int, float)):
            salary_str = f"{currency} {val:g}"

    # Application URL
    direct_url = data.get("url") or source_url or ""
    if source_url and direct_url and not direct_url.startswith("http"):
        direct_url = urljoin(source_url, direct_url)

    date_posted = str(data.get("datePosted") or "")

    return {
        "title": title,
        "company": company,
        "location": location,
        "salary": salary_str,
        "description": description[:5000],
        "url": direct_url,
        "source": "open-indexing",
        "job_type": job_type,
        "work_mode": work_mode,
        "posted_date": date_posted,
        "verified": True,
        "schema_indexed": True,
    }
