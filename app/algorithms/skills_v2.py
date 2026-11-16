"""Advanced Skills Extraction & Proficiency Inference - Hireco Algorithms v3.

Extends the basic skill normalization with:
1. Multi-source skill extraction (title, description, requirements, benefits)
2. Skill proficiency inference from context (years, keywords, project complexity)
3. Skill co-occurrence graph for related skill expansion
4. Skill ontology with categories, aliases, and IDF weights
5. Emerging skill detection from job market trends
"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extended Skill Ontology
# ---------------------------------------------------------------------------

# Skill categories for structured extraction
SKILL_CATEGORIES = {
    'programming_languages': {
        'python', 'java', 'javascript', 'typescript', 'go', 'rust', 'c++', 'c#',
        'ruby', 'php', 'swift', 'kotlin', 'scala', 'r', 'matlab', 'julia',
        'perl', 'shell', 'bash', 'powershell', 'dart', 'lua', 'haskell',
        'clojure', 'elixir', 'erlang', 'f#', 'vb.net', 'objective-c', 'cobol',
        'fortran', 'ada', 'pascal', 'delphi', 'groovy', 'solidity', 'move',
        'cairo', 'vyper', 'zig', 'nim', 'crystal', 'odin', 'v', 'carbon'
    },
    'frontend': {
        'react', 'vue', 'angular', 'svelte', 'next.js', 'nuxt', 'remix',
        'gatsby', 'astro', 'qwik', 'solid', 'lit', 'alpine', 'htmx',
        'jquery', 'backbone', 'ember', 'polymer', 'stencil', 'webpack',
        'vite', 'rollup', 'esbuild', 'turbo', 'babel', 'typescript', 'sass',
        'less', 'styled-components', 'emotion', 'tailwind', 'bootstrap',
        'material-ui', 'antd', 'chakra', 'radix', 'headless ui', 'shadcn',
        'framer motion', 'gsap', 'three.js', 'webgl', 'canvas', 'svg',
        'webpack', 'parcel', 'snowpack', 'pnpm', 'yarn', 'npm', 'bun'
    },
    'backend': {
        'node.js', 'express', 'fastify', 'koa', 'hono', 'elysia',
        'django', 'flask', 'fastapi', 'starlette', 'quart', 'sanic',
        'spring', 'spring boot', 'quarkus', 'micronaut', 'vert.x',
        'asp.net', 'asp.net core', 'gin', 'echo', 'fiber', 'chi',
        'actix', 'rocket', 'axum', 'warp', 'tide', 'phy', 'oak',
        'laravel', 'symfony', 'codeigniter', 'cakephp', 'yii',
        'rails', 'sinatra', 'hanami', 'phoenix', 'plug', 'cowboy',
        'graphql', 'rest', 'grpc', 'trpc', 'apollo', 'relay', 'urql',
        'websockets', 'socket.io', 'signalr', 'pusher', 'ably',
        'redis', 'memcached', 'rabbitmq', 'kafka', 'pulsar', 'nats',
        'celery', 'rq', 'dramatiq', 'bull', 'agenda', 'sidekiq',
        'elasticsearch', 'opensearch', 'solr', 'meilisearch', 'typesense'
    },
    'databases': {
        'postgresql', 'mysql', 'sqlite', 'mariadb', 'oracle', 'sql server',
        'mongodb', 'cassandra', 'dynamodb', 'redis', 'couchbase', 'neo4j',
        'elasticsearch', 'clickhouse', 'timescale', 'influxdb', 'questdb',
        'cockroachdb', 'yugabyte', 'spanner', 'cosmos db', 'firestore',
        'realtime database', 'supabase', 'planetscale', 'neon', 'turso',
        'prisma', 'drizzle', 'sqlalchemy', 'django orm', 'entity framework',
        'hibernate', 'mybatis', 'jpa', 'gorm', 'xorm', 'beego orm'
    },
    'cloud_devops': {
        'aws', 'azure', 'gcp', 'google cloud', 'digitalocean', 'linode',
        'vultr', 'hetzner', 'scaleway', 'ovh', 'oracle cloud', 'ibm cloud',
        'kubernetes', 'k8s', 'eks', 'aks', 'gke', 'openshift', 'rancher',
        'docker', 'podman', 'containerd', 'buildah', 'kaniko', 'buildkit',
        'terraform', 'pulumi', 'crossplane', 'ansible', 'chef', 'puppet',
        'saltstack', 'helm', 'kustomize', 'argocd', 'flux', 'tekton',
        'github actions', 'gitlab ci', 'jenkins', 'circleci', 'travis',
        'buildkite', 'drone', 'woodpecker', 'concourse', 'spinnaker',
        'prometheus', 'grafana', 'datadog', 'new relic', 'elastic', 'splunk',
        'loki', 'tempo', 'jaeger', 'zipkin', 'otel', 'open telemetry',
        'nginx', 'traefik', 'caddy', 'envoy', 'istio', 'linkerd', 'consul',
        'vault', 'nomad', 'packer', 'vagrant', 'terragrunt', 'atlantis'
    },
    'data_ai_ml': {
        'pandas', 'numpy', 'scipy', 'scikit-learn', 'xgboost', 'lightgbm',
        'catboost', 'tensorflow', 'pytorch', 'jax', 'flax', 'haiku',
        'keras', 'fastai', 'hugging face', 'transformers', 'datasets',
        'accelerate', 'peft', 'trl', 'langchain', 'llamaindex', 'haystack',
        'mlflow', 'weights & biases', 'wandb', 'neptune', 'comet', 'clearml',
        'dvc', 'kubeflow', 'airflow', 'prefect', 'dagster', 'luigi',
        'spark', 'flink', 'beam', 'ray', 'dask', 'polars', 'duckdb',
        'trino', 'presto', 'hive', 'hadoop', 'kafka', 'pulsar', 'flink',
        'dbt', 'airbyte', 'fivetran', 'stitch', 'melanox', 'kafka connect',
        'great expectations', 'soda', 'elementary', 'datafold', 'metaplane',
        'llm', 'gpt', 'claude', 'gemini', 'llama', 'mistral', 'mixtral',
        'embedding', 'vector database', 'pinecone', 'weaviate', 'milvus',
        'qdrant', 'chroma', 'faiss', 'annoy', 'hnsw', 'rag', 'fine-tuning',
        'rlhf', 'dpo', 'ppo', 'lora', 'qlora', 'adalora', 'prefix tuning'
    },
    'mobile': {
        'ios', 'android', 'swift', 'kotlin', 'objective-c', 'java',
        'react native', 'flutter', 'xamarin', 'ionic', 'capacitor',
        'expo', 'eas', 'fastlane', 'gradle', 'cocoapods', 'spm',
        'swiftui', 'uikit', 'compose', 'jetpack compose', 'room',
        'realm', 'sqlite', 'core data', 'firebase', 'supabase',
        'app store', 'play store', 'testflight', 'internal testing'
    },
    'testing': {
        'jest', 'vitest', 'mocha', 'jasmine', 'cypress', 'playwright',
        'puppeteer', 'selenium', 'webdriverio', 'testcafe', 'nightwatch',
        'pytest', 'unittest', 'nose', 'tox', 'hypothesis', 'factory boy',
        'junit', 'testng', 'mockito', 'mockk', 'powermock', 'arquillian',
        'espresso', 'uiautomator', 'robolectric', 'detox', 'appium',
        'k6', 'locust', 'gatling', 'jmeter', 'vegeta', 'wrk', 'hey',
        'contract testing', 'pact', 'spring cloud contract', 'postman',
        'newman', 'insomnia', 'hoppscotch', 'bruno', 'yaak'
    },
    'security': {
        'oauth', 'oidc', 'saml', 'jwt', 'jwe', 'jwk', 'pkce',
        'auth0', 'okta', 'keycloak', 'fusionauth', 'clerk', 'supabase auth',
        'firebase auth', 'nextauth', 'auth.js', 'lucia', 'better-auth',
        'owasp', 'sast', 'dast', 'iast', 'sca', 'dependency scanning',
        'secret scanning', 'semgrep', 'codeql', 'sonarqube', 'checkmarx',
        'veracode', 'snyk', 'dependabot', 'renovate', 'trivy', 'grype',
        'cosign', 'sigstore', 'rekor', 'fulcio', 'ctlog', 'sbom', 'spdx',
        'cyclonedx', 'slsa', 'provenance', 'attestation', 'in-toto'
    },
}

# Build flat skill set
ALL_KNOWN_SKILLS = set()
for cat_skills in SKILL_CATEGORIES.values():
    ALL_KNOWN_SKILLS.update(cat_skills)

# Skill aliases (expanded from matcher)
SKILL_ALIAS_MAP = {
    # Programming languages
    'js': 'javascript', 'ts': 'typescript', 'py': 'python', 'rb': 'ruby',
    'go': 'go', 'golang': 'go', 'csharp': 'c#', 'cpp': 'c++', 'cplusplus': 'c++',
    'fsharp': 'f#', 'vb': 'vb.net', 'vbnet': 'vb.net',
    
    # Frontend
    'reactjs': 'react', 'react.js': 'react', 'vuejs': 'vue', 'vue.js': 'vue',
    'nextjs': 'next.js', 'next.js': 'next.js', 'nuxtjs': 'nuxt', 'nuxt.js': 'nuxt',
    'sveltekit': 'svelte', 'remix.run': 'remix', 'gatsbyjs': 'gatsby',
    'tailwindcss': 'tailwind', 'tailwind css': 'tailwind', 'styled': 'styled-components',
    'mui': 'material-ui', 'material ui': 'material-ui', 'ant design': 'antd',
    
    # Backend
    'nodejs': 'node.js', 'node.js': 'node.js', 'expressjs': 'express',
    'fastapi': 'fastapi', 'django-rest-framework': 'django', 'drf': 'django',
    'springboot': 'spring boot', 'spring-boot': 'spring boot', 'aspnetcore': 'asp.net core',
    'gin-gonic': 'gin', 'echo-framework': 'echo', 'fiber-go': 'fiber',
    'actix-web': 'actix', 'rocket-rs': 'rocket', 'axum-rs': 'axum',
    
    # Databases
    'postgres': 'postgresql', 'psql': 'postgresql', 'mysql': 'mysql',
    'mongo': 'mongodb', 'dynamo': 'dynamodb', 'cassandra': 'cassandra',
    'redis': 'redis', 'elastic': 'elasticsearch', 'es': 'elasticsearch',
    'clickhouse': 'clickhouse', 'timescaledb': 'timescale', 'influx': 'influxdb',
    
    # Cloud
    'amazon web services': 'aws', 'google cloud platform': 'gcp', 'azure': 'azure',
    'k8s': 'kubernetes', 'kube': 'kubernetes', 'tf': 'terraform', 'iac': 'terraform',
    'ci/cd': 'github actions', 'cicd': 'github actions',
    
    # Data/ML
    'sklearn': 'scikit-learn', 'sklearn': 'scikit-learn', 'xgb': 'xgboost',
    'lgbm': 'lightgbm', 'catboost': 'catboost', 'tf': 'tensorflow',
    'torch': 'pytorch', 'hf': 'hugging face', 'huggingface': 'hugging face',
    'llm': 'llm', 'genai': 'llm', 'generative ai': 'llm', 'rag': 'rag',
    'vector db': 'vector database', 'vectordb': 'vector database',
    
    # Mobile
    'rn': 'react native', 'react-native': 'react native', 'flutter': 'flutter',
    'swiftui': 'swiftui', 'jetpack compose': 'compose',
    
    # Testing
    'e2e': 'cypress', 'e2e testing': 'cypress', 'unit testing': 'jest',
    'integration testing': 'pytest', 'load testing': 'k6',
    
    # Common abbreviations
    'api': 'rest', 'graphql': 'graphql', 'grpc': 'grpc', 'ws': 'websockets',
    'mq': 'rabbitmq', 'ci': 'github actions', 'cd': 'github actions',
    'ml': 'machine learning', 'ai': 'machine learning', 'dl': 'deep learning',
    'nlp': 'natural language processing', 'cv': 'computer vision',
}

# Proficiency indicators
PROFICIENCY_KEYWORDS = {
    'expert': ['expert', 'mastery', 'deep expertise', 'authority', 'thought leader',
               'architect', 'principal', 'staff', 'fellow', 'distinguished',
               '10+ years', '15+ years', '20+ years'],
    'advanced': ['advanced', 'senior', 'lead', 'proficient', 'strong', 'solid',
                 'extensive', 'comprehensive', 'in-depth', '5+ years', '7+ years',
                 '8+ years', 'deep knowledge', 'hands-on'],
    'intermediate': ['intermediate', 'mid-level', 'mid level', 'experience with',
                     'working knowledge', 'practical experience', '2+ years',
                     '3+ years', '4+ years', 'familiar', 'comfortable'],
    'beginner': ['beginner', 'junior', 'entry', 'basic', 'fundamental', 'learning',
                 'exposure to', 'awareness of', 'introductory', '0-2 years',
                 '1+ year', 'recent graduate', 'new grad'],
}

# Compute IDF weights for skills (inverse document frequency approximation)
# Rare/specialist skills get higher weight. Skills that appear in most tech
# postings (python, sql, git, react...) get low weight.
UBIQUITOUS_SKILLS = {
    'python', 'java', 'javascript', 'sql', 'html', 'css', 'git', 'github',
    'react', 'node.js', 'rest', 'docker', 'aws', 'mysql', 'agile', 'jest',
    'typescript', 'api', 'linux',
}
RARE_SKILLS = {
    'rag', 'llm', 'langchain', 'llamaindex', 'kubernetes', 'terraform',
    'kafka', 'spark', 'airflow', 'dbt', 'snowflake', 'bigquery', 'rust',
    'solidity', 'elixir', 'haskell', 'clojure', 'fine-tuning', 'rlhf',
    'lora', 'qlora', 'vector database', 'pinecone', 'weaviate', 'milvus',
    'qdrant', 'faiss', 'hugging face', 'cassandra', 'cockroachdb',
    'istio', 'linkerd', 'envoy', 'argocd', 'dagster', 'quarkus',
}

SKILL_IDF = {}
for skill in ALL_KNOWN_SKILLS:
    if skill in RARE_SKILLS:
        SKILL_IDF[skill] = 1.8
    elif skill in UBIQUITOUS_SKILLS:
        SKILL_IDF[skill] = 1.0
    else:
        # longer, more specific names tend to be rarer
        SKILL_IDF[skill] = round(min(1.6, 1.0 + 0.05 * max(0, len(skill) - 6)), 3)

# Build final ontology with metadata
SKILL_ONTOLOGY = {}
for category, skills in SKILL_CATEGORIES.items():
    for skill in skills:
        SKILL_ONTOLOGY[skill] = {
            'category': category,
            'idf': SKILL_IDF.get(skill, 1.0),
            'aliases': [a for a, c in SKILL_ALIAS_MAP.items() if c == skill],
        }

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class ExtractedSkill:
    """Skill with metadata."""
    name: str
    normalized: str
    category: str
    confidence: float
    proficiency: str  # 'expert', 'advanced', 'intermediate', 'beginner'
    proficiency_score: float  # 0-1
    source: str  # 'title', 'description', 'requirements', 'skills_list'
    context_snippet: str = ''


def normalize_skill(skill: str) -> str:
    """Normalize skill using alias map (safe, word-boundary aware)."""
    if not skill:
        return ''
    skill_lower = skill.strip().lower().rstrip('*').strip()
    if not skill_lower:
        return ''
    # Direct alias match
    if skill_lower in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[skill_lower]
    # Exact known skill
    if skill_lower in ALL_KNOWN_SKILLS:
        return skill_lower
    # Safe containment: only for tokens >= 4 chars, and only when the skill
    # appears as a whole word inside the token (or vice versa). This avoids
    # single letters like 'r' or 'c' hijacking unrelated tokens.
    if len(skill_lower) >= 4:
        for alias, canonical in SKILL_ALIAS_MAP.items():
            if len(alias) >= 4 and (re.search(rf'\b{re.escape(alias)}\b', skill_lower)
                                    or re.search(rf'\b{re.escape(skill_lower)}\b', alias)):
                return canonical
        for known in ALL_KNOWN_SKILLS:
            if len(known) >= 4 and re.search(rf'\b{re.escape(known)}\b', skill_lower):
                return known
    return skill_lower


def extract_skills_from_text(text: str, source: str = 'description') -> List[ExtractedSkill]:
    """Extract skills from free text with context awareness."""
    if not text:
        return []
    
    text_lower = text.lower()
    found_skills = []
    
    # 1. Direct known skill matches (longest first to avoid partial matches)
    sorted_skills = sorted(ALL_KNOWN_SKILLS, key=len, reverse=True)
    
    for skill in sorted_skills:
        skill_lower = skill.lower()
        # Word boundary match
        pattern = rf'\b{re.escape(skill_lower)}\b'
        matches = list(re.finditer(pattern, text_lower))
        
        if matches:
            # Get context around first match
            match = matches[0]
            start = max(0, match.start() - 50)
            end = min(len(text), match.end() + 50)
            context = text[start:end].strip()
            
            # Infer proficiency from context
            prof, prof_score = infer_skill_proficiency_from_context(context, skill)
            
            # Confidence based on match quality
            confidence = 0.9 if len(skill) > 3 else 0.7
            
            category = SKILL_ONTOLOGY.get(skill, {}).get('category', 'other')
            
            found_skills.append(ExtractedSkill(
                name=skill,
                normalized=skill,
                category=category,
                confidence=confidence,
                proficiency=prof,
                proficiency_score=prof_score,
                source=source,
                context_snippet=context,
            ))
    
    # 2. Version patterns (e.g., "Python 3.11", "React 18")
    version_pattern = r'\b([A-Za-z#+.]+)\s+(\d+(?:\.\d+)*)\b'
    for match in re.finditer(version_pattern, text):
        skill_name = match.group(1).strip()
        version = match.group(2)
        normalized = normalize_skill(skill_name)
        if normalized in ALL_KNOWN_SKILLS:
            # Check if already found
            if not any(s.normalized == normalized for s in found_skills):
                context = text[max(0, match.start()-50):match.end()+50]
                prof, prof_score = infer_skill_proficiency_from_context(context, normalized)
                found_skills.append(ExtractedSkill(
                    name=f"{skill_name} {version}",
                    normalized=normalized,
                    category=SKILL_ONTOLOGY.get(normalized, {}).get('category', 'other'),
                    confidence=0.85,
                    proficiency=prof,
                    proficiency_score=prof_score,
                    source=source,
                    context_snippet=context,
                ))
    
    return found_skills


def infer_skill_proficiency_from_context(context: str, skill: str) -> Tuple[str, float]:
    """Infer proficiency level from surrounding text."""
    context_lower = context.lower()
    
    # Check for explicit proficiency keywords
    for level, keywords in PROFICIENCY_KEYWORDS.items():
        for kw in keywords:
            if kw in context_lower:
                score_map = {'expert': 0.95, 'advanced': 0.8, 'intermediate': 0.55, 'beginner': 0.25}
                return level, score_map[level]
    
    # Check for years of experience patterns
    years_patterns = [
        r'(\d+)\s*\+?\s*years?\s*(?:of\s*)?(?:experience|exp)\s*(?:with|in|using)?\s*' + re.escape(skill.lower()),
        r'(?:experience|exp)\s*(?:with|in|using)?\s*' + re.escape(skill.lower()) + r'\s*(?:for|of)?\s*(\d+)\s*\+?\s*years?',
    ]
    
    for pattern in years_patterns:
        match = re.search(pattern, context_lower)
        if match:
            years = int(match.group(1))
            if years >= 10:
                return 'expert', 0.9
            elif years >= 5:
                return 'advanced', 0.75
            elif years >= 2:
                return 'intermediate', 0.5
            else:
                return 'beginner', 0.3
    
    # Default based on context richness
    if any(w in context_lower for w in ['architect', 'design', 'lead', 'mentor', 'own', 'drive']):
        return 'advanced', 0.7
    if any(w in context_lower for w in ['build', 'develop', 'implement', 'create', 'write']):
        return 'intermediate', 0.55
    
    return 'intermediate', 0.5  # default


def extract_skills_advanced(job: dict) -> List[ExtractedSkill]:
    """Extract skills from all job fields with provenance."""
    all_skills = []
    
    # Skills list field (highest confidence)
    skills_field = job.get('skills', '')
    if skills_field:
        if isinstance(skills_field, str):
            for token in re.split(r'[,;|/\n]+', skills_field):
                token = token.strip()
                if token:
                    normalized = normalize_skill(token)
                    if normalized in ALL_KNOWN_SKILLS:
                        all_skills.append(ExtractedSkill(
                            name=token,
                            normalized=normalized,
                            category=SKILL_ONTOLOGY.get(normalized, {}).get('category', 'other'),
                            confidence=0.95,
                            proficiency='intermediate',
                            proficiency_score=0.5,
                            source='skills_list',
                        ))
        elif isinstance(skills_field, (list, set)):
            for token in skills_field:
                token = str(token).strip()
                if token:
                    normalized = normalize_skill(token)
                    if normalized in ALL_KNOWN_SKILLS:
                        all_skills.append(ExtractedSkill(
                            name=token,
                            normalized=normalized,
                            category=SKILL_ONTOLOGY.get(normalized, {}).get('category', 'other'),
                            confidence=0.95,
                            proficiency='intermediate',
                            proficiency_score=0.5,
                            source='skills_list',
                        ))
    
    # Title (high signal for role skills)
    title = job.get('title', '')
    if title:
        all_skills.extend(extract_skills_from_text(title, 'title'))
    
    # Description
    desc = job.get('description', '')
    if desc:
        all_skills.extend(extract_skills_from_text(desc, 'description'))
    
    # Requirements/qualifications
    for field in ['requirements', 'qualifications', 'responsibilities', 'nice_to_have', 'preferred']:
        val = job.get(field, '')
        if val:
            all_skills.extend(extract_skills_from_text(val, field))
    
    # Deduplicate by normalized name, keep highest confidence
    deduped = {}
    for skill in all_skills:
        key = skill.normalized
        if key not in deduped or skill.confidence > deduped[key].confidence:
            deduped[key] = skill
    
    return list(deduped.values())


def infer_skill_proficiency(job: dict, skill: str) -> Tuple[str, float]:
    """Infer overall proficiency for a skill from entire job posting."""
    # Combine all text
    all_text = ' '.join([
        str(job.get('title', '')),
        str(job.get('description', '')),
        str(job.get('requirements', '')),
        str(job.get('skills', '')),
    ])
    
    # Find all contexts mentioning this skill
    skill_lower = skill.lower()
    contexts = []
    for match in re.finditer(rf'.{{0,100}}{re.escape(skill_lower)}.{{0,100}}', all_text, re.IGNORECASE):
        contexts.append(match.group())
    
    if not contexts:
        return 'intermediate', 0.5
    
    # Aggregate proficiency signals
    prof_scores = {'expert': 0, 'advanced': 0, 'intermediate': 0, 'beginner': 0}
    for ctx in contexts[:5]:  # limit contexts
        prof, score = infer_skill_proficiency_from_context(ctx, skill)
        prof_scores[prof] += score
    
    # Weighted vote
    best_prof = max(prof_scores, key=prof_scores.get)
    total = sum(prof_scores.values())
    confidence = prof_scores[best_prof] / total if total > 0 else 0.5
    
    return best_prof, confidence


def get_related_skills(skill: str, top_k: int = 10) -> List[Tuple[str, float]]:
    """Get related skills from co-occurrence (simplified - would use actual graph in prod)."""
    normalized = normalize_skill(skill)
    category = SKILL_ONTOLOGY.get(normalized, {}).get('category', '')
    
    if not category:
        return []
    
    # Return skills from same category weighted by IDF
    related = []
    for s in SKILL_CATEGORIES.get(category, []):
        if s != normalized:
            related.append((s, SKILL_IDF.get(s, 1.0)))
    
    # Sort by IDF (rarer = more specific signal)
    related.sort(key=lambda x: x[1], reverse=True)
    return related[:top_k]


def expand_skills_with_related(skills: Set[str], max_expansion: int = 5) -> Set[str]:
    """Expand skill set with related skills for query expansion."""
    expanded = set(skills)
    for skill in skills:
        related = get_related_skills(skill, top_k=3)
        for rel_skill, _ in related:
            if len(expanded) >= len(skills) + max_expansion:
                break
            expanded.add(rel_skill)
    return expanded
