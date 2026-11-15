"""
Configuration for the job scraper.
"""
import os
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass
class ScraperConfig:
    # Rate limiting
    requests_per_second: float = 1.0
    max_concurrent: int = 3
    request_timeout: int = 30
    
    # Retry settings
    max_retries: int = 3
    retry_backoff: float = 2.0
    
    # Browser settings
    use_browser: bool = True
    browser_timeout: int = 60
    headless: bool = True
    
    # Browser viewport & behavior (fixes dropdown visibility)
    browser_viewport_width: int = 1920
    browser_viewport_height: int = 1080
    browser_user_agent: str = ""  # Empty = use default
    browser_locale: str = "en-US"
    browser_timezone: str = "America/Los_Angeles"
    browser_args: List[str] = None  # Extra Chrome args
    
    # Page interaction settings
    wait_for_network_idle: bool = True
    wait_after_navigation: float = 2.0  # seconds
    auto_handle_cookies: bool = True
    auto_handle_modals: bool = True
    
    # Dropdown/filter handling
    click_dropdowns: bool = True
    expand_all_filters: bool = True
    scroll_to_load: bool = True
    
    # Storage
    output_dir: str = "data"
    database_url: Optional[str] = None  # e.g., "postgresql://user:pass@localhost/jobs"
    
    # User agent
    user_agent: str = "JobScraper/1.0 (+https://github.com/yourusername/job-scraper)"
    
    # Proxy (optional)
    proxy_url: Optional[str] = None
    
    # Company discovery
    company_sources: List[str] = None
    
    def __post_init__(self):
        if self.company_sources is None:
            self.company_sources = [
                "https://raw.githubusercontent.com/trimstray/the-book-of-secret-knowledge/master/lists/company-career-pages.md",
                "https://github.com/jobbole/awesome-python-cn/blob/master/README.md",
            ]
        if self.browser_args is None:
            self.browser_args = [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-web-security",
                "--disable-features=IsolateOrigins,site-per-process",
            ]


