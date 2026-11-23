"""Hireco Intelligent Job Enrichment and Quality Engine.

Extracts structured salary bands, standardizes seniority levels,
detects granular remote work modes, extracts standardized tech/business skills,
and assesses listing freshness and quality.
"""

from typing import Dict, List, Any, Optional, Tuple
import re
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

# ---------------------------------------------------------------------------
# 1. Tech and Business Skill Taxonomy (Canonical Keywords)
# ---------------------------------------------------------------------------

SKILL_TAXONOMY: Dict[str, List[str]] = {
    # Languages & Runtimes
    "Python": ["python", "py", "fastapi", "django", "flask", "pydantic"],
    "TypeScript": ["typescript", "ts"],
    "JavaScript": ["javascript", "js", "ecmascript"],
    "Node.js": ["nodejs", "node.js", "node js"],
    "Go": ["golang", "go programming", "go dev"],
    "Rust": ["rust", "rustlang"],
    "Java": ["java", "spring boot", "springboot"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "csharp", ".net", "dotnet", "asp.net"],
    "PHP": ["php", "laravel", "symfony"],
    "Ruby": ["ruby", "rails", "ruby on rails"],
    "Swift": ["swift", "ios", "swiftui"],
    "Kotlin": ["kotlin", "android"],

    # Frontend & UI
    "React": ["react", "react.js", "reactjs"],
    "Next.js": ["next.js", "nextjs"],
    "Vue.js": ["vue", "vue.js", "vuejs", "nuxt"],
    "Angular": ["angular", "angularjs"],
    "Tailwind CSS": ["tailwind", "tailwindcss"],
    "GraphQL": ["graphql", "apollo"],

    # Cloud, DevOps & Infrastructure
    "AWS": ["aws", "amazon web services", "ec2", "s3", "lambda"],
    "GCP": ["gcp", "google cloud", "bigquery"],
    "Azure": ["azure", "microsoft azure"],
    "Docker": ["docker", "container", "containers"],
    "Kubernetes": ["kubernetes", "k8s"],
    "Terraform": ["terraform", "iac"],
    "CI/CD": ["ci/cd", "github actions", "gitlab ci", "jenkins"],
    "Linux": ["linux", "bash", "shell"],

    # Data, Databases & AI/ML
    "PostgreSQL": ["postgresql", "postgres"],
    "MySQL": ["mysql"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Kafka": ["kafka", "event streaming"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow", "keras"],
    "LLMs": ["llm", "large language model", "genai", "generative ai", "rag", "langchain"],
    "Machine Learning": ["machine learning", "deep learning", "nlp", "computer vision"],
    "SQL": ["sql", "rdbms", "database"],

    # Business, Product & Growth
    "Product Management": ["product management", "roadmapping", "user stories", "prds"],
    "Product Design": ["product design", "figma", "ui/ux", "user research"],
    "Salesforce": ["salesforce", "sfdc", "crm"],
    "HubSpot": ["hubspot", "inbound marketing"],
    "SEO": ["seo", "organic growth", "sem"],
    "Data Analysis": ["data analysis", "tableau", "power bi", "looker", "excel"]
}

# ---------------------------------------------------------------------------
# 2. Seniority Levels
# ---------------------------------------------------------------------------

SENIORITY_PATTERNS = [
    ("Intern", re.compile(r"\b(intern|internship|trainee|apprentice)\b", re.I)),
    ("Entry", re.compile(r"\b(entry level|junior|jr|graduate|associate)\b", re.I)),
    ("Lead", re.compile(r"\b(tech lead|team lead|lead engineer|engineering lead|group lead)\b", re.I)),
    ("Staff", re.compile(r"\b(staff|staff engineer|staff designer|staff pm)\b", re.I)),
    ("Principal", re.compile(r"\b(principal|distinguished|fellow)\b", re.I)),
    ("Director", re.compile(r"\b(director|head of|vp|vice president)\b", re.I)),
    ("Executive", re.compile(r"\b(chief|c-level|cto|cpo|ceo|coo|cfo)\b", re.I)),
    ("Senior", re.compile(r"\b(senior|sr|sr\.|experienced)\b", re.I)),
    ("Mid", re.compile(r"\b(mid level|intermediate|engineer|developer|specialist)\b", re.I)),
]

