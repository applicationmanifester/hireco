-- Job Intelligence Platform Database Schema
-- Run with: psql -U postgres -d job_intelligence -f schema.sql

-- Enable extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "btree_gin";
CREATE EXTENSION IF NOT EXISTS "pgvector";

-- ============================================================================
-- ENUMS
-- ============================================================================

CREATE TYPE job_source AS ENUM (
    'greenhouse', 'lever', 'workday', 'icims', 'smartrecruiters', 'bamboohr',
    'jobvite', 'taleo', 'brassring', 'eightfold', 'phenom', 'custom', 'unknown',
    'linkedin', 'indeed', 'glassdoor', 'ziprecruiter', 'wellfound', 'otto',
    'join', 'personio', 'recruitee', 'teamtailor', 'homerun', 'ashby',
    'freshworks', 'workable', 'comeet', 'jobs2careers', 'adzuna', 'jobsch',
    'careerbuilder', 'monster', 'dice', 'hiringthing', 'breezy', 'jazzhr',
    'recruiting', 'manual', 'api', 'partner', 'rss', 'email'
);

CREATE TYPE job_type AS ENUM (
    'full_time', 'part_time', 'contract', 'freelance', 'internship',
    'temporary', 'seasonal', 'volunteer', 'apprenticeship', 'co_op',
    'per_diem', 'unknown'
);

CREATE TYPE experience_level AS ENUM (
    'intern', 'entry', 'junior', 'mid', 'senior', 'lead', 'principal',
    'staff', 'distinguished', 'fellow', 'executive', 'vp', 'director',
    'manager', 'unknown'
);

CREATE TYPE remote_policy AS ENUM (
    'onsite', 'hybrid', 'remote', 'remote_first', 'distributed',
    'flexible', 'unspecified'
);

CREATE TYPE company_size AS ENUM (
    '1-10', '11-50', '51-200', '201-500', '501-1000',
    '1001-5000', '5001-10000', '10000+', 'unknown'
);

CREATE TYPE funding_stage AS ENUM (
    'pre_seed', 'seed', 'series_a', 'series_b', 'series_c', 'series_d',
    'series_e', 'series_f', 'ipo', 'acquired', 'bootstrapped',
    'non_profit', 'government', 'unknown'
);

CREATE TYPE industry AS ENUM (
    'technology', 'fintech', 'healthcare', 'education', 'ecommerce',
    'financial_services', 'real_estate', 'manufacturing', 'retail',
    'media', 'transportation', 'energy', 'telecommunications',
    'consulting', 'non_profit', 'government', 'crypto_blockchain',
    'ai_ml', 'biotech', 'aerospace', 'automotive', 'gaming',
    'food_delivery', 'travel', 'hr_tech', 'devops', 'security',
    'data', 'other'
);

CREATE TYPE scraping_status AS ENUM (
    'pending', 'queued', 'running', 'completed', 'failed',
    'partial', 'cancelled', 'retrying'
);

CREATE TYPE processing_status AS ENUM (
    'raw', 'parsed', 'enriched', 'classified', 'deduplicated',
    'indexed', 'archived', 'error'
);

-- ============================================================================
-- COMPANIES TABLE
-- ============================================================================

