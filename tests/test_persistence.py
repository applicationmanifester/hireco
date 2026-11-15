import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.persistence import Database, get_database

db = Database(':memory:')
db.migrate()

JOB = {'uid': 'u1', 'source': 'naukri', 'title': 'Senior Python Engineer',
       'company': 'Hireco Labs', 'location': 'Bengaluru',
       'url': 'https://example.com/1', 'description': 'Flask and sqlite',
       'category': 'engineering', 'job_type': 'full_time',
       'work_mode': 'remote', 'salary_min': 1200000,
       'salary_max': 1800000, 'salary_currency': 'INR',
       'posted_at': '2026-11-13T10:00:00Z',
       'raw': {'skills': ['python', 'flask']}}


def check(name, fn):
    try:
        fn()
        print('PASS', name)
    except Exception as e:
        print('FAIL', name, '->', type(e).__name__, e)
        raise SystemExit(1)


def t_ingest():
    assert db.upsert_posting(JOB) == 'inserted'
    j2 = dict(JOB)
    j2['title'] = 'Staff Python Engineer'
    assert db.upsert_posting(j2) == 'updated'
    bulk = []
    for i in range(2, 12):
        b = dict(JOB)
        b['uid'] = 'u%d' % i
        b['title'] = 'Role %d' % i
        bulk.append(b)
    counts = db.upsert_postings(bulk)
    assert counts == {'inserted': 10, 'updated': 0, 'skipped': 0}, counts

check('ingest_upsert_counts', t_ingest)


def t_title_guard():
    try:
        db.upsert_posting({'uid': 'bad'})
    except ValueError:
        return
    raise AssertionError('missing title accepted')

check('missing_title_rejected', t_title_guard)


def t_search():
    rows = db.search_postings(query='python engineer')
    assert len(rows) == 1 and rows[0]['uid'] == 'u1', rows
    assert rows[0]['raw']['skills'] == ['python', 'flask']
    rows2 = db.search_postings(category='engineering', work_mode='remote')
    assert len(rows2) == 11
    rows3 = db.search_postings(category='engineering', work_mode='onsite')
    assert len(rows3) == 0

check('search_filters', t_search)


def t_saved_jobs():
    assert db.save_job(42, 'u1') is True
    assert db.save_job(42, 'u1') is False
    assert db.is_saved(42, 'u1') is True
    assert db.is_saved(43, 'u1') is False
    lst = db.list_saved_jobs(42)
    assert len(lst) == 1 and lst[0]['uid'] == 'u1' and lst[0]['save_id']
    assert db.unsave_job(42, 'u1') is True
    assert db.unsave_job(42, 'u1') is False
    assert db.is_saved(42, 'u1') is False

check('saved_jobs_roundtrip', t_saved_jobs)


def t_saved_searches():
    s = db.create_saved_search(42, 'backend', query='python',
                               location='Bengaluru', alert_enabled=True)
    db.create_saved_search(42, 'backend', query='python django')
    all_s = db.list_saved_searches(42)
    assert len(all_s) == 1 and all_s[0]['query'] == 'python django'
    assert db.update_saved_search(s['id'], 42, alert_enabled=False,
                                  sort='recent') is True
    prev = db.mark_search_run(s['id'], ['u1', 'u9'])
    assert prev == [], prev
    prev2 = db.mark_search_run(s['id'], ['u1', 'u11'])
    assert prev2 == ['u1', 'u9'], prev2
    assert db.delete_saved_search(s['id'], 43) is False
    assert db.delete_saved_search(s['id'], 42) is True

check('saved_searches_alert_diff', t_saved_searches)


def t_history():
    db.log_search(42, 'python', 'Bengaluru', 'engineering', 25)
    rec = db.recent_searches(42)
    assert rec and rec[0]['result_count'] == 25

check('search_history', t_history)


def t_stats():
    st = db.stats()
    assert st['postings'] == 11 and st['schema_version'] == 1
    hc = db.health_check()
    assert hc['status'] == 'ok'

check('stats_health', t_stats)


def t_persistence():
    d = tempfile.mkdtemp()
    p = os.path.join(d, 't.db')
    df = Database(p)
    df.migrate()
    bulk = []
    for i in range(1, 11):
        b = dict(JOB)
        b['uid'] = 'f%d' % i
        b['title'] = 'F %d' % i
        bulk.append(b)
    df.upsert_postings(bulk)
    df.save_job(7, 'f3')
    df.close()
    df2 = Database(p)
    df2.migrate()
    assert df2.count_postings() == 10
    assert df2.is_saved(7, 'f3') is True

check('file_persistence_reopen', t_persistence)


def t_singleton():
    a = get_database(':memory:')
    b = get_database(':memory:')
    assert a is b

check('singleton_identity', t_singleton)

print('ALL_TESTS_PASSED')
