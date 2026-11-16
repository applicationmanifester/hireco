"""ATS job boards (Greenhouse + Lever) — companies posting directly.

Thousands of companies host their careers pages on Greenhouse/Lever, which
expose free JSON feeds — no API key required. We keep a curated slug list
(each slug verified against the live endpoint) and fetch every board in
parallel; dead slugs are skipped silently.

    Greenhouse  https://boards-api.greenhouse.io/v1/boards/{slug}/jobs
    Lever       https://api.lever.co/v0/postings/{slug}?mode=json
"""
from typing import Any, Dict, List
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from .boards import (
    logger,
    _BoardBase,
    _matches_query,
    _parse_iso,
    _strip_html,
)

# Slugs verified live (HTTP 200) — extend as needed; 404s are skipped at runtime.
GREENHOUSE_SLUGS = [
    "affirm", "airbnb", "airtable", "algolia", "anthropic", "asana",
    "attentive", "automattic", "bitwarden", "blend", "box", "braze",
    "brex", "carta", "chainalysis", "checkr", "chime", "cloudflare",
    "cockroachlabs", "coinbase", "coursera", "crowdstrike", "databricks", "datadog",
    "dbt", "discord", "doordash", "doximity", "dremio", "duolingo",
    "elastic", "epicgames", "figma", "fivetran", "flexport", "gemini",
    "gitlab", "glossier", "gusto", "hootsuite", "instacart", "intercom",
    "klaviyo", "lattice", "launchdarkly", "lyft", "mattermost", "mixpanel",
    "modernhealth", "mongodb", "neo4j", "netlify", "nextdoor", "notion",
    "okta", "pagerduty", "palantir", "pinterest", "plaid", "postman",
    "purestorage", "qualtrics", "ramp", "reddit", "retool", "ripple",
    "robinhood", "roblox", "rubrik", "samsara", "scaleai", "seatgeek",
    "snyk", "splunk", "squarespace", "starburst", "stitchfix", "stripe",
    "sumologic", "tanium", "tripadvisor", "twilio", "typeform", "upwork",
    "vercel", "verkada", "warp", "webflow", "workato", "ziprecruiter",
    "zoominfo",
]
LEVER_SLUGS = [
    "affirm", "atlassian", "binance", "kinsta", "kraken", "loom",
    "outreach", "replit", "spotify",
]
ASHBY_SLUGS = [
    "baseten", "braintrust", "browserbase", "cartesia", "character", "cohere",
    "cursor", "deepgram", "elevenlabs", "firecrawl", "hyperbolic", "inngest",
    "langchain", "linear", "livekit", "midjourney", "mintlify", "modal",
    "neon", "openai", "perplexity", "pinecone", "poolside", "posthog",
    "railway", "replit", "resend", "runway", "sentry", "supabase",
    "synthesia", "unstructured", "vanta",
]

_BOARD_TIMEOUT = 10
_MAX_PER_COMPANY = 200


