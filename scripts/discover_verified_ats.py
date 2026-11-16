import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

MORE_GREENHOUSE = [
    "affirm", "airtable", "algolia", "allora", "anyscale", "apollographql", "appliedintuition",
    "aptible", "asana", "aurora", "auth0", "benchling", "bitwarden", "blend", "bolt", "braze",
    "canva", "carta", "cerebras", "chainalysis", "checkr", "chime", "chronosphere",
    "clearbit", "clickup", "cloudflare", "cockroachlabs", "coda", "cohere", "coinbase",
    "confluent", "couchbase", "coursera", "coyotedispatch", "crossbeam", "crowdstrike",
    "cruise", "crunchbase", "datadog", "databricks", "dbtlabs", "digitalocean", "discord",
    "docker", "doordash", "doximity", "drata", "dremio", "duolingo", "dynatrace", "elastic",
    "epicgames", "eventbrite", "fauna", "figma", "fivetran", "flexport", "fullstory",
    "gemini", "gitlab", "glossier", "gong", "grafana", "gusto", "harvey", "hashicorp",
    "hex", "hightouch", "hootsuite", "hopin", "hubspot", "hyperscience", "instacart",
    "intercom", "ironclad", "jasper", "klaviyo", "launchdarkly", "lattice", "linear",
    "lucid", "lyft", "marqeta", "mattermost", "mixpanel", "modernhealth", "mongodb",
    "mulesoft", "namely", "nauto", "neo4j", "netlify", "nextdoor", "notion", "nutanix",
    "onepeloton", "pagerduty", "palantir", "patreon", "pinterest", "plaid", "podium",
    "postman", "purestorage", "qualcomm", "qualtrics", "quora", "ramp", "rapid7",
    "reddit", "retool", "ripple", "roblox", "robinhood", "rubrik", "samsara", "scaleai",
    "seatgeek", "segment", "semrush", "sentinelone", "servicetitan", "shipbob", "shopify",
    "singlewire", "skydio", "snowflake", "snyk", "sonarsource", "sourcegraph", "splunk",
    "squarespace", "starburst", "stitchfix", "stripe", "sumologic", "superhuman", "surveymonkey",
    "talend", "tanium", "tripadvisor", "twilio", "typeform", "unity", "upwork", "verkada",
    "vimeo", "walkme", "warp", "webflow", "whatnot", "wiz", "workato", "zapier",
    "zendesk", "zillow", "ziprecruiter", "zoominfo", "zynga"
]

MORE_ASHBY = [
    "openai", "perplexity", "modal", "linear", "resend", "elevenlabs", "synthesia",
    "character", "cohere", "posthog", "vanta", "supabase", "railway", "pinecone",
    "baseten", "sentry", "together", "replicate", "mintlify", "axiom", "langchain",
    "inngest", "huggingface", "fal", "livekit", "neon", "cursor", "runway", "tavily",
    "unstructured", "deepgram", "hyperbolic", "together-ai", "groq", "anysphere",
    "replit", "scaleapi", "pydantic", "cohere-ai", "mistral", "cartesia", "poolside",
    "braintrust", "glean", "dbt", "fly", "turso", "tinybird", "calcom", "dub",
    "midjourney", "defog", "browserbase", "firecrawl"
]

MORE_LEVER = [
    "affirm", "atlassian", "binance", "canonical", "coursera", "deliveroo",
    "hopper", "ironclad", "kinsta", "kraken", "medium", "miro", "outreach",
    "replit", "seatgeek", "shopify", "sofi", "spotify", "udemy", "wealthfront",
    "yext", "zapier", "zscaler", "brex", "nerdwallet", "fullstory", "clearco",
    "brightwheel", "plaid", "grammarly", "bench", "instawork", "rover",
    "auth0", "box", "carta", "cloudera", "duda", "envoy", "gympass", "lucidchart",
    "marqeta", "optimizely", "quora", "shift", "thumbtack", "udacity", "zenefits"
]

verified_gh = set()
verified_ashby = set()
verified_lever = set()

def test_gh(s):
    try:
        r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs", timeout=5)
        if r.status_code == 200 and len(r.json().get("jobs", [])) > 0:
            return ("gh", s, len(r.json().get("jobs", [])))
    except Exception:
        pass
    return None

def test_ashby(s):
    try:
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{s}", timeout=5)
        if r.status_code == 200 and len(r.json().get("jobs", [])) > 0:
            return ("ashby", s, len(r.json().get("jobs", [])))
    except Exception:
        pass
    return None

def test_lever(s):
    try:
        r = requests.get(f"https://api.lever.co/v0/postings/{s}?mode=json", timeout=5)
        if r.status_code == 200 and len(r.json()) > 0:
            return ("lever", s, len(r.json()))
    except Exception:
        pass
    return None

with ThreadPoolExecutor(max_workers=35) as pool:
    futures = [pool.submit(test_gh, s) for s in set(MORE_GREENHOUSE)]
    futures += [pool.submit(test_ashby, s) for s in set(MORE_ASHBY)]
    futures += [pool.submit(test_lever, s) for s in set(MORE_LEVER)]

    total_jobs = 0
    results = []
    for f in as_completed(futures):
        res = f.result()
        if res:
            prov, slug, count = res
            results.append((prov, slug, count))
            total_jobs += count
            if prov == "gh":
                verified_gh.add(slug)
            elif prov == "ashby":
                verified_ashby.add(slug)
            elif prov == "lever":
                verified_lever.add(slug)

print(f"Total live jobs discovered from new verified companies: {total_jobs}")
print(f"Verified Greenhouse companies: {len(verified_gh)}")
print(f"Verified Ashby companies: {len(verified_ashby)}")
print(f"Verified Lever companies: {len(verified_lever)}")

import json
with open('scripts/verified_slugs.json', 'w') as out:
    json.dump({
        "greenhouse": sorted(list(verified_gh)),
        "ashby": sorted(list(verified_ashby)),
        "lever": sorted(list(verified_lever))
    }, out, indent=2)
print("Saved scripts/verified_slugs.json")
