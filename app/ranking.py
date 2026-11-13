"""Relevance ranking engine for Hireco.

Turns the UI's (previously cosmetic) "Sort by: Relevance" option into a real
scoring algorithm.

    score = (SUM(field_weight * matched_query_tokens_in_field)
             + phrase_bonuses) * coverage_scale + recency_boost

Field weights : title 6.0 | skills 4.0 | company 1.5 | description 1.0 | location 0.5
Phrase bonus  : full query phrase found in title +10 | skills +4 | description +2
Coverage      : score scaled by 0.5 + 0.5 * (query tokens matched / total),
                so hitting every token outranks hammering a single one.
Recency       : 3.0 * exp(-days_old / 21) added on top; 0 when date unknown.

Each query token is matched at most once per field (binary), which keeps
keyword-stuffed descriptions from gaming the ranking.

Public API:
    rank_jobs(jobs, query)  -> list sorted by relevance (mutates dicts to add
                               "relevance" 0-100 and "relevance_raw")
    score_job(job, query)   -> raw float score
    query_matches(fields, query) -> bool, token-based OR match used by filters
"""
from typing import Dict, List, Optional, Tuple
import math
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

# ---------------------------------------------------------------------------
# Query normalisation
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z0-9]+")

# Words that carry no matching signal in a job search.
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "for", "in", "at", "of", "to",
    "on", "with", "by", "is", "are", "as", "be", "my", "your", "me",
    # job-board noise
    "job", "jobs", "hiring", "opening", "openings", "vacancy", "vacancies",
    "position", "positions", "role", "roles", "wanted", "apply", "near",
})

# Searchers type abbreviations; postings spell them out. Each abbreviation
# expands into alternatives that count as a match for that query token
# (exact match only, to avoid false positives).
_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "js":        ("javascript",),
    "ts":        ("typescript",),
    "py":        ("python",),
    "ml":        ("machine", "learning"),
    "ai":        ("artificial", "intelligence"),
    "ui":        ("user", "interface"),
    "ux":        ("user", "experience"),
    "qa":        ("quality", "assurance"),
    "sde":       ("software", "engineer"),
    "swe":       ("software", "engineer"),
    "db":        ("database",),
    "nodejs":    ("node",),
    "internship": ("intern",),
    "backend":   ("back", "end"),
    "frontend":  ("front", "end"),
    "fullstack": ("full", "stack"),
}


