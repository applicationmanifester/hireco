"""Company career-site scraper (hybrid).

Reads a configurable list of companies from ``company_sites.json`` and
pulls live job postings from their public career endpoints — ATS JSON APIs
where available (Greenhouse, Lever, Ashby, Workday, SmartRecruiters,
Amazon.jobs, Microsoft) with a generic HTML fallback for everything else.

Entries can be added/disabled/edited in ``company_sites.json`` without
touching code. Results are cached in-process (default 30 min) because most
home-page/API hits would otherwise re-fetch dozens of boards.
"""
from typing import List, Dict, Any, Optional
from urllib.parse import quote_plus, urljoin
from html import unescape
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import logging
import os
import re
import threading
import time

from .base import BaseScraper

logger = logging.getLogger(__name__)

CACHE_TTL = int(os.environ.get("COMPANY_CACHE_TTL", "1800"))  # seconds
_RAW_CACHE: Dict[tuple, tuple] = {}   # key -> (expires_at, jobs)
_CACHE_LOCK = threading.Lock()
_CONFIG_CACHE: Optional[List[Dict[str, Any]]] = None  # loaded once per process

MAX_PER_COMPANY = int(os.environ.get("MAX_PER_COMPANY", "1000000"))  # no effective cap
MAX_WORKERS = 12

# Default "this href is a job posting" pattern for the HTML fallback.
DEFAULT_JOB_LINK_PATTERN = (
    r"(/job/|/jobs/|/job-|jobs/results/|jobid=|job_id=|/position/|/positions/"
    r"|/opening/|/vacanc|/requisition|/req-|/jobs$|/careers/jobs)"
)


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _fmt_date(dt: Optional[datetime]) -> str:
    return dt.strftime("%d %b %Y") if dt else ""


def _parse_iso(s: str) -> str:
    if not s:
        return ""
    try:
        s = s.strip().replace("Z", "+00:00")
        return _fmt_date(datetime.fromisoformat(s))
    except (ValueError, TypeError):
        return ""


def _parse_epoch_ms(ms) -> str:
    try:
        return _fmt_date(datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc))
    except (ValueError, TypeError, OSError, OverflowError):
        return ""


def _parse_us_date(s: str) -> str:
    if not s:
        return ""
    collapsed = " ".join(s.split())
    try:
        return _fmt_date(datetime.strptime(collapsed, "%B %d %Y"))
    except ValueError:
        try:
            return _fmt_date(datetime.strptime(collapsed, "%B %d, %Y"))
        except ValueError:
            return ""


def _norm_commitment(raw: str) -> str:
    s = re.sub(r"[_\-]", " ", (raw or "").lower())
    if "intern" in s:
        return "internship"
    if "part" in s:
        return "part-time"
    if any(k in s for k in ("contract", "temp", "freelance")):
        return "contract"
    if any(k in s for k in ("full", "permanent", "regular")):
        return "full-time"
    return ""


def _norm_workplace(raw: str) -> str:
    s = (raw or "").lower()
    if "remote" in s:
        return "remote"
    if "hybrid" in s:
        return "hybrid"
    if s:
        return "onsite"
    return ""


def _dig(item: Dict[str, Any], *keys: str) -> str:
    """Return the first non-empty value at item[key] (dot paths allowed)."""
    for key in keys:
        cur: Any = item
        ok = True
        for part in key.split("."):
            if isinstance(cur, dict) and cur.get(part) not in (None, "", []):
                cur = cur[part]
            else:
                ok = False
                break
        if ok:
            return str(cur)
    return ""


