"""Advanced Skills Extraction v2 - Hireco.

Enhancements:
- Context-aware skill extraction using NLP patterns
- Skill proficiency inference from context
- Emerging skill detection with trend tracking
- Skill standardization with ontology mapping
- Multi-language support
- Skill co-occurrence graph for recommendations
- Experience level extraction
- Certification detection
"""
from __future__ import annotations

import logging
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.utils.skills import (SKILLS_DB, ALL_SKILLS, SKILL_ALIASES,
                               extract_skills as _extract_skills,
                               categorize_skills as _categorize_skills)

try:
    import spacy
    _SPACY_AVAILABLE = True
except Exception:
    _SPACY_AVAILABLE = False

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extended Skill Ontology
# ---------------------------------------------------------------------------

# Skill categories with hierarchical structure
SKILL_ONTOLOGY = {
    'programming_languages': {
        'parent': 'technology',
        'skills': {
            'python': {'aliases': ['py', 'python3'], 'related': ['django', 'flask', 'fastapi', 'pandas', 'numpy']},
            'javascript': {'aliases': ['js', 'ecmascript'], 'related': ['typescript', 'node.js', 'react', 'vue']},
            'typescript': {'aliases': ['ts'], 'related': ['javascript', 'angular', 'nestjs']},
            'java': {'aliases': ['java8', 'java11', 'java17'], 'related': ['spring', 'spring boot', 'maven', 'gradle']},
            'go': {'aliases': ['golang'], 'related': ['gin', 'echo', 'fiber', 'kubernetes']},
            'rust': {'related': ['tokio', 'actix', 'wasm']},
            'c++': {'aliases': ['cpp', 'cxx'], 'related': ['cmake', 'qt', 'boost']},
            'c#': {'aliases': ['csharp', 'dotnet'], 'related': ['.net', 'asp.net', 'entity framework']},
            'ruby': {'related': ['rails', 'sinatra', 'rspec']},
            'php': {'related': ['laravel', 'symfony', 'composer']},
            'swift': {'related': ['ios', 'swiftui', 'xcode']},
            'kotlin': {'related': ['android', 'spring boot', 'ktor']},
            'scala': {'related': ['spark', 'akka', 'play framework']},
            'r': {'related': ['rstudio', 'tidyverse', 'shiny']},
            'matlab': {'related': ['simulink', 'signal processing']},
            'sql': {'related': ['postgresql', 'mysql', 'sqlite', 'sql server']},
            'html': {'related': ['css', 'javascript', 'dom']},
            'css': {'related': ['html', 'scss', 'tailwind', 'bootstrap']},
            'bash': {'aliases': ['shell', 'sh', 'zsh'], 'related': ['linux', 'scripting']},
            'powershell': {'related': ['windows', 'azure', 'automation']},
        }
    },
    'frameworks': {
        'parent': 'technology',
        'skills': {
            'react': {'related': ['redux', 'next.js', 'hooks', 'jsx']},
            'vue': {'related': ['nuxt', 'vuex', 'composition api']},
            'angular': {'related': ['rxjs', 'angular cli', 'typescript']},
            'svelte': {'related': ['sveltekit']},
            'next.js': {'aliases': ['nextjs'], 'related': ['react', 'vercel', 'ssr']},
            'django': {'related': ['python', 'orm', 'rest framework']},
            'flask': {'related': ['python', 'jinja2', 'sqlalchemy']},
            'fastapi': {'related': ['python', 'pydantic', 'asyncio', 'openapi']},
            'spring boot': {'related': ['java', 'spring', 'maven', 'jpa']},
            'express': {'related': ['node.js', 'middleware', 'rest']},
            'nestjs': {'related': ['typescript', 'node.js', 'decorators']},
            'laravel': {'related': ['php', 'eloquent', 'blade']},
            'rails': {'aliases': ['ruby on rails'], 'related': ['ruby', 'active record']},
            '.net core': {'aliases': ['asp.net core', 'dotnet core'], 'related': ['c#', 'entity framework']},
            'flutter': {'related': ['dart', 'mobile', 'ios', 'android']},
            'react native': {'related': ['react', 'mobile', 'ios', 'android']},
        }
    },
    'databases': {
        'parent': 'technology',
        'skills': {
            'postgresql': {'aliases': ['postgres', 'pg'], 'related': ['sql', 'orm', 'replication']},
            'mysql': {'related': ['sql', 'innodb', 'replication']},
            'mongodb': {'aliases': ['mongo'], 'related': ['nosql', 'aggregation', 'sharding']},
            'redis': {'related': ['caching', 'pub/sub', 'streams']},
            'elasticsearch': {'related': ['search', 'lucene', 'kibana', 'logstash']},
            'cassandra': {'related': ['nosql', 'distributed', 'cql']},
            'dynamodb': {'related': ['aws', 'nosql', 'serverless']},
            'sqlite': {'related': ['sql', 'embedded', 'local']},
            'oracle': {'related': ['sql', 'pl/sql', 'enterprise']},
            'sql server': {'aliases': ['mssql', 'tsql'], 'related': ['microsoft', 't-sql']},
            'mariadb': {'related': ['mysql', 'sql']},
            'neo4j': {'related': ['graph database', 'cypher']},
            'influxdb': {'related': ['time series', 'monitoring']},
            'timescaledb': {'related': ['postgresql', 'time series']},
            'cockroachdb': {'related': ['distributed sql', 'consistency']},
            'supabase': {'related': ['postgresql', 'firebase alternative', 'realtime']},
            'firebase': {'related': ['google', 'realtime', 'firestore']},
        }
    },
    'cloud_devops': {
        'parent': 'technology',
        'skills': {
            'aws': {'related': ['ec2', 's3', 'lambda', 'rds', 'cloudformation']},
            'azure': {'related': ['microsoft', 'functions', 'blob storage']},
            'gcp': {'aliases': ['google cloud'], 'related': ['bigquery', 'cloud run', 'firestore']},
            'docker': {'related': ['containerization', 'dockerfile', 'compose']},
            'kubernetes': {'aliases': ['k8s', 'k3s'], 'related': ['orchestration', 'helm', 'kubectl']},
            'terraform': {'related': ['iac', 'infrastructure as code', 'hcl']},
            'ansible': {'related': ['automation', 'playbook', 'configuration management']},
            'jenkins': {'related': ['ci/cd', 'pipeline', 'automation']},
            'github actions': {'related': ['ci/cd', 'github', 'workflow']},
            'gitlab ci': {'related': ['ci/cd', 'gitlab', 'pipeline']},
            'circleci': {'related': ['ci/cd', 'workflow']},
            'argocd': {'related': ['gitops', 'kubernetes', 'continuous delivery']},
            'helm': {'related': ['kubernetes', 'package manager', 'charts']},
            'prometheus': {'related': ['monitoring', 'metrics', 'alerting']},
            'grafana': {'related': ['visualization', 'dashboards', 'prometheus']},
            'elk stack': {'aliases': ['elastic stack'], 'related': ['logging', 'elasticsearch', 'kibana']},
            'datadog': {'related': ['monitoring', 'apm', 'logs']},
            'new relic': {'related': ['apm', 'observability']},
        }
    },
    'data_ai': {
        'parent': 'technology',
        'skills': {
            'machine learning': {'aliases': ['ml'], 'related': ['scikit-learn', 'model training', 'inference']},
            'deep learning': {'aliases': ['dl'], 'related': ['neural networks', 'backpropagation']},
            'tensorflow': {'related': ['keras', 'google', 'tflite']},
            'pytorch': {'related': ['facebook', 'torchscript', 'onnx']},
            'keras': {'related': ['tensorflow', 'high-level api']},
            'scikit-learn': {'aliases': ['sklearn'], 'related': ['python', 'classical ml']},
            'pandas': {'related': ['data manipulation', 'dataframe', 'python']},
            'numpy': {'related': ['numerical computing', 'arrays', 'python']},
            'spark': {'related': ['big data', 'distributed computing', 'scala', 'pyspark']},
            'hadoop': {'related': ['big data', 'hdfs', 'mapreduce']},
            'kafka': {'related': ['streaming', 'event driven', 'confluent']},
            'airflow': {'related': ['orchestration', 'dag', 'data pipeline']},
            'dbt': {'related': ['data transformation', 'sql', 'analytics engineering']},
            'snowflake': {'related': ['data warehouse', 'cloud', 'sql']},
            'bigquery': {'related': ['gcp', 'data warehouse', 'sql']},
            'redshift': {'related': ['aws', 'data warehouse', 'sql']},
            'tableau': {'related': ['visualization', 'bi', 'dashboards']},
            'power bi': {'related': ['microsoft', 'visualization', 'dax']},
            'looker': {'related': ['google', 'bi', 'lookml']},
            'nlp': {'aliases': ['natural language processing'], 'related': ['transformers', 'bert', 'spacy']},
            'computer vision': {'aliases': ['cv'], 'related': ['opencv', 'image processing', 'cnn']},
            'llm': {'aliases': ['large language model'], 'related': ['gpt', 'bert', 'transformers', 'fine-tuning']},
            'langchain': {'related': ['llm', 'orchestration', 'agents']},
            'hugging face': {'related': ['transformers', 'model hub', 'tokenizers']},
            'openai': {'related': ['gpt', 'api', 'embeddings']},
            'vector database': {'related': ['pinecone', 'weaviate', 'milvus', 'embeddings']},
            'pinecone': {'related': ['vector db', 'managed']},
            'weaviate': {'related': ['vector db', 'graphql']},
            'milvus': {'related': ['vector db', 'open source']},
            'rag': {'aliases': ['retrieval augmented generation'], 'related': ['llm', 'embeddings', 'vector db']},
            'fine-tuning': {'related': ['llm', 'transfer learning', 'peft', 'lora']},
        }
    },
    'tools': {
        'parent': 'technology',
        'skills': {
            'git': {'related': ['version control', 'github', 'gitlab']},
            'github': {'related': ['git', 'ci/cd', 'actions', 'copilot']},
            'gitlab': {'related': ['git', 'ci/cd', 'merge requests']},
            'bitbucket': {'related': ['git', 'atlassian', 'pipelines']},
            'jira': {'related': ['project management', 'agile', 'atlassian']},
            'confluence': {'related': ['documentation', 'atlassian']},
            'notion': {'related': ['documentation', 'wiki', 'productivity']},
            'vs code': {'aliases': ['vscode'], 'related': ['editor', 'extensions', 'debugging']},
            'intellij': {'related': ['ide', 'jetbrains', 'java', 'kotlin']},
            'pycharm': {'related': ['ide', 'jetbrains', 'python']},
            'vim': {'related': ['editor', 'modal', 'terminal']},
            'emacs': {'related': ['editor', 'extensible', 'lisp']},
            'postman': {'related': ['api testing', 'rest', 'collections']},
            'insomnia': {'related': ['api testing', 'rest', 'graphql']},
            'figma': {'related': ['design', 'prototyping', 'collaboration']},
            'sketch': {'related': ['design', 'macos', 'vector']},
            'adobe xd': {'related': ['design', 'prototyping', 'adobe']},
            'storybook': {'related': ['ui components', 'react', 'vue', 'documentation']},
            'jest': {'related': ['testing', 'javascript', 'unit test']},
            'cypress': {'related': ['e2e testing', 'javascript', 'automation']},
            'playwright': {'related': ['e2e testing', 'microsoft', 'cross-browser']},
            'selenium': {'related': ['browser automation', 'testing', 'webdriver']},
            'pytest': {'related': ['testing', 'python', 'fixtures']},
            'junit': {'related': ['testing', 'java', 'unit test']},
            'mockito': {'related': ['mocking', 'java', 'unit test']},
            'sonarqube': {'related': ['code quality', 'static analysis', 'ci/cd']},
        }
    },
    'soft_skills': {
        'parent': 'soft',
        'skills': {
            'communication': {'related': ['presentation', 'writing', 'verbal']},
            'leadership': {'related': ['management', 'mentoring', 'team lead']},
            'teamwork': {'related': ['collaboration', 'cross-functional']},
            'problem solving': {'related': ['analytical', 'critical thinking', 'debugging']},
            'critical thinking': {'related': ['analysis', 'decision making']},
            'adaptability': {'related': ['learning agility', 'flexibility']},
            'time management': {'related': ['prioritization', 'planning']},
            'project management': {'related': ['planning', 'execution', 'delivery']},
            'agile': {'related': ['scrum', 'kanban', 'sprint']},
            'scrum': {'related': ['agile', 'sprint', 'ceremonies']},
            'kanban': {'related': ['agile', 'flow', 'wip limits']},
            'mentoring': {'related': ['coaching', 'knowledge sharing']},
            'code review': {'related': ['quality', 'best practices', 'feedback']},
            'documentation': {'related': ['technical writing', 'readme', 'api docs']},
            'presentation': {'related': ['public speaking', 'communication', 'storytelling']},
        }
    },
}

