import re
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from pymongo.errors import ServerSelectionTimeoutError

from ..auth import get_current_user
from ..config import (
    APIFY_API_TOKEN,
    LINKEDIN_APIFY_ACTOR_ID,
    LINKEDIN_DAILY_RUN_HOUR,
    LINKEDIN_DEFAULT_MAX_COMMENTS,
    LINKEDIN_MAX_COMMENTS,
    LINKEDIN_MAX_PROFILES,
)
from ..db import linkedin_campaigns, linkedin_leads
from ..providers.linkedin_actors import (
    ALL_COMMENTS,
    all_comments_cap,
    date_range_options,
    detect_provider,
    supports_daily_schedule,
    supports_date_range,
)
from ..providers.linkedin_apify import abort_run
from .normalize import clean_phone
from .scheduler import DAILY, IDLE_STATUSES, fresh_run_fields, next_daily_run, resolve_timezone
from .urls import normalize_profile_url, profile_slug

router = APIRouter(prefix="/api/linkedin", tags=["linkedin"])

ACTIVE_STATUSES = ("pending", "queued", "running", "enriching")
SORT_FIELDS = {
    "created_at": "created_at",
    "comment_date": "comment.date",
    "name": "lead.name",
    "company": "lead.company",
}


class LinkedInCampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    target_profile_urls: list[str] = Field(default_factory=list, max_length=1000)
    target_profile_url: Optional[str] = Field(default=None, max_length=400)
    timezone: Optional[str] = Field(default="", max_length=64)
    enrich_contacts: bool = True


class LinkedInScheduleIn(BaseModel):
    enabled: bool


class LinkedInProfilesIn(BaseModel):
    target_profile_urls: list[str] = Field(min_length=1, max_length=1000)


def _parse_profiles(raw_urls) -> dict:
    profiles: dict = {}
    for raw in raw_urls:
        if not raw.strip():
            continue
        try:
            url = normalize_profile_url(raw)
        except ValueError:
            raise HTTPException(400, f"Invalid LinkedIn profile URL: {raw.strip()[:120]}")
        if len(url) > 300:
            raise HTTPException(400, f"LinkedIn profile URL is too long: {url[:120]}")
        profiles.setdefault(profile_slug(url), url)
    if not profiles:
        raise HTTPException(400, "Add at least one LinkedIn profile URL.")
    return profiles


def _campaign_profiles(campaign: dict) -> list[str]:
    urls = campaign.get("target_profile_urls") or [campaign.get("target_profile_url")]
    return [url for url in urls if url]


def serialize(doc):
    if not doc:
        return doc
    item = dict(doc)
    item["id"] = str(item.pop("_id", ""))
    for key, value in list(item.items()):
        if key in ("next_run_at", "last_run_at") and isinstance(value, datetime) and value.tzinfo is None:
            item[key] = value.replace(tzinfo=timezone.utc).isoformat()
        elif hasattr(value, "isoformat"):
            item[key] = value.isoformat()
        elif isinstance(value, dict):
            item[key] = serialize_nested(value)
    item.pop("raw", None)
    return item


def serialize_nested(value):
    if isinstance(value, dict):
        return {k: serialize_nested(v) for k, v in value.items() if k != "raw"}
    if isinstance(value, list):
        return [serialize_nested(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _id_candidates(value: str):
    ids = [value]
    if ObjectId.is_valid(value):
        ids.append(ObjectId(value))
    return ids


# LinkedIn campaigns and leads are shared by every signed-in user.
def _require_campaign(campaign_id: str):
    item = linkedin_campaigns.find_one({"_id": {"$in": _id_candidates(campaign_id)}})
    if not item:
        raise HTTPException(404, "LinkedIn campaign not found")
    return item


def _require_lead(lead_id: str):
    item = linkedin_leads.find_one({"_id": {"$in": _id_candidates(lead_id)}})
    if not item:
        item = linkedin_leads.find_one({"dedupe_key": lead_id})
    if not item:
        raise HTTPException(404, "LinkedIn lead not found")
    return item


def _queue_campaign(campaign_id: str):
    from ..tasks import run_linkedin_campaign_task

    try:
        run_linkedin_campaign_task.apply_async(args=[campaign_id], queue="discovery")
    except Exception as exc:
        linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "failed",
            "error": f"Could not enqueue LinkedIn campaign. Check Redis/Celery worker: {str(exc)[:400]}",
            "updated_at": datetime.now(timezone.utc),
        }})
        raise HTTPException(503, "Could not queue LinkedIn campaign. Make sure Redis is running and the Celery worker is started.")