class CompanySitesScraper(BaseScraper):
    source_name = "companies"
    CONFIG_PATH = os.path.join(os.path.dirname(__file__), "company_sites.json")

    def __init__(self, config_path: Optional[str] = None):
        super().__init__()
        self.config_path = config_path or self.CONFIG_PATH
        self.entries = self._load_config()

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------
    def _load_config(self) -> List[Dict[str, Any]]:
        global _CONFIG_CACHE
        if _CONFIG_CACHE is not None:
            return _CONFIG_CACHE
        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            entries = [e for e in data if isinstance(e, dict) and e.get("name") and e.get("type")]
            logger.info("Company sites: loaded %d companies from %s", len(entries), self.config_path)
            _CONFIG_CACHE = entries
            return entries
        except Exception as e:
            logger.error("Company sites: failed to load %s: %s", self.config_path, e)
            return []

    # ------------------------------------------------------------------
    # Public search
    # ------------------------------------------------------------------
    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        per_company = MAX_PER_COMPANY
        entries = [e for e in self.entries if e.get("enabled", True)]
        results: List[Optional[List[Dict[str, Any]]]] = [None] * len(entries)

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {
                pool.submit(self._fetch_company, e, query, per_company): i
                for i, e in enumerate(entries)
            }
            for fut in as_completed(futures):
                i = futures[fut]
                try:
                    results[i] = fut.result() or []
                except Exception as e:  # defensive — _fetch_company already swallows
                    logger.error("Company sites: worker failed: %s", e)
                    results[i] = []

        # Round-robin interleave so one board doesn't dominate the feed.
        buckets = [list(r) for r in results if r]
        interleaved: List[Dict[str, Any]] = []
        while any(buckets):
            for bucket in buckets:
                if bucket:
                    interleaved.append(bucket.pop(0))

        # Local keyword relevance filter (most ATS APIs have no search param).
        query = (query or "").strip().lower()
        if query:
            tokens = [t for t in re.split(r"\s+", query) if t]
            interleaved = [j for j in interleaved if self._matches_query(j, tokens)]

        logger.info("Company sites: %d companies -> %d jobs for query=%r",
                    len(entries), len(interleaved[:limit]), query)
        return interleaved[:limit]

    # ------------------------------------------------------------------
    # Fetch pipeline (cached)
    # ------------------------------------------------------------------
    def _fetch_company(self, entry: Dict[str, Any], query: str, per_company: int) -> List[Dict[str, Any]]:
        name = entry.get("name", "unknown")
        key = (name, (query or "").strip().lower(), per_company)
        now = time.time()
        with _CACHE_LOCK:
            hit = _RAW_CACHE.get(key)
            if hit and hit[0] > now:
                return hit[1][:per_company]

        try:
            stype = (entry.get("type") or "").lower()
            handler = {
                "greenhouse": self._search_greenhouse,
                "lever": self._search_lever,
                "ashby": self._search_ashby,
                "workday": self._search_workday,
                "smartrecruiters": self._search_smartrecruiters,
                "amazon": self._search_amazon,
                "microsoft": self._search_microsoft,
                "html": self._search_html,
            }.get(stype)
            if not handler:
                logger.warning("Company sites: %s has unknown type %r", name, stype)
                jobs = []
            else:
                jobs = handler(entry, query, per_company)
        except Exception as e:
            logger.warning("Company sites: %s failed: %s", name, e)
            jobs = []

        with _CACHE_LOCK:
            _RAW_CACHE[key] = (now + CACHE_TTL, jobs)
        return jobs[:per_company]

    # ------------------------------------------------------------------
    # Normalisation helper
    # ------------------------------------------------------------------
    def _job(self, entry: Dict[str, Any], *, title: str, url: str, location: str = "",
             posted_date: str = "", description: str = "", commitment: str = "",
             workplace: str = "", extra_text: str = "") -> Optional[Dict[str, Any]]:
        title = self.clean_text(title)
        if not title:
            return None
        company = entry.get("name", "")
        description = _strip_html(description)
        combined = f"{title} {company} {location} {description} {extra_text}".lower()

        job_type = _norm_commitment(commitment) or self._infer_job_type(combined)
        work_mode = _norm_workplace(workplace)
        if not work_mode:
            if re.search(r"\b(remote|work from home|wfh|telecommute)\b", combined):
                work_mode = "remote"
            elif "hybrid" in combined:
                work_mode = "hybrid"
            elif "virtual" in (location or "").lower():
                work_mode = "remote"
            else:
                work_mode = "onsite"
        category = self._infer_category(combined)
        return {
            "id": self.make_id(self.source_name, url or f"{company}:{title}", title),
            "title": title,
            "company": company,
            "location": self.clean_text(location) or "Unknown",
            "job_type": job_type,
            "work_mode": work_mode,
            "category": category,
            "salary": "",
            "description": description[:500],
            "url": url or "#",
            "source": self.source_name,
            "posted_date": posted_date or "",
        }

    @staticmethod
    def _matches_query(job: Dict[str, Any], tokens: List[str]) -> bool:
        hay = " ".join([
            job.get("title", ""), job.get("company", ""), job.get("location", ""),
            job.get("category", ""),
        ]).lower()
        return all(t in hay for t in tokens)

    # ------------------------------------------------------------------
    # Providers
    # ------------------------------------------------------------------
    def _search_greenhouse(self, entry, query, per_company):
        token = entry.get("token", "")
        url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        jobs = []
        for item in resp.json().get("jobs", []):
            loc = (item.get("location") or {}).get("name", "")
            job = self._job(
                entry,
                title=item.get("title", ""),
                url=item.get("absolute_url", ""),
                location=loc,
                posted_date=_parse_iso(item.get("first_published") or item.get("updated_at", "")),
                description=item.get("content", ""),
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_lever(self, entry, query, per_company):
        token = entry.get("token", "")
        url = f"https://api.lever.co/v0/postings/{token}?mode=json"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        jobs = []
        for item in resp.json():
            if not isinstance(item, dict):
                continue
            cats = item.get("categories") or {}
            locations = cats.get("allLocations") or [cats.get("location", "")]
            loc = ", ".join(dict.fromkeys(l for l in locations if l))
            job = self._job(
                entry,
                title=item.get("text") or item.get("title", ""),
                url=item.get("hostedUrl") or item.get("applyUrl", ""),
                location=loc,
                posted_date=_parse_epoch_ms(item.get("createdAt")),
                description=item.get("descriptionPlain") or item.get("description", ""),
                commitment=cats.get("commitment", ""),
                workplace=item.get("workplaceType", ""),
                extra_text=f"{cats.get('team', '')} {cats.get('department', '')}",
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_ashby(self, entry, query, per_company):
        token = entry.get("token", "")
        url = f"https://api.ashbyhq.com/posting-api/job-board/{token}"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        jobs = []
        for item in resp.json().get("jobs", []):
            if item.get("isListed") is False:
                continue
            workplace = item.get("workplaceType", "")
            if item.get("isRemote"):
                workplace = "remote"
            sec = item.get("secondaryLocations") or []
            loc_parts = [item.get("location", "")] + [s.get("location", "") for s in sec if isinstance(s, dict)]
            job = self._job(
                entry,
                title=item.get("title", ""),
                url=item.get("jobUrl") or item.get("applyUrl", ""),
                location=", ".join(dict.fromkeys(p for p in loc_parts if p)),
                posted_date=_parse_iso(item.get("publishedAt", "")),
                description=item.get("descriptionPlain") or item.get("descriptionHtml", ""),
                commitment=item.get("employmentType", ""),
                workplace=workplace,
                extra_text=f"{item.get('team', '')} {item.get('department', '')}",
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_workday(self, entry, query, per_company):
        tenant = entry.get("tenant", "")
        wd = entry.get("wd", "wd1")
        site = entry.get("site", "")
        base = f"https://{tenant}.{wd}.myworkdayjobs.com"
        url = f"{base}/wday/cxs/{tenant}/{site}/jobs"
        # Workday rejects absurdly large limits; cap per request.
        jobs = []
        offset = 0
        page_size = 20
        while len(jobs) < per_company:
            try:
                resp = self.session.post(url, json={
                    "appliedFacets": {},
                    "limit": page_size,
                    "offset": offset,
                    "searchText": query or "",
                }, timeout=12)
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                break
            postings = data.get("jobPostings") or []
            if not postings:
                break
            for item in postings:
                ext = item.get("externalPath", "")
                bullets = item.get("bulletFields") or []
                job = self._job(
                    entry,
                    title=item.get("title", ""),
                    url=f"{base}/{site}{ext}" if ext else "",
                    location=item.get("locationsText", ""),
                    posted_date=item.get("postedOn", ""),
                    commitment="",
                    extra_text=" ".join(str(b) for b in bullets),
                )
                if job:
                    jobs.append(job)
                if len(jobs) >= per_company:
                    break
            total = data.get("total", 0)
            offset += page_size
            if offset >= total or len(postings) < page_size:
                break
        return jobs[:per_company]

    def _search_smartrecruiters(self, entry, query, per_company):
        token = entry.get("token", "")
        url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings"
        resp = self.session.get(url, params={"limit": min(max(1, per_company), 100)}, timeout=10)
        resp.raise_for_status()
        jobs = []
        for item in resp.json().get("content", []):
            loc = (item.get("location") or {})
            full_loc = loc.get("fullLocation") or ", ".join(
                p for p in (loc.get("city"), loc.get("country")) if p
            )
            full_loc = re.sub(r"\s*,\s*,", ",", re.sub(r"\s+", " ", full_loc)).strip(", ")
            workplace = "remote" if loc.get("remote") else ("hybrid" if loc.get("hybrid") else "onsite")
            job = self._job(
                entry,
                title=item.get("name", ""),
                url=f"https://jobs.smartrecruiters.com/{token}/{item.get('id')}" if item.get("id") else "",
                location=full_loc,
                posted_date=_parse_iso(item.get("releasedDate", "")),
                commitment=((item.get("typeOfEmployment") or {}).get("label", "")),
                workplace=workplace,
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_amazon(self, entry, query, per_company):
        country = (entry.get("country") or "").strip().upper()
        params = {
            "query": query or "",
            "offset": 0,
            "result_limit": min(max(1, per_company), 100),
            "sort": "recent",
        }
        if country:
            params["country"] = country
        resp = self.session.get("https://www.amazon.jobs/en/search.json", params=params, timeout=12)
        resp.raise_for_status()
        jobs = []
        for item in resp.json().get("jobs") or []:
            loc = item.get("normalized_location") or item.get("location", "")
            loc = re.sub(r"\bIND\b", "India", str(loc))
            job_path = item.get("job_path", "")
            job = self._job(
                entry,
                title=item.get("title", ""),
                url=f"https://www.amazon.jobs{job_path}" if job_path else "",
                location=loc,
                posted_date=_parse_us_date(item.get("posted_date", "")),
                description=item.get("description_short") or item.get("description", ""),
                commitment=item.get("job_schedule_type", ""),
                workplace="remote" if "virtual" in str(loc).lower() else "",
                extra_text=f"{item.get('job_family') or ''} {item.get('job_category') or ''} {'internship' if item.get('is_intern') else ''}",
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_microsoft(self, entry, query, per_company):
        url = (
            "https://gcsservices.careers.microsoft.com/search/api/v1/search"
            f"?q={quote_plus(query or '')}&l=en_us&pg=1&pgSz={per_company}&o=Relevance&filters=%5B%5D"
        )
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        items: Any = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for k in ("value", "results", "jobs", "items", "data"):
                v = data.get(k)
                if isinstance(v, list):
                    items = v
                    break
            else:
                for v in data.values():
                    if isinstance(v, list) and v and isinstance(v[0], dict):
                        items = v
                        break
        jobs = []
        for item in items:
            if not isinstance(item, dict):
                continue
            job = self._job(
                entry,
                title=_dig(item, "title", "jobTitle", "name", "properties.title", "properties.jobTitle"),
                url=_dig(item, "positionUrl", "url", "applyUrl", "absolute_url",
                         "properties.positionUrl", "properties.url", "properties.applyUrl"),
                location=_dig(item, "location", "locations", "officeLocation",
                              "properties.location", "properties.primaryLocation",
                              "properties.locations"),
                posted_date=_parse_iso(_dig(item, "postedDate", "publishedDate",
                                            "properties.postedDate", "properties.publishedDate")),
                description=_dig(item, "description", "summary",
                                "properties.description", "properties.summary"),
                commitment=_dig(item, "employmentType", "jobType",
                               "properties.employmentType", "properties.jobType"),
                workplace=_dig(item, "workplaceType", "locationType",
                              "properties.workplaceType", "properties.locationType"),
            )
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    def _search_html(self, entry, query, per_company):
        url = entry.get("url", "")
        if not url:
            return []
        url = url.replace("{query}", quote_plus(query or ""))
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        soup = self._soup(resp.text)

        pattern = entry.get("job_link_pattern") or DEFAULT_JOB_LINK_PATTERN
        rx = re.compile(pattern, re.I)
        base_url = entry.get("base_url") or url

        # Anchor texts that are generic navigation, not actual job postings.
        NAV_TITLES = {
            "job search", "search jobs", "search for jobs", "find jobs", "jobs",
            "careers", "job openings", "view all jobs", "all jobs", "see all jobs",
            "browse jobs", "explore jobs", "apply now", "job listings",
        }

        jobs = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            absolute = urljoin(base_url, href)
            if entry.get("strip_query"):
                absolute = absolute.split("?")[0]
            absolute = absolute.split("#")[0]
            if absolute in seen:
                continue
            if not rx.search(absolute):
                continue
            title = self.clean_text(a.get_text(" "))
            if len(title) < 6:
                title = self._title_from_url_slug(absolute)
            if len(title) < 4:
                continue
            if title.strip().lower().rstrip(".") in NAV_TITLES:
                continue
            seen.add(absolute)
            job = self._job(entry, title=title, url=absolute, location="")
            if job:
                jobs.append(job)
            if len(jobs) >= per_company:
                break
        return jobs

    @staticmethod
    def _soup(text: str):
        from bs4 import BeautifulSoup
        return BeautifulSoup(text, "lxml")

    @staticmethod
    def _title_from_url_slug(url: str) -> str:
        path = re.sub(r"[?#].*$", "", url).rstrip("/")
        seg = path.rsplit("/", 1)[-1] if "/" in path else path
        seg = unescape(seg)
        seg = re.sub(r"^[0-9a-f]{6,}[-_]", "", seg, flags=re.I)  # leading id
        seg = re.sub(r"\.(html?|php|aspx?)$", "", seg, flags=re.I)
        seg = re.sub(r"[-_+]+", " ", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        return seg.title()
