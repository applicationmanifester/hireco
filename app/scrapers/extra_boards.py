"""Additional keyless job-board scrapers.

Sources verified to work without API keys:
    WorkingNomads   https://www.workingnomads.com/api/exposed_jobs/  (JSON)
    SkipTheDrive    https://www.skipthedrive.com/feed                (RSS)
    Jobspresso      https://jobspresso.co/feed/                      (RSS)

These reuse _BoardBase from boards.py for caching and job normalisation.
"""
from typing import Any, Dict, List

from .boards import (
    PER_SOURCE,
    _BoardBase,
    _matches_query,
    _parse_iso,
    _parse_rfc822,
    _strip_html,
)


class WorkingNomadsScraper(_BoardBase):
    source_name = "workingnomads"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            resp = self.session.get("https://www.workingnomads.com/api/exposed_jobs/",
                                    timeout=20)
            resp.raise_for_status()
            jobs = []
            for item in resp.json():
                if not isinstance(item, dict):
                    continue
                tags = item.get("tags") or []
                bits = [item.get("title"), item.get("company_name"),
                        item.get("location"), " ".join(map(str, tags)),
                        item.get("category_name")]
                if tokens and not _matches_query(bits, tokens):
                    continue
                jobs.append(self._job(
                    title=item.get("title", ""),
                    company=item.get("company_name", ""),
                    location=item.get("location") or "Remote",
                    url=item.get("url", ""),
                    posted_date=_parse_iso(item.get("pub_date", "")),
                    description=item.get("description", ""),
                    job_type="",
                    work_mode="remote",
                    extra_text=f"{item.get('category_name', '')} {' '.join(map(str, tags))}",
                ))
                if len(jobs) >= cap:
                    break
            return jobs

        return self._search_cached(query, limit, fetch)


def _rss_jobs(scraper: "_BoardBase", url: str, tokens, cap: int, timeout: int = 25):
    """Shared RSS -> job-dict parsing for simple WordPress-style job feeds."""
    from bs4 import BeautifulSoup
    resp = scraper.session.get(url, timeout=timeout)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.content, "xml")
    jobs = []
    for item in soup.find_all("item"):
        raw_title = (item.find("title").get_text() if item.find("title") else "").strip()
        if ": " in raw_title:
            company, title = raw_title.split(": ", 1)
        else:
            company, title = "", raw_title
        if not title or len(title) < 4:
            continue
        tags = [t.get_text() for t in item.find_all("category")]
        link = item.find("link")
        body = _strip_html(item.find("description").get_text() if item.find("description") else "")
        bits = [title, company, " ".join(tags), body[:300]]
        if tokens and not _matches_query(bits, tokens):
            continue
        jobs.append(scraper._job(
            title=title,
            company=company or "Unknown",
            location="Remote",
            url=link.get_text().strip() if link else "",
            posted_date=_parse_rfc822(item.find("pubDate").get_text() if item.find("pubDate") else ""),
            description=body,
            job_type="",
            work_mode="remote",
            extra_text=" ".join(tags),
        ))
        if len(jobs) >= cap:
            break
    return jobs


class SkipTheDriveScraper(_BoardBase):
    source_name = "skipthedrive"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            return _rss_jobs(self, "https://www.skipthedrive.com/feed", tokens, cap)

        return self._search_cached(query, limit, fetch)


class JobspressoScraper(_BoardBase):
    source_name = "jobspresso"

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = min(PER_SOURCE, max(limit, 4))

        def fetch():
            return _rss_jobs(self, "https://jobspresso.co/jobs/feed/", tokens, cap)

        return self._search_cached(query, limit, fetch)