def _parse_day(value: Optional[str], end: bool = False):
    if not value or not str(value).strip():
        return None
    try:
        day = datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(400, "Dates must use YYYY-MM-DD.")
    return day + timedelta(days=1) if end else day


def _lead_query(
    campaign_id: Optional[str] = None,
    q: Optional[str] = None,
    enrichment_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
):
    query: dict = {}
    slugs = list(dict.fromkeys(s.strip().lower() for s in (profiles or "").split(",") if s.strip()))[:1000]
    if slugs:
        pattern = "^https://www\\.linkedin\\.com/in/(" + "|".join(re.escape(s) for s in slugs) + ")/?$"
        query["target_profile.url"] = {"$regex": pattern, "$options": "i"}
    if campaign_id:
        _require_campaign(campaign_id)
        query["campaign_id"] = {"$in": _id_candidates(campaign_id)}
    if enrichment_status:
        query["enrichment.status"] = enrichment_status
    created = {}
    start = _parse_day(from_date)
    end = _parse_day(to_date, end=True)
    if start:
        created["$gte"] = start
    if end:
        created["$lt"] = end
    if created:
        query["created_at"] = created
    if q and q.strip():
        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [
            {"lead.name": pattern},
            {"lead.company": pattern},
            {"lead.job_title": pattern},
            {"post.content": pattern},
            {"post.author_name": pattern},
            {"target_profile.name": pattern},
            {"enrichment.business_email": pattern},
        ]
    return query


def _sort_spec(sort: str, order: str):
    field = SORT_FIELDS.get(sort or "created_at", "created_at")
    direction = 1 if (order or "desc").lower() == "asc" else -1
    return [(field, direction), ("_id", direction)]


def _flatten_lead(doc, campaign_map=None):
    row = serialize(doc)
    campaign = (campaign_map or {}).get(str(doc.get("campaign_id")), {})
    lead = row.get("lead") or {}
    comment = row.get("comment") or {}
    post = row.get("post") or {}
    enrichment = row.get("enrichment") or {}
    if enrichment.get("business_phone"):
        enrichment["business_phone"] = clean_phone(enrichment["business_phone"])
    row["campaign_name"] = campaign.get("name", "")
    row["daily_campaign"] = campaign.get("schedule") == DAILY
    row["name"] = lead.get("name") or post.get("author_name")
    row["linkedin_profile"] = lead.get("linkedin_url") or post.get("author_linkedin_url")
    row["job_title"] = lead.get("job_title") or enrichment.get("job_title")
    row["company"] = lead.get("company") or enrichment.get("company_name")
    row["comment_text"] = comment.get("text")
    row["post_content"] = post.get("content")
    row["original_post_url"] = post.get("url")
    row["comment_date"] = comment.get("date")
    row["post_date"] = post.get("date")
    row["business_email"] = enrichment.get("business_email")
    row["website"] = enrichment.get("company_website")
    row["enrichment_status"] = enrichment.get("status")
    return row


def _workbook(rows, filename):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LinkedIn Leads"
    headers = [
        "Campaign", "Commented By", "Commented By Profile", "Comment Date",
        "Name", "LinkedIn Profile", "Job Title", "Company", "Post Content",
        "Original Post URL", "Business Email", "Website",
        "Business Phone", "Company LinkedIn", "Enrichment Status",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="167D5A")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    for lead in rows:
        sheet.append([
            lead.get("campaign_name", ""),
            (lead.get("target_profile") or {}).get("name") or "",
            (lead.get("target_profile") or {}).get("url") or "",
            str(lead.get("comment_date") or "")[:10],
            lead.get("name") or "",
            lead.get("linkedin_profile") or "",
            lead.get("job_title") or "",
            lead.get("company") or "",
            lead.get("post_content") or "",
            lead.get("original_post_url") or "",
            lead.get("business_email") or "",
            lead.get("website") or "",
            (lead.get("enrichment") or {}).get("business_phone") or "",
            (lead.get("enrichment") or {}).get("company_linkedin_url") or "",
            lead.get("enrichment_status") or "",
        ])
    widths = [24, 24, 38, 14, 24, 38, 28, 24, 55, 42, 28, 32, 20, 36, 18]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/config")
