-- Job Scraper Database Schema
-- Run with: psql -U postgres -d jobs -f schema.sql

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Companies table
CREATE TABLE IF NOT EXISTS companies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) NOT NULL,
    domain VARCHAR(255) UNIQUE NOT NULL,
    career_url TEXT,
    ats_platform VARCHAR(50),
    ats_config JSONB DEFAULT '{}',
    logo_url TEXT,
    description TEXT,
    size VARCHAR(50),
    industry VARCHAR(100),
    headquarters JSONB,
    tags TEXT[] DEFAULT '{}',
    active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    last_scraped_at TIMESTAMPTZ
);

CREATE INDEX idx_companies_domain ON companies(domain);
CREATE INDEX idx_companies_ats ON companies(ats_platform);
CREATE INDEX idx_companies_active ON companies(active);

-- Jobs table
CREATE TABLE IF NOT EXISTS jobs (
    id VARCHAR(32) PRIMARY KEY,  -- SHA256 fingerprint (16 bytes = 32 hex chars)
    external_id VARCHAR(255) NOT NULL,
    source VARCHAR(50) NOT NULL,
    source_url TEXT,
    title VARCHAR(500) NOT NULL,
    company VARCHAR(255) NOT NULL,
    company_domain VARCHAR(255) NOT NULL,
    department VARCHAR(255),
    team VARCHAR(255),
    description TEXT,
    description_html TEXT,
    requirements TEXT,
    responsibilities TEXT,
    benefits TEXT,
    location JSONB NOT NULL DEFAULT '{}',
    job_type VARCHAR(50) DEFAULT 'unknown',
    experience_level VARCHAR(50) DEFAULT 'unknown',
    salary JSONB DEFAULT '{}',
    equity TEXT,
    posted_date TIMESTAMPTZ,
    updated_date TIMESTAMPTZ,
    expires_date TIMESTAMPTZ,
    scraped_date TIMESTAMPTZ DEFAULT NOW(),
    apply_url TEXT,
    company_logo_url TEXT,
    tags TEXT[] DEFAULT '{}',
    skills TEXT[] DEFAULT '{}',
    categories TEXT[] DEFAULT '{}',
    raw_data JSONB DEFAULT '{}',
    fingerprint VARCHAR(32) NOT NULL,
    
    UNIQUE(source, external_id)
);

CREATE INDEX idx_jobs_company ON jobs(company);
CREATE INDEX idx_jobs_company_domain ON jobs(company_domain);
CREATE INDEX idx_jobs_source ON jobs(source);
CREATE INDEX idx_jobs_fingerprint ON jobs(fingerprint);
CREATE INDEX idx_jobs_posted_date ON jobs(posted_date DESC);
CREATE INDEX idx_jobs_scraped_date ON jobs(scraped_date DESC);
CREATE INDEX idx_jobs_location_remote ON jobs((location->>'remote'));
CREATE INDEX idx_jobs_job_type ON jobs(job_type);
CREATE INDEX idx_jobs_experience_level ON jobs(experience_level);
CREATE INDEX idx_jobs_tags ON jobs USING GIN(tags);
CREATE INDEX idx_jobs_skills ON jobs USING GIN(skills);

-- Full-text search index
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS search_vector TSVECTOR;
CREATE INDEX idx_jobs_search ON jobs USING GIN(search_vector);

