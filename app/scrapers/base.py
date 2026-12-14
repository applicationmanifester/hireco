from abc import ABC, abstractmethod
from typing import List, Dict, Any
import os
import requests
import re
import hashlib
import logging
import time
import random
from bs4 import BeautifulSoup

# Import skills extraction
try:
    from app.utils.skills import extract_skills, skills_to_string
    _SKILLS_AVAILABLE = True
except Exception:
    _SKILLS_AVAILABLE = False
    def extract_skills(text: str, max_skills: int = 15) -> List[str]:
        return []
    def skills_to_string(skills: List[str], separator: str = ", ") -> str:
        return separator.join(skills)

logger = logging.getLogger(__name__)

class BaseScraper(ABC):
    source_name = "base"

    # Pool of realistic, up-to-date User-Agent strings for rotation.
    _UA_POOL = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    ]

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": random.choice(self._UA_POOL),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        })
        # Optional rotating proxy: set PROXY_URL or HTTP_PROXY/HTTPS_PROXY env vars.
        proxy = None
        try:
            from app.config import settings
            proxy = getattr(settings, "PROXY_URL", None)
        except Exception:
            proxy = None
        proxy = (proxy
                 or os.environ.get("PROXY_URL")
                 or os.environ.get("HTTPS_PROXY")
                 or os.environ.get("HTTP_PROXY"))
        # Fall back to the free proxy pool if no explicit proxy is configured.
        if not proxy:
            try:
                from app.scrapers.proxy_pool import get_proxy
                proxy = get_proxy()
            except Exception:
                proxy = None
        if proxy:
            self.session.proxies.update({"http": proxy, "https": proxy})
            logger.debug("%s: using proxy %s", self.source_name, proxy)
        # Rate limiting
        self._last_request_time = 0
        self._min_interval = 1.0  # seconds between requests

    def _rate_limit(self):
        """Enforce minimum interval between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed + random.uniform(0, 0.3))
        self._last_request_time = time.time()

    def _rotate_ua(self):
        try:
            self.session.headers["User-Agent"] = random.choice(self._UA_POOL)
        except Exception:
            pass

    def fetch(self, url: str, max_retries: int = 3) -> BeautifulSoup:
        """Fetch with exponential backoff, jitter and UA rotation."""
        for attempt in range(max_retries):
            try:
                self._rate_limit()
                self._rotate_ua()
                resp = self.session.get(url, timeout=15)
                resp.raise_for_status()
                return BeautifulSoup(resp.text, "lxml")
            except Exception as e:
                if attempt == max_retries - 1:
                    raise
                wait_time = (2 ** attempt) + random.uniform(0, 1)
                logger.warning(f"{self.source_name} fetch attempt {attempt + 1} failed: {e}, retrying in {wait_time:.1f}s")
                time.sleep(wait_time)
        return None

    @staticmethod
    def clean_text(text: str) -> str:
        if not text:
            return ""
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def make_id(source: str, url: str, title: str) -> str:
        raw = f"{source}|{url}|{title}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    # ---- Shared inference helpers (moved out of child scrapers) ----
    JOB_TYPE_KEYWORDS = {
        "contract": ["contract"],
        "part-time": ["part-time", "part time"],
        "internship": ["intern"],
    }
    WORK_MODE_KEYWORDS = {
        "remote": ["remote", "work from home", "wfh"],
        "hybrid": ["hybrid"],
    }
    CATEGORY_KEYWORDS = {
        "web3-crypto": ["blockchain", "web3", "cryptocurrency", "crypto", "bitcoin", "ethereum", "solidity", "defi", "smart contract", "digital asset"],
        "devrel-sales": ["developer advocate", "developer relations", "devrel", "developer evangelist", "developer community", "developer experience advocate"],
        "customer-success": ["customer success", "client success"],
        "research-science": ["research scientist", "researcher", "research associate", "research engineer", "research analyst", "research fellow"],
        "engineering": ["engineer", "developer", "software", "backend", "frontend", "full stack", "devops", "sre", "sde", "qa engineer", "programmer"],
        "design": ["designer", "ui designer", "ux designer", "product design", "graphic", "illustrator", "motion graphics", "design lead"],
        "data": ["data scientist", "data analyst", "data engineer", "machine learning", "ml engineer", "ai engineer", "business intelligence", "analytics", "deep learning"],
        "marketing": ["marketing", "seo", "social media", "content marketing", "growth marketing", "brand manager", "campaign", "demand generation", "ppc"],
        "sales": ["sales", "account executive", "business development", "account manager", "inside sales", "salesforce"],
        "hr": ["human resources", "recruiter", "talent acquisition", "people operations", "hr manager", "talent partner"],
        "operations": ["operations", "project manager", "program manager", "scrum master", "agile coach", "chief of staff", "operations manager"],
        "customer support": ["support specialist", "customer service", "help desk", "customer success", "client support", "support engineer"],
        "product": ["product manager", "product owner", "product management", "product analyst", "product lead", "associate product manager"],
        "finance": ["accountant", "accounting", "financial analyst", "finance manager", "auditor", "audit", "bookkeeper", "fp&a", "treasury", "tax manager", "taxation", "controller", "cfo", "investment banking", "capital markets"],
        "healthcare": ["nurse", "doctor", "physician", "clinical", "pharma", "pharmaceutical", "healthcare", "medical", "dentist", "pharmacist", "hospital", "patient care"],
        "legal": ["lawyer", "attorney", "counsel", "paralegal", "compliance officer", "litigation", "legal counsel", "advocate"],
        "education": ["teacher", "teaching", "professor", "lecturer", "faculty", "education", "trainer", "instructor", "curriculum", "tutor"],
        "logistics": ["logistics", "supply chain", "warehouse", "procurement", "freight", "dispatch", "delivery", "fleet"],
        "manufacturing": ["manufacturing", "plant manager", "assembly", "production line", "shop floor", "quality assurance", "maintenance technician", "production supervisor", "industrial"],
        "consulting": ["consultant", "consulting", "advisory"],
    }

    @staticmethod
    def _kw_found(text: str, kw: str) -> bool:
        """Substring match with alphanumeric boundaries, allowing a plural 's'.

        Prevents false positives like 'ml' in 'html', 'intern' in 'international',
        'ui' in 'unix', 'audit' in 'audition'.
        """
        return re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"s?(?![a-z0-9])", text) is not None

    @classmethod
    def _infer_job_type(cls, text: str, preferred: str = "") -> str:
        if preferred:
            return preferred
        t = " " + text.lower() + " "
        for val, kws in cls.JOB_TYPE_KEYWORDS.items():
            if any(cls._kw_found(t, k) for k in kws):
                return val
        return "full-time"

    @classmethod
    def _infer_work_mode(cls, text: str, preferred: str = "") -> str:
        if preferred:
            return preferred
        t = " " + text.lower() + " "
        for val, kws in cls.WORK_MODE_KEYWORDS.items():
            if any(cls._kw_found(t, k) for k in kws):
                return val
        return "onsite"

    @classmethod
    def _infer_category(cls, text: str, preferred: str = "") -> str:
        if preferred:
            return preferred
        t = " " + text.lower() + " "
        for cat, kws in cls.CATEGORY_KEYWORDS.items():
            if any(cls._kw_found(t, k) for k in kws):
                return cat
        return "other"

    def _extract_skills(self, text: str, max_skills: int = 10) -> str:
        """Extract skills from text and return as comma-separated string."""
        if _SKILLS_AVAILABLE:
            skills = extract_skills(text, max_skills=max_skills)
            return skills_to_string(skills)
        return ""

    @abstractmethod
    def search(self, query: str = "", location: str = "", **kwargs) -> List[Dict[str, Any]]:
        pass
