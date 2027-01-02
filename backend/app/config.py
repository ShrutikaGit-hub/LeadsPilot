import os
import json
from pathlib import Path
from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env", override=False)
load_dotenv(override=False)


def _env_str(key: str, default: str = "") -> str:
    value = os.getenv(key, default)
    if value is None:
        return default
    return str(value).strip().strip('"').strip("'")


MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017")
MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "leadpilot")
DEFAULT_PROVIDER = os.getenv("DEFAULT_PROVIDER", "apify").lower()
APIFY_API_TOKEN = os.getenv("APIFY_API_TOKEN", "") or os.getenv("APIFY_TOKEN", "")
APIFY_ACTOR_ID = os.getenv("APIFY_ACTOR_ID", "")

try:
    APIFY_ACTOR_INPUT_JSON = json.loads(os.getenv("APIFY_ACTOR_INPUT_JSON", "{}") or "{}")
except json.JSONDecodeError:
    APIFY_ACTOR_INPUT_JSON = {}

CORS_ORIGINS = [
    x.strip()
    for x in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    if x.strip()
]
MAX_LEADS_PER_CAMPAIGN = int(os.getenv("MAX_LEADS_PER_CAMPAIGN", "1000"))
CRAWL_TIMEOUT_SECONDS = float(os.getenv("CRAWL_TIMEOUT_SECONDS", "12"))

REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    REDIS_URL.rsplit("/", 1)[0] + "/1" if "/" in REDIS_URL else REDIS_URL,
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

FORM_DOMAIN_COOLDOWN_SECONDS = int(os.getenv("FORM_DOMAIN_COOLDOWN_SECONDS", "60"))
FORM_FILL_CITY = os.getenv("FORM_FILL_CITY", "Pune")
FORM_FILL_CITY_FALLBACKS = [
    x.strip() for x in os.getenv("FORM_FILL_CITY_FALLBACKS", "Mumbai").split(",") if x.strip()
]
FORM_FILL_STATE = os.getenv("FORM_FILL_STATE", "Maharashtra")
FORM_FILL_COUNTRY = os.getenv("FORM_FILL_COUNTRY", "India")
FORM_FILL_JOB_TITLE = os.getenv("FORM_FILL_JOB_TITLE", "Marketing Agency")
FORM_FILL_SOURCE = os.getenv("FORM_FILL_SOURCE", "Social Media")
FORM_FILL_SERVICES = [
    x.strip() for x in os.getenv(
        "FORM_FILL_SERVICES",
        "Connection,SEO,Social Media Marketing,PPC,Content Marketing,Website Design,"
        "Digital Marketing,Search Engine Optimization,Online Marketing,Internet Marketing,Marketing",
    ).split(",") if x.strip()
]
FORM_FILL_SERVICE_TEXT = os.getenv("FORM_FILL_SERVICE_TEXT", "Connection")

APIFY_POLL_INTERVAL_SECONDS = int(os.getenv("APIFY_POLL_INTERVAL_SECONDS", "10"))
APIFY_MAX_WAIT_SECONDS = int(os.getenv("APIFY_MAX_WAIT_SECONDS", "1800"))