class ATSScraper(_BoardBase):
    source_name = "ats"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(15000, max(limit, 1000))

        def fetch():
            tasks = ([("greenhouse", s) for s in GREENHOUSE_SLUGS]
                     + [("lever", s) for s in LEVER_SLUGS]
                     + [("ashby", s) for s in ASHBY_SLUGS])
            jobs: List[Dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=25) as pool:
                futures = {
                    pool.submit(self._fetch_board, provider, slug, tokens):
                        (provider, slug)
                    for provider, slug in tasks
                }
                for fut in as_completed(futures):
                    provider, slug = futures[fut]
                    try:
                        board_jobs = fut.result()
                    except Exception as e:
                        logger.debug("ATS board %s/%s failed: %s", provider, slug, e)
                        continue
                    jobs.extend(board_jobs)
                    if len(jobs) >= cap:
                        break
            return jobs[:cap]

        return self._search_cached(query, limit, fetch)

    # -- providers ----------------------------------------------------------

    def _fetch_board(self, provider: str, slug: str,
                     tokens: List[str]) -> List[Dict[str, Any]]:
        if provider == "greenhouse":
            return self._greenhouse(slug, tokens)
        elif provider == "ashby":
            return self._ashby(slug, tokens)
        return self._lever(slug, tokens)

    def _greenhouse(self, slug: str, tokens: List[str]) -> List[Dict[str, Any]]:
        resp = self.session.get(
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
            timeout=_BOARD_TIMEOUT)
        resp.raise_for_status()
        out = []
        for item in resp.json().get("jobs", []):
            title = item.get("title", "")
            if not title:
                continue
            loc_obj = item.get("location") or {}
            location = loc_obj.get("name", "") if isinstance(loc_obj, dict) else str(loc_obj)
            departments = " ".join(
                d.get("name", "") for d in item.get("departments") or []
                if isinstance(d, dict))
            bits = [title, slug, location, departments]
            if tokens and not _matches_query(bits, tokens):
                continue
            out.append(self._job(
                title=title,
                company=slug.replace("-", " ").title(),
                location=location or "Remote",
                url=item.get("absolute_url", ""),
                posted_date=_parse_iso(item.get("updated_at", "")),
                description=_strip_html(item.get("content", "")),
                job_type="",
                work_mode="remote" if "remote" in (location or "").lower() else "",
                extra_text=f"{departments} {slug}",
            ))
            if len(out) >= _MAX_PER_COMPANY:
                break
        return out

    def _lever(self, slug: str, tokens: List[str]) -> List[Dict[str, Any]]:
        resp = self.session.get(
            f"https://api.lever.co/v0/postings/{slug}",
            params={"mode": "json"}, timeout=_BOARD_TIMEOUT)
        resp.raise_for_status()
        out = []
        for item in resp.json():
            title = item.get("text", "")
            if not title:
                continue
            cats = item.get("categories") or {}
            location = cats.get("location", "") or ""
            commitment = cats.get("commitment", "") or ""
            team = cats.get("team", "") or ""
            bits = [title, slug, location, team]
            if tokens and not _matches_query(bits, tokens):
                continue
            created_ms = item.get("createdAt")
            posted = ""
            if created_ms:
                try:
                    posted = datetime.fromtimestamp(
                        float(created_ms) / 1000, tz=timezone.utc
                    ).strftime("%d %b %Y")
                except (ValueError, TypeError, OverflowError, OSError):
                    posted = ""
            out.append(self._job(
                title=title,
                company=slug.replace("-", " ").title(),
                location=location or "Remote",
                url=item.get("hostedUrl") or item.get("applyUrl") or "",
                posted_date=posted,
                description=_strip_html(
                    item.get("descriptionPlain") or item.get("description") or ""),
                job_type=commitment,
                work_mode="remote" if "remote" in (location or "").lower() else "",
                extra_text=f"{team} {commitment} {slug}",
            ))
            if len(out) >= _MAX_PER_COMPANY:
                break
        return out

    def _ashby(self, slug: str, tokens: List[str]) -> List[Dict[str, Any]]:
        resp = self.session.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
            timeout=_BOARD_TIMEOUT)
        resp.raise_for_status()
        out = []
        for item in resp.json().get("jobs", []):
            title = item.get("title", "")
            if not title:
                continue
            location = item.get("location", "") or ""
            sec_locations = item.get("secondaryLocations") or []
            if isinstance(sec_locations, list) and sec_locations:
                location = location + (", " + ", ".join(sec_locations) if location else ", ".join(sec_locations))
            department = item.get("department", "") or ""
            team = item.get("team", "") or ""
            is_remote = bool(item.get("isRemote"))
            workplace_type = (item.get("workplaceType") or "").lower()
            work_mode = "remote" if (is_remote or "remote" in workplace_type) else ("hybrid" if "hybrid" in workplace_type else "onsite")
            bits = [title, slug, location, department, team]
            if tokens and not _matches_query(bits, tokens):
                continue
            job_type_raw = item.get("employmentType", "") or ""
            job_type = "full-time" if "full" in job_type_raw.lower() else ("internship" if "intern" in job_type_raw.lower() else ("part-time" if "part" in job_type_raw.lower() else ""))
            out.append(self._job(
                title=title,
                company=slug.replace("-", " ").title(),
                location=location or ("Remote" if is_remote else "Worldwide"),
                url=item.get("jobUrl") or item.get("applyUrl") or "",
                posted_date=_parse_iso(item.get("publishedAt", "")),
                description=_strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or ""),
                job_type=job_type,
                work_mode=work_mode,
                extra_text=f"{department} {team} {slug}",
            ))
            if len(out) >= _MAX_PER_COMPANY:
                break
        return out