# Flatten ontology for quick lookup
ONTOLOGY_FLAT = {}
for category, data in SKILL_ONTOLOGY.items():
    for skill, info in data['skills'].items():
        ONTOLOGY_FLAT[skill.lower()] = {
            'category': category,
            'parent_category': data['parent'],
            'aliases': info.get('aliases', []),
            'related': info.get('related', []),
        }
        for alias in info.get('aliases', []):
            ONTOLOGY_FLAT[alias.lower()] = ONTOLOGY_FLAT[skill.lower()]

# Proficiency indicators
PROFICIENCY_PATTERNS = {
    'expert': [
        r'\b(expert|advanced|deep|extensive|mastery|architect|lead)\s+(knowledge|experience|proficiency)\s+(in|of|with)\s+',
        r'\b(5\+|6\+|7\+|8\+|9\+|10\+)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with)\s+',
        r'\b(senior|principal|staff|lead|architect)\s+.*\b(expert|deep|advanced)\b',
    ],
    'proficient': [
        r'\b(proficient|strong|solid|good|hands.?on)\s+(knowledge|experience|skills?)\s+(in|of|with)\s+',
        r'\b(3\+|4\+)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with)\s+',
        r'\b(mid.?level|intermediate)\s+.*\b(knowledge|experience)\b',
    ],
    'familiar': [
        r'\b(familiar|basic|working|some|exposure)\s+(knowledge|experience|understanding)\s+(of|with)\s+',
        r'\b(1\+|2\+)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with)\s+',
        r'\b(junior|entry.?level)\s+.*\b(knowledge|experience)\b',
        r'\b(nice to have|plus|bonus|preferred)\b.*\b',
    ],
}

