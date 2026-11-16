"""Skills extraction utilities for job descriptions - v2.

Improvements over v1:
- Bidirectional alias resolution: "golang" <-> "go", "reactjs" <-> "react",
  "k8s" <-> "kubernetes", etc. (v1 only mapped canonical -> alias).
- Robust word-boundary matching with special handling for C, C++, C#, F#,
  .NET, Go, R and CI/CD tokens (no false "r" / "c" matches).
- Rarity (IDF-style) weights so matchers can value distinctive skills higher.
- Public helpers used by the smart matcher and resume analyser:
    resolve_skill(), matches_in_text(), skill_variants(), skill_rarity(),
    skill_category(), categorize_skills().
"""
import re
from typing import Dict, List, Set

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

# ---------------------------------------------------------------------------
# Bidirectional alias map: canonical -> variants, and alias -> canonical
# ---------------------------------------------------------------------------
SKILL_VARIANTS: Dict[str, List[str]] = {
    "javascript": ["javascript", "js", "es6", "ecmascript"],
    "typescript": ["typescript", "ts"],
    "python": ["python", "py", "python3"],
    "c++": ["c++", "cpp", "c plus plus"],
    "c#": ["c#", "csharp", "c sharp", ".net c#"],
    "f#": ["f#", "fsharp", "f sharp"],
    "go": ["go", "golang", "go lang", "go programming"],
    "r": ["r", "r programming", "r language"],
    "vb.net": ["vb.net", "vbnet", "visual basic"],
    ".net core": [".net core", "dotnet core", "asp.net core"],
    "asp.net": ["asp.net", "aspnet"],
    "react": ["react", "reactjs", "react.js", "react.js"],
    "react native": ["react native", "react-native", "rn"],
    "vue": ["vue", "vuejs", "vue.js", "vue3"],
    "next.js": ["next.js", "nextjs", "next js"],
    "node.js": ["node.js", "nodejs", "node"],
    "express": ["express", "expressjs", "express.js"],
    "nestjs": ["nestjs", "nest.js"],
    "spring boot": ["spring boot", "springboot", "spring-boot"],
    "ruby on rails": ["rails", "ruby on rails"],
    "postgresql": ["postgresql", "postgres", "psql"],
    "mongodb": ["mongodb", "mongo"],
    "elasticsearch": ["elasticsearch", "elastic search", "elastic"],
    "sql server": ["sql server", "mssql", "ms sql"],
    "kubernetes": ["kubernetes", "k8s", "kube"],
    "aws": ["aws", "amazon web services"],
    "gcp": ["gcp", "google cloud", "google cloud platform"],
    "github actions": ["github actions", "gh actions"],
    "gitlab ci": ["gitlab ci", "gitlab-ci"],
    "machine learning": ["machine learning", "ml"],
    "deep learning": ["deep learning", "dl"],
    "nlp": ["nlp", "natural language processing"],
    "computer vision": ["computer vision", "cv", "opencv"],
    "llm": ["llm", "llms", "large language model"],
    "scikit-learn": ["scikit-learn", "sklearn"],
    "hugging face": ["hugging face", "huggingface", "hf"],
    "power bi": ["power bi", "powerbi"],
    "vs code": ["vs code", "vscode", "visual studio code"],
    "ci cd": ["ci cd", "ci/cd", "cicd", "continuous integration"],
    "rest": ["rest", "rest api", "restful"],
    "agile": ["agile", "agile methodology"],
    "html": ["html", "html5"],
    "css": ["css", "css3"],
}

ALIAS_TO_CANONICAL: Dict[str, str] = {}
for _canon, _variants in SKILL_VARIANTS.items():
    for _v in _variants:
        ALIAS_TO_CANONICAL[_v.lower()] = _canon
    ALIAS_TO_CANONICAL.setdefault(_canon, _canon)

# Legacy one-way alias map kept for backward compatibility
SKILL_ALIASES = {alias: canon for alias, canon in ALIAS_TO_CANONICAL.items() if alias != canon}

# ---------------------------------------------------------------------------
# Rarity (IDF-style) weights: distinctive skills count more in matching.
# 1.0 = ubiquitous (python, sql, git...)   2.0 = rare/specialist (rag, k8s...)
# ---------------------------------------------------------------------------
COMMON_SKILLS = {
    "python", "java", "javascript", "sql", "html", "css", "git", "github",
    "react", "node.js", "rest", "agile", "communication", "teamwork",
    "problem solving", "docker", "mysql", "aws", "json",
}
RARE_SKILLS = {
    "rag", "llm", "langchain", "kubernetes", "terraform", "kafka", "spark",
    "airflow", "dbt", "snowflake", "bigquery", "rust", "solidity", "elixir",
    "haskell", "clojure", "fine-tuning", "vector database", "pinecone",
    "weaviate", "milvus", "hugging face", "cassandra", "cockroachdb",
    "istio", "linkerd", "envoy", "argocd", "dagster",
}