# "k-data-lab" = searchTerms/locations/maxPlacesPerSearch schema;
# "legacy" = searchStringsArray/maxCrawledPlaces schema used by older Maps actors.
APIFY_ACTOR_INPUT_FORMAT = _env_str("APIFY_ACTOR_INPUT_FORMAT", "k-data-lab").lower()
APIFY_LANGUAGE = _env_str("APIFY_LANGUAGE", "en") or "en"
# Optional two-letter code; when empty the campaign's country is sent.
APIFY_COUNTRY_CODE = _env_str("APIFY_COUNTRY_CODE")
APIFY_INCLUDE_DETAILS = _env_str("APIFY_INCLUDE_DETAILS", "false").lower() == "true"
APIFY_SKIP_CLOSED = _env_str("APIFY_SKIP_CLOSED", "true").lower() == "true"
APIFY_WEBSITE_FILTER = _env_str("APIFY_WEBSITE_FILTER", "any").lower() or "any"
APIFY_PHONE_FILTER = _env_str("APIFY_PHONE_FILTER", "any").lower() or "any"
# One Google Maps search stops near 140 places; above this, deepScan is enabled.
APIFY_DEEP_SCAN_THRESHOLD = int(os.getenv("APIFY_DEEP_SCAN_THRESHOLD", "140"))
APIFY_MAX_SEARCH_TERMS = int(os.getenv("APIFY_MAX_SEARCH_TERMS", "25"))
APIFY_PER_SEARCH_OVERFETCH = float(os.getenv("APIFY_PER_SEARCH_OVERFETCH", "1.5"))
APIFY_FETCH_BUFFER_RATIO = float(os.getenv("APIFY_FETCH_BUFFER_RATIO", "0.5"))
APIFY_DATASET_PAGE_SIZE = int(os.getenv("APIFY_DATASET_PAGE_SIZE", "1000"))
APIFY_RUN_ATTEMPTS = max(1, int(os.getenv("APIFY_RUN_ATTEMPTS", "2")))

DISCOVERY_CRAWL_CONCURRENCY = max(1, int(os.getenv("DISCOVERY_CRAWL_CONCURRENCY", "6")))
# Keep below the Redis visibility_timeout (7200s) so acks_late tasks are not redelivered.
DISCOVERY_TASK_TIME_LIMIT_SECONDS = int(os.getenv("DISCOVERY_TASK_TIME_LIMIT_SECONDS", "6600"))

JWT_SECRET = os.getenv("JWT_SECRET", "leadpilot-dev-secret-change-me")
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "168"))

# Admin login (.env only — never MongoDB)
ADMIN_EMAIL = _env_str("ADMIN_EMAIL").lower()
ADMIN_PASSWORD = _env_str("ADMIN_PASSWORD")
ADMIN_NAME = _env_str("ADMIN_NAME", "Admin") or "Admin"
ADMIN_USER_ID = "env-admin"

PASSWORD_RESET_OTP_MINUTES = int(os.getenv("PASSWORD_RESET_OTP_MINUTES", "10"))
PASSWORD_RESET_MAX_ATTEMPTS = int(os.getenv("PASSWORD_RESET_MAX_ATTEMPTS", "5"))
PASSWORD_RESET_RESEND_SECONDS = int(os.getenv("PASSWORD_RESET_RESEND_SECONDS", "60"))

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "") or SMTP_USERNAME
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls").lower()

LEAD_SUBMIT_TIMEOUT_SECONDS = int(os.getenv("LEAD_SUBMIT_TIMEOUT_SECONDS", "300"))

