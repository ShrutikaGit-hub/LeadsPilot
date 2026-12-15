import os
import json
from pathlib import Path
from dotenv import load_dotenv

# Always load backend/.env regardless of the process working directory (important on servers).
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
MAX_LEADS_PER_CAMPAIGN = int(os.getenv("MAX_LEADS_PER_CAMPAIGN", "100"))
CRAWL_TIMEOUT_SECONDS = float(os.getenv("CRAWL_TIMEOUT_SECONDS", "12"))

# Redis/Celery. Use Redis Cloud or a locally installed Redis service.
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    REDIS_URL.rsplit("/", 1)[0] + "/1" if "/" in REDIS_URL else REDIS_URL,
)

# Gemini URL-context generation. The model is configurable in .env.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Conservative per-domain spacing for authorized form submissions.
FORM_DOMAIN_COOLDOWN_SECONDS = int(os.getenv("FORM_DOMAIN_COOLDOWN_SECONDS", "60"))

# Values used when a website's contact form asks for location / service.
FORM_FILL_CITY = os.getenv("FORM_FILL_CITY", "Pune")
# Used when a City dropdown has neither FORM_FILL_CITY nor an "Other" option.
FORM_FILL_CITY_FALLBACKS = [
    x.strip() for x in os.getenv("FORM_FILL_CITY_FALLBACKS", "Mumbai").split(",") if x.strip()
]
FORM_FILL_STATE = os.getenv("FORM_FILL_STATE", "Maharashtra")
FORM_FILL_COUNTRY = os.getenv("FORM_FILL_COUNTRY", "India")
# Preferred dropdown/radio/checkbox options, in priority order.
FORM_FILL_SERVICES = [
    x.strip() for x in os.getenv(
        "FORM_FILL_SERVICES",
        "SEO,Social Media Marketing,PPC,Content Marketing,Website Design,"
        "Digital Marketing,Search Engine Optimization,Online Marketing,Internet Marketing,Marketing",
    ).split(",") if x.strip()
]
# Typed into free-text "service / requirement" inputs.
FORM_FILL_SERVICE_TEXT = os.getenv("FORM_FILL_SERVICE_TEXT", "Digital Marketing / SEO")

APIFY_POLL_INTERVAL_SECONDS = int(os.getenv("APIFY_POLL_INTERVAL_SECONDS", "10"))
APIFY_MAX_WAIT_SECONDS = int(os.getenv("APIFY_MAX_WAIT_SECONDS", "1800"))

# Auth
JWT_SECRET = os.getenv("JWT_SECRET", "leadpilot-dev-secret-change-me")
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "168"))

# Fixed admin login credentials (sign in with role=admin on the login page).
# These are authenticated from .env only — never looked up in MongoDB.
ADMIN_EMAIL = _env_str("ADMIN_EMAIL").lower()
ADMIN_PASSWORD = _env_str("ADMIN_PASSWORD")
ADMIN_NAME = _env_str("ADMIN_NAME", "Admin") or "Admin"
ADMIN_USER_ID = "env-admin"

# Password reset OTP
PASSWORD_RESET_OTP_MINUTES = int(os.getenv("PASSWORD_RESET_OTP_MINUTES", "10"))
PASSWORD_RESET_MAX_ATTEMPTS = int(os.getenv("PASSWORD_RESET_MAX_ATTEMPTS", "5"))
PASSWORD_RESET_RESEND_SECONDS = int(os.getenv("PASSWORD_RESET_RESEND_SECONDS", "60"))

# Outgoing email (SMTP), used for password reset OTPs.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "") or SMTP_USERNAME
# "starttls" (port 587), "ssl" (port 465) or "none".
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls").lower()

# Per-lead browser submit budget (qualify + AI message + form fill).
LEAD_SUBMIT_TIMEOUT_SECONDS = int(os.getenv("LEAD_SUBMIT_TIMEOUT_SECONDS", "300"))
