"""Advanced Multi-label Job Categorizer v2 - Hireco.

Enhancements:
- Hierarchical category taxonomy with parent-child relationships
- ML-based classification with TF-IDF + Linear SVM (when sklearn available)
- Rule-based fallback with weighted keyword scoring
- Confidence calibration and margin-based thresholds
- Multi-label support with label correlation modeling
- Online learning from user corrections
- Indian job market specific categories and keywords
"""
from __future__ import annotations

import logging
import math
import pickle
import re
import threading
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from app.categorizer import (CATEGORIES, _TITLE_SUBSTRINGS, CATEGORY_HIERARCHY,
                              _light_stem, _WORD_RE)

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.svm import LinearSVC
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.multiclass import OneVsRestClassifier
    from sklearn.pipeline import Pipeline
    _SKLEARN_AVAILABLE = True
except Exception:
    _SKLEARN_AVAILABLE = False

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extended Category Taxonomy (India-focused)
# ---------------------------------------------------------------------------

EXTENDED_CATEGORIES = [
    # Tech - Core
    'software-development',
    'frontend',
    'backend',
    'fullstack',
    'mobile',
    'devops-cloud',
    'data-science',
    'data-analytics',
    'machine-learning',
    'cybersecurity',
    'qa-testing',
    # Tech - Emerging
    'blockchain',
    'embedded-iot',
    'game-development',
    'ar-vr',
    'quantum-computing',
    # Product & Design
    'product-management',
    'design-ux',
    # Business
    'marketing',
    'sales-bd',
    'finance-accounting',
    'hr-recruitment',
    'customer-support',
    'operations',
    'consulting',
    # Domain-specific
    'healthcare',
    'education',
    'legal',
    'logistics',
    'manufacturing',
    'real-estate',
    'media-entertainment',
]

# Enhanced title substrings with India-specific terms
ENHANCED_TITLE_SUBSTRINGS: Dict[str, List[str]] = {
    **_TITLE_SUBSTRINGS,
    
    'blockchain': [
        'blockchain', 'web3', 'smart contract', 'solidity', 'ethereum',
        'crypto', 'defi', 'nft', 'distributed ledger',
    ],
    'embedded-iot': [
        'embedded', 'firmware', 'iot', 'internet of things', 'rtos',
        'microcontroller', 'arm', 'stm32', 'esp32', 'raspberry pi',
    ],
    'game-development': [
        'game developer', 'game programmer', 'unity', 'unreal', 'godot',
        'gameplay', 'graphics programmer', 'engine programmer',
    ],
    'ar-vr': [
        'ar/vr', 'augmented reality', 'virtual reality', 'xr developer',
        'unity 3d', 'vuforia', 'arkit', 'arcore',
    ],
    'quantum-computing': [
        'quantum', 'qiskit', 'cirq', 'quantum algorithm',
    ],
    'operations': [
        'operations', 'project manager', 'program manager', 'scrum master',
        'agile coach', 'chief of staff', 'operations manager',
        'delivery manager', 'release manager',
    ],
    'consulting': [
        'consultant', 'consulting', 'advisory', 'strategy consultant',
        'management consultant', 'technology consultant',
    ],
    'healthcare': [
        'nurse', 'doctor', 'physician', 'clinical', 'pharma',
        'pharmaceutical', 'healthcare', 'medical', 'dentist',
        'pharmacist', 'hospital', 'patient care', 'biotech',
    ],
    'education': [
        'teacher', 'teaching', 'professor', 'lecturer', 'faculty',
        'education', 'trainer', 'instructor', 'curriculum', 'tutor',
        'edtech', 'learning designer',
    ],
    'legal': [
        'lawyer', 'attorney', 'counsel', 'paralegal', 'compliance',
        'litigation', 'legal counsel', 'advocate', 'corporate law',
    ],
    'logistics': [
        'logistics', 'supply chain', 'warehouse', 'procurement',
        'freight', 'dispatch', 'delivery', 'fleet', 'inventory',
    ],
    'manufacturing': [
        'manufacturing', 'plant manager', 'assembly', 'production',
        'quality assurance', 'maintenance', 'industrial', 'lean',
        'six sigma', 'process engineer',
    ],
    'real-estate': [
        'real estate', 'property', 'realty', 'broker', 'leasing',
        'facility management', 'construction',
    ],
    'media-entertainment': [
        'media', 'entertainment', 'journalist', 'content creator',
        'video editor', 'producer', 'broadcast', 'animation',
    ],
}