# LinkedIn Leads module. Actor IDs stay in environment config so providers can be switched
# without changing frontend or database structure. Tokens stay on the backend.
LINKEDIN_APIFY_ACTOR_ID = _env_str("LINKEDIN_APIFY_ACTOR_ID", "khadinakbar/linkedin-user-comments-reactions-scraper")
LINKEDIN_ENRICHMENT_ACTOR_ID = _env_str(
    "LINKEDIN_ENRICHMENT_ACTOR_ID", "harvestapi~linkedin-profile-scraper"
)
LINKEDIN_COMPANY_ACTOR_ID = _env_str("LINKEDIN_COMPANY_ACTOR_ID", "harvestapi~linkedin-company")
# Leads still missing an email go to these in order. Leave an ID blank to skip that step.
LINKEDIN_EMAIL_SEARCH_ACTOR_ID = _env_str(
    "LINKEDIN_EMAIL_SEARCH_ACTOR_ID", "harvestapi~linkedin-profile-scraper"
)
LINKEDIN_LEADS_SCRAPER_ACTOR_ID = _env_str("LINKEDIN_LEADS_SCRAPER_ACTOR_ID", "peakydev/leads-scraper")
LINKEDIN_MEMO23_EMAIL_ACTOR_ID = _env_str("LINKEDIN_MEMO23_EMAIL_ACTOR_ID", "memo23/linkedin-email-finder")
LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID = _env_str("LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID", "bulkleads/linkedin-email-finder")
LINKEDIN_PNDA_EMAIL_ACTOR_ID = _env_str("LINKEDIN_PNDA_EMAIL_ACTOR_ID", "pnda/email-finder")
LINKEDIN_DOMAIN_EMAIL_ACTOR_ID = _env_str("LINKEDIN_DOMAIN_EMAIL_ACTOR_ID", "actor-forge/domain-email-finder")
LINKEDIN_MAX_COMMENTS = max(1, int(os.getenv("LINKEDIN_MAX_COMMENTS", "1000")))
LINKEDIN_DEFAULT_MAX_COMMENTS = max(1, int(os.getenv("LINKEDIN_DEFAULT_MAX_COMMENTS", "20")))
LINKEDIN_TASK_TIME_LIMIT_SECONDS = int(os.getenv("LINKEDIN_TASK_TIME_LIMIT_SECONDS", "3600"))
LINKEDIN_MAX_PROFILES = min(500, max(1, int(os.getenv("LINKEDIN_MAX_PROFILES", "100"))))
LINKEDIN_DAILY_RUN_HOUR = min(23, max(0, int(os.getenv("LINKEDIN_DAILY_RUN_HOUR", "17"))))
# Follow-up emails are sent at this local hour, after the campaign's day delays.
LINKEDIN_FOLLOW_UP_HOUR = min(23, max(0, int(os.getenv("LINKEDIN_FOLLOW_UP_HOUR", "15"))))
LINKEDIN_SCHEDULE_TIMEZONE = _env_str("LINKEDIN_SCHEDULE_TIMEZONE", "Asia/Kolkata")
# Inbox used to detect bounced outreach. Defaults to the SMTP account. Leave IMAP_HOST blank to skip.
IMAP_HOST = _env_str("IMAP_HOST", "imap.gmail.com" if "gmail" in SMTP_HOST.lower() else "")
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
IMAP_USERNAME = _env_str("IMAP_USERNAME") or SMTP_USERNAME
IMAP_PASSWORD = os.getenv("IMAP_PASSWORD", "") or SMTP_PASSWORD
IMAP_FOLDER = _env_str("IMAP_FOLDER", "INBOX") or "INBOX"
# Public SocialChamps company profile link included in outreach emails. Leave blank to omit it.
COMPANY_PROFILE_URL = _env_str("COMPANY_PROFILE_URL")
# Link included and tracked in SocioCreator outreach. Defaults to the SocioCreator website.
SOCIOCREATOR_PROFILE_URL = _env_str("SOCIOCREATOR_PROFILE_URL", "https://sociocreator.com/")
# Public HTTPS origin of this backend, used in email open and click tracking links.
# Example: https://leadpilot.example.com  Recipients must be able to reach this URL.
PUBLIC_BASE_URL = _env_str("PUBLIC_BASE_URL").rstrip("/")
# Opens this soon after sending usually come from mail scanners, so they are not counted.
EMAIL_OPEN_MIN_DELAY_SECONDS = max(0, int(os.getenv("EMAIL_OPEN_MIN_DELAY_SECONDS", "60")))
# Repeated loads of the same email within this window count as one open.
EMAIL_OPEN_REPEAT_SECONDS = max(0, int(os.getenv("EMAIL_OPEN_REPEAT_SECONDS", "300")))
# Replace the sender's Sent copy with one without tracking, so reading it adds no opens.
# This permanently deletes the original Sent copy after backing it up.
EMAIL_CLEAN_SENT_COPY = _env_str("EMAIL_CLEAN_SENT_COPY", "true").lower() == "true"
# Comma-separated office IP addresses whose opens are ignored. Gmail hides the viewer's IP.
EMAIL_TRACKING_IGNORED_IPS = {x.strip() for x in _env_str("EMAIL_TRACKING_IGNORED_IPS").split(",") if x.strip()}