-- Trigger to update search vector
CREATE OR REPLACE FUNCTION update_job_search_vector()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vector :=
        setweight(to_tsvector('english', COALESCE(NEW.title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(NEW.company, '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(NEW.description, '')), 'C') ||
        setweight(to_tsvector('english', COALESCE(NEW.requirements, '')), 'C') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.tags, ' '), '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(array_to_string(NEW.skills, ' '), '')), 'B');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_update_job_search ON jobs;
CREATE TRIGGER trigger_update_job_search
    BEFORE INSERT OR UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION update_job_search_vector();

-- Scraping runs table (for tracking history)
CREATE TABLE IF NOT EXISTS scraping_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    companies_total INTEGER DEFAULT 0,
    companies_success INTEGER DEFAULT 0,
    companies_failed INTEGER DEFAULT 0,
    jobs_found INTEGER DEFAULT 0,
    jobs_new INTEGER DEFAULT 0,
    jobs_updated INTEGER DEFAULT 0,
    errors JSONB DEFAULT '[]',
    config JSONB DEFAULT '{}',
    status VARCHAR(20) DEFAULT 'running'  -- running, completed, failed
);

CREATE INDEX idx_scraping_runs_started ON scraping_runs(started_at DESC);

-- Company scraping results (per company per run)
CREATE TABLE IF NOT EXISTS company_scraping_results (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id UUID REFERENCES scraping_runs(id) ON DELETE CASCADE,
    company_id UUID REFERENCES companies(id) ON DELETE CASCADE,
    success BOOLEAN DEFAULT FALSE,
    jobs_found INTEGER DEFAULT 0,
    errors JSONB DEFAULT '[]',
    stats JSONB DEFAULT '{}',
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX idx_company_results_run ON company_scraping_results(run_id);
CREATE INDEX idx_company_results_company ON company_scraping_results(company_id);

-- Function to upsert job (insert or update)
CREATE OR REPLACE FUNCTION upsert_job(
    p_id VARCHAR(32),
    p_external_id VARCHAR(255),
    p_source VARCHAR(50),
    p_source_url TEXT,
    p_title VARCHAR(500),
    p_company VARCHAR(255),
    p_company_domain VARCHAR(255),
    p_department VARCHAR(255),
    p_team VARCHAR(255),
    p_description TEXT,
    p_description_html TEXT,
    p_requirements TEXT,
    p_responsibilities TEXT,
    p_benefits TEXT,
    p_location JSONB,
    p_job_type VARCHAR(50),
    p_experience_level VARCHAR(50),
    p_salary JSONB,
    p_equity TEXT,
    p_posted_date TIMESTAMPTZ,
    p_updated_date TIMESTAMPTZ,
    p_expires_date TIMESTAMPTZ,
    p_apply_url TEXT,
    p_company_logo_url TEXT,
    p_tags TEXT[],
    p_skills TEXT[],
    p_categories TEXT[],
    p_raw_data JSONB,
    p_fingerprint VARCHAR(32)
) RETURNS VOID AS $$
BEGIN
    INSERT INTO jobs (
        id, external_id, source, source_url, title, company, company_domain,
        department, team, description, description_html, requirements, responsibilities,
        benefits, location, job_type, experience_level, salary, equity,
        posted_date, updated_date, expires_date, apply_url, company_logo_url,
        tags, skills, categories, raw_data, fingerprint
    ) VALUES (
        p_id, p_external_id, p_source, p_source_url, p_title, p_company, p_company_domain,
        p_department, p_team, p_description, p_description_html, p_requirements, p_responsibilities,
        p_benefits, p_location, p_job_type, p_experience_level, p_salary, p_equity,
        p_posted_date, p_updated_date, p_expires_date, p_apply_url, p_company_logo_url,
        p_tags, p_skills, p_categories, p_raw_data, p_fingerprint
    )
    ON CONFLICT (source, external_id) DO UPDATE SET
        source_url = EXCLUDED.source_url,
        title = EXCLUDED.title,
        company = EXCLUDED.company,
        company_domain = EXCLUDED.company_domain,
        department = EXCLUDED.department,
        team = EXCLUDED.team,
        description = EXCLUDED.description,
        description_html = EXCLUDED.description_html,
        requirements = EXCLUDED.requirements,
        responsibilities = EXCLUDED.responsibilities,
        benefits = EXCLUDED.benefits,
        location = EXCLUDED.location,
        job_type = EXCLUDED.job_type,
        experience_level = EXCLUDED.experience_level,
        salary = EXCLUDED.salary,
        equity = EXCLUDED.equity,
        posted_date = EXCLUDED.posted_date,
        updated_date = EXCLUDED.updated_date,
        expires_date = EXCLUDED.expires_date,
        apply_url = EXCLUDED.apply_url,
        company_logo_url = EXCLUDED.company_logo_url,
        tags = EXCLUDED.tags,
        skills = EXCLUDED.skills,
        categories = EXCLUDED.categories,
        raw_data = EXCLUDED.raw_data,
        fingerprint = EXCLUDED.fingerprint,
        scraped_date = NOW();
END;
$$ LANGUAGE plpgsql;

-- View for active jobs with company info
CREATE OR REPLACE VIEW active_jobs AS
SELECT 
    j.*,
    c.name as company_name,
    c.domain as company_domain,
    c.logo_url as company_logo_url,
    c.industry,
    c.size
FROM jobs j
JOIN companies c ON j.company_domain = c.domain
WHERE c.active = TRUE
  AND (j.expires_date IS NULL OR j.expires_date > NOW())
ORDER BY j.posted_date DESC NULLS LAST;

-- View for job search
CREATE OR REPLACE VIEW job_search AS
SELECT 
    j.id,
    j.title,
    j.company,
    j.company_domain,
    j.location,
    j.job_type,
    j.experience_level,
    j.salary,
    j.posted_date,
    j.tags,
    j.skills,
    j.search_vector
FROM jobs j
WHERE j.expires_date IS NULL OR j.expires_date > NOW();

-- Grant permissions (adjust as needed)
-- GRANT ALL ON ALL TABLES IN SCHEMA public TO scraper_user;
-- GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO scraper_user;
-- GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO scraper_user;