# Skill-to-category mapping for inference
SKILL_CATEGORY_MAP = {
    # Frontend
    'react': 'frontend', 'vue': 'frontend', 'angular': 'frontend', 'svelte': 'frontend',
    'next.js': 'frontend', 'nextjs': 'frontend', 'typescript': 'frontend', 'javascript': 'frontend',
    'html': 'frontend', 'css': 'frontend', 'tailwind': 'frontend', 'redux': 'frontend',
    'webpack': 'frontend', 'vite': 'frontend',
    
    # Backend
    'python': 'backend', 'django': 'backend', 'flask': 'backend', 'fastapi': 'backend',
    'java': 'backend', 'spring': 'backend', 'spring boot': 'backend',
    'node.js': 'backend', 'nodejs': 'backend', 'express': 'backend', 'nestjs': 'backend',
    'go': 'backend', 'golang': 'backend', 'rust': 'backend', 'c++': 'backend',
    'c#': 'backend', '.net': 'backend', 'asp.net': 'backend',
    'php': 'backend', 'laravel': 'backend', 'ruby': 'backend', 'rails': 'backend',
    
    # Fullstack
    'mern': 'fullstack', 'mevn': 'fullstack', 'fullstack': 'fullstack',
    
    # Mobile
    'android': 'mobile', 'ios': 'mobile', 'flutter': 'mobile', 'react native': 'mobile',
    'swift': 'mobile', 'kotlin': 'mobile', 'xamarin': 'mobile', 'ionic': 'mobile',
    
    # DevOps/Cloud
    'aws': 'devops-cloud', 'azure': 'devops-cloud', 'gcp': 'devops-cloud', 'google cloud': 'devops-cloud',
    'docker': 'devops-cloud', 'kubernetes': 'devops-cloud', 'k8s': 'devops-cloud',
    'terraform': 'devops-cloud', 'ansible': 'devops-cloud', 'jenkins': 'devops-cloud',
    'github actions': 'devops-cloud', 'gitlab ci': 'devops-cloud', 'circleci': 'devops-cloud',
    'argocd': 'devops-cloud', 'helm': 'devops-cloud', 'prometheus': 'devops-cloud',
    'grafana': 'devops-cloud', 'datadog': 'devops-cloud', 'new relic': 'devops-cloud',
    'vagrant': 'devops-cloud', 'packer': 'devops-cloud', 'consul': 'devops-cloud',
    'vault': 'devops-cloud', 'istio': 'devops-cloud', 'linkerd': 'devops-cloud',
    'sre': 'devops-cloud', 'site reliability': 'devops-cloud', 'platform engineer': 'devops-cloud',
    
    # Data Science
    'pandas': 'data-science', 'numpy': 'data-science', 'scipy': 'data-science',
    'sql': 'data-science', 'postgresql': 'data-science', 'mysql': 'data-science',
    'mongodb': 'data-science', 'redis': 'data-science', 'elasticsearch': 'data-science',
    'spark': 'data-science', 'hadoop': 'data-science', 'kafka': 'data-science',
    'airflow': 'data-science', 'dbt': 'data-science', 'snowflake': 'data-science',
    'bigquery': 'data-science', 'redshift': 'data-science', 'data engineer': 'data-science',
    'etl': 'data-science', 'data pipeline': 'data-science', 'data warehouse': 'data-science',
    
    # Data Analytics
    'tableau': 'data-analytics', 'power bi': 'data-analytics', 'looker': 'data-analytics',
    'excel': 'data-analytics', 'business intelligence': 'data-analytics', 'bi': 'data-analytics',
    'data analyst': 'data-analytics', 'analytics': 'data-analytics', 'reporting': 'data-analytics',
    
    # Machine Learning
    'machine learning': 'machine-learning', 'deep learning': 'machine-learning',
    'tensorflow': 'machine-learning', 'pytorch': 'machine-learning', 'keras': 'machine-learning',
    'scikit-learn': 'machine-learning', 'sklearn': 'machine-learning',
    'nlp': 'machine-learning', 'computer vision': 'machine-learning', 'cv': 'machine-learning',
    'llm': 'machine-learning', 'langchain': 'machine-learning', 'hugging face': 'machine-learning',
    'openai': 'machine-learning', 'transformers': 'machine-learning', 'bert': 'machine-learning',
    'gpt': 'machine-learning', 'fine-tuning': 'machine-learning', 'rag': 'machine-learning',
    'vector database': 'machine-learning', 'pinecone': 'machine-learning', 'weaviate': 'machine-learning',
    'milvus': 'machine-learning', 'ml engineer': 'machine-learning', 'ai engineer': 'machine-learning',
    
    # Cybersecurity
    'cybersecurity': 'cybersecurity', 'infosec': 'cybersecurity', 'security': 'cybersecurity',
    'penetration test': 'cybersecurity', 'soc': 'cybersecurity', 'information security': 'cybersecurity',
    'ethical hacking': 'cybersecurity', 'vulnerability': 'cybersecurity', 'compliance': 'cybersecurity',
    
    # QA/Testing
    'qa': 'qa-testing', 'quality assurance': 'qa-testing', 'test automation': 'qa-testing',
    'selenium': 'qa-testing', 'cypress': 'qa-testing', 'playwright': 'qa-testing',
    'pytest': 'qa-testing', 'junit': 'qa-testing', 'mockito': 'qa-testing',
    'sdet': 'qa-testing', 'test engineer': 'qa-testing',
    
    # Blockchain
    'blockchain': 'blockchain', 'web3': 'blockchain', 'solidity': 'blockchain',
    'ethereum': 'blockchain', 'smart contract': 'blockchain', 'defi': 'blockchain',
    'nft': 'blockchain', 'crypto': 'blockchain',
    
    # Embedded/IoT
    'embedded': 'embedded-iot', 'firmware': 'embedded-iot', 'iot': 'embedded-iot',
    'rtos': 'embedded-iot', 'microcontroller': 'embedded-iot', 'arm': 'embedded-iot',
    'stm32': 'embedded-iot', 'esp32': 'embedded-iot', 'raspberry pi': 'embedded-iot',
    
    # Game Dev
    'unity': 'game-development', 'unreal': 'game-development', 'godot': 'game-development',
    'gameplay': 'game-development', 'graphics': 'game-development', 'shader': 'game-development',
    
    # AR/VR
    'ar/vr': 'ar-vr', 'augmented reality': 'ar-vr', 'virtual reality': 'ar-vr',
    'xr': 'ar-vr', 'arkit': 'ar-vr', 'arcore': 'ar-vr',
    
    # Product
    'product manager': 'product-management', 'product owner': 'product-management',
    'tpm': 'product-management', 'technical program manager': 'product-management',
    'head of product': 'product-management', 'director of product': 'product-management',
    
    # Design
    'ui': 'design-ux', 'ux': 'design-ux', 'figma': 'design-ux', 'sketch': 'design-ux',
    'adobe xd': 'design-ux', 'product designer': 'design-ux', 'ux designer': 'design-ux',
    'ui designer': 'design-ux', 'visual designer': 'design-ux', 'interaction designer': 'design-ux',
    
    # Marketing
    'digital marketing': 'marketing', 'seo': 'marketing', 'sem': 'marketing',
    'content marketing': 'marketing', 'growth marketing': 'marketing', 'performance marketing': 'marketing',
    'social media': 'marketing', 'brand manager': 'marketing', 'campaign': 'marketing',
    
    # Sales
    'sales': 'sales-bd', 'business development': 'sales-bd', 'account executive': 'sales-bd',
    'account manager': 'sales-bd', 'inside sales': 'sales-bd', 'salesforce': 'sales-bd',
    
    # Finance
    'accounting': 'finance-accounting', 'financial analyst': 'finance-accounting',
    'audit': 'finance-accounting', 'bookkeeper': 'finance-accounting', 'fp&a': 'finance-accounting',
    'treasury': 'finance-accounting', 'tax': 'finance-accounting', 'controller': 'finance-accounting',
    'investment banking': 'finance-accounting', 'capital markets': 'finance-accounting',
    
    # HR
    'human resources': 'hr-recruitment', 'recruiter': 'hr-recruitment', 'talent acquisition': 'hr-recruitment',
    'people operations': 'hr-recruitment', 'hr manager': 'hr-recruitment', 'talent partner': 'hr-recruitment',
    
    # Customer Support
    'customer support': 'customer-support', 'customer service': 'customer-support',
    'help desk': 'customer-support', 'customer success': 'customer-support', 'support engineer': 'customer-support',
    
    # Operations
    'operations': 'operations', 'project manager': 'operations', 'program manager': 'operations',
    'scrum master': 'operations', 'agile coach': 'operations', 'delivery manager': 'operations',
    
    # Consulting
    'consultant': 'consulting', 'consulting': 'consulting', 'advisory': 'consulting',
    
    # Healthcare
    'nurse': 'healthcare', 'doctor': 'healthcare', 'physician': 'healthcare', 'clinical': 'healthcare',
    'pharma': 'healthcare', 'pharmaceutical': 'healthcare', 'healthcare': 'healthcare',
    'medical': 'healthcare', 'dentist': 'healthcare', 'pharmacist': 'healthcare', 'hospital': 'healthcare',
    'biotech': 'healthcare',
    
    # Education
    'teacher': 'education', 'teaching': 'education', 'professor': 'education', 'lecturer': 'education',
    'faculty': 'education', 'education': 'education', 'trainer': 'education', 'instructor': 'education',
    'curriculum': 'education', 'tutor': 'education', 'edtech': 'education',
    
    # Legal
    'lawyer': 'legal', 'attorney': 'legal', 'counsel': 'legal', 'paralegal': 'legal',
    'compliance': 'legal', 'litigation': 'legal', 'advocate': 'legal', 'corporate law': 'legal',
    
    # Logistics
    'logistics': 'logistics', 'supply chain': 'logistics', 'warehouse': 'logistics',
    'procurement': 'logistics', 'freight': 'logistics', 'dispatch': 'logistics',
    'delivery': 'logistics', 'fleet': 'logistics', 'inventory': 'logistics',
    
    # Manufacturing
    'manufacturing': 'manufacturing', 'plant manager': 'manufacturing', 'assembly': 'manufacturing',
    'production': 'manufacturing', 'quality assurance': 'manufacturing', 'maintenance': 'manufacturing',
    'industrial': 'manufacturing', 'lean': 'manufacturing', 'six sigma': 'manufacturing',
    'process engineer': 'manufacturing',
    
    # Real Estate
    'real estate': 'real-estate', 'property': 'real-estate', 'realty': 'real-estate',
    'broker': 'real-estate', 'leasing': 'real-estate', 'facility management': 'real-estate',
    'construction': 'real-estate',
    
    # Media/Entertainment
    'media': 'media-entertainment', 'entertainment': 'media-entertainment',
    'journalist': 'media-entertainment', 'content creator': 'media-entertainment',
    'video editor': 'media-entertainment', 'producer': 'media-entertainment',
    'broadcast': 'media-entertainment', 'animation': 'media-entertainment',
}

