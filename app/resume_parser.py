"""
Resume parsing utilities for Hireco.
Extracts text from PDF, DOCX, and TXT resume files.
"""
import re
import logging
from pathlib import Path as _Path
from typing import List, Set
logger = logging.getLogger(__name__)
TECHNICAL_SKILLS_PATTERNS = [
    r"\\b(python|javascript|typescript|c\\+\\+|c#|go|rust|swift|kotlin|scala|ruby|php|perl|matlab|dart|elixir|clojure|haskell|lua)\\b",
    r"\\b(html|css|react|angular|vue|svelte|node|express|django|flask|fastapi|spring|laravel|rails|next|nuxt|gatsby|bootstrap|tailwind|sass|less|webpack|vite)\\b",
    r"\\b(sql|mysql|postgresql|mongodb|redis|cassandra|dynamodb|elasticsearch|oracle|sqlite|mariadb|couchdb|neo4j|supabase|firebase)\\b",
    r"\\b(aws|azure|gcp|docker|kubernetes|terraform|ansible|jenkins|nginx|apache|linux|bash|powershell)\\b",
    r"\\b(machine learning|ml|deep learning|ai|tensorflow|pytorch|keras|scikit-learn|pandas|numpy|scipy|jupyter|tableau|power bi|hadoop|spark|kafka|airflow|databricks|bigquery|snowflake)\\b",
]
SKILL_KEYWORDS: Set[str] = set()
for _pattern in TECHNICAL_SKILLS_PATTERNS:
    _skills_in_pattern = re.findall(r"\\b([a-zA-Z][a-zA-Z0-9.#\\+]{1,})\\b", _pattern)
    SKILL_KEYWORDS.update(s.lower() for s in _skills_in_pattern if len(s) > 1)
def extract_text_from_pdf(file_path: str) -> str:
    try:
        import PyPDF2
        text_parts: List[str] = []
        with open(file_path, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            for page in reader.pages:
                try:
                    text_parts.append(page.extract_text() or "")
                except Exception:
                    pass
        return "\\n".join(text_parts)
    except ImportError:
        logger.error("PyPDF2 not installed")
        return ""
    except Exception as e:
        logger.error(f"PDF extraction error: {e}")
        return ""
def extract_text_from_docx(file_path: str) -> str:
    try:
        from docx import Document
        doc = Document(file_path)
        paragraphs: List[str] = []
        for para in doc.paragraphs:
            if para.text.strip():
                paragraphs.append(para.text)
        return "\\n".join(paragraphs)
    except ImportError:
        logger.error("python-docx not installed")
        return ""
    except Exception as e:
        logger.error(f"DOCX extraction error: {e}")
        return ""
def extract_text_from_txt(file_path: str) -> str:
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        logger.error(f"TXT extraction error: {e}")
        return ""
def extract_text(file_path: str) -> str:
    ext = _Path(file_path).suffix.lower()
    if ext == ".pdf":
        return extract_text_from_pdf(file_path)
    elif ext == ".docx":
        return extract_text_from_docx(file_path)
    elif ext == ".txt":
        return extract_text_from_txt(file_path)
    else:
        logger.warning(f"Unsupported file type: {ext}")
        return ""
def extract_skills(text: str) -> List[str]:
    if not text:
        return []
    text_lower = text.lower()
    found_skills: Set[str] = set()
    words = re.findall(r"\\b[a-zA-Z][a-zA-Z0-9.#\\+]{1,}\\b", text_lower)
    for word in words:
        if word in SKILL_KEYWORDS:
            found_skills.add(word)
    return sorted(found_skills)