CREATE TABLE companies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    domain VARCHAR(255) UNIQUE NOT NULL,
    logo_url TEXT DEFAULT '',
    favicon_url TEXT DEFAULT '',
    description TEXT DEFAULT '',
    mission TEXT DEFAULT '',
    values TEXT[] DEFAULT '{}',
    industry industry[] DEFAULT '{}',
    size company_size DEFAULT 'unknown',
    employee_count INTEGER,
    funding_stage funding_stage DEFAULT 'unknown',
    total_funding NUMERIC(20, 2),
    last_funding_date TIMESTAMPTZ,
    investors TEXT[] DEFAULT '{}',
    headquarters JSONB DEFAULT '{}',
    offices JSONB DEFAULT '[]',
    remote_policy remote_policy DEFAULT 'unspecified',
    career_url TEXT DEFAULT '',
    ats_platform job_source DEFAULT 'unknown',
    ats_config JSONB DEFAULT '{}',
    job_board_url TEXT DEFAULT '',
    website TEXT DEFAULT '',
    linkedin_url TEXT DEFAULT '',
    twitter_url TEXT DEFAULT '',
    github_url TEXT DEFAULT '',
    crunchbase_url TEXT DEFAULT '',
    angellist_url TEXT DEFAULT '',
    glassdoor_url TEXT DEFAULT '',
    levels_fyi_url TEXT DEFAULT '',
    founded_year INTEGER,
    revenue_range VARCHAR(100) DEFAULT '',
    valuation NUMERIC(20, 2),
    stock_symbol VARCHAR(20) DEFAULT '',
    tags TEXT[] DEFAULT '{}',
    tech_stack TEXT[] DEFAULT '{}',
    categories TEXT[] DEFAULT '{}',
    last_scraped_at TIMESTAMPTZ,
    scrape_frequency_hours INTEGER DEFAULT 24,
    scrape_priority INTEGER DEFAULT 1,
    active BOOLEAN DEFAULT TRUE,
    scrape_errors INTEGER DEFAULT 0,
    last_scrape_status scraping_status DEFAULT 'pending',
    enriched_at TIMESTAMPTZ,
    enrichment_source VARCHAR(100) DEFAULT '',
    enrichment_data JSONB DEFAULT '{}',
    fingerprint VARCHAR(32) UNIQUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_companies_domain ON companies(domain);
CREATE INDEX idx_companies_ats ON companies(ats_platform);
CREATE INDEX idx_companies_active ON companies(active);
CREATE INDEX idx_companies_scrape_priority ON companies(scrape_priority, last_scraped_at);
CREATE INDEX idx_companies_industry ON companies USING GIN(industry);
CREATE INDEX idx_companies_tags ON companies USING GIN(tags);
CREATE INDEX idx_companies_fingerprint ON companies(fingerprint);

-- ============================================================================
-- JOBS TABLE
-- ============================================================================

CREATE TABLE jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    external_id VARCHAR(255) NOT NULL,
    source job_source NOT NULL,
    source_url TEXT DEFAULT '',
    apply_url TEXT DEFAULT '',
    title VARCHAR(500) NOT NULL,
    company VARCHAR(500) NOT NULL,
    company_domain VARCHAR(255) NOT NULL,
    department VARCHAR(255) DEFAULT '',
    team VARCHAR(255) DEFAULT '',
    division VARCHAR(255) DEFAULT '',
    description TEXT DEFAULT '',
    description_html TEXT DEFAULT '',
    description_raw TEXT DEFAULT '',
    requirements TEXT DEFAULT '',
    responsibilities TEXT DEFAULT '',
    qualifications TEXT DEFAULT '',
    nice_to_have TEXT DEFAULT '',
    benefits TEXT DEFAULT '',
    perks TEXT DEFAULT '',
    location JSONB DEFAULT '{}',
    job_type job_type DEFAULT 'unknown',
    experience_level experience_level DEFAULT 'unknown',
    remote_policy remote_policy DEFAULT 'unspecified',
    salary JSONB DEFAULT '{}',
    compensation_package JSONB DEFAULT '{}',
    posted_date TIMESTAMPTZ,
    updated_date TIMESTAMPTZ,
    expires_date TIMESTAMPTZ,
    filled_date TIMESTAMPTZ,
    scraped_date TIMESTAMPTZ DEFAULT NOW(),
    tags TEXT[] DEFAULT '{}',
    skills TEXT[] DEFAULT '{}',
    technologies TEXT[] DEFAULT '{}',
    categories TEXT[] DEFAULT '{}',
    keywords TEXT[] DEFAULT '{}',
    raw_data JSONB DEFAULT '{}',
    raw_html TEXT DEFAULT '',
    page_metadata JSONB DEFAULT '{}',
    company_logo_url TEXT DEFAULT '',
    company_description TEXT DEFAULT '',
    company_size company_size DEFAULT 'unknown',
    company_industry industry[] DEFAULT '{}',
    processing_status processing_status DEFAULT 'raw',
    processing_errors TEXT[] DEFAULT '{}',
    processing_warnings TEXT[] DEFAULT '{}',
    enriched_at TIMESTAMPTZ,
    classification_confidence NUMERIC(3, 2) DEFAULT 0.0,
    search_vector TSVECTOR,
    embedding VECTOR(1536),
    fingerprint VARCHAR(32) UNIQUE NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Unique constraint for deduplication