# Certification patterns
CERTIFICATION_PATTERNS = [
    r'\b(aws\s+(certified|certification)|azure\s+(certified|certification)|gcp\s+(certified|certification))\b',
    r'\b(ckad|cka|ckf)\b',
    r'\b(pmp|scrum master|csm|psm)\b',
    r'\b(comptia|security\+|network\+|a\+)\b',
    r'\b(cissp|ceh|oscp)\b',
    r'\b(oracle\s+certified|microsoft\s+certified|google\s+certified)\b',
    r'\b(tensorflow\s+developer|pytorch\s+certified)\b',
]

# Experience extraction patterns
EXPERIENCE_PATTERNS = [
    r'(\d+\+?)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with|using)\s+([a-zA-Z0-9\+\.#\s]+)',
    r'(\d+)\s*-\s*(\d+)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with|using)\s+([a-zA-Z0-9\+\.#\s]+)',
    r'(minimum|min|at least)\s+(\d+)\s*years?\s+(of\s+)?(experience|exp)\s+(in|with|using)\s+([a-zA-Z0-9\+\.#\s]+)',
]

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class ExtractedSkill:
    name: str
    canonical_name: str
    category: str
    confidence: float
    proficiency: str  # 'expert', 'proficient', 'familiar', 'unknown'
    years_experience: Optional[float] = None
    context: str = ''
    is_certification: bool = False
    related_skills: List[str] = field(default_factory=list)


