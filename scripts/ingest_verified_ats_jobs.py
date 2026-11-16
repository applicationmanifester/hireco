import json
import re
import requests
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

def clean_html(raw_html):
    if not raw_html:
        return ""
    clean = re.sub(r'<[^>]+>', ' ', str(raw_html))
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

def fetch_ashby_company(slug):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    out = []
    try:
        r = requests.get(url, timeout=8)
        if r.status_code == 200:
            data = r.json()
            jobs = data.get("jobs", [])
            for j in jobs:
                title = j.get("title", "").strip()
                if not title:
                    continue
                jid = j.get("id") or str(hash(title + slug))
                loc = j.get("location") or "Remote"
                dept = j.get("department") or "Engineering"
                comp_display = slug.replace("-", " ").title()
                comp_domain = f"{slug}.com"
                if slug == "openai":
                    comp_display = "OpenAI"
                elif slug == "elevenlabs":
                    comp_display = "ElevenLabs"
                elif slug == "supabase":
                    comp_display = "Supabase"
                    comp_domain = "supabase.com"
                elif slug == "cohere":
                    comp_display = "Cohere"
                    comp_domain = "cohere.com"
                elif slug == "modal":
                    comp_display = "Modal"
                    comp_domain = "modal.com"
                elif slug == "linear":
                    comp_display = "Linear"
                    comp_domain = "linear.app"
                elif slug == "cursor":
                    comp_display = "Cursor"
                    comp_domain = "cursor.com"
                elif slug == "perplexity":
                    comp_display = "Perplexity AI"
                    comp_domain = "perplexity.ai"

                job_url = j.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{jid}"
                
                # Category detection
                tl = title.lower()
                cat = "Engineering"
                if any(k in tl for k in ["product manager", "pm ", "head of product", "vp product"]):
                    cat = "Product"
                elif any(k in tl for k in ["designer", "design", "ux", "ui"]):
                    cat = "Product Design"
                elif any(k in tl for k in ["data", "machine learning", "ml", "ai ", "researcher"]):
                    cat = "Data & AI"
                elif any(k in tl for k in ["marketing", "growth", "content", "seo"]):
                    cat = "Marketing"
                elif any(k in tl for k in ["sales", "account executive", "bdr", "sdr"]):
                    cat = "Sales"

                # Experience level
                exp = "Mid-Level (2-5 yrs)"
                if any(k in tl for k in ["senior", "sr.", "lead", "staff", "principal"]):
                    exp = "Senior (5+ yrs)"
                elif any(k in tl for k in ["junior", "jr.", "entry", "associate", "intern"]):
                    exp = "Junior (0-2 yrs)"
                elif any(k in tl for k in ["director", "head of", "vp", "chief"]):
                    exp = "Executive / Lead"

                out.append({
                    "id": f"ashby-{slug}-{jid}",
                    "uid": f"ashby-{slug}-{jid}",
                    "title": title,
                    "company": comp_display,
                    "location": loc,
                    "category": cat,
                    "experience": exp,
                    "job_type": "Full-Time",
                    "work_mode": "Remote" if "remote" in loc.lower() else "Hybrid",
                    "url": job_url,
                    "apply_url": job_url,
                    "domain": comp_domain,
                    "logo": f"https://www.google.com/s2/favicons?domain={comp_domain}&sz=128",
                    "source": "Ashby ATS (Verified)",
                    "posted_date": datetime.now(timezone.utc).strftime("%d %b %Y"),
                    "description": clean_html(j.get("descriptionPlain") or j.get("description") or f"Open role for {title} at {comp_display}."),
                    "verified_ats": True
                })
    except Exception:
        pass
    return out