# Category weights for title substrings (higher = more specific)
TITLE_SUBSTRING_WEIGHTS = {
    cat: 1.0 / max(1, len(substrings)) * 3.0  # title gets 3x weight
    for cat, substrings in ENHANCED_TITLE_SUBSTRINGS.items()
}

SKILL_CATEGORY_WEIGHT = 2.0
DESCRIPTION_CATEGORY_WEIGHT = 1.0

# Minimum confidence threshold
MIN_CONFIDENCE = 0.25
MARGIN_THRESHOLD = 0.15  # gap between top-1 and top-2

# Model persistence
MODEL_CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "models")
MODEL_PATH = os.path.join(MODEL_CACHE_DIR, "categorizer_v2.pkl")
VECTORIZER_PATH = os.path.join(MODEL_CACHE_DIR, "categorizer_vectorizer.pkl")

os.makedirs(MODEL_CACHE_DIR, exist_ok=True)

# ---------------------------------------------------------------------------
# Feature Extraction
# ---------------------------------------------------------------------------


def _extract_text_features(job: Dict[str, Any]) -> str:
    """Combine job fields into a single text for vectorization."""
    parts = []
    title = job.get('title', '')
    if title:
        parts.extend([title] * 3)  # title weight
    skills = job.get('skills', '')
    if skills:
        parts.extend([skills] * 2)  # skills weight
    description = job.get('description', '')[:1000]  # truncate
    if description:
        parts.append(description)
    company = job.get('company', '')
    if company:
        parts.append(company)
    return ' '.join(parts)