def linkedin_config(user=Depends(get_current_user)):
    return {
        "actor_configured": bool(APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID),
        "provider": detect_provider(LINKEDIN_APIFY_ACTOR_ID),
        "supports_date_range": supports_date_range(LINKEDIN_APIFY_ACTOR_ID),
        "date_range_options": date_range_options(LINKEDIN_APIFY_ACTOR_ID),
        "default_max_comments": LINKEDIN_DEFAULT_MAX_COMMENTS,
        "max_comments": LINKEDIN_MAX_COMMENTS,
        "all_comments_cap": all_comments_cap(LINKEDIN_APIFY_ACTOR_ID),
        "supports_daily_schedule": supports_daily_schedule(LINKEDIN_APIFY_ACTOR_ID),
        "max_profiles": LINKEDIN_MAX_PROFILES,
        "daily_run_hour": LINKEDIN_DAILY_RUN_HOUR,
    }


@router.get("/stats")
def linkedin_stats(user=Depends(get_current_user)):
    campaigns = list(linkedin_campaigns.find({}))
    return {
        "total_campaigns": len(campaigns),
        "total_comments": linkedin_leads.count_documents({}),
        "total_unique_authors": len([
            value for value in linkedin_leads.distinct("lead.linkedin_url") if value
        ]),
        "enriched_leads": linkedin_leads.count_documents({"enrichment.status": "enriched"}),
        "active_campaigns": sum(1 for c in campaigns if c.get("status") in ACTIVE_STATUSES),
    }


@router.post("/campaigns")
def create_campaign(payload: LinkedInCampaignIn, user=Depends(get_current_user)):
    if not (APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID):
        raise HTTPException(400, "Add APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID to backend/.env and restart the backend.")
    if not supports_daily_schedule(LINKEDIN_APIFY_ACTOR_ID):
        raise HTTPException(400, "Set LINKEDIN_APIFY_ACTOR_ID to khadinakbar/linkedin-user-comments-reactions-scraper to create daily campaigns.")
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(400, "Campaign name is required.")
    raw_urls = list(payload.target_profile_urls)
    if payload.target_profile_url:
        raw_urls.append(payload.target_profile_url)
    profile_urls = list(_parse_profiles(raw_urls).values())
    if len(profile_urls) > LINKEDIN_MAX_PROFILES:
        raise HTTPException(400, f"A campaign can include up to {LINKEDIN_MAX_PROFILES} LinkedIn profiles.")
    tz_name = resolve_timezone((payload.timezone or "").strip())
    now = datetime.now(timezone.utc)
    campaign_id = str(uuid.uuid4())
    doc = {
        "_id": campaign_id,
        "user_id": str(user["_id"]),
        "name": name,
        "campaign_name": name,
        "target_profile_url": profile_urls[0],
        "target_profile_urls": profile_urls,
        "target_profile_name": "",
        "actor_id": LINKEDIN_APIFY_ACTOR_ID,
        "actor_run_id": "",
        "max_results": ALL_COMMENTS,
        "date_range": "24h",
        "schedule": DAILY,
        "schedule_enabled": True,
        "schedule_hour": LINKEDIN_DAILY_RUN_HOUR,
        "schedule_timezone": tz_name,
        "next_run_at": next_daily_run(now, tz_name),
        "last_run_at": None,
        "last_run_added": 0,
        "enrich_contacts": bool(payload.enrich_contacts),
        "status": "scheduled",
        "total_comments": 0,
        "total_unique_authors": 0,
        "enriched_count": 0,
        "cancel_requested": False,
        "retry_requested": False,
        "created_at": now,
        "updated_at": now,
        "error": "",
    }
    try:
        linkedin_campaigns.insert_one(doc)
    except ServerSelectionTimeoutError as exc:
        raise HTTPException(503, f"MongoDB unavailable: {exc}")
    return {"id": campaign_id, "message": "Daily LinkedIn campaign scheduled"}


@router.get("/campaigns")
def list_campaigns(user=Depends(get_current_user)):
    return [
        serialize(x)
        for x in linkedin_campaigns.find({}).sort("created_at", -1).limit(200)
    ]


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, user=Depends(get_current_user)):
    return serialize(_require_campaign(campaign_id))