# ATS Platform configurations
ATS_PATTERNS: Dict[str, Dict] = {
    "greenhouse": {
        "domains": ["greenhouse.io", "grnh.se"],
        "api_pattern": "https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs",
        "job_url_pattern": "https://boards.greenhouse.io/{board_token}/jobs/{job_id}",
        "selectors": {
            "job_list": ".job-post",
            "title": ".job-post-title",
            "location": ".job-post-location",
            "department": ".job-post-department",
            "description": ".job-post-content",
            "apply_url": "a.job-post-link",
        }
    },
    "lever": {
        "domains": ["lever.co"],
        "api_pattern": "https://api.lever.co/v0/postings/{company}?mode=json",
        "job_url_pattern": "https://jobs.lever.co/{company}/{job_id}",
        "selectors": {
            "job_list": ".posting",
            "title": ".posting-title",
            "location": ".posting-categories .location",
            "department": ".posting-categories .team",
            "description": ".posting-description",
            "apply_url": "a.posting-btn-submit",
        }
    },
    "workday": {
        "domains": ["myworkdayjobs.com", "wd1.myworkdayjobs.com", "wd3.myworkdayjobs.com", "wd5.myworkdayjobs.com"],
        "api_pattern": None,  # Uses GraphQL
        "graphql_endpoint": "/graphql",
        "selectors": {
            "job_list": "[data-automation-id='jobPostingItem']",
            "title": "[data-automation-id='jobTitle']",
            "location": "[data-automation-id='locations']",
            "description": "[data-automation-id='jobPostingDescription']",
        }
    },
    "icims": {
        "domains": ["icims.com", "jobs.icims.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".iCIMS_JobsTable .job",
            "title": ".title a",
            "location": ".location",
            "description": ".description",
        }
    },
    "smartrecruiters": {
        "domains": ["smartrecruiters.com", "careers.smartrecruiters.com"],
        "api_pattern": "https://api.smartrecruiters.com/v1/companies/{company}/postings",
        "selectors": {
            "job_list": ".job-item",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
    "bamboohr": {
        "domains": ["bamboohr.com", "careers.bamboohr.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".job-listing",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
    "jobvite": {
        "domains": ["jobvite.com", "jobs.jobvite.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".jv-job-list .jv-job",
            "title": ".jv-job-title",
            "location": ".jv-job-location",
            "description": ".jv-job-description",
        }
    },
    "taleo": {
        "domains": ["taleo.net", "taleo.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": "#recentjobs .job",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
    "brassring": {
        "domains": ["brassring.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".job-result",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
    "eightfold": {
        "domains": ["eightfold.ai", "careers.eightfold.ai"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".job-card",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
    "phenom": {
        "domains": ["phenompeople.com", "careers.phenompeople.com"],
        "api_pattern": None,
        "selectors": {
            "job_list": ".job-listing",
            "title": ".job-title",
            "location": ".job-location",
            "description": ".job-description",
        }
    },
}


# Common career page paths to try
CAREER_PAGE_PATHS = [
    "/careers",
    "/jobs",
    "/join-us",
    "/work-with-us",
    "/careers/jobs",
    "/about/careers",
    "/company/careers",
    "/en/careers",
    "/en/jobs",
]


DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Cache-Control": "max-age=0",
}


# Known company career page overrides (domain -> career URL)
KNOWN_CAREER_URLS = {
    "google.com": "https://careers.google.com/jobs/results/",
    "microsoft.com": "https://careers.microsoft.com/us/en/search-results",
    "amazon.com": "https://www.amazon.jobs/en/search",
    "meta.com": "https://www.metacareers.com/jobs",
    "apple.com": "https://jobs.apple.com/en-us/search",
    "netflix.com": "https://jobs.netflix.com/search",
    "uber.com": "https://www.uber.com/global/en/careers/list/",
    "airbnb.com": "https://careers.airbnb.com/positions/",
    "stripe.com": "https://stripe.com/jobs/search",
    "shopify.com": "https://www.shopify.com/careers/search",
    "spotify.com": "https://www.lifeatspotify.com/jobs",
    "twitter.com": "https://careers.twitter.com/en/search.html",
    "linkedin.com": "https://careers.linkedin.com/jobs",
    "salesforce.com": "https://www.salesforce.com/company/careers/",
    "adobe.com": "https://careers.adobe.com/us/en/search-results",
    "nvidia.com": "https://www.nvidia.com/en-us/about-nvidia/careers/",
    "intel.com": "https://www.intel.com/content/www/us/en/jobs/job-search.html",
    "amd.com": "https://www.amd.com/en/careers/jobs",
    "tesla.com": "https://www.tesla.com/careers/search",
    "spacex.com": "https://www.spacex.com/careers",
    "openai.com": "https://openai.com/careers",
    "anthropic.com": "https://www.anthropic.com/careers",
    "databricks.com": "https://www.databricks.com/company/careers",
    "snowflake.com": "https://www.snowflake.com/careers/",
    "palantir.com": "https://www.palantir.com/careers/",
    "coinbase.com": "https://www.coinbase.com/careers",
    "robinhood.com": "https://robinhood.com/careers",
    "doordash.com": "https://www.doordash.com/careers/",
    "instacart.com": "https://careers.instacart.com/",
    "reddit.com": "https://www.redditinc.com/careers",
    "discord.com": "https://discord.com/careers",
    "notion.so": "https://www.notion.so/careers",
    "figma.com": "https://www.figma.com/careers",
    "canva.com": "https://www.canva.com/jobs/",
    "atlassian.com": "https://www.atlassian.com/company/careers",
    "gitlab.com": "https://about.gitlab.com/jobs/",
    "github.com": "https://github.com/careers",
    "gitlab.com": "https://about.gitlab.com/jobs/",
    "vercel.com": "https://vercel.com/careers",
    "netlify.com": "https://www.netlify.com/careers/",
    "cloudflare.com": "https://www.cloudflare.com/careers/",
    "datadog.com": "https://www.datadoghq.com/careers/",
    "mongodb.com": "https://www.mongodb.com/careers",
    "elastic.co": "https://www.elastic.co/about/careers",
    "confluent.io": "https://www.confluent.io/careers/",
    "hashicorp.com": "https://www.hashicorp.com/careers",
    "docker.com": "https://www.docker.com/company/careers/",
    "kubernetes.io": "https://kubernetes.io/community/careers/",
    "grafana.com": "https://grafana.com/about/careers/",
    "prometheus.io": "https://prometheus.io/community/careers/",
}


def get_config() -> ScraperConfig:
    """Get configuration from environment or defaults."""
    return ScraperConfig(
        requests_per_second=float(os.getenv("SCRAPER_RPS", "1.0")),
        max_concurrent=int(os.getenv("SCRAPER_MAX_CONCURRENT", "3")),
        request_timeout=int(os.getenv("SCRAPER_TIMEOUT", "30")),
        use_browser=os.getenv("SCRAPER_USE_BROWSER", "true").lower() == "true",
        headless=os.getenv("SCRAPER_HEADLESS", "true").lower() == "true",
        browser_viewport_width=int(os.getenv("SCRAPER_VIEWPORT_WIDTH", "1920")),
        browser_viewport_height=int(os.getenv("SCRAPER_VIEWPORT_HEIGHT", "1080")),
        browser_locale=os.getenv("SCRAPER_LOCALE", "en-US"),
        browser_timezone=os.getenv("SCRAPER_TIMEZONE", "America/Los_Angeles"),
        wait_for_network_idle=os.getenv("SCRAPER_WAIT_NETWORK", "true").lower() == "true",
        wait_after_navigation=float(os.getenv("SCRAPER_WAIT_NAV", "2.0")),
        auto_handle_cookies=os.getenv("SCRAPER_HANDLE_COOKIES", "true").lower() == "true",
        auto_handle_modals=os.getenv("SCRAPER_HANDLE_MODALS", "true").lower() == "true",
        click_dropdowns=os.getenv("SCRAPER_CLICK_DROPDOWNS", "true").lower() == "true",
        expand_all_filters=os.getenv("SCRAPER_EXPAND_FILTERS", "true").lower() == "true",
        scroll_to_load=os.getenv("SCRAPER_SCROLL_LOAD", "true").lower() == "true",
        output_dir=os.getenv("SCRAPER_OUTPUT_DIR", "data"),
        database_url=os.getenv("DATABASE_URL"),
        proxy_url=os.getenv("PROXY_URL"),
        user_agent=os.getenv("SCRAPER_USER_AGENT", ScraperConfig.user_agent),
    )