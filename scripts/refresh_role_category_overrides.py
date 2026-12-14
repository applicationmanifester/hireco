"""Generate static-feed category overrides for specialist role families.

The source feed files are retained as-is. This small overlay lets the static
site expose specialist categories without rewriting the large job catalog.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    ROOT / "public" / "data" / "jobs.json",
    ROOT / "public" / "data" / "jobs_currency_markets.json",
    ROOT / "public" / "data" / "jobs_verified_ats.json",
)
OUTPUT_FILE = ROOT / "public" / "data" / "jobs_category_overrides.json"

CATEGORY_PATTERNS = (
    (
        "web3-crypto",
        re.compile(
            r"\b(?:blockchain|web3|crypto(?:currency)?|bitcoin|ethereum|solidity|"
            r"defi|smart contract|digital assets?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "devrel-sales",
        re.compile(
            r"\b(?:developer advocate|developer relations|devrel|developer evangelist|"
            r"developer community (?:manager|lead)|developer experience advocate)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "customer-success",
        re.compile(r"\b(?:customer success|client success)\b", re.IGNORECASE),
    ),
    (
        "research-science",
        re.compile(
            r"\b(?:researcher|research scientist|research associate|research engineer|"
            r"research analyst|research fellow)\b",
            re.IGNORECASE,
        ),
    ),
)


def _canonical_url(value: Any) -> str:
    return str(value or "").strip().lower().rstrip("/")


def _load_jobs() -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for path in SOURCE_FILES:
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
        jobs.extend(data.get("jobs", []))
    return jobs


def build_overrides(jobs: list[dict[str, Any]]) -> list[dict[str, str]]:
    overrides: dict[str, str] = {}
    for job in jobs:
        url = _canonical_url(job.get("url"))
        title = str(job.get("title") or "")
        if not url or url == "#":
            continue
        for category, pattern in CATEGORY_PATTERNS:
            if pattern.search(title):
                overrides.setdefault(url, category)
                break
    return [
        {"url": url, "category": category}
        for url, category in sorted(overrides.items())
    ]


def main() -> None:
    overrides = build_overrides(_load_jobs())
    payload = {
        "overrides": overrides,
        "total": len(overrides),
        "category_counts": {
            category: sum(item["category"] == category for item in overrides)
            for category, _ in CATEGORY_PATTERNS
        },
    }
    OUTPUT_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(overrides)} specialist category overrides to {OUTPUT_FILE}")
    for category, count in payload["category_counts"].items():
        print(f"  {category}: {count}")


if __name__ == "__main__":
    main()