@router.post("/campaigns/{campaign_id}/start")
def start_campaign(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    if campaign.get("status") in ("queued", "running", "enriching"):
        raise HTTPException(400, "This LinkedIn campaign is already running.")
    if not (APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID):
        raise HTTPException(400, "Add APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID to backend/.env and restart the backend.")
    if campaign.get("schedule") == DAILY:
        now = datetime.now(timezone.utc)
        fields = fresh_run_fields(now)
        if campaign.get("status") == "failed" and campaign.get("actor_run_id"):
            # Resume the failed run so its results are not paid for twice.
            fields = {"status": "queued", "error": "", "cancel_requested": False, "updated_at": now}
        claimed = linkedin_campaigns.update_one(
            {"_id": campaign["_id"], "status": campaign.get("status")}, {"$set": fields}
        )
        if not claimed.modified_count:
            raise HTTPException(400, "This LinkedIn campaign is already running.")
        _queue_campaign(str(campaign["_id"]))
        return {"id": str(campaign["_id"]), "message": "LinkedIn campaign queued"}
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, {"$set": {
        "status": "queued",
        "error": "",
        "cancel_requested": False,
        "retry_requested": True,
        "updated_at": datetime.now(timezone.utc),
    }})
    _queue_campaign(str(campaign["_id"]))
    return {"id": str(campaign["_id"]), "message": "LinkedIn campaign queued"}


@router.post("/campaigns/{campaign_id}/cancel")
def cancel_campaign(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    if campaign.get("status") in IDLE_STATUSES:
        raise HTTPException(400, "Only pending, queued, running, or enriching campaigns can be cancelled.")
    if campaign.get("actor_run_id"):
        abort_run(campaign["actor_run_id"])
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, {"$set": {
        "status": "cancelled",
        "cancel_requested": True,
        "updated_at": datetime.now(timezone.utc),
    }})
    return {"id": str(campaign["_id"]), "message": "LinkedIn campaign cancelled"}


@router.post("/campaigns/{campaign_id}/schedule")
def update_schedule(campaign_id: str, payload: LinkedInScheduleIn, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    if campaign.get("schedule") != DAILY:
        raise HTTPException(400, "Only daily LinkedIn campaigns have a schedule.")
    now = datetime.now(timezone.utc)
    fields = {"schedule_enabled": payload.enabled, "schedule_hour": LINKEDIN_DAILY_RUN_HOUR, "updated_at": now}
    if payload.enabled:
        fields["next_run_at"] = next_daily_run(now, campaign.get("schedule_timezone") or "")
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, {"$set": fields})
    return {"id": str(campaign["_id"]), "message": "Daily schedule resumed" if payload.enabled else "Daily schedule paused"}


@router.post("/campaigns/{campaign_id}/profiles")
def add_profiles(campaign_id: str, payload: LinkedInProfilesIn, user=Depends(get_current_user)):
    incoming = _parse_profiles(payload.target_profile_urls)
    for _ in range(3):
        campaign = _require_campaign(campaign_id)
        if campaign.get("schedule") != DAILY:
            raise HTTPException(400, "Profiles can only be added to daily LinkedIn campaigns.")
        current = _campaign_profiles(campaign)
        known = {profile_slug(url) for url in current}
        added = [url for slug, url in incoming.items() if slug not in known]
        if not added:
            raise HTTPException(400, "These profiles are already in this campaign.")
        updated = current + added
        if len(updated) > LINKEDIN_MAX_PROFILES:
            remaining = max(0, LINKEDIN_MAX_PROFILES - len(current))
            raise HTTPException(400, f"A campaign can include up to {LINKEDIN_MAX_PROFILES} profiles. You can add {remaining} more.")
        result = linkedin_campaigns.update_one(
            {"_id": campaign["_id"], "target_profile_urls": campaign.get("target_profile_urls")},
            {"$set": {"target_profile_urls": updated, "updated_at": datetime.now(timezone.utc)}},
        )
        if result.modified_count:
            duplicates = len(incoming) - len(added)
            message = f"Added {len(added)} profile{'s' if len(added) != 1 else ''}"
            if duplicates:
                message += f" ({duplicates} already in the campaign)"
            included = "It" if len(added) == 1 else "They"
            return {"id": str(campaign["_id"]), "added": len(added), "message": f"{message}. {included} will be included in the next run."}
    raise HTTPException(409, "This campaign was just updated. Please try again.")