CREATE UNIQUE INDEX uq_job_source_external ON jobs(source, external_id);

-- Indexes
CREATE INDEX idx_jobs_company ON jobs(company);
CREATE INDEX idx_jobs_company_domain ON jobs(company_domain);
CREATE INDEX idx_jobs_source ON jobs(source);
CREATE INDEX idx_jobs_fingerprint ON jobs(fingerprint);
CREATE INDEX idx_jobs_content_hash ON jobs(content_hash);
CREATE INDEX idx_jobs_posted_date ON jobs(posted_date DESC NULLS LAST);
CREATE INDEX idx_jobs_scraped_date ON jobs(scraped_date DESC);
CREATE INDEX idx_jobs_expires_date ON jobs(expires_date) WHERE expires_date IS NOT NULL;
CREATE INDEX idx_jobs_job_type ON jobs(job_type);
CREATE INDEX idx_jobs_experience_level ON jobs(experience_level);
CREATE INDEX idx_jobs_remote_policy ON jobs(remote_policy);
CREATE INDEX idx_jobs_processing_status ON jobs(processing_status);
CREATE INDEX idx_jobs_location_remote ON jobs((location->>'remote')) WHERE (location->>'remote')::boolean = true;
CREATE INDEX idx_jobs_location_city ON jobs((location->>'city'));
CREATE INDEX idx_jobs_salary_min ON jobs((salary->>'min_amount')::numeric) WHERE (salary->>'min_amount') IS NOT NULL;
CREATE INDEX idx_jobs_salary_max ON jobs((salary->>'max_amount')::numeric) WHERE (salary->>'max_amount') IS NOT NULL;
CREATE INDEX idx_jobs_tags ON jobs USING GIN(tags);
CREATE INDEX idx_jobs_skills ON jobs USING GIN(skills);
CREATE INDEX idx_jobs_technologies ON jobs USING GIN(technologies);
CREATE INDEX idx_jobs_categories ON jobs USING GIN(categories);
CREATE INDEX idx_jobs_keywords ON jobs USING GIN(keywords);
CREATE INDEX idx_jobs_search_vector ON jobs USING GIN(search_vector);
CREATE INDEX idx_jobs_embedding ON jobs USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX idx_jobs_company_domain_posted ON jobs(company_domain, posted_date DESC);
CREATE INDEX idx_jobs_active_posted ON jobs(expires_date, posted_date DESC) WHERE expires_date IS NULL OR expires_date > NOW();

-- ============================================================================
-- SCRAPING JOBS TABLE
-- ============================================================================

CREATE TABLE scraping_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id UUID NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    company_name VARCHAR(500) NOT NULL,
    company_domain VARCHAR(255) NOT NULL,
    career_url TEXT DEFAULT '',
    ats_platform job_source DEFAULT 'unknown',
    status scraping_status DEFAULT 'pending',
    priority INTEGER DEFAULT 1,
    scheduled_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    pages_scraped INTEGER DEFAULT 0,
    jobs_found INTEGER DEFAULT 0,
    jobs_new INTEGER DEFAULT 0,
    jobs_updated INTEGER DEFAULT 0,
    jobs_failed INTEGER DEFAULT 0,
    errors TEXT[] DEFAULT '{}',
    warnings TEXT[] DEFAULT '{}',
    stats JSONB DEFAULT '{}',
    retry_count INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 3,
    parent_job_id UUID REFERENCES scraping_jobs(id) ON DELETE SET NULL,
    worker_id VARCHAR(100) DEFAULT '',
    worker_hostname VARCHAR(255) DEFAULT '',
    config_snapshot JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_scraping_jobs_company ON scraping_jobs(company_id);
CREATE INDEX idx_scraping_jobs_status ON scraping_jobs(status);
CREATE INDEX idx_scraping_jobs_scheduled ON scraping_jobs(scheduled_at);
CREATE INDEX idx_scraping_jobs_worker ON scraping_jobs(worker_id);
CREATE INDEX idx_scraping_jobs_priority ON scraping_jobs(priority DESC, scheduled_at);

-- ============================================================================
-- SCRAPING RUNS TABLE
-- ============================================================================

