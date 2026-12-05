"""
Resume parsing utilities for Hireco.
Extracts clean text and high-precision technical skills from PDF, DOCX, and TXT resumes.
"""
import re
import logging
from pathlib import Path as _Path
from typing import List, Dict, Tuple, Optional

logger = logging.getLogger(__name__)

# Canonical Skills Taxonomy: (Canonical Name, Regex Pattern)
SKILL_PATTERNS: List[Tuple[str, str]] = [
    # Languages
    ("Python", r"(?i)(?<!\w)python(?!\w)"),
    ("JavaScript", r"(?i)(?<!\w)(?:javascript|es6|es20\d\d)(?!\w)"),
    ("TypeScript", r"(?i)(?<!\w)typescript(?!\w)"),
    ("C#", r"(?i)(?<!\w)(?:c#|c-sharp|csharp)(?![a-zA-Z0-9#])"),
    ("C++", r"(?i)(?<!\w)(?:c\+\+|cpp)(?![a-zA-Z0-9+])"),
    ("C", r"(?i)(?<![a-zA-Z0-9_])c(?![a-zA-Z0-9_+])(?=\s+(?:programming|developer|language|code))"),
    ("Go", r"(?i)(?<!\w)(?:golang|go\s+programming|go\s+language)(?!\w)|(?<=\busing\s)go(?!\w)"),
    ("Rust", r"(?i)(?<!\w)rust(?!\w)"),
    ("Java", r"(?i)(?<!\w)java(?!\w)(?!\s*script)"),
    ("PHP", r"(?i)(?<!\w)php(?!\w)"),
    ("Ruby", r"(?i)(?<!\w)ruby(?!\w)"),
    ("Kotlin", r"(?i)(?<!\w)kotlin(?!\w)"),
    ("Swift", r"(?i)(?<!\w)swift(?!\w)"),
    ("Scala", r"(?i)(?<!\w)scala(?!\w)"),
    ("R", r"(?i)(?<![a-zA-Z0-9_])r(?=\s+(?:programming|language|scripting|studio))"),
    ("Dart", r"(?i)(?<!\w)dart(?!\w)"),
    ("Solidity", r"(?i)(?<!\w)solidity(?!\w)"),
    ("SQL", r"(?i)(?<!\w)sql(?!\w)"),
    ("HTML5", r"(?i)(?<!\w)html(?:5)?(?!\w)"),
    ("CSS3", r"(?i)(?<!\w)css(?:3)?(?!\w)"),
    ("Bash / Shell", r"(?i)(?<!\w)(?:bash|shell\s+scripting|zsh)(?!\w)"),

    # Frontend Frameworks & Libraries
    ("React", r"(?i)(?<!\w)react(?:\.js|js)?(?!\w)(?!\s*native)"),
    ("React Native", r"(?i)(?<!\w)react\s*native(?!\w)"),
    ("Next.js", r"(?i)(?<!\w)next(?:\.js)?(?!\w)"),
    ("Vue.js", r"(?i)(?<!\w)vue(?:\.js)?(?!\w)"),
    ("Nuxt.js", r"(?i)(?<!\w)nuxt(?:\.js)?(?!\w)"),
    ("Angular", r"(?i)(?<!\w)angular(?:\.js)?(?!\w)"),
    ("Svelte", r"(?i)(?<!\w)svelte(?:\.js)?(?!\w)"),
    ("Tailwind CSS", r"(?i)(?<!\w)tailwind(?:\s*css)?(?!\w)"),
    ("Redux", r"(?i)(?<!\w)redux(?!\w)"),
    ("GraphQL", r"(?i)(?<!\w)graphql(?!\w)"),
    ("Webpack", r"(?i)(?<!\w)webpack(?!\w)"),
    ("Vite", r"(?i)(?<!\w)vite(?!\w)"),

    # Backend Frameworks & Runtimes
    ("Node.js", r"(?i)(?<!\w)node(?:\.js)?(?!\w)"),
    ("Express.js", r"(?i)(?<!\w)express(?:\.js)?(?!\w)"),
    ("FastAPI", r"(?i)(?<!\w)fastapi(?!\w)"),
    ("Django", r"(?i)(?<!\w)django(?!\w)"),
    ("Flask", r"(?i)(?<!\w)flask(?!\w)"),
    ("Spring Boot", r"(?i)(?<!\w)spring\s*boot(?!\w)"),
    (".NET", r"(?i)(?<!\w)(?:\.net|dotnet)(?!\w)"),
    (".NET Core", r"(?i)(?<!\w)(?:\.net\s*core|dotnet\s*core)(?!\w)"),
    ("ASP.NET", r"(?i)(?<!\w)asp\.net(?!\w)"),
    ("Ruby on Rails", r"(?i)(?<!\w)(?:rails|ruby\s+on\s+rails)(?!\w)"),
    ("NestJS", r"(?i)(?<!\w)nestjs(?!\w)"),
    ("REST APIs", r"(?i)(?<!\w)rest(?:ful)?(?:\s*api[s]?)?(?!\w)"),
    ("gRPC", r"(?i)(?<!\w)grpc(?!\w)"),
    ("Microservices", r"(?i)(?<!\w)microservices?(?!\w)"),

    # Databases & Storage
    ("PostgreSQL", r"(?i)(?<!\w)postgre(?:sql)?(?!\w)|(?<!\w)psql(?!\w)"),
    ("MySQL", r"(?i)(?<!\w)mysql(?!\w)"),
    ("MongoDB", r"(?i)(?<!\w)mongo(?:db)?(?!\w)"),
    ("Redis", r"(?i)(?<!\w)redis(?!\w)"),
    ("Elasticsearch", r"(?i)(?<!\w)elastic(?:\s*search)?(?!\w)"),
    ("SQLite", r"(?i)(?<!\w)sqlite(?!\w)"),
    ("Cassandra", r"(?i)(?<!\w)cassandra(?!\w)"),
    ("DynamoDB", r"(?i)(?<!\w)dynamodb(?!\w)"),
    ("Firebase", r"(?i)(?<!\w)firebase(?!\w)"),
    ("Supabase", r"(?i)(?<!\w)supabase(?!\w)"),
    ("Snowflake", r"(?i)(?<!\w)snowflake(?!\w)"),
    ("BigQuery", r"(?i)(?<!\w)bigquery(?!\w)"),
    ("ClickHouse", r"(?i)(?<!\w)clickhouse(?!\w)"),

    # Cloud, DevOps & Infrastructure
    ("AWS", r"(?i)(?<!\w)(?:aws|amazon\s+web\s+services|ec2|s3|lambda)(?!\w)"),
    ("GCP", r"(?i)(?<!\w)(?:gcp|google\s+cloud(?:\s+platform)?)(?!\w)"),
    ("Azure", r"(?i)(?<!\w)(?:azure|microsoft\s+azure)(?!\w)"),
    ("Docker", r"(?i)(?<!\w)docker(?!\w)"),
    ("Kubernetes", r"(?i)(?<!\w)(?:kubernetes|k8s)(?!\w)"),
    ("Terraform", r"(?i)(?<!\w)terraform(?!\w)"),
    ("CI/CD", r"(?i)(?<!\w)(?:ci/cd|ci-cd|continuous\s+integration)(?!\w)"),
    ("GitHub Actions", r"(?i)(?<!\w)github\s*actions(?!\w)"),
    ("GitLab CI", r"(?i)(?<!\w)gitlab\s*ci(?!\w)"),
    ("Jenkins", r"(?i)(?<!\w)jenkins(?!\w)"),
    ("Ansible", r"(?i)(?<!\w)ansible(?!\w)"),
    ("Helm", r"(?i)(?<!\w)helm(?!\w)"),
    ("Linux", r"(?i)(?<!\w)linux(?!\w)"),
    ("Nginx", r"(?i)(?<!\w)nginx(?!\w)"),
    ("Kafka", r"(?i)(?<!\w)kafka(?!\w)"),
    ("RabbitMQ", r"(?i)(?<!\w)rabbitmq(?!\w)"),
    ("Prometheus", r"(?i)(?<!\w)prometheus(?!\w)"),
    ("Grafana", r"(?i)(?<!\w)grafana(?!\w)"),
    ("Datadog", r"(?i)(?<!\w)datadog(?!\w)"),

    # AI, ML & Data Science
    ("Machine Learning", r"(?i)(?<!\w)(?:machine\s+learning|ml)(?!\w)"),
    ("Deep Learning", r"(?i)(?<!\w)deep\s+learning(?!\w)"),
    ("Artificial Intelligence", r"(?i)(?<!\w)(?:artificial\s+intelligence|generative\s+ai|genai)(?!\w)"),
    ("PyTorch", r"(?i)(?<!\w)pytorch(?!\w)"),
    ("TensorFlow", r"(?i)(?<!\w)tensorflow(?!\w)"),
    ("Keras", r"(?i)(?<!\w)keras(?!\w)"),
    ("Scikit-Learn", r"(?i)(?<!\w)(?:scikit-learn|sklearn)(?!\w)"),
    ("LLMs", r"(?i)(?<!\w)(?:llm[s]?|large\s+language\s+model[s]?)(?!\w)"),
    ("NLP", r"(?i)(?<!\w)(?:nlp|natural\s+language\s+processing)(?!\w)"),
    ("Computer Vision", r"(?i)(?<!\w)(?:computer\s+vision|opencv)(?!\w)"),
    ("Pandas", r"(?i)(?<!\w)pandas(?!\w)"),
    ("NumPy", r"(?i)(?<!\w)numpy(?!\w)"),
    ("LangChain", r"(?i)(?<!\w)langchain(?!\w)"),
    ("RAG", r"(?i)(?<!\w)(?:rag|retrieval\s+augmented\s+generation)(?!\w)"),
    ("Spark", r"(?i)(?<!\w)(?:apache\s+spark|spark)(?!\w)"),
    ("dbt", r"(?i)(?<!\w)dbt(?!\w)"),
    ("Airflow", r"(?i)(?<!\w)(?:airflow|apache\s+airflow)(?!\w)"),
    ("CUDA", r"(?i)(?<!\w)cuda(?!\w)"),

    # Mobile
    ("iOS", r"(?i)(?<!\w)ios(?!\w)"),
    ("Android", r"(?i)(?<!\w)android(?!\w)"),
    ("Flutter", r"(?i)(?<!\w)flutter(?!\w)"),
    ("SwiftUI", r"(?i)(?<!\w)swiftui(?!\w)"),
    ("Jetpack Compose", r"(?i)(?<!\w)jetpack\s+compose(?!\w)"),

    # Security & Testing
    ("Cybersecurity", r"(?i)(?<!\w)(?:cybersecurity|infosec|information\s+security)(?!\w)"),
    ("Penetration Testing", r"(?i)(?<!\w)(?:penetration\s+testing|pentest)(?!\w)"),
    ("Playwright", r"(?i)(?<!\w)playwright(?!\w)"),
    ("Cypress", r"(?i)(?<!\w)cypress(?!\w)"),
    ("Selenium", r"(?i)(?<!\w)selenium(?!\w)"),
    ("Jest", r"(?i)(?<!\w)jest(?!\w)"),
    ("Pytest", r"(?i)(?<!\w)pytest(?!\w)"),
    ("DevSecOps", r"(?i)(?<!\w)devsecops(?!\w)"),
    ("OAuth", r"(?i)(?<!\w)oauth(?:2(?:\.0)?)?(?!\w)"),

    # Tools & Design
    ("Git", r"(?i)(?<!\w)git(?!\w)(?!\s*lab)(?!\s*hub)"),
    ("GitHub", r"(?i)(?<!\w)github(?!\w)"),
    ("GitLab", r"(?i)(?<!\w)gitlab(?!\w)"),
    ("Jira", r"(?i)(?<!\w)jira(?!\w)"),
    ("Postman", r"(?i)(?<!\w)postman(?!\w)"),
    ("Figma", r"(?i)(?<!\w)figma(?!\w)")
]

