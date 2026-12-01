"""Public job-board scrapers.

Adds broad, query-driven coverage to Hireco beyond Indeed/LinkedIn/company
sites. Every source here is a free, public endpoint (no API key required):

    RemoteOK            https://remoteok.com/api           (JSON, remote jobs)
    Remotive            https://remotive.com/api/...       (JSON, remote jobs)
    Arbeitnow           https://www.arbeitnow.com/api/...  (JSON, EU + remote)
    Jobicy              https://jobicy.com/api/v2/...      (JSON, remote jobs)
    We Work Remotely    https://weworkremotely.com/remote-jobs.rss (RSS)
    HN Who is Hiring    https://hn.algolia.com/api/v1/...  (JSON, YC startups)

Results are cached in-process (default 30 min, COMPANY_CACHE_TTL-style via
BOARD_CACHE_TTL env var) so the home page doesn't refetch feeds on every hit.
"""
from typing import List, Dict, Any
from html import unescape
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import os
import re
import threading
import time

from .base import BaseScraper

logger = logging.getLogger(__name__)

BOARD_CACHE_TTL = int(os.environ.get("BOARD_CACHE_TTL", "1800"))  # seconds
_BOARD_CACHE: Dict[tuple, tuple] = {}   # key -> (expires_at, jobs)
_CACHE_LOCK = threading.Lock()

PER_SOURCE = int(os.environ.get("PER_SOURCE", "1000000"))  # jobs fetched per board per search (no effective cap)
_STRIP_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _strip_html(text: str) -> str:
    if not text:
        return ""
    return _WS.sub(" ", unescape(_STRIP_TAGS.sub(" ", text))).strip()


def _fmt_date(dt) -> str:
    return dt.strftime("%d %b %Y") if dt else ""


def _parse_iso(s: str) -> str:
    if not s:
        return ""
    try:
        s = str(s).strip().replace("Z", "+00:00")
        return _fmt_date(datetime.fromisoformat(s))
    except (ValueError, TypeError, OverflowError):
        return str(s)[:16]  # keep a readable fragment rather than nothing


def _parse_epoch(v) -> str:
    try:
        return _fmt_date(datetime.fromtimestamp(float(v), tz=timezone.utc))
    except (ValueError, TypeError, OSError, OverflowError):
        return ""


def _parse_rfc822(s: str) -> str:
    try:
        return _fmt_date(parsedate_to_datetime(str(s).strip()))
    except (ValueError, TypeError, OverflowError):
        return ""


def _norm_board_type(raw) -> str:
    """Normalise job-type strings from boards (handles German contract terms)."""
    s = _WS.sub(" ", re.sub(r"[_\-/]", " ", str(raw or "").lower()))
    if "unbefrist" in s or "permanent" in s or "full" in s:
        return "full-time"
    if "part" in s:
        return "part-time"
    if "intern" in s:
        return "internship"
    if any(k in s for k in ("contract", "befrist", "temp", "freelance", "temporary", "contractor")):
        return "contract"
    return ""


def _matches_query(hay_parts, tokens: List[str]) -> bool:
    hay = " ".join(str(p) for p in hay_parts).lower()
    return all(t in hay for t in tokens)


class _BoardBase(BaseScraper):
    """Shared caching + response handling for board scrapers."""

    def _search_cached(self, query: str, limit: int, fetch_fn) -> List[Dict[str, Any]]:
        key = (self.source_name, (query or "").strip().lower())
        now = time.time()
        with _CACHE_LOCK:
            hit = _BOARD_CACHE.get(key)
            if hit and hit[0] > now:
                return hit[1][:limit]
        try:
            jobs = fetch_fn() or []
        except Exception as e:
            logger.error("%s failed: %s", self.source_name, e)
            jobs = []
        # A failed/empty fetch is cached only briefly so a transient network
        # hiccup doesn't starve the feed for the full TTL.
        ttl = BOARD_CACHE_TTL if jobs else 60
        with _CACHE_LOCK:
            _BOARD_CACHE[key] = (now + ttl, jobs)
        return jobs[:limit]

    def _query_tokens(self, query: str) -> List[str]:
        return [t for t in re.split(r"\s+", (query or "").strip().lower()) if t]

    def _job(self, *, title, company, location, url, posted_date, description,
             job_type, work_mode, extra_text="", salary="") -> Dict[str, Any]:
        combined = f"{title} {company} {location} {description} {extra_text}".lower()
        return {
            "id": self.make_id(self.source_name, url or f"{company}:{title}", title),
            "title": self.clean_text(title),
            "company": self.clean_text(company),
            "location": self.clean_text(location) or "Remote",
            "job_type": job_type or self._infer_job_type(combined),
            "work_mode": work_mode or self._infer_work_mode(combined),
            "category": self._infer_category(combined),
            "salary": salary or "",
            "description": _strip_html(description)[:500],
            "url": url or "#",
            "source": self.source_name,
            "posted_date": posted_date or "",
        }


