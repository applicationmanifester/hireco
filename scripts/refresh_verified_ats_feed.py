"""Refresh additional listings from verified public Ashby and Greenhouse boards."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.scrapers.base import BaseScraper  # noqa: E402
from scripts.ingest_verified_ats_jobs import (  # noqa: E402
    fetch_ashby_company,
    fetch_greenhouse_company,
)


SLUGS_FILE = ROOT / "scripts" / "verified_slugs.json"
BASE_FEED = ROOT / "public" / "data" / "jobs.json"
MARKET_FEED = ROOT / "public" / "data" / "jobs_currency_markets.json"
OUTPUT_FEED = ROOT / "public" / "data" / "jobs_verified_ats.json"
MAX_DESCRIPTION_LENGTH = 1800


def _url_key(job: dict[str, Any]) -> str:
    return str(job.get("url") or "").strip().lower().rstrip("/")


def _load_jobs(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return data.get("jobs", []) if isinstance(data, dict) else data


def _normalize_job(job: dict[str, Any], source: str, timestamp: str) -> dict[str, Any]:
    normalized = dict(job)
    title = str(normalized.get("title") or "").strip()
    description = str(normalized.get("description") or "").strip()
    if len(description) > MAX_DESCRIPTION_LENGTH:
        description = description[:MAX_DESCRIPTION_LENGTH].rsplit(" ", 1)[0].rstrip() + "…"

    normalized.update(
        {
            "title": title,
            "company": str(normalized.get("company") or "Unknown").strip(),
            "location": str(normalized.get("location") or "Unknown").strip(),
            "description": description,
            "skills": normalized.get("skills") or "",
            "category": BaseScraper._infer_category(title),
            "job_type": BaseScraper._infer_job_type(title),
            "work_mode": str(normalized.get("work_mode") or "onsite").lower(),
            "source": source,
            "salary": normalized.get("salary") or "",
            "posted_date": normalized.get("posted_date") or "",
            "first_seen": timestamp,
            "last_seen": timestamp,
            "times_seen": 1,
            "expires_at": "",
            "is_active": 1,
        }
    )
    normalized.pop("apply_url", None)
    normalized["uid"] = str(normalized.get("uid") or normalized.get("id") or "")
    return normalized


def _fetch_boards(slugs: dict[str, list[str]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    jobs: list[dict[str, Any]] = []
    board_counts = {"ashby": 0, "greenhouse": 0}
    tasks: list[tuple[str, str, Callable[[str], list[dict[str, Any]]]]] = []
    tasks.extend(("ashby", slug, fetch_ashby_company) for slug in slugs.get("ashby", []))
    tasks.extend(("greenhouse", slug, fetch_greenhouse_company) for slug in slugs.get("greenhouse", []))

    with ThreadPoolExecutor(max_workers=min(30, max(1, len(tasks)))) as pool:
        futures = {pool.submit(fetcher, slug): (provider, slug) for provider, slug, fetcher in tasks}
        for future in as_completed(futures):
            provider, slug = futures[future]
            try:
                board_jobs = future.result()
            except Exception as exc:
                print(f"Warning: {provider}/{slug} failed: {type(exc).__name__}")
                continue
            board_counts[provider] += len(board_jobs)
            jobs.extend(board_jobs)

    return jobs, board_counts


def main() -> None:
    with SLUGS_FILE.open(encoding="utf-8") as handle:
        slugs = json.load(handle)

    known_urls = {
        _url_key(job)
        for path in (BASE_FEED, MARKET_FEED)
        for job in _load_jobs(path)
        if _url_key(job) and _url_key(job) != "#"
    }
    fetched_jobs, board_counts = _fetch_boards(slugs)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    new_jobs: list[dict[str, Any]] = []
    seen_urls = set(known_urls)
    for raw_job in fetched_jobs:
        url = _url_key(raw_job)
        title = str(raw_job.get("title") or "").strip()
        if not url or url == "#" or not title or "\ufffd" in title or url in seen_urls:
            continue
        seen_urls.add(url)
        source = "ashby_verified" if str(raw_job.get("source", "")).startswith("Ashby") else "greenhouse_verified"
        job = _normalize_job(raw_job, source, timestamp)
        job["url"] = str(raw_job.get("url") or "").strip()
        new_jobs.append(job)

    payload = {
        "jobs": new_jobs,
        "total": len(new_jobs),
        "generated_at": timestamp,
        "boards": sum(len(slugs.get(key, [])) for key in ("ashby", "greenhouse")),
        "board_posting_counts": board_counts,
    }
    OUTPUT_FEED.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FEED.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))

    companies = {str(job.get("company") or "").strip().lower() for job in new_jobs}
    print(f"Fetched {len(fetched_jobs)} postings from {payload['boards']} verified boards.")
    print(f"Added {len(new_jobs)} unique active listings across {len(companies - {''})} companies.")
    print(f"Board counts: {board_counts}")
    print(f"Wrote {OUTPUT_FEED.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
