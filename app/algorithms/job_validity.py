"""
Job Validity & Eligibility Checking Algorithm.

Determines whether a job posting supports applications by evaluating:
  * Expiration (past `expires_at`)
  * Job status (closed, archived, draft, paused)
  * Missing required fields (title, company, location, url)
  * Invalid or placeholder URLs
  * Salary anomalies (unrealistically high/low)
  * Description anomalies (too short, keyword stuffed, placeholder text)
  * Employer/inactive status
  * Geographic/application restrictions
  * Job age limits (too old without recent activity)
  * Duplicate/syndicated postings

Returns a structured result with:
  * is_applicable: bool — can a user apply?
  * eligibility_score: float 0-100
  * blocking_issues: list[str] — hard blockers (application not possible)
  * warnings: list[str] — soft warnings (apply with caution)
  * reasons: dict — detailed breakdown by check category
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "at", "of", "to", "on",
    "with", "by", "is", "are", "was", "were", "job", "jobs", "hiring",
    "opening", "position", "role", "full-time", "part-time",
}

# Placeholder / dummy company names often used in scraped or test postings
PLACEHOLDER_COMPANIES = {
    "company", "confidential", "private", "undisclosed", "n/a", "na",
    "tbd", "anonymous", "startup", "stealth", "employer", "client",
    "our client", "a company", "the company", "test", "demo",
    "example", "sample", "abc corp", "xyz corp",
}

# Placeholder / dummy URLs
PLACEHOLDER_URL_PATTERNS = [
    r"^#$",
    r"^https?://example\.com",
    r"^https?://yourcompany\.com",
    r"^https?://TODO",
    r"^https?://PLACEHOLDER",
    r"^https?://CHANGE_ME",
    r"javascript:",
    r"^mailto:$",
]

# Urgency / scam language that makes a job suspicious
SUSPICIOUS_PATTERNS = [
    r"send.*resume.*to.*gmail",
    r"whatsapp.*\d{10}",
    r"registration fee",
    r"processing fee",
    r"training fee",
    r"deposit.*money",
    r"pay.*to.*join",
    r"refundable.*deposit",
    r"earn.*\$.*per.*day",
    r"work from home.*no experience",
    r"data entry.*no experience",
    r"make money.*fast",
]

# Minimum description length for a credible posting
MIN_DESCRIPTION_LENGTH = 50

# Maximum job age (days) before considered stale/expired without recent activity
MAX_JOB_AGE_DAYS = 60


def _tokens(text: str) -> List[str]:
    return [t for t in _WORD_RE.findall((text or "").lower()) if t not in _STOPWORDS]


def _parse_date(posted: str) -> Optional[datetime]:
    if not posted:
        return None
    s = str(posted).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = parsedate_to_datetime(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _parse_lpa(salary_text: str) -> Optional[float]:
    if not salary_text:
        return None
    nums = re.findall(r"(\d[\d,]*(?:\.\d+)?)", str(salary_text).replace(",", ""))
    if not nums:
        return None
    val = float(nums[0])
    low = str(salary_text).lower()
    if "lpa" in low or "lakh" in low:
        return val
    if "k" in low:
        return val / 100.0
    if "/month" in low or "per month" in low or "monthly" in low:
        return val * 12 / 100000
    return val if val > 1 else val / 100.0


def _is_placeholder_url(url: str) -> bool:
    if not url or url == "#":
        return True
    url_lower = str(url).lower().strip()
    for pat in PLACEHOLDER_URL_PATTERNS:
        if re.search(pat, url_lower):
            return True
    return False


def _is_placeholder_company(company: str) -> bool:
    if not company:
        return True
    c = company.strip().lower()
    return c in PLACEHOLDER_COMPANIES or len(c) < 2


def _has_suspicious_language(text: str) -> Optional[str]:
    text_l = (text or "").lower()
    for pat in SUSPICIOUS_PATTERNS:
        if re.search(pat, text_l):
            return f"Suspicious language detected: {pat}"
    return None


class JobValidityResult:
    """Result of a job validity check."""

    def __init__(
        self,
        is_applicable: bool,
        eligibility_score: float,
        blocking_issues: List[str],
        warnings: List[str],
        reasons: Dict[str, Any],
        job_id: Optional[str] = None,
    ):
        self.is_applicable = is_applicable
        self.eligibility_score = round(eligibility_score, 2)
        self.blocking_issues = blocking_issues
        self.warnings = warnings
        self.reasons = reasons
        self.job_id = job_id
        self.checked_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "is_applicable": self.is_applicable,
            "eligibility_score": self.eligibility_score,
            "blocking_issues": self.blocking_issues,
            "warnings": self.warnings,
            "reasons": self.reasons,
            "checked_at": self.checked_at,
        }


class JobValidityChecker:
    """
    Checks whether a job posting supports applications.

    Each check adds to a risk/block score. A job is considered inapplicable
    if it has any blocking_issues OR if its eligibility_score falls below
    min_applicable_score.
    """

    def __init__(
        self,
        min_applicable_score: float = 40.0,
        max_job_age_days: int = MAX_JOB_AGE_DAYS,
        min_description_length: int = MIN_DESCRIPTION_LENGTH,
        max_salary_lpa: float = 200.0,
        min_salary_lpa: float = 0.5,
        inactive_employer_ids: Optional[Set[int]] = None,
        restricted_locations: Optional[Set[str]] = None,
        allow_remote_bypass_location: bool = True,
    ):
        self.min_applicable_score = min_applicable_score
        self.max_job_age_days = max_job_age_days
        self.min_description_length = min_description_length
        self.max_salary_lpa = max_salary_lpa
        self.min_salary_lpa = min_salary_lpa
        self.inactive_employer_ids = inactive_employer_ids or set()
        self.restricted_locations = restricted_locations or set()
        self.allow_remote_bypass_location = allow_remote_bypass_location

    # ------------------------------------------------------------------
    # Individual checks
    # ------------------------------------------------------------------

    def _check_expiration(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check if job is past its expires_at."""
        expires_at = job.get("expires_at") or ""
        if not expires_at:
            return 0.0, None, None
        dt = _parse_date(expires_at)
        if dt is None:
            return 0.0, None, None
        if dt < datetime.now(timezone.utc):
            return 1.0, "expired", f"Job expired on {expires_at}"
        # Warning if expiring soon (< 7 days)
        days_left = (dt - datetime.now(timezone.utc)).days
        if days_left <= 7:
            return 0.2, "expiring_soon", f"Job expires in {days_left} day(s)"
        return 0.0, None, None

    def _check_status(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check job status field."""
        status = str(job.get("status", "active")).lower()
        if status in ("closed", "archived", "draft", "paused", "inactive", "filled", "cancelled"):
            return 1.0, "status_blocked", f"Job status is '{status}' — not accepting applications"
        if status not in ("active", "open", "live", "published", ""):
            return 0.3, "status_unknown", f"Unknown job status: '{status}'"
        return 0.0, None, None

    def _check_required_fields(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check for missing required fields."""
        missing = []
        title = str(job.get("title", "")).strip()
        if not title:
            missing.append("title")
        company = str(job.get("company", "")).strip()
        if not company:
            missing.append("company")
        location = str(job.get("location", "")).strip()
        if not location:
            missing.append("location")
        url = str(job.get("url", "")).strip()
        if not url:
            missing.append("url")
        if missing:
            return 1.0, "missing_required_fields", f"Missing required fields: {', '.join(missing)}"
        return 0.0, None, None

    def _check_url_validity(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check application URL validity."""
        url = str(job.get("url", "")).strip()
        if not url or url == "#":
            return 1.0, "invalid_url", "No valid application URL"
        if _is_placeholder_url(url):
            return 1.0, "placeholder_url", "Application URL is a placeholder"
        # Check for suspicious patterns
        susp = _has_suspicious_language(url)
        if susp:
            return 0.5, "suspicious_url", susp
        return 0.0, None, None

    def _check_company_validity(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check company name validity."""
        company = str(job.get("company", "")).strip()
        if not company:
            return 0.5, "missing_company", "Company name is missing"
        if _is_placeholder_company(company):
            return 0.6, "placeholder_company", f"Company appears to be placeholder: '{company}'"
        return 0.0, None, None

    def _check_description_validity(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check description length and content."""
        desc = str(job.get("description", "")).strip()
        title = str(job.get("title", "")).strip()
        if not desc and not title:
            return 1.0, "no_content", "No title or description provided"
        if len(desc) < self.min_description_length and len(title) < 30:
            return 0.5, "short_description", f"Description too short ({len(desc)} chars)"
        susp = _has_suspicious_language(desc)
        if susp:
            return 0.7, "suspicious_description", susp
        return 0.0, None, None

    def _check_salary_validity(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check salary plausibility."""
        salary = str(job.get("salary", "")).strip()
        if not salary:
            return 0.1, "no_salary", "No salary information provided"
        lpa = _parse_lpa(salary)
        if lpa is None:
            return 0.2, "unparseable_salary", f"Could not parse salary: '{salary}'"
        if lpa > self.max_salary_lpa:
            return 0.5, "unrealistic_salary_high", f"Salary {lpa:.0f} LPA seems unrealistically high"
        if lpa < self.min_salary_lpa:
            return 0.3, "unrealistic_salary_low", f"Salary {lpa:.0f} LPA seems unrealistically low"
        return 0.0, None, None

    def _check_employer_status(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check if employer is inactive."""
        employer_id = job.get("employer_id")
        if employer_id is not None and int(employer_id) in self.inactive_employer_ids:
            return 1.0, "inactive_employer", f"Employer {employer_id} is inactive"
        return 0.0, None, None

    def _check_location_restriction(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check if job location is restricted."""
        location = str(job.get("location", "")).strip()
        work_mode = str(job.get("work_mode", "")).lower()
        if not location:
            return 0.0, None, None
        if self.allow_remote_bypass_location and (
            work_mode == "remote" or "remote" in location.lower()
        ):
            return 0.0, None, None
        loc_lower = location.lower()
        for restricted in self.restricted_locations:
            if restricted.lower() in loc_lower:
                return 1.0, "restricted_location", f"Location '{location}' is restricted"
        return 0.0, None, None

    def _check_job_age(self, job: Dict[str, Any]) -> Tuple[float, Optional[str], Optional[str]]:
        """Check if job is too old without recent activity."""
        posted = _parse_date(job.get("posted_date", "") or "")
        updated = _parse_date(job.get("updated_at", "") or "")
        last_activity = updated or posted
        if last_activity is None:
            return 0.0, None, None
        age_days = (datetime.now(timezone.utc) - last_activity).days
        if age_days > self.max_job_age_days:
            return 1.0, "stale_job", f"Job is {age_days} days old (exceeds {self.max_job_age_days}d limit)"
        if age_days > self.max_job_age_days // 2:
            return 0.2, "aging_job", f"Job is {age_days} days old"
        return 0.0, None, None

    def _check_duplication_signal(
        self, job: Dict[str, Any], all_jobs: Optional[List[Dict[str, Any]]] = None
    ) -> Tuple[float, Optional[str], Optional[str]]:
        """Basic duplication signal: same title+company+location across multiple postings."""
        if all_jobs is None:
            return 0.0, None, None
        title = str(job.get("title", "")).strip().lower()
        company = str(job.get("company", "")).strip().lower()
        location = str(job.get("location", "")).strip().lower()
        if not title or not company:
            return 0.0, None, None
        dup_count = 0
        for other in all_jobs:
            if other is job:
                continue
            if (
                str(other.get("title", "")).strip().lower() == title
                and str(other.get("company", "")).strip().lower() == company
                and str(other.get("location", "")).strip().lower() == location
            ):
                dup_count += 1
        if dup_count > 3:
            return 0.4, "possible_duplicate", f"Appears {dup_count + 1} times (possible syndication)"
        return 0.0, None, None

    # ------------------------------------------------------------------
    # Main check
    # ------------------------------------------------------------------

    def check(
        self,
        job: Dict[str, Any],
        all_jobs: Optional[List[Dict[str, Any]]] = None,
    ) -> JobValidityResult:
        """
        Run all validity checks on a single job.

        Returns a JobValidityResult with blocking issues, warnings, and score.
        """
        job_id = str(job.get("id", "") or job.get("uid", ""))

        checks: List[Tuple[float, Optional[str], Optional[str]]] = [
            self._check_expiration(job),
            self._check_status(job),
            self._check_required_fields(job),
            self._check_url_validity(job),
            self._check_company_validity(job),
            self._check_description_validity(job),
            self._check_salary_validity(job),
            self._check_employer_status(job),
            self._check_location_restriction(job),
            self._check_job_age(job),
            self._check_duplication_signal(job, all_jobs),
        ]

        blocking_issues: List[str] = []
        warnings: List[str] = []
        reasons: Dict[str, Any] = {}
        total_block_weight = 0.0
        total_warn_weight = 0.0

        check_names = [
            "expiration", "status", "required_fields", "url_validity",
            "company_validity", "description_validity", "salary_validity",
            "employer_status", "location_restriction", "job_age", "duplication",
        ]

        for name, (weight, issue, detail) in zip(check_names, checks):
            reasons[name] = {
                "weight": weight,
                "issue": issue,
                "detail": detail,
            }
            if weight >= 1.0 and issue:
                blocking_issues.append(detail or issue)
                total_block_weight += weight
            elif weight > 0 and issue:
                warnings.append(detail or issue)
                total_warn_weight += weight

        # Compute eligibility score: start at 100, subtract weights
        base_score = 100.0
        deduction = min(total_block_weight * 40, 100) + min(total_warn_weight * 20, 50)
        eligibility_score = max(0.0, base_score - deduction)

        # A job is applicable if no blocking issues AND score above threshold
        is_applicable = (
            len(blocking_issues) == 0
            and eligibility_score >= self.min_applicable_score
        )

        return JobValidityResult(
            is_applicable=is_applicable,
            eligibility_score=eligibility_score,
            blocking_issues=blocking_issues,
            warnings=warnings,
            reasons=reasons,
            job_id=job_id,
        )

    def check_batch(
        self,
        jobs: List[Dict[str, Any]],
    ) -> List[JobValidityResult]:
        """Check validity for a batch of jobs."""
        return [self.check(job, all_jobs=jobs) for job in jobs]

    def filter_applicable(
        self,
        jobs: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[JobValidityResult]]:
        """
        Filter jobs to only those that are applicable.

        Returns (applicable_jobs, validity_results).
        """
        results = self.check_batch(jobs)
        applicable = []
        for job, result in zip(jobs, results):
            if result.is_applicable:
                applicable.append(job)
        return applicable, results


# Module-level singleton
_default_checker: Optional[JobValidityChecker] = None


def get_default_checker() -> JobValidityChecker:
    global _default_checker
    if _default_checker is None:
        _default_checker = JobValidityChecker()
    return _default_checker


def check_job_validity(
    job: Dict[str, Any],
    all_jobs: Optional[List[Dict[str, Any]]] = None,
    min_applicable_score: float = 40.0,
) -> JobValidityResult:
    """Convenience: check validity using default checker."""
    checker = JobValidityChecker(min_applicable_score=min_applicable_score)
    return checker.check(job, all_jobs=all_jobs)


def filter_applicable_jobs(
    jobs: List[Dict[str, Any]],
    min_applicable_score: float = 40.0,
) -> Tuple[List[Dict[str, Any]], List[JobValidityResult]]:
    """Convenience: filter to applicable jobs using default checker."""
    checker = JobValidityChecker(min_applicable_score=min_applicable_score)
    return checker.filter_applicable(jobs)


__all__ = [
    "JobValidityChecker",
    "JobValidityResult",
    "get_default_checker",
    "check_job_validity",
    "filter_applicable_jobs",
]
