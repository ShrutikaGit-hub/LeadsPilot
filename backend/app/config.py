import os
import json
from dotenv import load_dotenv

load_dotenv()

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

# Per-lead browser submit budget (qualify + AI message + form fill).
LEAD_SUBMIT_TIMEOUT_SECONDS = int(os.getenv("LEAD_SUBMIT_TIMEOUT_SECONDS", "300"))

BRANCH_LABELS = {
    "healthcare": "Healthcare",
    "retail": "Retail",
    "automobile": "Automobile",
    "it-software": "IT & Software",
    "education": "Education",
    "finance-banking": "Finance & Banking",
    "digital-marketing": "Digital Marketing",
    "construction": "Construction",
    "beauty-wellness": "Beauty & Wellness",
    "food-beverage": "Food & Beverage",
    "travel-tourism": "Travel & Tourism",
    "logistics-transportation": "Logistics & Transportation",
    "media-entertainment": "Media & Entertainment",
    "e-commerce": "E-commerce",
    "telecommunications": "Telecommunications",
    "insurance": "Insurance",
}
BRANCH_OPTIONS = tuple(BRANCH_LABELS.keys())
BRANCH_SEARCH_QUERIES = {
    "healthcare": "healthcare digital marketing agency",
    "retail": "retail digital marketing agency",
    "automobile": "automobile digital marketing agency",
    "it-software": "IT software digital marketing agency",
    "education": "education digital marketing agency",
    "finance-banking": "finance banking digital marketing agency",
    "digital-marketing": "digital marketing agency",
    "construction": "construction digital marketing agency",
    "beauty-wellness": "beauty wellness digital marketing agency",
    "food-beverage": "food beverage digital marketing agency",
    "travel-tourism": "travel tourism digital marketing agency",
    "logistics-transportation": "logistics transportation digital marketing agency",
    "media-entertainment": "media entertainment digital marketing agency",
    "e-commerce": "ecommerce digital marketing agency",
    "telecommunications": "telecommunications digital marketing agency",
    "insurance": "insurance digital marketing agency",
}
CITY_OPTIONS = [
    x.strip()
    for x in os.getenv(
        "CITY_OPTIONS",
        "Pune,Mumbai,Delhi,Bengaluru,Hyderabad,Chennai,Kolkata,Ahmedabad,Jaipur,Surat,Lucknow,Chandigarh,Indore,Nagpur,Coimbatore",
    ).split(",")
    if x.strip()
]
