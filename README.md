# Hireco — Job Aggregator with Relevance Ranking

A FastAPI web app that scrapes jobs from 11 live sources in parallel, unifies them
into one searchable feed, and ranks every result with a scoring engine — so the
default *"Sort by: Relevance"* actually means something.

```
py run.py            # → http://127.0.0.1:8000
```

## Features

- **Aggregation** — Indeed, LinkedIn, Python.org, RemoteOK, Remotive, Arbeitnow,
  Jobicy, WeWorkRemotely, Hacker News (Who's Hiring), HimalayasApp, plus 43
  company career sites, all fetched concurrently with per-source error isolation.
- **Relevance ranking** — a transparent, weighted scoring algorithm (see below);
  each card shows a "⚡ 92% match" badge when ranking is active.
- **Search & filters** — free-text query, location, job type, work mode, category,
  source; token-based matching with abbreviation awareness (`ml` ↔ machine
  learning, `js` ↔ javascript, plural-tolerant stemming).
- **Employer tools** — post a job (`/post-job`), verified/promoted postings
  (`/api/admin/posts/{uid}/verify|promote`).
- **Job seeker tools** — save jobs, salary insights (`/salaries`), job alerts
  (`/alerts`) with scheduled runs, application tracking (`/tracker`).
- **Stats** — per-category/mode/type/source counts and average salary on every
  search (`/api/jobs` → `stats`).
- **Resume match finder** (`/resume-matches`) — upload a resume, then see live
  roles ranked by fit with a transparent skills-gap breakdown.
- **Visual tracker** (`/tracker`) — drag applications between pipeline columns
  (Applied → Interview → Offer → Closed) or use each card's status menu.
- **Side-by-side compare** (`/compare-jobs`) — shortlist up to three roles and
  compare pay, location, mode and skills in one table.

## The ranking algorithm (`app/ranking.py`)

```
score = ( Σ field_weight × matched_query_tokens  +  phrase_bonuses ) × coverage_scale
        + recency_boost        (only when at least one token matched)

field weights : title 6.0 · skills 4.0 · company 1.5 · description 1.0 · location 0.5
phrase bonus  : full query phrase in title +10 · skills +4 · description +2
coverage      : scale = 0.5 + 0.5 × (query tokens matched / total)
recency       : 3.0 × e^(−days_old / 21) — parses "2 days ago", ISO dates,
                epoch ms, RFC822; unknown dates get no boost
```

Design notes:

- Each query token counts **once per field** — keyword-stuffed descriptions can't
  game the score.
- **Coverage scale** makes hitting *all* query tokens outrank hammering one token.
- Query tokenization drops stopwords/job-noise ("python **job** hiring" → `python`),
  light-stems plurals, and expands abbreviations **both directions** — searching
  "machine learning" finds postings titled "ML Engineer".
- Prefix matching is one-way (query stem must be a prefix of a posting word,
  5+ chars) so `develop` in a description never satisfies a `developer` query,
  and `java` never matches `javascript`.
- Ordering is deterministic — score → age → title — keeping pagination stable.

## API

| Endpoint | Description |
|---|---|
| `GET /api/jobs?query=&location=&job_type=&work_mode=&category=&source=&sort=&limit=&page=` | Search + filters + stats + pagination |
| `GET /api/sources` | Available sources |
| `GET /health` | Liveness + source list |
| `POST /api/save-job` / `POST /api/unsave-job` / `GET /api/saved-jobs` | Saved jobs |
| `POST /api/post-job` | Employer posting |
| `POST /api/admin/posts/{uid}/verify` · `/promote` (+ un-*) | Moderation |
| `POST/GET /api/alerts`, `POST /api/alerts/{id}/run`, `POST /api/alerts/run-all` | Saved-search alerts |
| `POST /api/track-job`, `GET /api/tracked`, `POST /api/tracked/{id}` | Application tracker |

`sort` values: `relevance` (default) · `date` · `salary-high` · `salary-low`.

## Development

```bash
pip install -r requirements.txt
py -m pytest tests/ -q        # 24 ranking-engine unit tests
py run.py                     # dev server on http://127.0.0.1:8000
```

### Stylesheets

Hireco uses two layers: `app/static/css/style.css` (the design system) and
`app/static/css/tailwind.css` (layout/spacing utility classes referenced by the
Jinja templates). After changing utility classes in templates, rebuild the
Tailwind layer with:

```bash
npx tailwindcss -c tailwind.config.js -i scripts/tailwind.input.css \
  -o app/static/css/tailwind.css --minify
```

A `Dockerfile` is included; the Jinja template cache is disabled in dev so
template edits show up on refresh.

## Project structure

```
app/
  main.py               # routes, filters, sorting, in-memory stores
  ranking.py            # relevance scoring engine
  db.py, alerts.py      # persistence + alert scheduler (newer modules)
  models.py             # pydantic schemas
  scrapers/             # base + per-source scrapers + aggregator
  utils/                # skills / salary extraction
  templates/, static/   # UI
tests/test_ranking.py   # unit tests for the ranking engine
```

## Contributing (for agents & humans)

This repo is edited by multiple agents in parallel — **pull before editing**
(`git pull --rebase`), keep changes small, and commit with descriptive messages.
