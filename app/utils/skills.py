"""Skills extraction utilities for job descriptions."""
import re
from typing import List, Set

# Comprehensive skills database categorized
SKILLS_DB = {
    "programming_languages": [
        "python", "javascript", "typescript", "java", "c++", "c#", "go", "rust",
        "ruby", "php", "swift", "kotlin", "scala", "r", "matlab", "sql", "html",
        "css", "bash", "powershell", "perl", "lua", "dart", "elixir", "clojure",
        "haskell", "f#", "vb.net", "objective-c", "assembly", "cobol", "fortran"
    ],
    "frameworks": [
        "react", "vue", "angular", "svelte", "next.js", "nuxt", "remix", "gatsby",
        "django", "flask", "fastapi", "spring", "spring boot", "express", "nestjs",
        "laravel", "rails", "asp.net", ".net core", "gin", "echo", "fiber",
        "flutter", "react native", "xamarin", "ionic", "electron", "tauri"
    ],
    "databases": [
        "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "cassandra",
        "dynamodb", "sqlite", "oracle", "sql server", "mariadb", "neo4j",
        "influxdb", "timescaledb", "cockroachdb", "fauna", "supabase", "firebase"
    ],
    "cloud_devops": [
        "aws", "azure", "gcp", "google cloud", "docker", "kubernetes", "k8s",
        "terraform", "ansible", "jenkins", "github actions", "gitlab ci", "circleci",
        "argocd", "helm", "prometheus", "grafana", "elk stack", "datadog", "new relic",
        "vagrant", "packer", "consul", "vault", "istio", "linkerd", "envoy"
    ],
    "data_ai": [
        "machine learning", "deep learning", "tensorflow", "pytorch", "keras",
        "scikit-learn", "pandas", "numpy", "spark", "hadoop", "kafka", "airflow",
        "dbt", "snowflake", "bigquery", "redshift", "tableau", "power bi", "looker",
        "nlp", "computer vision", "llm", "langchain", "hugging face", "openai",
        "vector database", "pinecone", "weaviate", "milvus", "rag", "fine-tuning"
    ],
    "tools": [
        "git", "github", "gitlab", "bitbucket", "jira", "confluence", "notion",
        "vs code", "intellij", "pycharm", "vim", "emacs", "postman", "insomnia",
        "figma", "sketch", "adobe xd", "zeplin", "storybook", "jest", "cypress",
        "playwright", "selenium", "pytest", "junit", "mockito", "sonarqube"
    ],
    "soft_skills": [
        "communication", "leadership", "teamwork", "problem solving", "critical thinking",
        "adaptability", "time management", "project management", "agile", "scrum",
        "kanban", "mentoring", "code review", "documentation", "presentation"
    ]
}

# Flatten all skills for quick lookup
ALL_SKILLS: Set[str] = set()
for category_skills in SKILLS_DB.values():
    ALL_SKILLS.update(skill.lower() for skill in category_skills)

# Common aliases/variations
SKILL_ALIASES = {
    "js": "javascript",
    "ts": "typescript",
    "py": "python",
    "k8s": "kubernetes",
    "ml": "machine learning",
    "ai": "machine learning",
    "dl": "deep learning",
    "nlp": "natural language processing",
    "ci/cd": "ci cd",
    "ci cd": "ci cd",
    "rest api": "rest",
    "graphql": "graphql",
    "aws": "aws",
    "gcp": "google cloud",
    "postgres": "postgresql",
    "mongo": "mongodb",
    "es": "elasticsearch",
    "tf": "terraform",
    "k8s": "kubernetes",
}


def extract_skills(text: str, max_skills: int = 20) -> List[str]:
    """
    Extract skills from job description text.
    Returns a list of matched skills (normalized to canonical names).
    """
    if not text:
        return []
    
    text_lower = text.lower()
    found_skills = set()
    
    # Direct skill matching with word boundaries
    for skill in ALL_SKILLS:
        # Use word boundary regex to avoid partial matches
        pattern = r'(?<![a-z0-9+.#])' + re.escape(skill) + r'(?![a-z0-9+.#])'
        if re.search(pattern, text_lower):
            # Normalize via aliases
            canonical = SKILL_ALIASES.get(skill, skill)
            found_skills.add(canonical)
    
    # Also check for versioned skills like "python 3", "java 17", "node.js 18"
    versioned_pattern = r'(?<![a-z0-9])(python|java|node\.js|node|go|rust|php|ruby|\.net|c\+\+|c#)(?:\s+\d+(\.\d+)*)?'
    for match in re.finditer(versioned_pattern, text_lower):
        base_skill = match.group(1)
        canonical = SKILL_ALIASES.get(base_skill, base_skill)
        found_skills.add(canonical)
    
    # Sort by relevance (could be enhanced with frequency counting)
    # For now, return alphabetically for consistency
    result = sorted(found_skills)
    return result[:max_skills]


def categorize_skills(skills: List[str]) -> dict:
    """Group skills by category."""
    result = {cat: [] for cat in SKILLS_DB.keys()}
    result["other"] = []
    
    skill_to_cat = {}
    for cat, cat_skills in SKILLS_DB.items():
        for skill in cat_skills:
            skill_to_cat[skill.lower()] = cat
    
    for skill in skills:
        cat = skill_to_cat.get(skill.lower(), "other")
        result[cat].append(skill)
    
    # Remove empty categories
    return {k: v for k, v in result.items() if v}


def skills_to_string(skills: List[str], separator: str = ", ") -> str:
    """Convert skills list to display string."""
    return separator.join(skills)


def string_to_skills(skills_str: str) -> List[str]:
    """Parse skills string back to list."""
    if not skills_str:
        return []
    return [s.strip() for s in skills_str.split(",") if s.strip()]