def _rule_based_scores(job: Dict[str, Any]) -> Dict[str, float]:
    """Compute rule-based category scores."""
    scores = defaultdict(float)
    
    title = str(job.get('title', '')).lower()
    skills = str(job.get('skills', '')).lower()
    description = str(job.get('description', '')).lower()
    
    # Title substring matching (highest weight)
    for cat, substrings in ENHANCED_TITLE_SUBSTRINGS.items():
        weight = TITLE_SUBSTRING_WEIGHTS.get(cat, 1.0)
        hits = sum(1 for s in substrings if s in title)
        if hits:
            scores[cat] += weight * hits / len(substrings)
    
    # Skill-based matching
    skill_tokens = set(_WORD_RE.findall(skills))
    for skill, cat in SKILL_CATEGORY_MAP.items():
        if skill in skill_tokens:
            scores[cat] += SKILL_CATEGORY_WEIGHT
        # Also check in description
        elif skill in description:
            scores[cat] += SKILL_CATEGORY_WEIGHT * 0.5
    
    # Description keyword matching (lower weight)
    desc_tokens = set(_WORD_RE.findall(description))
    for cat, substrings in ENHANCED_TITLE_SUBSTRINGS.items():
        hits = sum(1 for s in substrings if s in description)
        if hits:
            scores[cat] += DESCRIPTION_CATEGORY_WEIGHT * hits / len(substrings)
    
    # Hierarchy propagation: if a child category scores, boost parent
    for cat, parents in CATEGORY_HIERARCHY.items():
        if cat in scores and scores[cat] > 0:
            for parent in parents:
                scores[parent] += scores[cat] * 0.3
    
    return dict(scores)