def _light_stem(word: str) -> str:
    """Cheap plural stripper applied identically to query and document words."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _stem_words(text: str) -> List[str]:
    if not text:
        return []
    return [_light_stem(w) for w in _WORD_RE.findall(text.lower())]


def _tokenize_query(query: str) -> List[Tuple[str, Tuple[str, ...]]]:
    """Split a query into matchable 'units'.

    Each unit is (stem, alternatives) where `stem` is the stemmed query word
    (eligible for prefix matching) and `alternatives` are synonym expansions
    (exact match only).

    Expansion is bidirectional: "js" gains alternative "javascript", and a
    query containing every word of an expansion ("machine learning") gains
    the abbreviation "ml" as an alternative — so "machine learning" finds
    postings titled "ML Engineer".
    """
    units: List[Tuple[str, List[str]]] = []
    seen = set()
    for word in _WORD_RE.findall(query.lower()):
        stem = _light_stem(word)
        if stem in _STOPWORDS or stem in seen:
            continue
        seen.add(stem)
        alts: List[str] = []
        for syn in _SYNONYMS.get(word, ()):
            for part in _WORD_RE.findall(syn):
                alt = _light_stem(part)
                if alt and alt not in alts:
                    alts.append(alt)
        units.append([stem, alts])

    # Reverse direction: query words that together spell out an abbreviation
    # also match postings that use the abbreviation.
    if len(units) >= 2:
        qstems = {u[0] for u in units}
        for abbrev, parts in _SYNONYMS.items():
            pstems = {_light_stem(p) for p in _WORD_RE.findall(" ".join(parts))}
            if pstems and pstems <= qstems:
                for u in units:
                    if u[0] in pstems and abbrev not in u[1]:
                        u[1].append(abbrev)
        # single-word expansions: "javascript" also matches a bare "js"
        for u in units:
            for abbrev, parts in _SYNONYMS.items():
                if len(parts) == 1 and u[0] == _light_stem(parts[0]) \
                        and abbrev not in u[1]:
                    u[1].append(abbrev)

    return [(stem, tuple(alts)) for stem, alts in units]


# ---------------------------------------------------------------------------
# Field matching
# ---------------------------------------------------------------------------

_FIELD_WEIGHTS: Dict[str, float] = {
    "title": 6.0,
    "skills": 4.0,
    "company": 1.5,
    "description": 1.0,
    "location": 0.5,
}

# (minimum phrase length in tokens, bonus) pairs — see _phrase_bonus().
_PHRASE_BONUSES: Tuple[Tuple[str, float], ...] = (
    ("title", 10.0),
    ("skills", 4.0),
    ("description", 2.0),
)

_DESCRIPTION_CAP = 1500  # chars considered when scoring long descriptions


def _unit_matches(unit: Tuple[str, Tuple[str, ...]], words: List[str]) -> bool:
    stem, alts = unit
    for w in words:
        if w == stem:
            return True
        # One-way prefix "stemming-lite": the query stem may be a prefix of a
        # posting word ("develop" -> "developers"), never the reverse, so the
        # word "develop" in a description cannot satisfy a "developer" query.
        if len(stem) >= 5 and len(w) >= 5 and w.startswith(stem):
            return True
    return any(alt in words for alt in alts)


# ---------------------------------------------------------------------------
# Recency parsing — handles every posted_date format the scrapers emit
# ---------------------------------------------------------------------------

_RELATIVE_RE = re.compile(r"(\d+)\+?\s*(second|minute|hour|day|week|month|year)", re.I)
_UNIT_DAYS = {
    "second": 1 / 86400, "minute": 1 / 1440, "hour": 1 / 24,
    "day": 1.0, "week": 7.0, "month": 30.0, "year": 365.0,
}
_PLAIN_DATE_FORMATS = (
    "%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y", "%d/%m/%Y", "%m/%d/%Y",
)


def _to_days(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)


def _days_since_posted(posted: str) -> Optional[float]:
    """Best-effort age in days for any posted_date string. None = unknown."""
    if not posted:
        return None
    s = posted.strip()
    low = s.lower()

    m = _RELATIVE_RE.search(low)  # "2 days ago", "Posted 13 Days Ago", "30+ days ago"
    if m:
        return float(m.group(1)) * _UNIT_DAYS[m.group(2).lower()]
    if "just posted" in low or low in ("today", "new"):
        return 0.0
    if "yesterday" in low:
        return 1.0

    if re.fullmatch(r"\d{13}", s):  # epoch milliseconds
        return _to_days(datetime.fromtimestamp(float(s) / 1000, tz=timezone.utc))
    if re.fullmatch(r"\d{10}(\.\d+)?", s):  # epoch seconds
        return _to_days(datetime.fromtimestamp(float(s), tz=timezone.utc))

    try:  # ISO 8601, with or without time/timezone
        return _to_days(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        pass
    try:  # RFC 822 ("Thu, 13 Nov 2026 10:00:00 GMT")
        return _to_days(parsedate_to_datetime(s))
    except (TypeError, ValueError):
        pass
    for fmt in _PLAIN_DATE_FORMATS:
        try:
            return _to_days(datetime.strptime(s, fmt))
        except ValueError:
            continue
    return None


def _recency_boost(job: dict) -> float:
    days = _days_since_posted(job.get("posted_date") or "")
    if days is None:
        return 0.0
    return 3.0 * math.exp(-days / 21.0)


# ---------------------------------------------------------------------------
# Public scoring API
# ---------------------------------------------------------------------------

def score_job(job: dict, query: str) -> float:
    """Raw relevance score of one job against a query. 0.0 for empty queries."""
    units = _tokenize_query(query)
    if not units:
        return 0.0

    fields = {
        "title":       job.get("title") or "",
        "skills":      job.get("skills") or "",
        "company":     job.get("company") or "",
        "description": (job.get("description") or "")[:_DESCRIPTION_CAP],
        "location":    job.get("location") or "",
    }

    phrase = " ".join(stem for stem, _ in units)
    use_phrase = len(units) >= 2

    text_score = 0.0
    matched_idx: set = set()  # union of matched units across all fields
    phrase_bonuses = dict(_PHRASE_BONUSES)
    for name, text in fields.items():
        words = _stem_words(text)
        if not words:
            continue
        field_hit = False
        for idx, unit in enumerate(units):
            if _unit_matches(unit, words):
                matched_idx.add(idx)
                field_hit = True
                text_score += _FIELD_WEIGHTS[name]  # once per matched unit per field
        if field_hit and use_phrase and phrase in " ".join(words):
            text_score += phrase_bonuses.get(name, 0.0)

    coverage = len(matched_idx) / len(units)
    coverage_scale = 0.5 + 0.5 * coverage

    # Recency only boosts jobs that matched at least one token, so fresh but
    # irrelevant postings can never outrank relevant ones.
    recency = _recency_boost(job) if matched_idx else 0.0
    return text_score * coverage_scale + recency


def _age_days(job: dict) -> float:
    """Age in days, with unknown dates mapping to +inf (sort last)."""
    days = _days_since_posted(job.get("posted_date") or "")
    return days if days is not None else float("inf")


def rank_jobs(jobs: List[dict], query: str) -> List[dict]:
    """Return jobs sorted by relevance (best first).

    Attaches job["relevance"] (0-100, best match = 100) and job["relevance_raw"]
    when a query is given. With no query, relevance == recency: newest first.
    Deterministic tiebreakers (age, then title) keep pagination stable.
    """
    jobs = list(jobs)
    if not query or not query.strip():
        jobs.sort(key=lambda j: (_age_days(j), (j.get("title") or "").lower()))
        return jobs

    scored = [(job, score_job(job, query)) for job in jobs]
    best = max((s for _, s in scored), default=0.0)
    for job, s in scored:
        job["relevance_raw"] = round(s, 3)
        job["relevance"] = int(round(100.0 * s / best)) if best > 0 else 0

    scored.sort(key=lambda js: (-js[1], _age_days(js[0]), (js[0].get("title") or "").lower()))
    return [job for job, _ in scored]


def query_matches(fields: Dict[str, str], query: str) -> bool:
    """Token-based OR filter: True when ANY query token hits ANY field.

    Replaces the old whole-substring check that dropped multi-word queries
    like "python developer" unless the exact phrase appeared verbatim.
    """
    if not query or not query.strip():
        return True
    units = _tokenize_query(query)
    if not units:
        return True
    words: List[str] = []
    for text in fields.values():
        words.extend(_stem_words(text or ""))
    return any(_unit_matches(unit, words) for unit in units)