# ---------------------------------------------------------------------------
# 3. Salary Regex Extraction
# ---------------------------------------------------------------------------

# Matches e.g. "$120,000 - $180,000", "$120k - $180k", "$80/hr", "₹15-28 LPA"
SALARY_PATTERNS = [
    # USD Ranges with k/K or full numbers
    (re.compile(r"\$\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?\s*(?:-|–|to)\s*\$\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?", re.I), "USD", "year"),
    # Hourly USD
    (re.compile(r"\$\s*(\d{2,3})\s*(?:-|–|to)\s*\$\s*(\d{2,3})\s*/\s*(?:hr|hour)", re.I), "USD", "hour"),
    # Single salary with k
    (re.compile(r"\$\s*(\d{2,3})\s*[kK]\b", re.I), "USD", "year"),
    # INR Lakhs Per Annum: ₹15 - 28 LPA, 15-28 LPA, 15 to 25 Lakhs
    (re.compile(r"(?:₹|INR|Rs\.?)\s*(\d{1,2}(?:\.\d+)?)\s*(?:-|–|to)\s*(\d{1,2}(?:\.\d+)?)\s*(?:LPA|Lakhs?|L)\b", re.I), "INR", "year"),
    (re.compile(r"\b(\d{1,2}(?:\.\d+)?)\s*(?:-|–|to)\s*(\d{1,2}(?:\.\d+)?)\s*(?:LPA|Lakhs?)\b", re.I), "INR", "year"),
    # EUR Ranges
    (re.compile(r"€\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?\s*(?:-|–|to)\s*€?\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?", re.I), "EUR", "year"),
    # GBP Ranges
    (re.compile(r"£\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?\s*(?:-|–|to)\s*£?\s*(\d{2,3})(?:,\d{3})?(?:\s*k|\s*K)?", re.I), "GBP", "year"),
]

# ---------------------------------------------------------------------------
# 4. Enrichment Implementation
# ---------------------------------------------------------------------------

def extract_skills(text: str) -> List[str]:
    """Extract canonical skills from job title and description."""
    if not text:
        return []
    lower = text.lower()
    matched = []
    for canonical, variations in SKILL_TAXONOMY.items():
        for var in variations:
            # Word boundary regex for clean token match
            pattern = r"(?:\b|_)" + re.escape(var) + r"(?:\b|_)"
            if re.search(pattern, lower):
                matched.append(canonical)
                break
    return matched[:12]


def extract_seniority(title: str, description: str = "") -> str:
    """Identify seniority level, checking title first then description."""
    t_lower = (title or "").lower()
    for level, regex in SENIORITY_PATTERNS:
        if regex.search(t_lower):
            return level
    d_lower = (description or "")[:300].lower()
    for level, regex in SENIORITY_PATTERNS:
        if regex.search(d_lower):
            return level
    return "Mid"


def extract_salary(text: str) -> Dict[str, Any]:
    """Parse salary ranges, currencies, and pay periods."""
    if not text:
        return {"has_salary": False, "salary_display": ""}

    for regex, currency, period in SALARY_PATTERNS:
        match = regex.search(text)
        if match:
            raw = match.group(0).strip()
            # Normalize display string
            return {
                "has_salary": True,
                "salary_display": raw,
                "salary_currency": currency,
                "salary_period": period,
                "salary_raw": raw
            }

    return {"has_salary": False, "salary_display": ""}


