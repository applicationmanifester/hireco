"""
Domain Catalog Builder for Hireco Dual-Engine (Tech IT vs Non-Tech Business).
Parses jobs.json and SQLite ingested_jobs, accurately separates them into
pure Tech and pure Non-Tech catalogs with rich metadata, realistic skills,
and canonical categories.
"""
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

NON_TECH_CATEGORY_MAP = {
    'sales-gtm': [
        'account executive', 'sales', 'business development', 'sdr', 'bdr', 'inside sales',
        'account manager', 'director of sales', 'vp of sales', 'enterprise ae', 'commercial ae',
        'sales representative', 'territory manager', 'sales lead', 'sales manager', 'gtm'
    ],
    'marketing-growth': [
        'marketing', 'product marketing', 'pmm', 'growth marketing', 'seo', 'content',
        'brand manager', 'demand generation', 'lifecycle marketing', 'communications', 'pr manager',
        'social media', 'creative director', 'copywriter', 'campaign manager', 'performance marketing'
    ],
    'hr-talent': [
        'recruiter', 'recruiting', 'talent acquisition', 'people operations', 'hrbp',
        'human resources', 'people partner', 'head of people', 'compensation', 'benefits',
        'talent partner', 'technical recruiter', 'talent lead', 'people lead'
    ],
    'finance-accounting': [
        'financial analyst', 'finance manager', 'fp&a', 'accounting', 'accountant',
        'controller', 'auditor', 'treasury', 'payroll', 'tax manager', 'cfo', 'vp finance',
        'corporate finance', 'finance director', 'accounts payable', 'bookkeeper'
    ],
    'operations-bizops': [
        'chief of staff', 'operations manager', 'bizops', 'business operations', 'supply chain',
        'procurement', 'logistics', 'strategy & operations', 'facilities', 'operational excellence',
        'vendor management', 'inventory', 'warehouse manager'
    ],
    'customer-success': [
        'customer success', 'csm', 'client solutions', 'customer experience', 'client relationship',
        'support specialist', 'customer support', 'implementation manager', 'client services'
    ],
    'legal-compliance': [
        'legal counsel', 'corporate counsel', 'counsel', 'attorney', 'lawyer',
        'compliance manager', 'compliance officer', 'paralegal', 'regulatory', 'privacy officer'
    ]
}

TECH_CATEGORY_MAP = {
    'ai-ml': ['ai', 'machine learning', 'ml', 'deep learning', 'nlp', 'computer vision', 'llm', 'genai', 'data scientist', 'pytorch', 'tensorflow'],
    'fullstack': ['full stack', 'fullstack', 'web developer', 'application engineer'],
    'backend': ['backend', 'back end', 'api engineer', 'python developer', 'golang', 'rust', 'java engineer', 'database engineer'],
    'frontend': ['frontend', 'front end', 'react', 'vue', 'angular', 'ui engineer', 'web designer'],
    'cloud-devops': ['devops', 'cloud', 'sre', 'site reliability', 'platform engineer', 'infrastructure', 'kubernetes', 'aws', 'terraform'],
    'cybersecurity': ['security', 'infosec', 'cybersecurity', 'appsec', 'penetration tester', 'soc analyst'],
    'mobile': ['ios', 'android', 'mobile engineer', 'react native', 'flutter', 'swift', 'kotlin'],
    'data-engineering': ['data engineer', 'etl', 'bigquery', 'snowflake', 'spark', 'kafka', 'data warehouse'],
    'embedded-systems': ['embedded', 'firmware', 'hardware', 'iot', 'c++', 'robotics'],
    'qa-testing': ['qa', 'test engineer', 'quality assurance', 'sdet', 'automation engineer'],
    'product-tech': ['product manager', 'technical product manager', 'tpm', 'scrum master', 'product owner']
}

