"""Best-effort rotating proxy pool built from free public proxy lists.

NOTE: Free proxies are unreliable, slow, and sometimes malicious. Treat this as a
stopgap only. For production use a paid rotating residential proxy and set
PROXY_URL in .env instead.
"""
from __future__ import annotations

import logging
import random
import time
from typing import List, Optional

logger = logging.getLogger(__name__)

_SOURCES = [
    "https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=5000&country=all&ssl=all&anonymity=elite",
    "https://www.proxy-list.download/api/v1/get?type=http",
]

_pool: List[str] = []
_last_refresh = 0.0
_REFRESH_INTERVAL = 300  # seconds


def _fetch_raw() -> List[str]:
    out: List[str] = []
    try:
        import requests
    except Exception:
        return out
    for url in _SOURCES:
        try:
            r = requests.get(url, timeout=15)
            if r.status_code != 200:
                continue
            for line in r.text.splitlines():
                line = line.strip()
                if ":" in line and not line.startswith("#"):
                    out.append("http://" + line)
        except Exception as e:
            logger.debug("proxy source %s failed: %s", url, e)
    # de-dupe
    seen = set()
    uniq = []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _health_check(proxy: str, timeout: float = 6.0) -> bool:
    try:
        import requests
        r = requests.get("https://httpbin.org/ip", proxies={"http": proxy, "https": proxy},
                         timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        return r.status_code == 200
    except Exception:
        return False


def refresh(force: bool = False) -> List[str]:
    global _pool, _last_refresh
    now = time.time()
    if not force and (now - _last_refresh) < _REFRESH_INTERVAL and _pool:
        return _pool
    raw = _fetch_raw()
    if not raw:
        return _pool
    # health-check a sample to keep the pool small and working
    working: List[str] = []
    for p in random.sample(raw, min(15, len(raw))):
        if _health_check(p, timeout=4.0):
            working.append(p)
        if len(working) >= 8:
            break
    if working:
        _pool = working
        _last_refresh = now
        logger.info("proxy pool refreshed: %d working proxies", len(_pool))
    else:
        logger.warning("proxy pool refresh found no working proxies")
    return _pool


def get_proxy() -> Optional[str]:
    """Return a random working proxy URL, or None if none available."""
    if not _pool:
        refresh()
    if not _pool:
        return None
    return random.choice(_pool)


def get_proxies_dict() -> Optional[dict]:
    p = get_proxy()
    if not p:
        return None
    return {"http": p, "https": p}
