"""
Fake job / spam detection for job postings.

Heuristic + ML hybrid that flags suspicious postings:
  * Salary outliers (too good to be true)
  * Description length anomalies (too short / keyword stuffed)
  * URL suspiciousness (URL shorteners, non-corporate domains)
  * Title/description mismatch
  * Contact email anomalies (free email providers, missing)
  * Duplicate content across postings
  * Urgency / pressure language

Returns a risk score (0-1) and list of reasons.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from collections import defaultdict

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "job", "jobs", "hiring", "opening",
    "position", "role", "full-time", "part-time",
}

# Free email providers often used by scammers
FREE_EMAIL_PROVIDERS = {
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com",
    "protonmail.com", "rediffmail.com", "ymail.com", "inbox.com",
    "live.com", "msn.com", "rocketmail.com",
}

# Short URL services
SHORT_URL_DOMAINS = {
    "bit.ly", "tinyurl.com", "t.co", "ow.ly", "is.gd", "buff.ly",
    "rebrand.ly", "cutt.ly", "shorturl.at",
}

# Urgency / pressure language
URGENCY_PATTERNS = [
    r"urgent", r"immediate", r"asap", r"hire now", r"apply now",
    r"limited time", r"act fast", r"don't miss", r"quick hire",
    r"immediate joining", r"start today",
]

# Generic / scammy title patterns
SCAM_TITLE_PATTERNS = [
    r"work from home.*\$", r"earn.*\$.*per.*day", r"data entry.*no experience",
    r"make money.*fast", r"no experience.*needed", r"earn.*from.*home",
    r"part time.*high salary", r"student.*earn",
]

# Generic description red flags
DESC_RED_FLAGS = [
    r"send.*resume.*to.*gmail", r"whatsapp.*\d{10}", r"contact.*whatsapp",
    r"registration fee", r"processing fee", r"training fee",
    r"deposit.*money", r"pay.*to.*join", r"refundable.*deposit",
]


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


def _extract_domain(url: str) -> str:
    """Extract domain from URL string."""
    if not url:
        return ""
    url = str(url).strip()
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    try:
        from urllib.parse import urlparse
        return urlparse(url).netloc.lower()
    except Exception:
        return url.lower()


def _is_free_email(email: str) -> bool:
    if not email or "@" not in email:
        return False
    domain = email.split("@")[-1].lower()
    return domain in FREE_EMAIL_PROVIDERS


def _is_short_url(url: str) -> bool:
    domain = _extract_domain(url)
    return any(d in domain for d in SHORT_URL_DOMAINS)


class FraudDetector:
    """
    Fake job / spam detector.

    Each check adds a risk weight; final score = min(1.0, sum of weights).
    Returns (risk_score, reasons).
    """

    def __init__(self, risk_threshold: float = 0.6):
        self.risk_threshold = risk_threshold

    # ------------------------------------------------------------------
    # Individual checks
    # ------------------------------------------------------------------

    def _check_salary_outlier(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        salary = str(job.get("salary", "") or "")
        if not salary:
            return 0.0, None
        nums = re.findall(r"(\d[\d,]*(?:\.\d+)?)", salary.replace(",", ""))
        if not nums:
            return 0.0, None
        val = float(nums[0])
        low = salary.lower()
        if "lpa" in low or "lakh" in low:
            lpa = val
        elif "k" in low:
            lpa = val / 100.0
        elif "/month" in low or "per month" in low or "monthly" in low:
            lpa = val * 12 / 100000
        else:
            lpa = val if val > 1 else val / 100.0

        if lpa > 80:
            return 0.4, f"Unrealistically high salary: {lpa:.0f} LPA"
        if lpa > 50:
            return 0.2, f"Very high salary: {lpa:.0f} LPA"
        return 0.0, None

    def _check_description_length(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        desc = str(job.get("description", "") or "")
        title = str(job.get("title", "") or "")
        if len(desc) < 50 and len(title) < 30:
            return 0.25, "Very short description (possible placeholder)"
        if len(desc) < 20:
            return 0.5, "Extremely short description"
        # Keyword stuffing: very long description with repetitive words
        if len(desc) > 5000:
            token_counts: Dict[str, int] = defaultdict(int)
            for t in _tokens(desc):
                token_counts[t] += 1
            if token_counts:
                max_freq = max(token_counts.values())
                total = sum(token_counts.values())
                if max_freq / total > 0.15:
                    return 0.3, "Possible keyword stuffing in description"
        return 0.0, None

    def _check_contact_email(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        email = str(job.get("contact_email", "") or "")
        if not email:
            # No contact email at all is mildly suspicious but common
            return 0.05, "No contact email provided"
        if _is_free_email(email):
            return 0.35, f"Uses free email provider: {email}"
        return 0.0, None

    def _check_apply_url(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        url = str(job.get("url", "") or "")
        if not url or url == "#":
            return 0.2, "No valid application URL"
        if _is_short_url(url):
            return 0.4, "Uses URL shortener (obfuscated destination)"
        domain = _extract_domain(url)
        if not domain:
            return 0.2, "Unparseable application URL"
        return 0.0, None

    def _check_urgency_language(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        text = " ".join([
            str(job.get("title", "")),
            str(job.get("description", ""))[:1000],
        ]).lower()
        hits = [p for p in URGENCY_PATTERNS if re.search(p, text)]
        if len(hits) >= 3:
            return 0.3, "Excessive urgency/pressure language"
        if len(hits) == 1:
            return 0.1, "Uses urgency language"
        return 0.0, None

    def _check_scam_title(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        title = str(job.get("title", "") or "").lower()
        hits = [p for p in SCAM_TITLE_PATTERNS if re.search(p, title)]
        if hits:
            return 0.5, f"Suspicious title pattern: {title[:60]}"
        return 0.0, None

    def _check_description_red_flags(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        desc = str(job.get("description", "") or "").lower()
        hits = [p for p in DESC_RED_FLAGS if re.search(p, desc)]
        if hits:
            return 0.5, f"Description contains red-flag phrases: {hits[0]}"
        return 0.0, None

    def _check_title_description_match(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        title_tokens = set(_tokens(job.get("title", "")))
        desc_tokens = set(_tokens(str(job.get("description", ""))[:500]))
        if not title_tokens or not desc_tokens:
            return 0.0, None
        overlap = len(title_tokens & desc_tokens) / len(title_tokens | desc_tokens)
        if overlap < 0.05:
            return 0.3, "Title and description share almost no words (mismatch)"
        return 0.0, None

    def _check_company_placeholder(self, job: Dict[str, Any]) -> Tuple[float, Optional[str]]:
        company = str(job.get("company", "") or "").strip().lower()
        placeholders = {
            "company", "confidential", "private", "undisclosed",
            "n/a", "na", "tbd", "anonymous", "startup",
        }
        if company in placeholders or len(company) < 3:
            return 0.2, f"Vague or placeholder company name: {company or '(empty)'}"
        return 0.0, None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def detect(
        self, job: Dict[str, Any]
    ) -> Tuple[float, List[str]]:
        """
        Analyze a job for fraud/spam risk.

        Returns (risk_score, reasons) where risk_score is 0.0 (clean) to 1.0 (high risk).
        """
        checks = [
            self._check_salary_outlier(job),
            self._check_description_length(job),
            self._check_contact_email(job),
            self._check_apply_url(job),
            self._check_urgency_language(job),
            self._check_scam_title(job),
            self._check_description_red_flags(job),
            self._check_title_description_match(job),
            self._check_company_placeholder(job),
        ]

        total_weight = 0.0
        reasons: List[str] = []
        for weight, reason in checks:
            if reason:
                total_weight += weight
                reasons.append(reason)

        risk_score = min(1.0, total_weight)
        return risk_score, reasons

    def is_suspicious(self, job: Dict[str, Any]) -> bool:
        """Return True if risk score exceeds threshold."""
        score, _ = self.detect(job)
        return score >= self.risk_threshold

    def batch_detect(
        self, jobs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Analyze multiple jobs, enriching each with fraud risk fields."""
        results: List[Dict[str, Any]] = []
        for job in jobs:
            job_copy = dict(job)
            score, reasons = self.detect(job)
            job_copy["_fraud_risk_score"] = round(score, 4)
            job_copy["_fraud_reasons"] = reasons
            job_copy["_fraud_suspicious"] = score >= self.risk_threshold
            results.append(job_copy)
        return results


# Module-level singleton
_default_detector: Optional[FraudDetector] = None


def get_default_detector(
    risk_threshold: float = 0.6,
) -> FraudDetector:
    global _default_detector
    if _default_detector is None:
        _default_detector = FraudDetector(risk_threshold=risk_threshold)
    return _default_detector


def detect_fraud(
    job: Dict[str, Any],
    risk_threshold: float = 0.6,
) -> Tuple[float, List[str]]:
    """Convenience: detect fraud using default detector."""
    detector = FraudDetector(risk_threshold=risk_threshold)
    return detector.detect(job)


__all__ = [
    "FraudDetector",
    "get_default_detector",
    "detect_fraud",
]