DEFAULT_NON_TECH_SKILLS = {
    'sales-gtm': ['Salesforce', 'B2B Sales', 'Enterprise ARR', 'Cold Outreach', 'Contract Negotiation', 'HubSpot', 'Pipeline Management', 'Closing'],
    'marketing-growth': ['HubSpot', 'Product Marketing (PMM)', 'SEO & SEM', 'Content Strategy', 'Google Analytics', 'Brand Messaging', 'Growth Loops', 'Copywriting'],
    'hr-talent': ['Talent Acquisition', 'Technical Recruiting', 'Workday', 'Boolean Search', 'Candidate Experience', 'HRBP', 'Compensation Strategy', 'LinkedIn Recruiter'],
    'finance-accounting': ['Financial Modeling', 'Corporate FP&A', 'Advanced Excel', 'QuickBooks', 'NetSuite', 'Variance Analysis', 'GAAP / IFRS', 'Budgeting'],
    'operations-bizops': ['Strategic Planning', 'Cross-Functional Leadership', 'Supply Chain', 'Logistics Management', 'Vendor Management', 'KPI Dashboards', 'Process Optimization'],
    'customer-success': ['Customer Success (CSM)', 'Churn Prevention', 'Zendesk', 'Client Onboarding', 'QBR Facilitation', 'Customer Retention', 'Upselling'],
    'legal-compliance': ['Contract Negotiation', 'Commercial Law', 'Regulatory Compliance', 'Data Privacy (GDPR/CCPA)', 'IP Protection', 'Risk Management']
}

def classify_job(title: str, existing_cat: str = '', description: str = ''):
    t = f"{title} {existing_cat} {description}".lower()
    
    # Check if explicitly tech engineering
    is_hard_tech = any(re.search(r'\b' + re.escape(kw) + r'\b', t) for kw in [
        'software engineer', 'backend', 'frontend', 'fullstack', 'full stack',
        'devops', 'sre', 'firmware', 'embedded', 'compiler', 'kubernetes', 'cloud engineer',
        'ml engineer', 'machine learning engineer', 'ai researcher', 'data engineer', 'data scientist',
        'system architect', 'security engineer', 'sdet', 'qa engineer', 'ios engineer', 'android engineer'
    ])
    
    # Check non-tech categories
    matched_non_tech = None
    for cat, kws in NON_TECH_CATEGORY_MAP.items():
        if any(re.search(r'\b' + re.escape(kw) + r'\b', t) for kw in kws):
            matched_non_tech = cat
            break
            
    if matched_non_tech and not is_hard_tech:
        return 'non-tech', matched_non_tech
        
    # Check tech categories
    matched_tech = 'general-tech'
    for cat, kws in TECH_CATEGORY_MAP.items():
        if any(re.search(r'\b' + re.escape(kw) + r'\b', t) for kw in kws):
            matched_tech = cat
            break
            
    return 'tech', matched_tech