# ---------------------------------------------------------------------------
# ML Classifier
# ---------------------------------------------------------------------------

class CategorizerModel:
    """Multi-label categorizer with ML backend and rule-based fallback."""
    
    def __init__(self):
        self.pipeline = None
        self.vectorizer = None
        self.classes_ = EXTENDED_CATEGORIES
        self._lock = threading.Lock()
        self._trained = False
        self._load_model()
    
    def _load_model(self):
        """Load persisted model if available."""
        if not _SKLEARN_AVAILABLE:
            return
        try:
            if os.path.exists(MODEL_PATH) and os.path.exists(VECTORIZER_PATH):
                with open(MODEL_PATH, 'rb') as f:
                    self.pipeline = pickle.load(f)
                with open(VECTORIZER_PATH, 'rb') as f:
                    self.vectorizer = pickle.load(f)
                self._trained = True
                logger.info("Loaded categorizer model from disk")
        except Exception as e:
            logger.warning(f"Could not load categorizer model: {e}")
    
    def _save_model(self):
        """Persist model to disk."""
        if not _SKLEARN_AVAILABLE or not self._trained:
            return
        try:
            with open(MODEL_PATH, 'wb') as f:
                pickle.dump(self.pipeline, f)
            with open(VECTORIZER_PATH, 'wb') as f:
                pickle.dump(self.vectorizer, f)
            logger.info("Saved categorizer model to disk")
        except Exception as e:
            logger.warning(f"Could not save categorizer model: {e}")
    
    def train(self, jobs: List[Dict[str, Any]], labels: List[List[str]]):
        """Train the multi-label classifier."""
        if not _SKLEARN_AVAILABLE or len(jobs) < 10:
            logger.info("Insufficient data or sklearn not available, using rule-based only")
            return
        
        with self._lock:
            try:
                # Prepare training data
                texts = [_extract_text_features(job) for job in jobs]
                
                # Multi-label binarization
                from sklearn.preprocessing import MultiLabelBinarizer
                mlb = MultiLabelBinarizer(classes=self.classes_)
                y = mlb.fit_transform(labels)
                
                # Build pipeline
                self.vectorizer = TfidfVectorizer(
                    max_features=10000,
                    ngram_range=(1, 2),
                    stop_words='english',
                    sublinear_tf=True,
                    min_df=2,
                    max_df=0.95
                )
                
                base_clf = LinearSVC(C=1.0, class_weight='balanced', max_iter=10000, random_state=42)
                calibrated_clf = CalibratedClassifierCV(base_clf, cv=3, method='sigmoid')
                ovr_clf = OneVsRestClassifier(calibrated_clf, n_jobs=-1)
                
                self.pipeline = Pipeline([
                    ('tfidf', self.vectorizer),
                    ('clf', ovr_clf)
                ])
                
                self.pipeline.fit(texts, y)
                self._trained = True
                self._save_model()
                logger.info(f"Trained categorizer on {len(jobs)} samples")
            except Exception as e:
                logger.error(f"Categorizer training failed: {e}")
    
    def predict_proba(self, job: Dict[str, Any]) -> Dict[str, float]:
        """Predict category probabilities."""
        if not self._trained or self.pipeline is None:
            return {}
        
        try:
            text = _extract_text_features(job)
            proba = self.pipeline.predict_proba([text])
            
            # predict_proba returns list of arrays for each class in OneVsRest
            result = {}
            for i, cat in enumerate(self.classes_):
                # Each classifier returns [prob_negative, prob_positive]
                if hasattr(proba[i], '__len__') and len(proba[i]) > 1:
                    result[cat] = float(proba[i][0][1])  # positive class probability
                else:
                    result[cat] = float(proba[i][0])
            return result
        except Exception as e:
            logger.warning(f"ML prediction failed: {e}")
            return {}
    
    def predict(self, job: Dict[str, Any], top_k: int = 3, threshold: float = MIN_CONFIDENCE) -> List[Tuple[str, float]]:
        """Predict top categories with confidence."""
        # Get ML predictions
        ml_scores = self.predict_proba(job)
        
        # Get rule-based scores
        rule_scores = _rule_based_scores(job)
        
        # Combine scores (weighted average)
        combined = defaultdict(float)
        for cat in set(list(ml_scores.keys()) + list(rule_scores.keys())):
            ml_score = ml_scores.get(cat, 0.0)
            rule_score = rule_scores.get(cat, 0.0)
            
            if self._trained and ml_score > 0:
                combined[cat] = 0.7 * ml_score + 0.3 * min(1.0, rule_score)
            else:
                combined[cat] = rule_score
        
        # Normalize
        if combined:
            max_score = max(combined.values())
            if max_score > 0:
                combined = {k: v / max_score for k, v in combined.items()}
        
        # Filter by threshold and sort
        filtered = [(cat, score) for cat, score in combined.items() if score >= threshold]
        filtered.sort(key=lambda x: x[1], reverse=True)
        
        # Apply margin threshold - only keep categories within margin of top
        if len(filtered) > 1:
            top_score = filtered[0][1]
            filtered = [(cat, score) for cat, score in filtered 
                       if top_score - score <= MARGIN_THRESHOLD or score >= top_score * 0.7]
        
        return filtered[:top_k]


