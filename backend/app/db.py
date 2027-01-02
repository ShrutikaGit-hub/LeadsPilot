from pymongo import MongoClient
from .config import MONGODB_URL, MONGODB_DATABASE

# Longer socket timeouts avoid "The read operation timed out" on slow Atlas/VPN links.
client = MongoClient(
    MONGODB_URL,
    serverSelectionTimeoutMS=15000,
    connectTimeoutMS=20000,
    socketTimeoutMS=120000,
)
db = client[MONGODB_DATABASE]
users = db["users"]
campaigns = db["campaigns"]
leads = db["leads"]
# Websites (by normalized domain) where no contact form exists; never searched again.
excluded_sites = db["excluded_sites"]
password_resets = db["password_resets"]
linkedin_campaigns = db["linkedin_campaigns"]
linkedin_leads = db["linkedin_leads"]
linkedin_brands = db["linkedin_brands"]
linkedin_industry_cache = db["linkedin_industry_cache"]

try:
    users.create_index("email", unique=True, background=True)
    password_resets.create_index("expires_at", expireAfterSeconds=0, background=True)
    campaigns.create_index([("user_id", 1), ("created_at", -1)], background=True)
    leads.create_index([("site_key", 1), ("form_submit_status", 1)], background=True)
    leads.create_index([("campaign_id", 1), ("hidden", 1)], background=True)
    linkedin_campaigns.create_index([("user_id", 1), ("created_at", -1)], background=True)
    linkedin_campaigns.create_index([("schedule", 1), ("schedule_enabled", 1), ("next_run_at", 1)], background=True)
    linkedin_leads.create_index([("campaign_id", 1), ("dedupe_key", 1)], unique=True, background=True)
    linkedin_leads.create_index([("campaign_id", 1), ("created_at", -1)], background=True)
    linkedin_leads.create_index([("campaign_id", 1), ("post_key", 1)], background=True)
    linkedin_leads.create_index([("user_id", 1), ("created_at", -1)], background=True)
    linkedin_campaigns.create_index([("created_at", -1)], background=True)
    linkedin_leads.create_index([("created_at", -1)], background=True)
    linkedin_leads.create_index([("site_key", 1), ("form_submit_status", 1)], background=True)
    linkedin_leads.create_index([("campaign_id", 1), ("form_submit_status", 1)], background=True)
    linkedin_leads.create_index(
        [("email_sequence_active", 1), ("next_email_at", 1), ("email_status", 1)],
        background=True,
    )
    linkedin_leads.create_index([("industry_category_id", 1)], background=True)
    linkedin_leads.create_index([("industry_status", 1)], background=True)
    linkedin_leads.create_index("email_track_token", background=True, sparse=True)
    linkedin_leads.create_index("form_track_token", background=True, sparse=True)
    linkedin_leads.create_index("email_history.track_token", background=True, sparse=True)
    linkedin_leads.create_index("email_opened_at", background=True, sparse=True)
    linkedin_leads.create_index("email_profile_clicked_at", background=True, sparse=True)
except Exception:
    pass