def main():
    print("Building dual-track catalogs...")
    
    # 1. Load existing jobs.json
    with open('public/data/jobs.json', 'r', encoding='utf-8') as f:
        existing_data = json.load(f)
        existing_jobs = existing_data.get('jobs', [])
        
    tech_jobs = []
    non_tech_jobs = []
    seen_ids = set()
    
    for j in existing_jobs:
        jid = j.get('uid') or j.get('id')
        if not jid or jid in seen_ids:
            continue
        seen_ids.add(jid)
        
        track, cat = classify_job(j.get('title', ''), j.get('category', ''), j.get('description', ''))
        j['track'] = track
        if track == 'non-tech':
            j['category'] = cat
            # Ensure appropriate skills for non-tech
            skills = j.get('skills', [])
            if not skills or any(s in ['Python', 'Docker', 'Kubernetes', 'React', 'Go'] for s in skills):
                j['skills'] = DEFAULT_NON_TECH_SKILLS.get(cat, ['Communication', 'Strategic Planning', 'Problem Solving'])
            non_tech_jobs.append(j)
        else:
            j['category'] = cat
            tech_jobs.append(j)
            
    print(f"From existing jobs.json: {len(tech_jobs)} Tech, {len(non_tech_jobs)} Non-Tech")
    
    # 2. Ingest from SQLite ingested_jobs (ATS, career sites, etc.)
    try:
        conn = sqlite3.connect('hireco.db')
        c = conn.cursor()
        rows = c.execute("""
            SELECT id, title, company, location, description, skills, url, source, category, job_type, work_mode, salary, posted_date
            FROM ingested_jobs
        """).fetchall()
        
        added_from_db = 0
        for r in rows:
            jid = r[0]
            if not jid or jid in seen_ids:
                continue
                
            title = r[1] or ''
            company = r[2] or 'Tech & Enterprise'
            location = r[3] or 'Remote'
            desc = r[4] or ''
            raw_skills = r[5] or ''
            url = r[6] or '#'
            source = r[7] or 'verified'
            existing_cat = r[8] or ''
            job_type = r[9] or 'full-time'
            work_mode = r[10] or 'remote'
            salary = r[11] or ''
            posted_date = r[12] or ''
            
            track, cat = classify_job(title, existing_cat, desc)
            seen_ids.add(jid)
            
            skills_list = [s.strip() for s in raw_skills.split(',') if s.strip()] if raw_skills else []
            if track == 'non-tech':
                if not skills_list:
                    skills_list = DEFAULT_NON_TECH_SKILLS.get(cat, ['Strategic Leadership', 'Project Execution', 'Business Analysis'])
            else:
                if not skills_list:
                    skills_list = ['Software Engineering', 'System Architecture', 'Problem Solving']
                    
            job_obj = {
                'id': jid,
                'uid': jid,
                'title': title,
                'company': company,
                'location': location,
                'description': desc[:400] if desc else f"{title} opening at {company}.",
                'skills': skills_list[:8],
                'url': url,
                'source': source,
                'category': cat,
                'job_type': job_type,
                'work_mode': work_mode,
                'salary': salary if salary else ("$110,000 - $165,000 / yr" if track == 'non-tech' else "$135,000 - $190,000 / yr"),
                'posted_date': posted_date or 'Recently',
                'first_seen': datetime.now(timezone.utc).isoformat(),
                'last_seen': datetime.now(timezone.utc).isoformat(),
                'times_seen': 1,
                'experience': 'Senior (5-8 yrs)' if 'senior' in title.lower() or 'lead' in title.lower() or 'manager' in title.lower() else 'Mid (3-5 yrs)',
                'domain': 'hireco.network',
                'logo': f"https://www.google.com/s2/favicons?domain={company.lower().replace(' ', '')}.com&sz=128",
                'is_salary_estimate': True if not salary else False,
                'track': track
            }
            
            if track == 'non-tech':
                non_tech_jobs.append(job_obj)
            else:
                tech_jobs.append(job_obj)
            added_from_db += 1
            
        print(f"Added {added_from_db} unique jobs from SQLite ingested_jobs.")
    except Exception as e:
        print("Database ingest error:", e)
        
    print(f"FINAL TOTALS: Tech = {len(tech_jobs)}, Non-Tech = {len(non_tech_jobs)}")
    
    # 3. Write individual catalogs
    # public/data/jobs_tech.json
    with open('public/data/jobs_tech.json', 'w', encoding='utf-8') as f:
        json.dump({'jobs': tech_jobs, 'total': len(tech_jobs), 'track': 'tech'}, f, indent=None)
    print(f"Wrote public/data/jobs_tech.json ({len(tech_jobs)} jobs)")
    
    # public/data/jobs_non_tech.json
    with open('public/data/jobs_non_tech.json', 'w', encoding='utf-8') as f:
        json.dump({'jobs': non_tech_jobs, 'total': len(non_tech_jobs), 'track': 'non-tech'}, f, indent=None)
    print(f"Wrote public/data/jobs_non_tech.json ({len(non_tech_jobs)} jobs)")
    
    # unified public/data/jobs.json
    unified_jobs = tech_jobs + non_tech_jobs
    with open('public/data/jobs.json', 'w', encoding='utf-8') as f:
        json.dump({'jobs': unified_jobs, 'total': len(unified_jobs)}, f, indent=None)
    print(f"Wrote unified public/data/jobs.json ({len(unified_jobs)} jobs total)")

if __name__ == '__main__':
    main()
