import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

CANDIDATE_GREENHOUSE = [
    "airtable", "algolia", "apollographql", "braze", "carta", "cockroachlabs",
    "confluent", "couchbase", "coursera", "crunchbase", "digitalocean", "docker",
    "dynatrace", "eventbrite", "fivetran", "grafana", "hashicorp", "hubspot",
    "launchdarkly", "lucid", "marqeta", "mattermost", "mixpanel", "pagerduty",
    "patreon", "podium", "qualtrics", "quora", "rapid7", "ripple", "roblox",
    "rubrik", "segment", "semrush", "sentinelone", "shopify", "snowflake",
    "sourcegraph", "sumologic", "tanium", "tripadvisor", "unity", "upwork",
    "walkme", "zapier", "zendesk", "zillow", "zoominfo", "zynga", "atlassian",
    "epicgames", "hootsuite", "intercom", "lattice", "miro", "nextdoor",
    "nutanix", "onepeloton", "scaleai", "seatgeek", "surveymonkey", "workato"
]

CANDIDATE_LEVER = [
    "affirm", "atlassian", "binance", "canonical", "coursera", "deliveroo",
    "hopper", "ironclad", "kinsta", "kraken", "medium", "miro", "outreach",
    "replit", "seatgeek", "shopify", "sofi", "spotify", "udemy", "wealthfront",
    "yext", "zapier", "zscaler", "brex", "nerdwallet", "fullstory", "clearco",
    "brightwheel", "plaid", "grammarly", "bench", "instawork", "rover"
]

CANDIDATE_ASHBY = [
    "openai", "perplexity", "modal", "linear", "resend", "elevenlabs",
    "synthesia", "character", "cohere", "posthog", "vanta", "supabase",
    "railway", "pinecone", "baseten", "sentry", "together", "replicate",
    "mintlify", "axiom", "langchain", "inngest", "huggingface", "fal",
    "livekit", "neon", "cursor", "runway", "tavily", "unstructured",
    "deepgram", "hyperbolic", "together-ai", "groq"
]

valid_greenhouse = []
valid_lever = []
valid_ashby = []

def check_gh(slug):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    try:
        r = requests.get(url, timeout=5)
        if r.status_code == 200:
            count = len(r.json().get("jobs", []))
            return ("gh", slug, count)
    except Exception:
        pass
    return ("gh", slug, 0)

def check_lever(slug):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        r = requests.get(url, timeout=5)
        if r.status_code == 200:
            count = len(r.json())
            return ("lever", slug, count)
    except Exception:
        pass
    return ("lever", slug, 0)

def check_ashby(slug):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    try:
        r = requests.get(url, timeout=5)
        if r.status_code == 200:
            count = len(r.json().get("jobs", []))
            return ("ashby", slug, count)
    except Exception:
        pass
    return ("ashby", slug, 0)

with ThreadPoolExecutor(max_workers=30) as pool:
    futures = []
    for s in CANDIDATE_GREENHOUSE:
        futures.append(pool.submit(check_gh, s))
    for s in CANDIDATE_LEVER:
        futures.append(pool.submit(check_lever, s))
    for s in CANDIDATE_ASHBY:
        futures.append(pool.submit(check_ashby, s))

    for f in as_completed(futures):
        provider, slug, count = f.result()
        if count > 0:
            if provider == "gh":
                valid_greenhouse.append((slug, count))
            elif provider == "lever":
                valid_lever.append((slug, count))
            elif provider == "ashby":
                valid_ashby.append((slug, count))

print(f"Validated Greenhouse: {len(valid_greenhouse)} companies")
for s, c in sorted(valid_greenhouse, key=lambda x: -x[1])[:10]:
    print(f"  {s}: {c} jobs")

print(f"\nValidated Lever: {len(valid_lever)} companies")
for s, c in sorted(valid_lever, key=lambda x: -x[1])[:10]:
    print(f"  {s}: {c} jobs")

print(f"\nValidated Ashby: {len(valid_ashby)} companies")
for s, c in sorted(valid_ashby, key=lambda x: -x[1])[:10]:
    print(f"  {s}: {c} jobs")