def _normalize_skill_name(skill: str) -> str:
    """Normalize skill name using aliases."""
    skill_lower = skill.lower().strip()
    return SKILL_ALIASES.get(skill_lower, skill_lower)


def _get_skill_info(skill: str) -> Dict:
    """Get ontology info for a skill."""
    return ONTOLOGY_FLAT.get(skill.lower(), {'category': 'other', 'parent_category': 'other', 'aliases': [], 'related': []})


def _detect_proficiency(text: str, skill: str) -> Tuple[str, Optional[float]]:
    """Detect proficiency level and years of experience for a skill in text."""
    text_lower = text.lower()
    skill_lower = skill.lower()
    
    # Find skill context (sentence/window around skill)
    skill_pos = text_lower.find(skill_lower)
    if skill_pos == -1:
        return 'unknown', None
    
    # Extract surrounding context (200 chars)
    start = max(0, skill_pos - 100)
    end = min(len(text_lower), skill_pos + len(skill_lower) + 100)
    context = text_lower[start:end]
    
    # Check proficiency patterns
    for level, patterns in PROFICIENCY_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, context):
                return level, None
    
    # Check for explicit years
    for pattern in EXPERIENCE_PATTERNS:
        matches = re.finditer(pattern, text_lower)
        for match in matches:
            groups = match.groups()
            if skill_lower in groups[-1].lower():
                if len(groups) >= 2 and groups[1]:
                    # Range pattern
                    try:
                        return 'proficient', (float(groups[0]) + float(groups[1])) / 2
                    except (ValueError, IndexError):
                        pass
                else:
                    try:
                        return 'proficient', float(groups[0])
                    except (ValueError, IndexError):
                        pass
    
    return 'unknown', None