class RemoteOKScraper(_BoardBase):
    source_name = "remoteok"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            resp = self.session.get("https://remoteok.com/api", timeout=15)
            resp.raise_for_status()
            jobs = []
            for item in resp.json():
                if not isinstance(item, dict) or not item.get("position"):
                    continue  # element 0 is the legal notice
                tags = item.get("tags") or []
                text_bits = [item.get("position"), item.get("company"), item.get("location"),
                             " ".join(map(str, tags))]
                if tokens and not _matches_query(text_bits, tokens):
                    continue
                url = item.get("url") or item.get("apply_url") or ""
                jobs.append(self._job(
                    title=item.get("position", ""),
                    company=item.get("company", ""),
                    location=item.get("location") or "Remote",
                    url=url,
                    posted_date=_parse_iso(item.get("date", "")),
                    description=item.get("description", ""),
                    job_type="",
                    work_mode="remote",
                    extra_text=" ".join(map(str, tags)),
                ))
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class RemotiveScraper(_BoardBase):
    source_name = "remotive"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            params = {}
            if cap and cap < 100:
                params["limit"] = max(cap, 50)
            if tokens:
                params["search"] = query.strip()
            resp = self.session.get("https://remotive.com/api/remote-jobs", params=params, timeout=15)
            resp.raise_for_status()
            jobs = []
            for item in resp.json().get("jobs", []):
                salary = item.get("salary") or ""
                bits = [item.get("title"), item.get("company_name"),
                        item.get("candidate_required_location"),
                        " ".join(map(str, item.get("tags") or [])), item.get("category")]
                if tokens and not _matches_query(bits, tokens):
                    continue
                jobs.append(self._job(
                    title=item.get("title", ""),
                    company=item.get("company_name", ""),
                    location=item.get("candidate_required_location") or "Remote",
                    url=item.get("url", ""),
                    posted_date=_parse_iso(item.get("publication_date", "")),
                    description=item.get("description", ""),
                    job_type=_norm_board_type(item.get("job_type")),
                    work_mode="remote",
                    extra_text=f"{item.get('category', '')} {' '.join(map(str, item.get('tags') or []))}",
                    salary=salary,
                ))
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class ArbeitnowScraper(_BoardBase):
    source_name = "arbeitnow"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            jobs = []
            seen_pages = set()
            for page_num in range(1, 51):  # API returns ~100 jobs per page, up to 5000 jobs
                resp = self.session.get(
                    f"https://www.arbeitnow.com/api/job-board-api?page={page_num}",
                    timeout=20)
                resp.raise_for_status()
                data = resp.json().get("data", [])
                if not data or page_num in seen_pages:
                    break
                seen_pages.add(page_num)
                for item in data:
                    tags = item.get("tags") or []
                    job_types = item.get("job_types") or []
                    bits = [item.get("title"), item.get("company_name"), item.get("location"),
                            " ".join(map(str, tags)), " ".join(map(str, job_types))]
                    if tokens and not _matches_query(bits, tokens):
                        continue
                    remote = bool(item.get("remote"))
                    jobs.append(self._job(
                        title=item.get("title", ""),
                        company=item.get("company_name", ""),
                        location=item.get("location") or ("Remote" if remote else "Unknown"),
                        url=item.get("url", ""),
                        posted_date=_parse_epoch(item.get("created_at")),
                        description=item.get("description", ""),
                        job_type=_norm_board_type(" ".join(map(str, job_types))),
                        work_mode="remote" if remote else "onsite",
                        extra_text=" ".join(map(str, tags)),
                    ))
                    if len(jobs) >= cap:
                        break
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class JobicyScraper(_BoardBase):
    source_name = "jobicy"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            resp = self.session.get("https://jobicy.com/api/v2/remote-jobs",
                                    params={"count": min(100, max(cap, 50))}, timeout=15)
            resp.raise_for_status()
            jobs = []
            for item in resp.json().get("jobs", []):
                industries = item.get("jobIndustry") or []
                bits = [item.get("jobTitle"), item.get("companyName"), item.get("jobGeo"),
                        " ".join(map(str, industries))]
                if tokens and not _matches_query(bits, tokens):
                    continue
                jt = item.get("jobType") or []
                bits_type = " ".join(map(str, jt)) if isinstance(jt, list) else str(jt)
                jobs.append(self._job(
                    title=item.get("jobTitle", ""),
                    company=item.get("companyName", ""),
                    location=item.get("jobGeo") or "Remote",
                    url=item.get("url", ""),
                    posted_date=_parse_iso(item.get("pubDate", "")),
                    description=item.get("jobDescription") or item.get("jobExcerpt", ""),
                    job_type=_norm_board_type(bits_type),
                    work_mode="remote",
                    extra_text=" ".join(map(str, industries)),
                ))
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class WeWorkRemotelyScraper(_BoardBase):
    source_name = "weworkremotely"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            from bs4 import BeautifulSoup
            jobs = []
            seen_links = set()
            feeds = ["https://weworkremotely.com/remote-jobs.rss"] + [
                f"https://weworkremotely.com/categories/{slug}.rss" for slug in (
                    "remote-programming-jobs", "remote-devops-sysadmin-jobs",
                    "remote-design-jobs", "remote-customer-support-jobs",
                    "remote-sales-marketing-jobs", "remote-business-mgmt-jobs",
                    "remote-finance-legal-jobs", "remote-all-other-jobs",
                )]
            for feed_url in feeds:
                try:
                    resp = self.session.get(feed_url, timeout=25)
                    resp.raise_for_status()
                except Exception as e:
                    logger.warning("WWR feed %s failed: %s", feed_url, e)
                    continue
                soup = BeautifulSoup(resp.content, "xml")
                for item in soup.find_all("item"):
                    raw_title = (item.find("title").get_text() if item.find("title") else "").strip()
                    if ": " in raw_title:
                        company, title = raw_title.split(": ", 1)
                    else:
                        company, title = "", raw_title
                    link = item.find("link")
                    link_url = link.get_text().strip() if link else ""
                    if link_url and link_url in seen_links:
                        continue
                    if link_url:
                        seen_links.add(link_url)
                    tags = [t.get_text() for t in item.find_all("category")]
                    skills = item.find("skills").get_text(" ") if item.find("skills") else ""
                    region = (item.find("country").get_text() if item.find("country") else "").strip()
                    if not region:
                        region = (item.find("region").get_text() if item.find("region") else "").strip()
                    bits = [title, company, region, " ".join(tags), skills]
                    if tokens and not _matches_query(bits, tokens):
                        continue
                    jobs.append(self._job(
                        title=title,
                        company=company or "Unknown",
                        location=region or "Remote",
                        url=link_url,
                        posted_date=_parse_rfc822(item.find("pubDate").get_text() if item.find("pubDate") else ""),
                        description=item.find("description").get_text() if item.find("description") else "",
                        job_type=_norm_board_type(item.find("type").get_text() if item.find("type") else ""),
                        work_mode="remote",
                        extra_text=f"{' '.join(tags)} {skills}",
                    ))
                    if len(jobs) >= cap:
                        break
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class HNWhoIsHiringScraper(_BoardBase):
    source_name = "hackernews"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            jobs = []
            seen = set()
            for algolia_page in range(5):  # Algolia paginates from 0; 5 pages x 100
                params = {"tags": "job", "hitsPerPage": 100,
                          "page": algolia_page}
                if tokens:
                    params["query"] = query.strip()
                resp = self.session.get("https://hn.algolia.com/api/v1/search_by_date",
                                        params=params, timeout=15)
                resp.raise_for_status()
                hits = resp.json().get("hits", [])
                if not hits:
                    break
                for item in hits:
                    title = (item.get("title") or "").strip()
                    if not title:
                        continue
                    object_id = item.get("objectID", "")
                    if object_id and object_id in seen:
                        continue
                    if object_id:
                        seen.add(object_id)
                    # "Company (YC W24) is hiring …" -> company = "Company (YC W24)"
                    company = re.split(r"\s+is\s+(hiring|looking)", title, maxsplit=1, flags=re.I)[0]
                    company = company.split(" - ")[0].strip().strip(",")[:60] or "Startup (HN)"
                    body = _strip_html(item.get("job_text") or "")
                    bits = [title, company, body[:300]]
                    if tokens and not _matches_query(bits, tokens):
                        continue
                    jobs.append(self._job(
                        title=title,
                        company=company,
                        location="Unknown",
                        url=f"https://news.ycombinator.com/item?id={object_id}" if object_id else "",
                        posted_date=_parse_iso(item.get("created_at", "")),
                        description=body,
                        job_type="",  # inferred from text
                        work_mode="",
                    ))
                    if len(jobs) >= cap:
                        break
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class HimalayasScraper(_BoardBase):
    source_name = "himalayas"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            jobs = []
            cursor = None
            pages_fetched = 0
            max_pages = 30
            while pages_fetched < max_pages and len(jobs) < cap:
                params = {"limit": 100}
                if cursor:
                    params["cursor"] = cursor
                resp = self.session.get("https://himalayas.app/jobs/api", params=params, timeout=20)
                resp.raise_for_status()
                data = resp.json()
                page_jobs = data.get("jobs", [])
                if not page_jobs:
                    break
                for item in page_jobs:
                    title = item.get("title", "")
                    company = item.get("companyName", "")
                    location_text = ", ".join(item.get("locationRestrictions") or []) or "Remote"
                    salary = ""
                    if item.get("minSalary") and item.get("maxSalary"):
                        salary = f"{item.get('currency', 'USD')} {item.get('minSalary')} - {item.get('maxSalary')}"
                        if item.get("salaryPeriod"):
                            salary += f" / {item.get('salaryPeriod')}"
                    remote = "remote" if item.get("remote") else "onsite"
                    url = item.get("applicationLink", "") or ""
                    if not url and item.get("companySlug") and item.get("slug"):
                        url = f"https://himalayas.app/companies/{item['companySlug']}/jobs/{item['slug']}"
                    jobs.append(self._job(
                        title=title,
                        company=company,
                        location=location_text,
                        url=url,
                        posted_date=_parse_iso(item.get("published_at", "")),
                        description=item.get("role_description", "") or item.get("main_requirements", ""),
                        job_type=_norm_board_type(item.get("employmentType", "")),
                        work_mode=remote,
                        extra_text=" ".join(item.get("categories") or []),
                        salary=salary,
                    ))
                    if len(jobs) >= cap:
                        break
                cursor = data.get("nextCursor")
                pages_fetched += 1
                if not cursor:
                    break
            return jobs[:cap]

        return self._search_cached(query, limit, fetch)