def extract_text_from_pdf(file_path: str) -> str:
    """Extract clean text from PDF using pypdf with PyPDF2 fallback."""
    # 1. Try modern pypdf
    try:
        import pypdf
        text_parts = []
        with open(file_path, "rb") as f:
            reader = pypdf.PdfReader(f)
            for page in reader.pages:
                try:
                    t = page.extract_text()
                    if t:
                        text_parts.append(t)
                except Exception:
                    pass
        res = "\n".join(text_parts)
        if res.strip():
            return res
    except ImportError:
        pass
    except Exception as e:
        logger.warning(f"pypdf extraction issue: {e}")

    # 2. Try PyPDF2
    try:
        import PyPDF2
        text_parts = []
        with open(file_path, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            for page in reader.pages:
                try:
                    t = page.extract_text()
                    if t:
                        text_parts.append(t)
                except Exception:
                    pass
        return "\n".join(text_parts)
    except Exception as e:
        logger.error(f"PDF extraction error: {e}")
        return ""

def extract_text_from_docx(file_path: str) -> str:
    """Extract clean text from DOCX."""
    try:
        from docx import Document
        doc = Document(file_path)
        paragraphs = [para.text for para in doc.paragraphs if para.text.strip()]
        # Also extract from tables if present
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        paragraphs.append(cell.text.strip())
        return "\n".join(paragraphs)
    except ImportError:
        logger.error("python-docx not installed")
        return ""
    except Exception as e:
        logger.error(f"DOCX extraction error: {e}")
        return ""

def extract_text_from_txt(file_path: str) -> str:
    """Extract text from TXT with robust multi-encoding decoding."""
    for enc in ["utf-8", "latin-1", "cp1252"]:
        try:
            with open(file_path, "r", encoding=enc, errors="ignore") as f:
                return f.read()
        except Exception:
            pass
    return ""

def extract_text(file_path: str) -> str:
    ext = _Path(file_path).suffix.lower()
    if ext == ".pdf":
        return extract_text_from_pdf(file_path)
    elif ext in (".docx", ".doc"):
        return extract_text_from_docx(file_path)
    elif ext in (".txt", ".md", ".rtf"):
        return extract_text_from_txt(file_path)
    else:
        logger.warning(f"Unsupported file type: {ext}")
        return ""

def extract_skills(text: str) -> List[str]:
    """High-precision extraction of technical skills from resume text."""
    if not text:
        return []

    found: List[str] = []
    seen = set()

    for canonical_name, pattern in SKILL_PATTERNS:
        if canonical_name in seen:
            continue
        if re.search(pattern, text):
            found.append(canonical_name)
            seen.add(canonical_name)

    return found

# Skill profiles used by infer_candidate_role(); names match the canonical
# names emitted by SKILL_PATTERNS above (compared lowercase).
_ROLE_PROFILE_SKILLS: Dict[str, List[str]] = {
    "ai": [
        "pytorch", "tensorflow", "keras", "scikit-learn", "machine learning",
        "deep learning", "artificial intelligence", "llms", "nlp",
        "computer vision", "langchain", "rag",
    ],
    "cloud": [
        "kubernetes", "docker", "terraform", "aws", "gcp", "azure",
        "ci/cd", "github actions", "gitlab ci", "jenkins", "ansible", "helm",
        "prometheus", "grafana", "datadog", "linux", "nginx",
    ],
    "frontend": [
        "react", "next.js", "vue.js", "nuxt.js", "svelte", "angular",
        "typescript", "tailwind css", "redux", "html5", "css3",
    ],
    "backend": [
        "python", "java", "go", "rust", "c#", "c++", "php", "ruby", "scala",
        "fastapi", "django", "flask", "spring boot", "ruby on rails",
        "node.js", "express.js", "nestjs", ".net", ".net core", "asp.net",
        "rest apis", "grpc", "microservices", "graphql",
        "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "sqlite",
        "cassandra", "dynamodb", "clickhouse", "kafka", "rabbitmq",
    ],
    "mobile": [
        "ios", "android", "swift", "swiftui", "kotlin", "jetpack compose",
        "react native", "flutter", "dart",
    ],
    "security": [
        "cybersecurity", "penetration testing", "devsecops", "oauth",
    ],
}

def infer_candidate_role(skills: List[str]) -> str:
    """Infer candidate primary profile based on extracted skills."""
    skills_lower = {s.lower() for s in skills}
    counts = {
        group: sum(1 for s in group_skills if s in skills_lower)
        for group, group_skills in _ROLE_PROFILE_SKILLS.items()
    }
    ai_count = counts["ai"]
    cloud_count = counts["cloud"]
    frontend_count = counts["frontend"]
    backend_count = counts["backend"]
    mobile_count = counts["mobile"]
    security_count = counts["security"]

    # Specialty profiles must actually DOMINATE the candidate's stack: a
    # backend engineer who lists "PyTorch, LLMs" among a dozen platform
    # skills is still a Backend Engineer, not an AI/ML Engineer.
    general_count = max(frontend_count, backend_count)
    if ai_count >= 2 and ai_count >= general_count:
        return "AI / Machine Learning Engineer"
    if cloud_count >= 2 and cloud_count >= general_count:
        return "Cloud & DevOps / SRE Engineer"
    if mobile_count >= 1 and mobile_count >= general_count:
        return "Mobile Application Engineer"
    if security_count >= 1 and security_count >= general_count:
        return "Cybersecurity Engineer"
    if frontend_count >= 2 and backend_count >= 2:
        return "Senior Fullstack Engineer"
    if frontend_count >= 2:
        return "Frontend Engineer"
    if backend_count >= 2:
        return "Backend Engineer"

    return "Software Engineer"


def parse_resume_file(contents: bytes, filename: str) -> dict:
    """Parse resume bytes into raw text, skills, and inferred role.

    Args:
        contents: Raw file bytes (PDF, DOCX, TXT).
        filename: Original filename used to determine file type.

    Returns:
        Dict with keys: raw_text, skills, inferred_role.
    """
    import tempfile
    import os
    from pathlib import Path as _Path

    ext = _Path(filename).suffix.lower()
    if ext not in (".pdf", ".docx", ".doc", ".txt", ".md", ".rtf"):
        raise ValueError(f"Unsupported file type: {ext}")

    # Write bytes to a temp file so extract_text can read it
    suffix = ext if ext else ".txt"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    try:
        raw_text = extract_text(tmp_path)
        skills = extract_skills(raw_text) if raw_text else []
        inferred_role = infer_candidate_role(skills) if skills else "Software Engineer"
        return {
            "raw_text": raw_text,
            "skills": skills,
            "inferred_role": inferred_role,
        }
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
