"""Brands a LinkedIn campaign can run for. Campaigns saved without a brand are SocialChamps.

Users can add more brands. Each campaign keeps a copy of its custom brand in brand_info.
"""
import re
from datetime import datetime, timezone
from typing import Annotated
from urllib.parse import urlparse

from bson import ObjectId
from pydantic import StringConstraints
from pymongo.errors import DuplicateKeyError

from .. import config
from ..db import linkedin_brands, linkedin_campaigns

SOCIALCHAMPS = "socialchamps"
SOCIOCREATOR = "sociocreator"
CUSTOM_PREFIX = "custom-"
BrandId = Annotated[str, StringConstraints(pattern=r"^(socialchamps|sociocreator|custom-[a-z0-9-]{1,60})$")]

BRANDS = {
    SOCIALCHAMPS: {
        "label": "SocialChamps",
        "company": "SocialChamps Media Pvt. Ltd.",
        "website": "https://socialchamps.com/",
        "intro": "You can explore our company profile here:",
    },
    SOCIOCREATOR: {
        "label": "SocioCreator",
        "company": "SocioCreator",
        "website": "https://sociocreator.com/",
        "intro": "You can learn more about SocioCreator here:",
    },
}


def is_custom(brand) -> bool:
    return isinstance(brand, str) and brand.startswith(CUSTOM_PREFIX)


def campaign_brand(campaign: dict) -> str:
    brand = (campaign or {}).get("brand")
    return brand if brand in BRANDS or is_custom(brand) else SOCIALCHAMPS


def is_socialchamps(campaign: dict) -> bool:
    return campaign_brand(campaign) == SOCIALCHAMPS


def custom_info(doc: dict) -> dict:
    name = doc.get("name") or ""
    return {"label": name, "company": name, "website": doc.get("website") or "",
            "description": doc.get("description") or "", "intro": f"You can learn more about {name} here:"}


def brand_info(campaign: dict) -> dict:
    brand = campaign_brand(campaign)
    if brand in BRANDS:
        return BRANDS[brand]
    return (campaign or {}).get("brand_info") or custom_info({"name": brand[len(CUSTOM_PREFIX):]})


def custom_link(campaign: dict) -> str:
    """Tracked link for every brand other than SocialChamps."""
    if campaign_brand(campaign) == SOCIOCREATOR:
        return str(config.SOCIOCREATOR_PROFILE_URL or "").strip()
    return brand_info(campaign)["website"]


def brand_signature(campaign: dict) -> str:
    info = brand_info(campaign)
    lines = [campaign.get("sender_name"), info["company"], campaign.get("sender_phone"),
             campaign.get("sender_email"), info["website"]]
    return "\n".join(str(line).strip() for line in lines if str(line or "").strip())


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50].strip("-")


def list_custom_brands() -> list[dict]:
    return list(linkedin_brands.find({}).sort("created_at", 1))


def find_custom_brand(brand: str):
    return linkedin_brands.find_one({"_id": brand})


def add_custom_brand(name: str, website: str, description: str, user_id: str) -> dict:
    name, description, website = " ".join(name.split()), description.strip(), website.strip()
    slug = _slug(name)
    if len(name) < 2 or not slug:
        raise ValueError("Enter a brand name with at least two letters or numbers.")
    if len(description) < 10:
        raise ValueError("Describe what this brand offers so the AI can write about it.")
    if website and not re.match(r"https?://", website, re.I):
        website = f"https://{website}"
    try:
        host = urlparse(website).hostname or ""
    except ValueError:
        host = ""
    if "." not in host or re.search(r"[\s<>\"']", website):
        raise ValueError("Enter a valid brand website, such as https://example.com.")
    taken = ValueError(f"{name} already exists. Choose it from the list.")
    if slug.replace("-", "") in BRANDS:
        raise taken
    doc = {"_id": CUSTOM_PREFIX + slug, "name": name, "website": website, "description": description,
           "created_by": user_id, "created_at": datetime.now(timezone.utc)}
    try:
        linkedin_brands.insert_one(doc)
    except DuplicateKeyError:
        raise taken
    return doc


def campaign_filter(brand: str) -> dict:
    if brand != SOCIALCHAMPS:
        return {"brand": brand}
    return {"brand": {"$in": [None, "", SOCIALCHAMPS]}}


def lead_filter(brand: str, campaigns=None) -> dict:
    """Leads belong to their campaign's brand. Leads of unknown campaigns stay with SocialChamps."""
    source = linkedin_campaigns if campaigns is None else campaigns
    match = {"brand": {"$nin": [None, "", SOCIALCHAMPS]}} if brand == SOCIALCHAMPS else {"brand": brand}
    ids = []
    for doc in source.find(match, {"_id": 1}):
        key = str(doc["_id"])
        ids.append(key)
        if ObjectId.is_valid(key):
            ids.append(ObjectId(key))
    if brand != SOCIALCHAMPS:
        return {"campaign_id": {"$in": ids}}
    return {"campaign_id": {"$nin": ids}} if ids else {}