class PythonOrgScraper(_BoardBase):
    source_name = "pythonorg"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            from bs4 import BeautifulSoup
            jobs = []
            seen_urls = set()
            for page_num in ("", "2", "3", "4", "5"):  # listing paginates at /jobs/?page=N
                try:
                    resp = self.session.get(
                        "https://www.python.org/jobs/" + (f"?page={page_num}" if page_num else ""),
                        timeout=20)
                    resp.raise_for_status()
                except Exception as e:
                    if jobs:  # page 1 succeeded — keep what we have
                        logger.warning("pythonorg page %s failed: %s", page_num or 1, e)
                        break
                    raise
                soup = BeautifulSoup(resp.text, "lxml")
                soup = BeautifulSoup(resp.text, "lxml")
                for li in soup.select("ol.list-recent-jobs li, ol li"):
                    a = li.find("a")
                    if not a:
                        continue
                    title = a.get_text(strip=True)
                    if not title or len(title) < 4:
                        continue
                    href = a.get("href", "")
                    url = href if href.startswith("http") else f"https://www.python.org{href}"
                    if url in seen_urls:
                        continue
                    seen_urls.add(url)
                    # Parse company and location from text
                    text = li.get_text(" ", strip=True)
                    company = ""
                    loc = ""
                    # Format: "TitleCompanyLocationTags..."
                    # Try to extract from spans
                    spans = li.find_all("span")
                    if len(spans) >= 2:
                        company = spans[0].get_text(strip=True) if spans[0] else ""
                        loc = spans[1].get_text(strip=True) if len(spans) > 1 else ""
                    bits = [title, company, loc]
                    if tokens and not _matches_query(bits, tokens):
                        continue
                    jobs.append(self._job(
                        title=title,
                        company=company or "Unknown",
                        location=loc or "Remote",
                        url=url,
                        posted_date="",
                        description=text[:300],
                        job_type="full-time",
                        work_mode="remote",
                        extra_text="python",
                    ))
                    if len(jobs) >= cap:
                        break
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class LandingJobsScraper(_BoardBase):
    source_name = "landingjobs"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            resp = self.session.get("https://landing.jobs/api/v1/jobs", params={"per_page": 30}, timeout=20)
            resp.raise_for_status()
            jobs = []
            for item in resp.json():
                title = item.get("title", "")
                # Company from URL slug: /at/{company_slug}/...
                url = item.get("url", "")
                company = "Unknown"
                if "/at/" in url:
                    parts = url.split("/at/")[1].split("/")
                    if parts:
                        company = parts[0].replace("-", " ").title()
                locs = item.get("locations") or []
                location_text = ", ".join(
                    f"{l.get('city', '')}, {l.get('country_code', '')}".strip(", ")
                    for l in locs if isinstance(l, dict)
                ) or "Remote"
                salary = ""
                if item.get("gross_salary_low") and item.get("gross_salary_high"):
                    salary = f"EUR {item['gross_salary_low']} - {item['gross_salary_high']}"
                remote = "remote" if item.get("remote") else "onsite"
                bits = [title, company, location_text, " ".join(item.get("tags") or [])]
                if tokens and not _matches_query(bits, tokens):
                    continue
                jobs.append(self._job(
                    title=title,
                    company=company,
                    location=location_text,
                    url=url,
                    posted_date=_parse_iso(item.get("published_at", "")),
                    description=item.get("role_description", "") or item.get("main_requirements", ""),
                    job_type=_norm_board_type(item.get("type", "")),
                    work_mode=remote,
                    extra_text=" ".join(item.get("tags") or []),
                    salary=salary,
                ))
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