def _detect_certifications(text: str) -> List[str]:
    """Detect certifications mentioned in text."""
    certs = []
    text_lower = text.lower()
    for pattern in CERTIFICATION_PATTERNS:
        matches = re.finditer(pattern, text_lower)
        for match in matches:
            certs.append(match.group(0))
    return certs

# ---------------------------------------------------------------------------
# Main Extraction Functions
# ---------------------------------------------------------------------------


def extract_skills_v2(text: str, max_skills: int = 30, include_proficiency: bool = True) -> List[ExtractedSkill]:
    """Advanced skill extraction with proficiency and context."""
    if not text:
        return []
    
    text_lower = text.lower()
    found_skills = {}
    
    # Direct skill matching with word boundaries
    for skill in ALL_SKILLS:
        pattern = r'(?<![a-z0-9+.#])' + re.escape(skill) + r'(?![a-z0-9+.#])'
        matches = list(re.finditer(pattern, text_lower))
        if matches:
            canonical = _normalize_skill_name(skill)
            info = _get_skill_info(canonical)
            
            # Use first match for context
            match = matches[0]
            context_start = max(0, match.start() - 100)
            context_end = min(len(text_lower), match.end() + 100)
            context = text_lower[context_start:context_end]
            
            proficiency = 'unknown'
            years_exp = None
            if include_proficiency:
                proficiency, years_exp = _detect_proficiency(text, skill)
            
            is_cert = any(cert in context for cert in _detect_certifications(text))
            
            found_skills[canonical] = ExtractedSkill(
                name=skill,
                canonical_name=canonical,
                category=info['category'],
                confidence=0.9,  # high for direct matches
                proficiency=proficiency,
                years_experience=years_exp,
                context=context,
                is_certification=is_cert,
                related_skills=info.get('related', [])[:5]
            )
    
    # Versioned skills (e.g., "Python 3.9", "Java 17")
    versioned_pattern = r'(?<![a-z0-9])(python|java|node\.js|node|go|rust|php|ruby|\.net|c\+\+|c#)(?:\s+(\d+(?:\.\d+)*))?'
    for match in re.finditer(versioned_pattern, text_lower):
        base_skill = match.group(1)
        version = match.group(2)
        canonical = _normalize_skill_name(base_skill)
        
        if canonical not in found_skills:
            info = _get_skill_info(canonical)
            found_skills[canonical] = ExtractedSkill(
                name=f"{base_skill} {version}" if version else base_skill,
                canonical_name=canonical,
                category=info['category'],
                confidence=0.85,
                proficiency='unknown',
                years_experience=None,
                context='',
                is_certification=False,
                related_skills=info.get('related', [])[:5]
            )
    
    # Sort by confidence, then by proficiency (expert > proficient > familiar > unknown)
    proficiency_order = {'expert': 3, 'proficient': 2, 'familiar': 1, 'unknown': 0}
    sorted_skills = sorted(found_skills.values(),
                          key=lambda s: (s.confidence, proficiency_order.get(s.proficiency, 0)),
                          reverse=True)
    
    return sorted_skills[:max_skills]


