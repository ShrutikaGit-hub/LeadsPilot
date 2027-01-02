"""Keep one visible lead per LinkedIn post in each campaign."""
import logging
from datetime import datetime, timezone

from ..db import linkedin_campaigns, linkedin_leads
from .normalize import post_key
from .urls import profile_slug

logger = logging.getLogger("leadpilot.linkedin.dedupe")

# Noise leads are left out of every list, count, and processing step.
VISIBLE = {"duplicate_of": None, "noise_status": {"$ne": "noise"}}
NOISE_ONLY = {"duplicate_of": None, "noise_status": "noise"}


def visible(query: dict = None) -> dict:
    return {**(query or {}), **VISIBLE}


def lead_post_key(doc: dict) -> str:
    if doc.get("post_key"):
        return doc["post_key"]
    post = doc.get("post") or {}
    comment = doc.get("comment") or {}
    return post_key(post.get("url") or "", comment.get("url") or "") or doc.get("dedupe_key") or str(doc.get("_id"))


def find_post_lead(campaign_id, key: str):
    return linkedin_leads.find_one(
        {"campaign_id": campaign_id, "post_key": key, "duplicate_of": None},
        {"target_profile": 1, "also_commented": 1},
    )


def add_commenter(primary: dict, commenter: dict):
    commenter = commenter or {}
    slug = profile_slug(commenter.get("url") or "")
    if not slug:
        return
    known = [primary.get("target_profile") or {}] + list(primary.get("also_commented") or [])
    if any(profile_slug(item.get("url") or "") == slug for item in known):
        return
    entry = {"url": commenter.get("url"), "name": commenter.get("name")}
    primary["also_commented"] = list(primary.get("also_commented") or []) + [entry]
    linkedin_leads.update_one({"_id": primary["_id"]}, {"$addToSet": {"also_commented": entry}})


def refresh_campaign_stats(campaign_id) -> tuple:
    total = linkedin_leads.count_documents(visible({"campaign_id": campaign_id}))
    authors = [
        a for a in linkedin_leads.distinct(
            "lead.linkedin_url", visible({"campaign_id": campaign_id, "lead.linkedin_url": {"$nin": [None, ""]}})
        ) if a
    ]
    enriched = linkedin_leads.count_documents(visible({"campaign_id": campaign_id, "enrichment.status": "enriched"}))
    linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {
        "total_comments": total,
        "total_unique_authors": len(authors),
        "enriched_count": enriched,
        "updated_at": datetime.now(timezone.utc),
    }})
    return total, len(authors), enriched


def dedupe_campaign(campaign_id) -> int:
    """Assign post keys and hide repeated posts, keeping the earliest lead for each."""
    primaries = {}
    hidden = 0
    cursor = linkedin_leads.find(
        {"campaign_id": campaign_id},
        {"post_key": 1, "dedupe_key": 1, "post.url": 1, "comment.url": 1, "target_profile": 1,
         "also_commented": 1, "duplicate_of": 1, "enrichment.status": 1},
    ).sort([("created_at", 1), ("_id", 1)])
    docs = list(cursor)
    enriched_keys = {lead_post_key(d) for d in docs if (d.get("enrichment") or {}).get("status") == "enriched"}
    chosen = {}
    for doc in docs:
        key = lead_post_key(doc)
        if key in chosen:
            continue
        if key not in enriched_keys or (doc.get("enrichment") or {}).get("status") == "enriched":
            chosen[key] = doc
    for key, doc in chosen.items():
        primaries[key] = doc
    for doc in docs:
        key = lead_post_key(doc)
        primary = primaries.get(key)
        fields = {}
        if doc.get("post_key") != key:
            fields["post_key"] = key
        if primary is doc:
            if doc.get("duplicate_of") is not None:
                fields["duplicate_of"] = None
                doc["duplicate_of"] = None
        else:
            if doc.get("duplicate_of") != primary["_id"]:
                fields["duplicate_of"] = primary["_id"]
                hidden += 1
            for commenter in [doc.get("target_profile")] + list(doc.get("also_commented") or []):
                add_commenter(primary, commenter)
        if fields:
            linkedin_leads.update_one({"_id": doc["_id"]}, {"$set": fields})

    refresh_campaign_stats(campaign_id)
    last_run_id = (linkedin_campaigns.find_one({"_id": campaign_id}, {"actor_run_id": 1}) or {}).get("actor_run_id")
    if last_run_id and linkedin_campaigns.find_one({"_id": campaign_id, "schedule": "daily"}, {"_id": 1}):
        added = linkedin_leads.count_documents(visible({"campaign_id": campaign_id, "source.actor_run_id": last_run_id}))
        linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {"last_run_added": added}})
    return hidden


def dedupe_existing_posts() -> int:
    pending = linkedin_leads.distinct("campaign_id", {"post_key": {"$exists": False}})
    hidden = sum(dedupe_campaign(campaign_id) for campaign_id in pending)
    if hidden:
        logger.info("Hid %d duplicate LinkedIn post leads", hidden)
    return hidden
