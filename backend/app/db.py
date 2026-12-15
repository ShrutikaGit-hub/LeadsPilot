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

try:
    users.create_index("email", unique=True, background=True)
    password_resets.create_index("expires_at", expireAfterSeconds=0, background=True)
    campaigns.create_index([("user_id", 1), ("created_at", -1)], background=True)
    leads.create_index([("site_key", 1), ("form_submit_status", 1)], background=True)
    leads.create_index([("campaign_id", 1), ("hidden", 1)], background=True)
except Exception:
    pass
