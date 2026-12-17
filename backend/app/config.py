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
APIFY_API_TOKEN = os.getenv("APIFY_API_TOKEN", "")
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
FORM_FILL_SERVICES = [
    x.strip() for x in os.getenv(
        "FORM_FILL_SERVICES",
        "SEO,Social Media Marketing,PPC,Content Marketing,Website Design,"
        "Digital Marketing,Search Engine Optimization,Online Marketing,Internet Marketing,Marketing",
    ).split(",") if x.strip()
]
FORM_FILL_SERVICE_TEXT = os.getenv("FORM_FILL_SERVICE_TEXT", "Digital Marketing / SEO")

APIFY_POLL_INTERVAL_SECONDS = int(os.getenv("APIFY_POLL_INTERVAL_SECONDS", "10"))
APIFY_MAX_WAIT_SECONDS = int(os.getenv("APIFY_MAX_WAIT_SECONDS", "1800"))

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
