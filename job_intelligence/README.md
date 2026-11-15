# Job Intelligence Platform

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.105+-green.svg)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15+-blue.svg)](https://www.postgresql.org/)

**Enterprise-grade job scraping and intelligence platform** with AI-powered extraction, real-time streaming, and distributed architecture.

## 🚀 Features

### Core Scraping
- **20+ ATS Platforms**: Greenhouse, Lever, Workday, iCIMS, SmartRecruiters, BambooHR, Jobvite, Taleo, Eightfold, Phenom, Ashby, Workable, Recruitee, Teamtailor, Homerun, Personio, Comeet, Freshworks, Join, Otto
- **Generic HTML Fallback**: Intelligent parsing for custom career pages
- **Anti-Bot Evasion**: Browser fingerprinting, proxy rotation, CAPTCHA solving (2Captcha, CapSolver)
- **Distributed Architecture**: Horizontal scaling with priority queues

### AI-Powered Intelligence
- **Structured Extraction**: GPT-4/Claude for parsing unstructured job postings
- **Auto-Classification**: Categories, experience levels, job types, remote policies
- **Skill Normalization**: Taxonomy-based skill extraction and standardization
- **Salary Estimation**: Market-based compensation prediction
- **Company Enrichment**: Website, LinkedIn, Crunchbase data augmentation

### Real-Time & Streaming
- **Event-Driven**: Kafka/Redis Streams for job events
- **Webhooks**: Real-time notifications for job changes
- **Change Detection**: Incremental updates with diff tracking
- **Dead Letter Queue**: Automatic retry for failed messages

### Search & Analytics
- **Full-Text Search**: PostgreSQL + Elasticsearch
- **Vector Search**: Semantic similarity with embeddings (Qdrant/Pinecone/Weaviate)
- **Facets & Filters**: Dynamic filter counts for UI
- **GraphQL & REST APIs**: Flexible querying

### Enterprise Features
- **Multi-Tenancy**: Organization isolation
- **RBAC**: Role-based access control
- **Audit Logging**: Complete operation history
- **Scheduling**: Cron-based automated runs
- **Monitoring**: Prometheus metrics, OpenTelemetry tracing, Grafana dashboards
- **Kubernetes Ready**: Helm charts, operators, autoscaling

## 📦 Quick Start

### Installation

```bash
# Clone and install
git clone https://github.com/yourorg/job-intelligence
cd job-intelligence

# Install with all dependencies
pip install -e ".[dev]"

# Install Playwright browsers
playwright install chromium

# Set up environment
cp .env.example .env
# Edit .env with your configuration
```

### Configuration

```bash
# Core settings
export JOB_INTELLIGENCE__ENVIRONMENT=development
export JOB_INTELLIGENCE__DATABASE__HOST=localhost
export JOB_INTELLIGENCE__DATABASE__PASSWORD=secure_password
export JOB_INTELLIGENCE__REDIS__HOST=localhost
export JOB_INTELLIGENCE__KAFKA__BOOTSTRAP_SERVERS=localhost:9092

# AI (optional but recommended)
export JOB_INTELLIGENCE__AI__OPENAI_API_KEY=sk-...
export JOB_INTELLIGENCE__AI__ANTHROPIC_API_KEY=sk-ant-...

# Proxy (for production scale)
export JOB_INTELLIGENCE__PROXY__ENABLED=true
export JOB_INTELLIGENCE__PROXY__PROVIDERS=["brightdata", "oxylabs"]

# CAPTCHA (for protected sites)
export JOB_INTELLIGENCE__CAPTCHA__ENABLED=true
export JOB_INTELLIGENCE__CAPTCHA__PROVIDER=2captcha
export JOB_INTELLIGENCE__CAPTCHA__API_KEY=...
```

### Run Scraping

```bash
# Initialize database
job-intelligence db migrate

# Import companies
job-intelligence companies import --file companies.json

# Run full scrape
job-intelligence scrape --mode full --limit 100

# Run incremental (scheduled)
job-intelligence scheduler start
```

### Start API Server

```bash
# Development
job-intelligence serve --reload

# Production
job-intelligence serve --workers 4 --host 0.0.0.0 --port 8000
```

### GraphQL API

```bash
# Query jobs
curl -X POST http://localhost:8000/graphql \
  -H "Content-Type: application/json" \
  -d '{"query": "{ jobs(input: {query: \"python\", remotePolicy: \"remote\", pageSize: 10}) { jobs { title company location remotePolicy salaryMin salaryMax } total } }"}'

# Query companies
curl -X POST http://localhost:8000/graphql \
  -H "Content-Type: application/json" \
  -d '{"query": "{ companies { name domain industry size careerUrl atsPlatform } }"}'
```

### REST API

```bash
# Search jobs
curl "http://localhost:8000/api/v1/jobs?query=python&remote_policy=remote&page_size=20"

# Get company
curl "http://localhost:8000/api/v1/companies/domain/stripe.com"

# Start scraping run
curl -X POST "http://localhost:8000/api/v1/scraping/runs" \
  -H "Content-Type: application/json" \
  -d '{"mode": "incremental"}'
```

## 🏗 Architecture

```
┌─────────────────────────────────────────────────────────────────┐
                    JOB INTELLIGENCE PLATFORM
└─────────────────────────────────────────────────────────────────┘

┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
│   SOURCES   │─▶│  INGESTION  │─▶│ PROCESSING  │─▶│  STORAGE    │
│             │  │   LAYER     │  │  PIPELINE   │  │   LAYER     │
├─────────────┤  ├─────────────┤  ├─────────────┤  ├─────────────┤
│• Company API│  │• Kafka/Redis│  │• AI Parser  │  │• PostgreSQL │
│• Career Sites│  │• Rate Limit │  │• Classifier │  │• Elasticsearch│
│• Job Boards │  │• Dedupe     │  │• Enricher   │  │• Redis Cache│
│• RSS/Feeds  │  │• Priority Q │  │• Normalizer │  │• Vector DB  │
│• Partner API│  │• Retry/DLQ  │  │• Validator  │  │• S3/Blob    │
└─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘
       │                │                │                │
       ▼                ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    ORCHESTRATION & MONITORING                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐             │
│  │  Scheduler  │  │  Metrics    │  │  Tracing    │             │
│  │  (Cron)     │  │  (Prom)     │  │  (OTel)     │             │
│  └─────────────┘  └─────────────┘  └─────────────┘             │
└─────────────────────────────────────────────────────────────────┘
```

## 🔧 Company Configuration

```json
[
  {
    "name": "Stripe",
    "domain": "stripe.com",
    "career_url": "https://boards.greenhouse.io/stripe",
    "ats_platform": "greenhouse",
    "ats_config": {"board_token": "stripe"},
    "industry": ["fintech", "payments"],
    "size": "1001-5000",
    "funding_stage": "series_e",
    "tags": ["api-first", "remote-friendly"]
  },
  {
    "name": "Airbnb",
    "domain": "airbnb.com",
    "career_url": "https://jobs.lever.co/airbnb",
    "ats_platform": "lever",
    "ats_config": {"company_slug": "airbnb"},
    "industry": ["travel", "marketplace"],
    "size": "5001-10000",
    "funding_stage": "ipo"
  },
  {
    "name": "Microsoft",
    "domain": "microsoft.com",
    "career_url": "https://careers.microsoft.com/us/en/search-results",
    "ats_platform": "workday",
    "ats_config": {"tenant": "microsoft", "site": "microsoft-careers"},
    "industry": ["technology", "cloud"],
    "size": "10000+",
    "funding_stage": "ipo"
  }
]
```

## 📊 Expected Scale

| Company Type | Jobs/Company | 500 Companies |
|--------------|--------------|---------------|
| Greenhouse   | 50-500       | 25,000-250,000|
| Lever        | 50-300       | 25,000-150,000|
| Workday      | 200-2,000    | 100,000-1M    |
| Custom       | 10-100       | 5,000-50,000  |
| **Total**    |              | **150K-1.5M** |

## 🔒 Legal & Ethics

- Respects `robots.txt` and `Terms of Service`
- Configurable rate limiting per domain
- Identifies with descriptive User-Agent
- Supports official partner APIs where available
- Data retention policies built-in

## 🐳 Docker Deployment

```yaml
# docker-compose.yml
services:
  api:
    build: .
    ports: ["8000:8000"]
    environment:
      - DATABASE_URL=postgresql://postgres@db:5432/jobs
      - REDIS_URL=redis://redis:6379
    depends_on: [db, redis]
  
  worker:
    build: .
    command: job-intelligence scrape --mode incremental
    deploy:
      replicas: 3
    depends_on: [redis, kafka]
  
  scheduler:
    build: .
    command: job-intelligence scheduler start
    depends_on: [redis]
  
  db:
    image: postgres:15
    volumes: [postgres_data:/var/lib/postgresql/data]
  
  redis:
    image: redis:7-alpine
  
  kafka:
    image: confluentinc/cp-kafka:7.5.0
```

## 📈 Monitoring

```bash
# Prometheus metrics
curl http://localhost:8000/metrics

# Grafana dashboards included:
# - Scraping throughput & latency
# - Job discovery rates
# - AI extraction accuracy
# - Queue depths & processing times
# - Error rates by source
# - Proxy health & CAPTCHA solve rates
```

## 🤝 Contributing

1. Fork the repository
2. Create feature branch (`git checkout -b feature/amazing-feature`)
3. Run tests (`pytest`)
4. Run linting (`ruff check . && black --check .`)
5. Submit PR

## 📄 License

MIT License - see [LICENSE](LICENSE) for details.

## 🙋 Support

- **Issues**: [GitHub Issues](https://github.com/yourorg/job-intelligence/issues)
- **Discussions**: [GitHub Discussions](https://github.com/yourorg/job-intelligence/discussions)
- **Security**: security@yourorg.com
- **Enterprise**: sales@yourorg.com

---

**Built with ❤️ for the job market intelligence community**