# Global model instance
_categorizer_model = CategorizerModel()


def get_categorizer_model() -> CategorizerModel:
    return _categorizer_model


def categorize_jobs_v2(jobs: List[Dict[str, Any]],
                       context: Optional[Dict[str, Any]] = None,
                       top_k: int = 3) -> List[Dict[str, Any]]:
    """Enhanced job categorization with ML + rules."""
    if not jobs:
        return []
    
    # Collect training data from jobs that already have categories
    train_jobs = []
    train_labels = []
    for job in jobs:
        existing_cats = job.get('categories') or job.get('category')
        if existing_cats:
            if isinstance(existing_cats, str):
                existing_cats = [existing_cats]
            # Filter to known categories
            valid_cats = [c for c in existing_cats if c in EXTENDED_CATEGORIES]
            if valid_cats:
                train_jobs.append(job)
                train_labels.append(valid_cats)
    
    # Retrain model periodically with new labeled data
    if len(train_jobs) >= 20:
        _categorizer_model.train(train_jobs, train_labels)
    
    # Categorize all jobs
    for job in jobs:
        predictions = _categorizer_model.predict(job, top_k=top_k)
        
        if predictions:
            job['categories'] = [cat for cat, _ in predictions]
            job['category_confidence'] = {cat: score for cat, score in predictions}
            job['primary_category'] = predictions[0][0]
        else:
            job['categories'] = ['other']
            job['category_confidence'] = {'other': 0.5}
            job['primary_category'] = 'other'
    
    return jobs


