"""Unit tests for the relevance ranking engine (app/ranking.py).

Pure tests — no network, no FastAPI, no fixtures required.
"""
from datetime import datetime, timezone

from app.ranking import (
    _days_since_posted,
    _tokenize_query,
    query_matches,
    rank_jobs,
    score_job,
)


def _job(title="", company="", location="", skills="", description="",
         posted_date="", **extra):
    job = {
        "title": title, "company": company, "location": location,
        "skills": skills, "description": description, "posted_date": posted_date,
        "url": "#", "source": "demo",
    }
    job.update(extra)
    return job


# ---------------------------------------------------------------------------
# Tokenisation
# ---------------------------------------------------------------------------

def test_stopwords_and_noise_dropped():
    stems = [s for s, _ in _tokenize_query("a python job hiring near me")]
    assert stems == ["python"]


def test_plural_stemming():
    assert [s for s, _ in _tokenize_query("developers")] == ["developer"]


def test_synonym_expansion():
    units = dict(_tokenize_query("js"))
    assert units["js"] == ("javascript",)


def test_multi_word_synonym():
    units = dict(_tokenize_query("ml"))
    assert units["ml"] == ("machine", "learning")


# ---------------------------------------------------------------------------
# query_matches (filter semantics)
# ---------------------------------------------------------------------------

def test_multiword_query_without_exact_phrase():
    assert query_matches({"title": "Python Developer"}, "python developer")
    # OR semantics: a single hit passes the filter (ranking pushes it down)
    assert query_matches({"title": "Python Snake Handler"}, "python developer")
    # ...but zero hits never pass
    assert not query_matches({"title": "Golang Engineer"}, "python developer")


def test_or_semantics_recall():
    # any token in any field passes — ranking decides the order afterwards
    assert query_matches({"title": "Golang Developer"}, "python developer")


def test_abbreviations_match_spelled_out_postings():
    assert query_matches({"title": "ML Engineer"}, "machine learning")
    assert query_matches({"title": "Machine Learning Engineer"}, "ml")
    assert query_matches({"skills": "JavaScript, React"}, "js")


def test_empty_query_matches_everything():
    assert query_matches({"title": "anything"}, "")


# ---------------------------------------------------------------------------
# score_job
# ---------------------------------------------------------------------------

def test_title_match_beats_description_only():
    strong = _job(title="Python Developer", description="we need a golang person")
    weak = _job(title="Warehouse Associate",
                description="python scripting is nice to have")
    assert score_job(strong, "python developer") > score_job(weak, "python developer")


def test_full_coverage_beats_partial():
    both = _job(title="Python Developer")
    partial = _job(title="Python Scripter")
    assert score_job(both, "python developer") > score_job(partial, "python developer")


def test_coverage_is_union_across_fields():
    # "developer" only in title, "python" only in description → both units
    # matched somewhere → coverage 1.0, so it must outrank a job matching
    # only one of the two tokens in its title.
    split = _job(title="Developer",
                 description="strong python skills required")
    title_only = _job(title="Developer",
                      description="build mobile apps")
    assert score_job(split, "python developer") > score_job(title_only, "python developer")


def test_java_does_not_match_javascript():
    assert score_job(_job(title="Java Developer"), "java") > \
           score_job(_job(title="JavaScript Developer"), "java")


def test_phrase_bonus_helps_exact_titles():
    exact = _job(title="Data Scientist")
    jumbled = _job(title="Data and Analytics Scientist")
    assert score_job(exact, "data scientist") > score_job(jumbled, "data scientist")


def test_recency_boost_applies_only_to_matching_jobs():
    fresh = _job(title="Python Developer", posted_date="Today")
    stale = _job(title="Python Developer", posted_date="3 months ago")
    assert score_job(fresh, "python") > score_job(stale, "python")
    # a zero-match job gets no recency credit at all
    assert score_job(_job(title="Gardener", posted_date="Today"), "python") == 0.0


def test_company_search_scores_company_field():
    assert score_job(_job(title="Software Engineer", company="Google"),
                     "google") > 0
    assert score_job(_job(title="Software Engineer", company="Acme"),
                     "google") == 0.0


def test_zero_score_for_irrelevant():
    assert score_job(_job(title="Nurse"), "python developer") == 0.0


# ---------------------------------------------------------------------------
# rank_jobs
# ---------------------------------------------------------------------------