def extract_skills_simple(text: str, max_skills: int = 20) -> List[str]:
    """Backward compatible simple extraction returning list of strings."""
    skills = extract_skills_v2(text, max_skills=max_skills, include_proficiency=False)
    return [s.canonical_name for s in skills]


def categorize_skills_v2(skills: List[ExtractedSkill]) -> Dict[str, List[ExtractedSkill]]:
    """Group extracted skills by category with proficiency info."""
    result = defaultdict(list)
    for skill in skills:
        result[skill.category].append(skill)
    return dict(result)


def get_skill_recommendations(skills: List[str], top_k: int = 10) -> List[Tuple[str, float]]:
    """Recommend related skills based on co-occurrence."""
    # Build co-occurrence from ontology
    recommendations = Counter()
    
    for skill in skills:
        skill_lower = skill.lower()
        info = _get_skill_info(skill_lower)
        for related in info.get('related', []):
            if related.lower() not in [s.lower() for s in skills]:
                recommendations[related] += 1
    
    # Also check category siblings
    for skill in skills:
        skill_lower = skill.lower()
        info = _get_skill_info(skill_lower)
        category = info['category']
        # Add other skills from same category
        if category in SKILL_ONTOLOGY:
            for cat_skill in SKILL_ONTOLOGY[category]['skills']:
                if cat_skill.lower() not in [s.lower() for s in skills]:
                    recommendations[cat_skill] += 0.5
    
    return recommendations.most_common(top_k)


def extract_experience_requirements(text: str) -> Dict[str, Any]:
    """Extract experience requirements from job description."""
    result = {
        'total_years': None,
        'skill_specific': {},  # skill -> years
        'seniority_level': None,
    }
    
    text_lower = text.lower()
    
    # Overall experience
    overall_patterns = [
        r'(\d+)\s*\+?\s*years?\s+(of\s+)?(experience|exp)\b',
        r'(minimum|min|at least)\s+(\d+)\s*years?',
        r'(\d+)\s*-\s*(\d+)\s*years?',
    ]
    
    for pattern in overall_patterns:
        match = re.search(pattern, text_lower)
        if match:
            groups = match.groups()
            try:
                if len(groups) >= 2 and groups[1] and groups[1].isdigit():
                    result['total_years'] = (int(groups[0]) + int(groups[1])) / 2
                else:
                    result['total_years'] = int(groups[0])
                break
            except (ValueError, IndexError):
                pass
    
    # Skill-specific experience
    for pattern in EXPERIENCE_PATTERNS:
        matches = re.finditer(pattern, text_lower)
        for match in matches:
            groups = match.groups()
            if len(groups) >= 5:
                skill = groups[-1].strip()
                try:
                    years = float(groups[0])
                    result['skill_specific'][skill] = years
                except (ValueError, IndexError):
                    pass
    
    # Seniority level
    seniority_keywords = {
        'intern': ['intern', 'internship', 'trainee'],
        'junior': ['junior', 'jr', 'entry', 'entry.level', 'associate', '0-2', '0-1'],
        'mid': ['mid', 'intermediate', '2-4', '3-5'],
        'senior': ['senior', 'sr', 'lead', '5\+', '5-7', '6-8'],
        'staff': ['staff', 'principal', 'architect', '8\+', '10\+'],
    }
    
    for level, keywords in seniority_keywords.items():
        for kw in keywords:
            if re.search(r'\b' + re.escape(kw) + r'\b', text_lower):
                result['seniority_level'] = level
                break
        if result['seniority_level']:
            break
    
    return result