CREATE TABLE scraping_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) DEFAULT '',
    description TEXT DEFAULT '',
    trigger VARCHAR(50) DEFAULT 'manual',
    status scraping_status DEFAULT 'pending',
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    companies_total INTEGER DEFAULT 0,
    companies_queued INTEGER DEFAULT 0,
    companies_running INTEGER DEFAULT 0,
    companies_completed INTEGER DEFAULT 0,
    companies_failed INTEGER DEFAULT 0,
    jobs_found INTEGER DEFAULT 0,
    jobs_new INTEGER DEFAULT 0,
    jobs_updated INTEGER DEFAULT 0,
    jobs_failed INTEGER DEFAULT 0,
    errors TEXT[] DEFAULT '{}',
    config JSONB DEFAULT '{}',
    duration_seconds NUMERIC(10, 2) DEFAULT 0.0,
    avg_jobs_per_company NUMERIC(10, 2) DEFAULT 0.0,
    success_rate NUMERIC(5, 4) DEFAULT 0.0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_scraping_runs_status ON scraping_runs(status);
CREATE INDEX idx_scraping_runs_started ON scraping_runs(started_at DESC);
CREATE INDEX idx_scraping_runs_trigger ON scraping_runs(trigger);

-- ============================================================================
-- SKILL TAXONOMY TABLE
-- ============================================================================

CREATE TABLE skill_taxonomy (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    version VARCHAR(50) DEFAULT '1.0',
    skills JSONB DEFAULT '{}',
    categories TEXT[] DEFAULT '{}',
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- ============================================================================
-- WEBHOOK CONFIGS TABLE
-- ============================================================================

CREATE TABLE webhook_configs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    url TEXT NOT NULL,
    events TEXT[] DEFAULT '{}',
    secret VARCHAR(255) DEFAULT '',
    active BOOLEAN DEFAULT TRUE,
    retry_count INTEGER DEFAULT 3,
    timeout INTEGER DEFAULT 30,
    headers JSONB DEFAULT '{}',
    filter JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_webhook_configs_active ON webhook_configs(active);

-- ============================================================================
-- EXPORT JOBS TABLE
-- ============================================================================

CREATE TABLE export_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) DEFAULT '',
    format VARCHAR(20) DEFAULT 'json',
    filters JSONB DEFAULT '{}',
    status scraping_status DEFAULT 'pending',
    file_path TEXT DEFAULT '',
    file_size BIGINT DEFAULT 0,
    record_count INTEGER DEFAULT 0,
    download_url TEXT DEFAULT '',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_export_jobs_status ON export_jobs(status);

-- ============================================================================
-- IMPORT JOBS TABLE
-- ============================================================================

CREATE TABLE import_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) DEFAULT '',
    source VARCHAR(50) DEFAULT '',
    file_path TEXT DEFAULT '',
    format VARCHAR(50) DEFAULT '',
    status scraping_status DEFAULT 'pending',
    total_records INTEGER DEFAULT 0,
    processed_records INTEGER DEFAULT 0,
    successful_records INTEGER DEFAULT 0,
    failed_records INTEGER DEFAULT 0,
    errors TEXT[] DEFAULT '{}',
    mapping JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- ============================================================================
-- EVENT LOG TABLE (for audit trail)
-- ============================================================================