def classify_work_mode(location: str, title: str = "", description: str = "") -> Dict[str, Any]:
    """Classify granular remote vs hybrid vs onsite work mode."""
    loc_lower = (location or "").lower()
    full_text = f"{title} {location} {description[:300]}".lower()

    if "hybrid" in full_text:
        return {"work_mode": "hybrid", "remote_scope": "hybrid", "is_remote": False}

    if "remote" in loc_lower or "remote" in full_text or "telecommute" in full_text or "anywhere" in loc_lower:
        if any(country in loc_lower for country in ["us only", "usa only", "united states", "india only", "uk only", "emea", "latam"]):
            return {"work_mode": "remote", "remote_scope": "country_restricted", "is_remote": True}
        return {"work_mode": "remote", "remote_scope": "worldwide", "is_remote": True}

    if loc_lower in ["", "flexible", "worldwide", "global"]:
        return {"work_mode": "remote", "remote_scope": "worldwide", "is_remote": True}

    return {"work_mode": "onsite", "remote_scope": "onsite", "is_remote": False}


def calculate_freshness(posted_date_str: str) -> Dict[str, Any]:
    """Calculate job age in days and assess freshness."""
    if not posted_date_str:
        return {"days_old": 999, "is_fresh": False, "is_expired": False, "relative_time": "Recently"}

    now = datetime.now(timezone.utc)
    parsed_dt = None

    # Try ISO formats
    try:
        parsed_dt = datetime.fromisoformat(posted_date_str.replace("Z", "+00:00"))
    except Exception:
        pass

    # Try standard RFC / date formats
    if not parsed_dt:
        for fmt in ("%d %b %Y", "%Y-%m-%d", "%b %d, %Y", "%d/%m/%Y"):
            try:
                parsed_dt = datetime.strptime(posted_date_str.strip(), fmt).replace(tzinfo=timezone.utc)
                break
            except Exception:
                pass

    if not parsed_dt:
        try:
            parsed_dt = parsedate_to_datetime(posted_date_str)
        except Exception:
            pass

    if not parsed_dt:
        return {"days_old": 999, "is_fresh": False, "is_expired": False, "relative_time": posted_date_str}

    if parsed_dt.tzinfo is None:
        parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)

    delta = now - parsed_dt
    days = max(0, delta.days)

    if days == 0:
        rel = "Today"
    elif days == 1:
        rel = "Yesterday"
    elif days < 7:
        rel = f"{days}d ago"
    elif days < 30:
        rel = f"{days // 7}w ago"
    else:
        rel = f"{days // 30}mo ago"

    return {
        "days_old": days,
        "is_fresh": days <= 2,         # Active within past 48 hours
        "is_expired": days > 45,       # Expired threshold
        "relative_time": rel
    }


def enrich_job(job: Dict[str, Any]) -> Dict[str, Any]:
    """Deeply enrich a single job dictionary with verified metadata."""
    title = job.get("title") or ""
    desc = job.get("description") or ""
    location = job.get("location") or ""
    posted_date = job.get("posted_date") or ""

    # 1. Skills
    existing_skills = job.get("skills")
    if isinstance(existing_skills, list) and existing_skills:
        skills = existing_skills
    elif isinstance(existing_skills, str) and existing_skills.strip():
        skills = [s.strip() for s in existing_skills.split(",") if s.strip()]
    else:
        skills = extract_skills(f"{title} {desc}")

    # 2. Seniority
    seniority = job.get("experience_level") or extract_seniority(title, desc)

    # 3. Salary
    salary_info = extract_salary(f"{job.get('salary', '')} {title} {desc}")
    salary_display = job.get("salary") or salary_info.get("salary_display") or ""

    # 4. Work Mode
    wm_info = classify_work_mode(location, title, desc)

    # 5. Freshness
    freshness = calculate_freshness(posted_date)

    enriched = dict(job)
    enriched.update({
        "skills": skills,
        "seniority": seniority,
        "salary": salary_display,
        "has_salary": bool(salary_display),
        "work_mode": wm_info["work_mode"],
        "remote_scope": wm_info["remote_scope"],
        "is_remote": wm_info["is_remote"],
        "days_old": freshness["days_old"],
        "is_fresh": freshness["is_fresh"],
        "is_expired": freshness["is_expired"],
        "relative_time": freshness["relative_time"],
        "is_direct_ats": any(source in str(job.get("source", "")).lower() for source in ["greenhouse", "lever", "ashby", "workable", "direct"])
    })
    return enriched