@router.get("/profiles")
def list_profiles(campaign_id: Optional[str] = None, user=Depends(get_current_user)):
    """Profiles that can be used to filter leads, keyed by LinkedIn slug."""
    if campaign_id:
        campaign_docs = [_require_campaign(campaign_id)]
        match = {"campaign_id": {"$in": _id_candidates(campaign_id)}}
    else:
        campaign_docs = list(linkedin_campaigns.find(
            {}, {"target_profile_url": 1, "target_profile_urls": 1, "target_profile_name": 1}
        ))
        match = {}
    profiles: dict = {}
    for campaign in campaign_docs:
        urls = _campaign_profiles(campaign)
        for url in urls:
            slug = profile_slug(url)
            if not slug:
                continue
            entry = profiles.setdefault(slug, {"value": slug, "url": url, "name": "", "leads": 0})
            if url == campaign.get("target_profile_url") and campaign.get("target_profile_name"):
                entry["name"] = entry["name"] or campaign["target_profile_name"]
    grouped = linkedin_leads.aggregate([
        {"$match": match},
        {"$group": {"_id": "$target_profile.url", "name": {"$max": "$target_profile.name"}, "count": {"$sum": 1}}},
    ])
    for row in grouped:
        slug = profile_slug(row.get("_id") or "")
        if not slug:
            continue
        entry = profiles.setdefault(slug, {"value": slug, "url": row["_id"], "name": "", "leads": 0})
        entry["leads"] += row["count"]
        if row.get("name"):
            entry["name"] = row["name"]
    items = [{**p, "label": p["name"] or p["value"]} for p in profiles.values()]
    items.sort(key=lambda p: p["label"].lower())
    return items


@router.get("/campaigns/{campaign_id}/results")
def campaign_results(
    campaign_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    q: Optional[str] = None,
    enrichment_status: Optional[str] = None,
    profiles: Optional[str] = None,
    sort: str = Query(default="created_at"),
    order: str = Query(default="desc"),
    user=Depends(get_current_user),
):
    campaign = _require_campaign(campaign_id)
    query = _lead_query(campaign_id, q, enrichment_status, profiles=profiles)
    total = linkedin_leads.count_documents(query)
    skip = (page - 1) * page_size
    rows = [
        _flatten_lead(x, {str(campaign["_id"]): campaign})
        for x in linkedin_leads.find(query).sort(_sort_spec(sort, order)).skip(skip).limit(page_size)
    ]
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


@router.get("/campaigns/{campaign_id}/export")
@router.get("/campaigns/{campaign_id}/export.xlsx")
def export_campaign(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    query = _lead_query(campaign_id)
    rows = [
        _flatten_lead(x, {str(campaign["_id"]): campaign})
        for x in linkedin_leads.find(query).sort("created_at", -1)
    ]
    safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in campaign.get("name", "linkedin-campaign"))
    return _workbook(rows, f"{safe_name}-linkedin-leads.xlsx")


@router.get("/leads")
def list_leads(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    campaign_id: Optional[str] = None,
    q: Optional[str] = None,
    enrichment_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
    sort: str = Query(default="created_at"),
    order: str = Query(default="desc"),
    user=Depends(get_current_user),
):
    query = _lead_query(campaign_id, q, enrichment_status, from_date, to_date, profiles)
    campaign_docs = list(linkedin_campaigns.find({}, {"name": 1, "schedule": 1}))
    campaign_map = {str(item["_id"]): item for item in campaign_docs}
    total = linkedin_leads.count_documents(query)
    skip = (page - 1) * page_size
    rows = [
        _flatten_lead(x, campaign_map)
        for x in linkedin_leads.find(query).sort(_sort_spec(sort, order)).skip(skip).limit(page_size)
    ]
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


@router.get("/leads/export")
@router.get("/leads/export.xlsx")
def export_leads(
    campaign_id: Optional[str] = None,
    q: Optional[str] = None,
    enrichment_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
    user=Depends(get_current_user),
):
    query = _lead_query(campaign_id, q, enrichment_status, from_date, to_date, profiles)
    campaign_docs = list(linkedin_campaigns.find({}, {"name": 1, "schedule": 1}))
    campaign_map = {str(item["_id"]): item for item in campaign_docs}
    rows = [_flatten_lead(x, campaign_map) for x in linkedin_leads.find(query).sort("created_at", -1)]
    return _workbook(rows, "leadpilot-linkedin-leads.xlsx")


@router.get("/leads/{lead_id}")
def get_lead(lead_id: str, user=Depends(get_current_user)):
    return serialize(_require_lead(lead_id))