def skills_to_string_v2(skills: List[ExtractedSkill], separator: str = ", ",
                        include_proficiency: bool = True) -> str:
    """Convert extracted skills to display string."""
    parts = []
    for skill in skills:
        if include_proficiency and skill.proficiency != 'unknown':
            parts.append(f"{skill.canonical_name} ({skill.proficiency})")
        else:
            parts.append(skill.canonical_name)
    return separator.join(parts)


def string_to_skills_v2(skills_str: str) -> List[ExtractedSkill]:
    """Parse skill string back to ExtractedSkill objects."""
    if not skills_str:
        return []
    
    skills = []
    for part in skills_str.split(','):
        part = part.strip()
        # Check for proficiency in parentheses
        prof_match = re.match(r'^(.+?)\s*\((expert|proficient|familiar)\)$', part)
        if prof_match:
            name = prof_match.group(1).strip()
            proficiency = prof_match.group(2)
        else:
            name = part
            proficiency = 'unknown'
        
        canonical = _normalize_skill_name(name)
        info = _get_skill_info(canonical)
        skills.append(ExtractedSkill(
            name=name,
            canonical_name=canonical,
            category=info['category'],
            confidence=1.0,
            proficiency=proficiency,
        ))
    
    return skills


# ---------------------------------------------------------------------------
# Skill Trend Tracking (for emerging skills)
# ---------------------------------------------------------------------------

class SkillTrendTracker:
    """Track skill mention frequency over time for trend detection."""
    
    def __init__(self, window_days: int = 30):
        self.window_days = window_days
        self.mentions: Dict[str, List[Tuple[float, int]]] = defaultdict(list)  # skill -> [(timestamp, count)]
        self._lock = threading.Lock()
    
    def record_mentions(self, skills: List[str], timestamp: float = None):
        """Record skill mentions from a job posting."""
        if timestamp is None:
            timestamp = time.time()
        
        skill_counts = Counter(s.lower() for s in skills)
        
        with self._lock:
            for skill, count in skill_counts.items():
                self.mentions[skill].append((timestamp, count))
                # Prune old entries
                cutoff = timestamp - self.window_days * 86400
                self.mentions[skill] = [(ts, c) for ts, c in self.mentions[skill] if ts > cutoff]
    
    def get_trending_skills(self, top_k: int = 20, min_mentions: int = 5) -> List[Tuple[str, float]]:
        """Get trending skills by growth rate."""
        with self._lock:
            now = time.time()
            midpoint = now - self.window_days * 86400 / 2
            
            trends = []
            for skill, mentions in self.mentions.items():
                if not mentions:
                    continue
                
                # Split into first half and second half
                first_half = sum(c for ts, c in mentions if ts < midpoint)
                second_half = sum(c for ts, c in mentions if ts >= midpoint)
                
                if first_half + second_half < min_mentions:
                    continue
                
                # Growth rate
                if first_half > 0:
                    growth = (second_half - first_half) / first_half
                else:
                    growth = float('inf') if second_half > 0 else 0
                
                trends.append((skill, growth, first_half + second_half))
            
            # Sort by growth, then by total mentions
            trends.sort(key=lambda x: (-x[1], -x[2]))
            return [(skill, growth) for skill, growth, _ in trends[:top_k]]
    
    def get_skill_velocity(self, skill: str) -> float:
        """Get velocity (mentions per day) for a skill."""
        with self._lock:
            mentions = self.mentions.get(skill.lower(), [])
            if not mentions:
                return 0.0
            total = sum(c for _, c in mentions)
            return total / self.window_days

import time  # for SkillTrendTracker

# Global trend tracker
_trend_tracker = SkillTrendTracker()

def get_trend_tracker() -> SkillTrendTracker:
    return _trend_tracker
