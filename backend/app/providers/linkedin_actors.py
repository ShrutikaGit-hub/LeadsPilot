"""Actor-specific input builders for LinkedIn comment extraction.

Each adapter knows one actor's documented input schema. Campaign processing
selects an adapter from LINKEDIN_APIFY_ACTOR_ID and never hardcodes payloads
in API routes or Celery tasks.
"""
from ..config import LINKEDIN_APIFY_ACTOR_ID

HARVEST_POSTED_LIMITS = {"24h", "week", "month"}
PATIENT_WINDOWS = {"24h", "week", "month", "3months", "6months", "year", "any"}
KHADIN_WINDOWS = {
    "24h": "Last 24 hours",
    "week": "Last week",
    "month": "Last month",
    "3months": "Last 3 months",
    "6months": "Last 6 months",
    "12months": "Last 12 months",
}
KHADIN_MIN_COMMENTS = 25
KHADIN_MAX_COMMENTS = 2000


def _actor_key(actor_id: str) -> str:
    return (actor_id or "").strip().lower().replace("/", "~")


def detect_provider(actor_id: str = "") -> str:
    key = _actor_key(actor_id or LINKEDIN_APIFY_ACTOR_ID)
    if key == "khadinakbar~linkedin-user-comments-reactions-scraper":
        return "khadinakbar"
    if "harvestapi" in key and "comment" in key:
        return "harvestapi"
    if "patient_discovery" in key or "linkedin-engagement-extractor" in key:
        return "patient_discovery"
    if "api-ninja" in key and "profile-scraper" in key:
        return "api_ninja"
    if "harvestapi" in key:
        return "harvestapi"
    return "generic"


def supports_date_range(actor_id: str = "") -> bool:
    return detect_provider(actor_id) in {"khadinakbar", "harvestapi", "patient_discovery"}


def date_range_options(actor_id: str = "") -> list[dict]:
    provider = detect_provider(actor_id)
    if provider == "khadinakbar":
        return [{"value": "", "label": "Any time"}] + [
            {"value": value, "label": label} for value, label in KHADIN_WINDOWS.items()
        ]
    if provider == "harvestapi":
        return [
            {"value": "", "label": "Any time"},
            {"value": "24h", "label": "Last 24 hours"},
            {"value": "week", "label": "Last week"},
            {"value": "month", "label": "Last month"},
        ]
    if provider == "patient_discovery":
        return [
            {"value": "any", "label": "Any time"},
            {"value": "24h", "label": "Last 24 hours"},
            {"value": "week", "label": "Last week"},
            {"value": "month", "label": "Last month"},
            {"value": "3months", "label": "Last 3 months"},
            {"value": "6months", "label": "Last 6 months"},
            {"value": "year", "label": "Last year"},
        ]
    return [{"value": "", "label": "Not supported by the selected actor"}]


# Campaign value meaning "as many comments as the provider allows".
# HarvestAPI treats maxItems=0 as every available page, up to 100 pages of 20.
ALL_COMMENTS = 0
HARVEST_ALL_COMMENTS_CAP = 2000


def all_comments_cap(actor_id: str = "") -> int:
    """Return the provider's ceiling for an "all comments" run, or 0 when unsupported."""
    key = _actor_key(actor_id or LINKEDIN_APIFY_ACTOR_ID)
    if detect_provider(key) == "khadinakbar":
        return KHADIN_MAX_COMMENTS
    return HARVEST_ALL_COMMENTS_CAP if "harvestapi~linkedin-profile-comments" in key else 0


def build_actor_input(profile_url: str, max_results: int, date_range: str = "", actor_id: str = "") -> dict:
    actor_id = actor_id or LINKEDIN_APIFY_ACTOR_ID
    provider = detect_provider(actor_id)
    limit = max(1, int(max_results or 20))
    if max_results == ALL_COMMENTS and all_comments_cap(actor_id):
        limit = ALL_COMMENTS
    window = (date_range or "").strip().lower()

    if provider == "khadinakbar":
        total = min(limit or KHADIN_MAX_COMMENTS, KHADIN_MAX_COMMENTS)
        payload = {
            "profiles": [profile_url],
            "scrapeType": "comments",
            # commentsLimit cannot go below 25; maxResults caps the saved rows.
            "commentsLimit": max(KHADIN_MIN_COMMENTS, total),
            "maxResults": total,
        }
        if window in KHADIN_WINDOWS:
            payload["postedLimit"] = window
        return payload

    if provider == "harvestapi":
        payload = {"profiles": [profile_url], "maxItems": limit}
        if window in HARVEST_POSTED_LIMITS:
            payload["postedLimit"] = window
        return payload

    if provider == "patient_discovery":
        payload = {
            "profile_urls": [profile_url],
            "max_comments_per_profile": limit,
            "commented_within": window if window in PATIENT_WINDOWS else "any",
        }
        return payload

    if provider == "api_ninja":
        return {
            "profileUrls": [profile_url],
            "scraperModes": ["comments"],
            "maxResults": limit,
            "parseAllResults": False,
        }

    # Generic fallback: send the most common profile-comment fields. Unknown
    # actors should be given a dedicated adapter after inspecting their schema.
    return {
        "profiles": [profile_url],
        "profileUrls": [profile_url],
        "profile_urls": [profile_url],
        "maxItems": limit,
        "maxResults": limit,
        "max_comments_per_profile": limit,
    }


KHADIN_MAX_RESULTS = 20000


def supports_daily_schedule(actor_id: str = "") -> bool:
    return detect_provider(actor_id) == "khadinakbar"


def build_daily_actor_input(profile_urls: list[str], monitor_name: str, actor_id: str = "") -> dict:
    """Collect the last 24 hours of comments for every profile in one run."""
    if not supports_daily_schedule(actor_id):
        raise RuntimeError("The configured LinkedIn actor does not support daily campaigns.")
    return {
        "profiles": list(profile_urls),
        "scrapeType": "comments",
        "commentsLimit": KHADIN_MAX_COMMENTS,
        "maxResults": KHADIN_MAX_RESULTS,
        "postedLimit": "24h",
        # Skip rows already returned by an earlier run of this campaign.
        "onlyNewSinceLastRun": True,
        "monitorName": monitor_name[:100],
    }


def build_profile_enrichment_input(profile_urls: list[str]) -> dict:
    urls = [u for u in profile_urls if u]
    return {
        "profileScraperMode": "Profile details no email ($4 per 1k)",
        "queries": urls,
        "urls": urls,
    }


def build_company_enrichment_input(company_urls: list[str]) -> dict:
    return {"companies": [u for u in company_urls if u]}
