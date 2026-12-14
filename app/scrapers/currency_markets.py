"""Public ATS listings for major currency markets outside the existing feeds."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from .ats import ATSScraper
from .boards import logger


class CurrencyMarketScraper(ATSScraper):
    """Aggregate verified employer boards focused on Swiss and euro markets."""

    source_name = "currency_markets"
    BOARDS = (
        ("greenhouse", "proton"),
        ("greenhouse", "celonis"),
        ("greenhouse", "canonical"),
        ("greenhouse", "adyen"),
        ("lever", "sonarsource"),
        ("ashby", "doctolib"),
    )

    def search(self, query: str = "", location: str = "", job_type: str = "",
               work_mode: str = "", category: str = "", limit: int = 20,
               page: int = 1, per_page: int = 20) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)
        cap = max(limit, 1000)

        def fetch() -> List[Dict[str, Any]]:
            jobs: List[Dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=len(self.BOARDS)) as pool:
                futures = {
                    pool.submit(self._fetch_board, provider, slug, tokens): (provider, slug)
                    for provider, slug in self.BOARDS
                }
                for future in as_completed(futures):
                    provider, slug = futures[future]
                    try:
                        jobs.extend(future.result())
                    except Exception as exc:
                        logger.warning("Currency market board %s/%s failed: %s", provider, slug, exc)
            return jobs[:cap]

        return self._search_cached(query, limit, fetch)