def test_relevance_order_and_normalisation():
    jobs = [
        _job(title="Python Developer", posted_date="3 days ago"),
        _job(title="Senior Python Developer", posted_date="Today"),
        _job(title="Gardener", posted_date="1 week ago"),
    ]
    ranked = rank_jobs(jobs, "python developer")
    assert ranked[0]["title"] == "Senior Python Developer"
    assert ranked[0]["relevance"] == 100
    assert ranked[-1]["title"] == "Gardener"
    assert ranked[-1]["relevance"] == 0
    assert all(0 <= j["relevance"] <= 100 for j in ranked)


def test_no_query_falls_back_to_recency():
    jobs = [_job(title="Old", posted_date="1 month ago"),
            _job(title="New", posted_date="Today")]
    ranked = rank_jobs(jobs, "")
    assert [j["title"] for j in ranked] == ["New", "Old"]


def test_unknown_dates_sort_last_in_recency_fallback():
    jobs = [_job(title="Unknown"), _job(title="Old", posted_date="1 month ago")]
    ranked = rank_jobs(jobs, "")
    assert [j["title"] for j in ranked] == ["Old", "Unknown"]


def test_tiebreak_is_deterministic():
    a = _job(title="Python Dev Alpha", company="A")
    b = _job(title="Python Dev Beta", company="B")
    # same score, same date → alphabetical by title regardless of input order
    assert [j["company"] for j in rank_jobs([b, a], "python")] == ["A", "B"]
    assert [j["company"] for j in rank_jobs([a, b], "python")] == ["A", "B"]


def test_empty_input():
    assert rank_jobs([], "python") == []
    assert rank_jobs([], "") == []


# ---------------------------------------------------------------------------
# Date parser
# ---------------------------------------------------------------------------

def test_relative_dates():
    assert _days_since_posted("Just posted") == 0.0
    assert _days_since_posted("Today") == 0.0
    assert _days_since_posted("Yesterday") == 1.0
    assert abs(_days_since_posted("2 days ago") - 2) < 0.01
    assert abs(_days_since_posted("1 week ago") - 7) < 0.01
    assert abs(_days_since_posted("3 weeks ago") - 21) < 0.01
    assert abs(_days_since_posted("1 month ago") - 30) < 0.01
    assert abs(_days_since_posted("30+ days ago") - 30) < 0.01
    assert abs(_days_since_posted("Posted 13 Days Ago") - 13) < 0.01


def test_absolute_dates():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # date-only strings parse as midnight, so age is < 24h
    assert abs(_days_since_posted(today)) < 1.0
    assert _days_since_posted("") is None
    assert _days_since_posted("garbage text") is None


def test_epoch_and_iso():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    assert abs(_days_since_posted(str(now_ms))) < 0.01
    iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert abs(_days_since_posted(iso)) < 0.01


# ---------------------------------------------------------------------------
# Algorithmic improvements: Typos, Modern Tech Synonyms, and Seniority
# ---------------------------------------------------------------------------

def test_typo_tolerance_fuzzy_match():
    # User types "pyton" instead of "python" or "kubernets" instead of "kubernetes"
    py_job = _job(title="Python Developer")
    k8s_job = _job(title="Kubernetes Administrator")
    assert score_job(py_job, "pyton developer") > 0.0
    assert query_matches({"title": "Python Developer"}, "pyton")
    assert query_matches({"title": "Kubernetes Administrator"}, "kubernets")


def test_modern_tech_synonyms():
    # K8s -> Kubernetes, Postgres -> PostgreSQL
    k8s_job = _job(title="Kubernetes SRE")
    pg_job = _job(title="PostgreSQL DBA")
    assert query_matches({"title": "Kubernetes SRE"}, "k8s")
    assert query_matches({"title": "PostgreSQL DBA"}, "postgres")
    assert score_job(k8s_job, "k8s") > 0.0
    assert score_job(pg_job, "postgres") > 0.0


def test_seniority_stage_ranking():
    # Seniority match should boost matching level
    sr_job = _job(title="Senior Python Engineer")
    jr_job = _job(title="Junior Python Engineer")
    assert score_job(sr_job, "senior python") > score_job(jr_job, "senior python")
    assert score_job(jr_job, "junior python") > score_job(sr_job, "junior python")