CREATE TABLE event_log (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    event_type VARCHAR(100) NOT NULL,
    entity_type VARCHAR(50) NOT NULL,
    entity_id UUID NOT NULL,
    payload JSONB DEFAULT '{}',
    previous_payload JSONB DEFAULT '{}',
    changed_fields TEXT[] DEFAULT '{}',
    user_id UUID,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_event_log_entity ON event_log(entity_type, entity_id);
CREATE INDEX idx_event_log_type ON event_log(event_type);
CREATE INDEX idx_event_log_created ON event_log(created_at DESC);

-- ============================================================================
-- TRIGGERS & FUNCTIONS
-- ============================================================================

-- Updated at trigger
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply updated_at trigger to all tables
CREATE TRIGGER update_companies_updated_at BEFORE UPDATE ON companies
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_jobs_updated_at BEFORE UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_scraping_jobs_updated_at BEFORE UPDATE ON scraping_jobs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_scraping_runs_updated_at BEFORE UPDATE ON scraping_runs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_skill_taxonomy_updated_at BEFORE UPDATE ON skill_taxonomy
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_webhook_configs_updated_at BEFORE UPDATE ON webhook_configs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_export_jobs_updated_at BEFORE UPDATE ON export_jobs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_import_jobs_updated_at BEFORE UPDATE ON import_jobs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Search vector trigger
CREATE OR REPLACE FUNCTION update_job_search_vector()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vector :=
        setweight(to_tsvector('english', COALESCE(NEW.title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(NEW.company, '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(NEW.description, '')), 'C') ||
        setweight(to_tsvector('english', COALESCE(NEW.requirements, '')), 'C') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.tags, ' '), '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.skills, ' '), '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.technologies, ' '), '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.categories, ' '), '')), 'B');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_update_job_search ON jobs;
CREATE TRIGGER trigger_update_job_search
    BEFORE INSERT OR UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION update_job_search_vector();

-- Event logging trigger
CREATE OR REPLACE FUNCTION log_job_changes()
RETURNS TRIGGER AS $$
DECLARE
    changed_fields TEXT[] := '{}';
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO event_log (event_type, entity_type, entity_id, payload, changed_fields)
        VALUES ('created', 'job', NEW.id, to_jsonb(NEW), ARRAY['*']);
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        -- Find changed fields
        IF OLD.title IS DISTINCT FROM NEW.title THEN changed_fields := array_append(changed_fields, 'title'); END IF;
        IF OLD.description IS DISTINCT FROM NEW.description THEN changed_fields := array_append(changed_fields, 'description'); END IF;
        IF OLD.location IS DISTINCT FROM NEW.location THEN changed_fields := array_append(changed_fields, 'location'); END IF;
        IF OLD.salary IS DISTINCT FROM NEW.salary THEN changed_fields := array_append(changed_fields, 'salary'); END IF;
        IF OLD.job_type IS DISTINCT FROM NEW.job_type THEN changed_fields := array_append(changed_fields, 'job_type'); END IF;
        IF OLD.experience_level IS DISTINCT FROM NEW.experience_level THEN changed_fields := array_append(changed_fields, 'experience_level'); END IF;
        IF OLD.remote_policy IS DISTINCT FROM NEW.remote_policy THEN changed_fields := array_append(changed_fields, 'remote_policy'); END IF;
        IF OLD.status IS DISTINCT FROM NEW.status THEN changed_fields := array_append(changed_fields, 'status'); END IF;
        IF OLD.skills IS DISTINCT FROM NEW.skills THEN changed_fields := array_append(changed_fields, 'skills'); END IF;
        IF OLD.tags IS DISTINCT FROM NEW.tags THEN changed_fields := array_append(changed_fields, 'tags'); END IF;
        IF OLD.expires_date IS DISTINCT FROM NEW.expires_date THEN changed_fields := array_append(changed_fields, 'expires_date'); END IF;
        IF OLD.filled_date IS DISTINCT FROM NEW.filled_date THEN changed_fields := array_append(changed_fields, 'filled_date'); END IF;
        
        IF array_length(changed_fields, 1) > 0 THEN
            INSERT INTO event_log (event_type, entity_type, entity_id, payload, previous_payload, changed_fields)
            VALUES ('updated', 'job', NEW.id, to_jsonb(NEW), to_jsonb(OLD), changed_fields);
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        INSERT INTO event_log (event_type, entity_type, entity_id, payload, changed_fields)
        VALUES ('deleted', 'job', OLD.id, to_jsonb(OLD), ARRAY['*']);
        RETURN OLD;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_log_job_changes ON jobs;
CREATE TRIGGER trigger_log_job_changes
    AFTER INSERT OR UPDATE OR DELETE ON jobs
    FOR EACH ROW EXECUTE FUNCTION log_job_changes();

-- Upsert function for jobs
CREATE OR REPLACE FUNCTION upsert_job(
    p_external_id VARCHAR(255),
    p_source job_source,
    p_source_url TEXT,
    p_apply_url TEXT,
    p_title VARCHAR(500),
    p_company VARCHAR(500),
    p_company_domain VARCHAR(255),
    p_department VARCHAR(255),
    p_team VARCHAR(255),
    p_division VARCHAR(255),
    p_description TEXT,
    p_description_html TEXT,
    p_description_raw TEXT,
    p_requirements TEXT,
    p_responsibilities TEXT,
    p_qualifications TEXT,
    p_nice_to_have TEXT,
    p_benefits TEXT,
    p_perks TEXT,
    p_location JSONB,
    p_job_type job_type,
    p_experience_level experience_level,
    p_remote_policy remote_policy,
    p_salary JSONB,
    p_compensation_package JSONB,
    p_posted_date TIMESTAMPTZ,
    p_updated_date TIMESTAMPTZ,
    p_expires_date TIMESTAMPTZ,
    p_filled_date TIMESTAMPTZ,
    p_scraped_date TIMESTAMPTZ,
    p_tags TEXT[],
    p_skills TEXT[],
    p_technologies TEXT[],
    p_categories TEXT[],
    p_keywords TEXT[],
    p_raw_data JSONB,
    p_raw_html TEXT,
    p_page_metadata JSONB,
    p_company_logo_url TEXT,
    p_company_description TEXT,
    p_company_size company_size,
    p_company_industry industry[],
    p_processing_status processing_status,
    p_processing_errors TEXT[],
    p_processing_warnings TEXT[],
    p_enriched_at TIMESTAMPTZ,
    p_classification_confidence NUMERIC(3,2),
    p_search_vector TSVECTOR,
    p_embedding VECTOR(1536),
    p_fingerprint VARCHAR(32),
    p_content_hash VARCHAR(64)
) RETURNS VOID AS $$
BEGIN
    INSERT INTO jobs (
        external_id, source, source_url, apply_url, title, company, company_domain,
        department, team, division, description, description_html, description_raw,
        requirements, responsibilities, qualifications, nice_to_have, benefits, perks,
        location, job_type, experience_level, remote_policy, salary, compensation_package,
        posted_date, updated_date, expires_date, filled_date, scraped_date,
        tags, skills, technologies, categories, keywords,
        raw_data, raw_html, page_metadata, company_logo_url, company_description,
        company_size, company_industry, processing_status, processing_errors,
        processing_warnings, enriched_at, classification_confidence,
        search_vector, embedding, fingerprint, content_hash
    ) VALUES (
        p_external_id, p_source, p_source_url, p_apply_url, p_title, p_company, p_company_domain,
        p_department, p_team, p_division, p_description, p_description_html, p_description_raw,
        p_requirements, p_responsibilities, p_qualifications, p_nice_to_have, p_benefits, p_perks,
        p_location, p_job_type, p_experience_level, p_remote_policy, p_salary, p_compensation_package,
        p_posted_date, p_updated_date, p_expires_date, p_filled_date, p_scraped_date,
        p_tags, p_skills, p_technologies, p_categories, p_keywords,
        p_raw_data, p_raw_html, p_page_metadata, p_company_logo_url, p_company_description,
        p_company_size, p_company_industry, p_processing_status, p_processing_errors,
        p_processing_warnings, p_enriched_at, p_classification_confidence,
        p_search_vector, p_embedding, p_fingerprint, p_content_hash
    )
    ON CONFLICT (source, external_id) DO UPDATE SET
        source_url = EXCLUDED.source_url,
        apply_url = EXCLUDED.apply_url,
        title = EXCLUDED.title,
        company = EXCLUDED.company,
        company_domain = EXCLUDED.company_domain,
        department = EXCLUDED.department,
        team = EXCLUDED.team,
        division = EXCLUDED.division,
        description = EXCLUDED.description,
        description_html = EXCLUDED.description_html,
        description_raw = EXCLUDED.description_raw,
        requirements = EXCLUDED.requirements,
        responsibilities = EXCLUDED.responsibilities,
        qualifications = EXCLUDED.qualifications,
        nice_to_have = EXCLUDED.nice_to_have,
        benefits = EXCLUDED.benefits,
        perks = EXCLUDED.perks,
        location = EXCLUDED.location,
        job_type = EXCLUDED.job_type,
        experience_level = EXCLUDED.experience_level,
        remote_policy = EXCLUDED.remote_policy,
        salary = EXCLUDED.salary,
        compensation_package = EXCLUDED.compensation_package,
        posted_date = EXCLUDED.posted_date,
        updated_date = EXCLUDED.updated_date,
        expires_date = EXCLUDED.expires_date,
        filled_date = EXCLUDED.filled_date,
        scraped_date = EXCLUDED.scraped_date,
        tags = EXCLUDED.tags,
        skills = EXCLUDED.skills,
        technologies = EXCLUDED.technologies,
        categories = EXCLUDED.categories,
        keywords = EXCLUDED.keywords,
        raw_data = EXCLUDED.raw_data,
        raw_html = EXCLUDED.raw_html,
        page_metadata = EXCLUDED.page_metadata,
        company_logo_url = EXCLUDED.company_logo_url,
        company_description = EXCLUDED.company_description,
        company_size = EXCLUDED.company_size,
        company_industry = EXCLUDED.company_industry,
        processing_status = EXCLUDED.processing_status,
        processing_errors = EXCLUDED.processing_errors,
        processing_warnings = EXCLUDED.processing_warnings,
        enriched_at = EXCLUDED.enriched_at,
        classification_confidence = EXCLUDED.classification_confidence,
        search_vector = EXCLUDED.search_vector,
        embedding = EXCLUDED.embedding,
        fingerprint = EXCLUDED.fingerprint,
        content_hash = EXCLUDED.content_hash,
        updated_at = NOW();
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- VIEWS
-- ============================================================================

-- Active jobs with company info
CREATE OR REPLACE VIEW active_jobs AS
SELECT 
    j.*,
    c.name as company_name,
    c.domain as company_domain,
    c.logo_url as company_logo_url,
    c.industry,
    c.size,
    c.funding_stage
FROM jobs j
JOIN companies c ON j.company_domain = c.domain
WHERE c.active = TRUE
  AND (j.expires_date IS NULL OR j.expires_date > NOW())
  AND j.processing_status IN ('enriched', 'classified', 'deduplicated', 'indexed')
ORDER BY j.posted_date DESC NULLS LAST;

-- Job search view with computed fields
CREATE OR REPLACE VIEW job_search AS
SELECT 
    j.id,
    j.title,
    j.company,
    j.company_domain,
    j.location,
    j.job_type,
    j.experience_level,
    j.remote_policy,
    j.salary,
    j.posted_date,
    j.tags,
    j.skills,
    j.search_vector,
    c.logo_url as company_logo_url,
    c.industry as company_industry,
    c.size as company_size
FROM jobs j
JOIN companies c ON j.company_domain = c.domain
WHERE c.active = TRUE
  AND (j.expires_date IS NULL OR j.expires_date > NOW())
  AND j.processing_status IN ('enriched', 'classified', 'deduplicated', 'indexed');

-- Scraping run summary
CREATE OR REPLACE VIEW scraping_run_summary AS
SELECT 
    sr.*,
    CASE 
        WHEN sr.companies_total > 0 THEN sr.companies_completed::numeric / sr.companies_total
        ELSE 0 
    END as completion_rate,
    CASE 
        WHEN sr.companies_completed > 0 THEN sr.jobs_found::numeric / sr.companies_completed
        ELSE 0 
    END as avg_jobs_per_company
FROM scraping_runs sr
ORDER BY sr.started_at DESC NULLS LAST;

-- Company scraping health
CREATE OR REPLACE VIEW company_scraping_health AS
SELECT 
    c.id,
    c.name,
    c.domain,
    c.ats_platform,
    c.active,
    c.last_scraped_at,
    c.scrape_frequency_hours,
    c.last_scrape_status,
    c.scrape_errors,
    CASE 
        WHEN c.last_scraped_at IS NULL THEN 'never_scraped'
        WHEN c.last_scraped_at < NOW() - INTERVAL '1 hour' * c.scrape_frequency_hours * 2 THEN 'overdue'
        WHEN c.last_scraped_at < NOW() - INTERVAL '1 hour' * c.scrape_frequency_hours THEN 'due'
        ELSE 'healthy'
    END as health_status,
    (
        SELECT COUNT(*) FROM jobs j WHERE j.company_domain = c.domain
        AND j.expires_date IS NULL
    ) as active_jobs_count
FROM companies c
WHERE c.active = TRUE
ORDER BY health_status DESC, c.last_scraped_at ASC NULLS FIRST;

-- ============================================================================
-- GRANTS (adjust for your user)
-- ============================================================================

-- GRANT ALL ON ALL TABLES IN SCHEMA public TO job_intelligence_user;
-- GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO job_intelligence_user;
-- GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO job_intelligence_user;