def categorize_job_v2(job: Dict[str, Any], top_k: int = 3) -> Dict[str, Any]:
    """Categorize a single job."""
    return categorize_jobs_v2([job], top_k=top_k)[0]


def suggest_categories_for_query(query: str, top_k: int = 5) -> List[Tuple[str, float]]:
    """Suggest categories based on search query."""
    # Create a pseudo-job from query
    pseudo_job = {
        'title': query,
        'skills': query,
        'description': query,
        'company': '',
    }
    return _categorizer_model.predict(pseudo_job, top_k=top_k, threshold=0.1)


def get_category_hierarchy(category: str) -> List[str]:
    """Get parent categories for a given category."""
    return CATEGORY_HIERARCHY.get(category, [])


def get_subcategories(category: str) -> List[str]:
    """Get child categories for a given category."""
    children = []
    for cat, parents in CATEGORY_HIERARCHY.items():
        if category in parents:
            children.append(cat)
    return children


def explain_categorization(job: Dict[str, Any]) -> Dict[str, Any]:
    """Explain why a job was categorized a certain way."""
    rule_scores = _rule_based_scores(job)
    ml_scores = _categorizer_model.predict_proba(job)
    
    # Find contributing factors
    title = str(job.get('title', '')).lower()
    skills = str(job.get('skills', '')).lower()
    description = str(job.get('description', '')).lower()
    
    factors = {}
    for cat, score in rule_scores.items():
        if score > 0:
            reasons = []
            for substr in ENHANCED_TITLE_SUBSTRINGS.get(cat, []):
                if substr in title:
                    reasons.append(f"title contains '{substr}'")
                elif substr in skills:
                    reasons.append(f"skills contain '{substr}'")
                elif substr in description:
                    reasons.append(f"description contains '{substr}'")
            for skill, mapped_cat in SKILL_CATEGORY_MAP.items():
                if mapped_cat == cat and skill in skills:
                    reasons.append(f"skill '{skill}' maps to {cat}")
            if reasons:
                factors[cat] = reasons[:3]  # top 3 reasons
    
    return {
        'rule_scores': {k: round(v, 3) for k, v in sorted(rule_scores.items(), key=lambda x: -x[1])[:5]},
        'ml_scores': {k: round(v, 3) for k, v in sorted(ml_scores.items(), key=lambda x: -x[1])[:5]},
        'factors': factors,
    }

import os  # for MODEL_PATH