_SKILL_CATEGORY: Dict[str, str] = {}
for _cat, _skills in SKILLS_DB.items():
    for _s in _skills:
        _SKILL_CATEGORY[_s] = _cat


def resolve_skill(token: str) -> str:
    """Resolve any skill token/alias to its canonical name."""
    t = (token or "").strip().lower().rstrip("*")
    if not t:
        return ""
    if t in ALIAS_TO_CANONICAL:
        return ALIAS_TO_CANONICAL[t]
    # strip common suffixes: "developer", "engineer", "programming"
    t = re.sub(r"\s+(developer|engineer|programming|language|skills?)$", "", t).strip()
    if t in ALIAS_TO_CANONICAL:
        return ALIAS_TO_CANONICAL[t]
    return t if t in ALL_SKILLS else t


def skill_variants(skill: str) -> List[str]:
    """All textual variants (incl. the canonical) for a canonical skill."""
    canon = resolve_skill(skill)
    variants = SKILL_VARIANTS.get(canon, [canon])
    return list(dict.fromkeys(variants + [canon]))


def _escape(token: str) -> str:
    return re.escape(token.strip().lower())


def _match_regexes(skill: str):
    """Build word-boundary regexes for a skill's variants.

    Special-cases C-like tokens (c, c++, c#, f#, r) and dotted tokens
    (.net, next.js, node.js, vb.net) so they don't match inside words.
    """
    canon = resolve_skill(skill)
    if not canon:
        return []
    out = []
    for v in skill_variants(canon):
        if not v:
            continue
        e = _escape(v)
        if v in ("c", "r", "go"):
            # bare single letters / "go" only in clear contexts
            if v == "go":
                out.append(re.compile(r"(?<![a-z0-9+#.])(?:golang|go(?:\s*(?:lang|programming|developer|engineer)))(?![a-z0-9+#])"))
                out.append(re.compile(r"(?<![a-z0-9+#])(?:using|with|in)\s+go(?![a-z0-9+#])"))
            else:
                out.append(re.compile(r"(?<![a-z0-9+#.])" + e + r"(?=\s*(?:programming|language|developer|scripting|studio))"))
            continue
        # lookbehind: not preceded by letter/digit/+#; ahead: not followed by letter/digit
        # (allowing trailing + or # would break c++ vs c++11 — acceptable trade-off)
        out.append(re.compile(r"(?<![a-z0-9+#])" + e + r"(?![a-z0-9+#]|\s*\d+\.\d)"))
    return out


def matches_in_text(skill: str, text: str) -> bool:
    """True when the skill (any variant) occurs as a standalone token in text."""
    if not skill or not text:
        return False
    low = text.lower()
    for rx in _match_regexes(skill):
        if rx.search(low):
            return True
    return False


def skill_rarity(skill: str) -> float:
    """IDF-style weight: common ~1.0, rare up to 2.0."""
    canon = resolve_skill(skill)
    if canon in RARE_SKILLS:
        return 1.8
    if canon in COMMON_SKILLS:
        return 1.0
    if canon in ALL_SKILLS:
        # longer, more specific names tend to be rarer
        return min(1.6, 1.0 + 0.05 * max(0, len(canon) - 6))
    return 1.4  # unknown skills: mildly distinctive


def skill_category(skill: str) -> str:
    canon = resolve_skill(skill)
    return _SKILL_CATEGORY.get(canon, "other")


def extract_skills(text: str, max_skills: int = 40) -> List[str]:
    """
    Extract skills from job description text.
    Returns a list of canonical skill names, rarest (most distinctive) first.
    """
    if not text:
        return []
    low = text.lower()
    found: Dict[str, float] = {}
    for skill in ALL_SKILLS:
        canon = ALIAS_TO_CANONICAL.get(skill, skill)
        if canon in found:
            continue
        if matches_in_text(skill, low):
            found[canon] = skill_rarity(canon)
    # also catch versioned mentions e.g. "python 3.11", "node 18"
    for match in re.finditer(r"(?<![a-z0-9+#])(python|java|node(?:\.js)?|go|rust|\.net|c\+\+|c#)(?![a-z0-9+#])", low):
        canon = resolve_skill(match.group(1))
        found.setdefault(canon, skill_rarity(canon))
    result = sorted(found, key=lambda s: (-found[s], s))
    return result[:max_skills]


def categorize_skills(skills: List[str]) -> dict:
    """Group skills by category."""
    result = {cat: [] for cat in SKILLS_DB.keys()}
    result["other"] = []

    for skill in skills:
        cat = skill_category(skill)
        result.setdefault(cat, []).append(skill)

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