class EuroJobsScraper(_BoardBase):
    source_name = "eurojobs"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            from bs4 import BeautifulSoup
            from urllib.parse import quote_plus as _quote_plus
            search_q = query.strip() if query.strip() else "python"
            jobs = []
            page = 1
            max_pages = 10  # fetch up to 10 pages for more coverage
            while len(jobs) < cap and page <= max_pages:
                url = f"https://eurojobs.com/jobs?q={_quote_plus(search_q)}&page={page}"
                resp = self.session.get(url, timeout=20)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "lxml")
                articles = soup.select("article")
                if not articles:
                    break
                for article in articles:
                    title_el = article.find("a", href=True)
                    if not title_el:
                        continue
                    title = title_el.get_text(strip=True)
                    if not title or len(title) < 4:
                        continue
                    url_job = title_el.get("href", "")
                    if url_job and not url_job.startswith("http"):
                        url_job = f"https://eurojobs.com{url_job}"
                    # Parse company from text
                    text = article.get_text(" | ", strip=True)
                    company = "Unknown"
                    location_text = ""
                    for part in text.split("|"):
                        part = part.strip()
                        if part.lower().startswith("company:"):
                            company = part.split(":", 1)[-1].strip()
                        elif part.lower().startswith("location:"):
                            location_text = part.split(":", 1)[-1].strip()
                    bits = [title, company, location_text]
                    if tokens and not _matches_query(bits, tokens):
                        continue
                    jobs.append(self._job(
                        title=title,
                        company=company,
                        location=location_text or "Europe",
                        url=url_job,
                        posted_date="",
                        description=text[:300],
                        job_type="full-time",
                        work_mode="onsite",
                        extra_text="",
                    ))
                    if len(jobs) >= cap:
                        break
                page += 1
            return jobs

        return self._search_cached(query, limit, fetch)


SCRAPERS = {
    "remoteok": RemoteOKScraper,
    "remotive": RemotiveScraper,
    "arbeitnow": ArbeitnowScraper,
    "jobicy": JobicyScraper,
    "weworkremotely": WeWorkRemotelyScraper,
    "hackernews": HNWhoIsHiringScraper,
    "himalayas": HimalayasScraper,
    "pythonorg": PythonOrgScraper,
    "landingjobs": LandingJobsScraper,
    "eurojobs": EuroJobsScraper,
}
