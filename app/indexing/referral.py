"""Referral attribution utility for Hireco Open Indexing.

Appends clean UTM parameters to outbound URLs so employers and ATS dashboards
(Google Analytics, Mixpanel, Lever, Greenhouse) immediately recognize Hireco as
a high-volume source of qualified applicants.
"""
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

HIRECO_UTM_SOURCE = "hireco"
HIRECO_UTM_MEDIUM = "job_search"
HIRECO_UTM_CAMPAIGN = "hireco_open_indexing"


def add_referral_attribution(url: str, campaign: str = HIRECO_UTM_CAMPAIGN) -> str:
    """Appends UTM referral tracking to destination URLs."""
    if not url or not url.startswith("http"):
        return url

    parsed = urlparse(url)
    query_params = dict(parse_qsl(parsed.query))

    # Add standard attribution tags without overriding existing custom tracking
    query_params.setdefault("utm_source", HIRECO_UTM_SOURCE)
    query_params.setdefault("utm_medium", HIRECO_UTM_MEDIUM)
    query_params.setdefault("utm_campaign", campaign)
    query_params.setdefault("ref", HIRECO_UTM_SOURCE)

    new_query = urlencode(query_params)
    return urlunparse(parsed._replace(query=new_query))