def fetch_greenhouse_company(slug):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    out = []
    try:
        r = requests.get(url, timeout=8)
        if r.status_code == 200:
            data = r.json()
            jobs = data.get("jobs", [])
            for j in jobs:
                title = j.get("title", "").strip()
                if not title:
                    continue
                jid = str(j.get("id"))
                loc_obj = j.get("location") or {}
                loc = loc_obj.get("name", "") if isinstance(loc_obj, dict) else str(loc_obj)
                if not loc:
                    loc = "Remote"
                
                comp_display = slug.replace("-", " ").title()
                comp_domain = f"{slug}.com"
                if slug == "roblox":
                    comp_display = "Roblox"
                elif slug == "epicgames":
                    comp_display = "Epic Games"
                elif slug == "scaleai":
                    comp_display = "Scale AI"
                    comp_domain = "scale.com"
                elif slug == "qualtrics":
                    comp_display = "Qualtrics"
                elif slug == "rubrik":
                    comp_display = "Rubrik"
                elif slug == "fivetran":
                    comp_display = "Fivetran"
                elif slug == "braze":
                    comp_display = "Braze"

                job_url = j.get("absolute_url") or f"https://job-boards.greenhouse.io/{slug}/jobs/{jid}"

                # Category detection
                tl = title.lower()
                cat = "Engineering"
                if any(k in tl for k in ["product manager", "pm ", "head of product"]):
                    cat = "Product"
                elif any(k in tl for k in ["designer", "design", "ux", "ui"]):
                    cat = "Product Design"
                elif any(k in tl for k in ["data", "machine learning", "ml", "ai ", "data scientist"]):
                    cat = "Data & AI"
                elif any(k in tl for k in ["marketing", "growth", "content"]):
                    cat = "Marketing"
                elif any(k in tl for k in ["sales", "account executive", "bdr", "sdr"]):
                    cat = "Sales"

                # Experience level
                exp = "Mid-Level (2-5 yrs)"
                if any(k in tl for k in ["senior", "sr.", "lead", "staff", "principal"]):
                    exp = "Senior (5+ yrs)"
                elif any(k in tl for k in ["junior", "jr.", "entry", "associate", "intern"]):
                    exp = "Junior (0-2 yrs)"
                elif any(k in tl for k in ["director", "head of", "vp"]):
                    exp = "Executive / Lead"

                out.append({
                    "id": f"gh-{slug}-{jid}",
                    "uid": f"gh-{slug}-{jid}",
                    "title": title,
                    "company": comp_display,
                    "location": loc,
                    "category": cat,
                    "experience": exp,
                    "job_type": "Full-Time",
                    "work_mode": "Remote" if "remote" in loc.lower() else "Hybrid",
                    "url": job_url,
                    "apply_url": job_url,
                    "domain": comp_domain,
                    "logo": f"https://www.google.com/s2/favicons?domain={comp_domain}&sz=128",
                    "source": "Greenhouse ATS (Verified)",
                    "posted_date": datetime.now(timezone.utc).strftime("%d %b %Y"),
                    "description": clean_html(j.get("content") or f"Open position for {title} at {comp_display}."),
                    "verified_ats": True
                })
    except Exception:
        pass
    return out

def main():
    with open('scripts/verified_slugs.json', 'r') as f:
        slugs = json.load(f)

    ashby_slugs = slugs.get("ashby", [])
    gh_slugs = slugs.get("greenhouse", [])

    print(f"Fetching from {len(ashby_slugs)} Ashby and {len(gh_slugs)} Greenhouse verified company boards...")

    all_new_jobs = []
    with ThreadPoolExecutor(max_workers=30) as pool:
        futures = [pool.submit(fetch_ashby_company, s) for s in ashby_slugs]
        futures += [pool.submit(fetch_greenhouse_company, s) for s in gh_slugs]

        for fut in as_completed(futures):
            res = fut.result()
            if res:
                all_new_jobs.extend(res)

    print(f"Fetched {len(all_new_jobs)} total raw jobs from verified company boards.")

    # Load existing jobs
    jobs_path = 'public/data/jobs.json'
    with open(jobs_path, 'r', encoding='utf-8') as f:
        existing_data = json.load(f)

    is_dict = isinstance(existing_data, dict)
    existing_jobs = existing_data.get('jobs', existing_data) if is_dict else existing_data

    # Existing URLs & deduplication keys
    existing_keys = set()
    for j in existing_jobs:
        comp = (j.get('company') or '').lower().strip()
        title = (j.get('title') or '').lower().strip()
        url = (j.get('url') or '').strip()
        if url:
            existing_keys.add(url)
        if comp and title:
            existing_keys.add(f"{comp}::{title}")

    # Deduplicate and append new verified jobs
    added_jobs = []
    for j in all_new_jobs:
        comp = j['company'].lower().strip()
        title = j['title'].lower().strip()
        url = j['url'].strip()
        key = f"{comp}::{title}"
        if url in existing_keys or key in existing_keys:
            continue
        existing_keys.add(url)
        existing_keys.add(key)
        added_jobs.append(j)

    print(f"Added {len(added_jobs)} new non-duplicate verified jobs!")

    # Merge into dataset
    combined_jobs = existing_jobs + added_jobs
    print(f"New total active roles in Hireco dataset: {len(combined_jobs)}")

    # Distinct valid companies count
    distinct_companies = len(set(j.get('company', '').strip().lower() for j in combined_jobs if j.get('company')))
    print(f"New total verified companies in Hireco dataset: {distinct_companies}")

    if is_dict:
        existing_data['jobs'] = combined_jobs
        final_data = existing_data
    else:
        final_data = combined_jobs

    with open(jobs_path, 'w', encoding='utf-8') as f:
        json.dump(final_data, f, indent=2)

    print("public/data/jobs.json successfully updated!")

if __name__ == '__main__':
    main()
