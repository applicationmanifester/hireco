"""Refresh the static expansion feed from verified international ATS boards."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.scrapers.currency_markets import CurrencyMarketScraper  # noqa: E402


BASE_FEED = ROOT / "public" / "data" / "jobs.json"
OUTPUT_FEED = ROOT / "public" / "data" / "jobs_currency_markets.json"

# Official, public ATS endpoints with verified active listings in Swiss,
# European, UK, and global remote markets. The boards are also registered in
# app.scrapers.currency_markets so scheduled backend ingests can refresh them.
MARKET_BOARDS = CurrencyMarketScraper.BOARDS


def _url_key(job: dict) -> str:
    return str(job.get("url") or "").strip().lower().rstrip("/")


def main() -> None:
    with BASE_FEED.open(encoding="utf-8") as handle:
        base_data = json.load(handle)
    existing_jobs = base_data.get("jobs", []) if isinstance(base_data, dict) else base_data
    existing_urls = {_url_key(job) for job in existing_jobs if _url_key(job) and _url_key(job) != "#"}

    scraper = CurrencyMarketScraper()
    fetched_jobs: list[dict] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=len(MARKET_BOARDS)) as pool:
        futures = {
            pool.submit(scraper._fetch_board, provider, slug, []): (provider, slug)
            for provider, slug in MARKET_BOARDS
        }
        for future in as_completed(futures):
            provider, slug = futures[future]
            try:
                jobs = future.result()
                if not jobs:
                    errors.append(f"{provider}/{slug} returned no jobs")
                fetched_jobs.extend(jobs)
            except Exception as exc:
                errors.append(f"{provider}/{slug}: {type(exc).__name__}")

    if errors:
        raise RuntimeError("Market feed refresh stopped; " + "; ".join(errors))

    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    delta_jobs: list[dict] = []
    seen_urls = set(existing_urls)
    for job in fetched_jobs:
        url = _url_key(job)
        if not job.get("title") or not url or url == "#" or url in seen_urls:
            continue
        seen_urls.add(url)
        job["uid"] = job.get("uid") or job.get("id")
        job["skills"] = job.get("skills") or ""
        job["expires_at"] = job.get("expires_at") or ""
        job["is_active"] = 1
        job["first_seen"] = timestamp
        job["last_seen"] = timestamp
        job["times_seen"] = 1
        delta_jobs.append(job)

    OUTPUT_FEED.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "jobs": delta_jobs,
        "total": len(delta_jobs),
        "generated_at": timestamp,
        "boards": len(MARKET_BOARDS),
    }
    with OUTPUT_FEED.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))

    companies = {str(job.get("company") or "").strip().lower() for job in delta_jobs}
    print(f"Fetched {len(fetched_jobs)} current postings from {len(MARKET_BOARDS)} verified boards.")
    print(f"Added {len(delta_jobs)} new listings across {len(companies - {''})} companies.")
    print(f"Wrote {OUTPUT_FEED.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
