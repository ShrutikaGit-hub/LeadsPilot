import re
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Literal, Optional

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
    GEMINI_API_KEY,
    LINKEDIN_APIFY_ACTOR_ID,
    LINKEDIN_DAILY_RUN_HOUR,
    LINKEDIN_FOLLOW_UP_HOUR,
    LINKEDIN_DEFAULT_MAX_COMMENTS,
    LINKEDIN_MAX_COMMENTS,
    LINKEDIN_MAX_PROFILES,
)
from ..default_linkedin_ai_prompt import (
    DEFAULT_EMAIL_AI_PROMPT,
    DEFAULT_LINKEDIN_AI_PROMPT,
    DEFAULT_SOCIOCREATOR_EMAIL_PROMPT,
    DEFAULT_SOCIOCREATOR_FORM_PROMPT,
    email_prompt,
    form_prompt,
)
from ..db import linkedin_campaigns, linkedin_leads
from ..email_tracking import clean_tracking, is_bounced, tracking_report
from . import form_tracking
from ..mailer import smtp_configured
from ..providers.linkedin_actors import (
    ALL_COMMENTS,
    all_comments_cap,
    date_range_options,
    detect_provider,
    supports_daily_schedule,
    supports_date_range,
)
from ..providers.linkedin_apify import abort_run
from . import noise
from .brands import (
    BRANDS, SOCIALCHAMPS, SOCIOCREATOR, BrandId, add_custom_brand, brand_info, campaign_brand, campaign_filter,
    custom_info, find_custom_brand, is_custom, lead_filter, list_custom_brands,
)
from .dedupe import NOISE_ONLY, refresh_campaign_stats, visible
from .report import build_report
from .normalize import clean_phone
from .email_outreach import FOLLOW_UP_INTERVAL_DAYS, parse_follow_up_days, start_email_outreach, stop_email_sequences
from .industry import category_by_id, category_options
from .outreach import skip_remaining_form_fills, start_form_filling
from .scheduler import (
    DAILY,
    IDLE_STATUSES,
    apply_pending_settings,
    fresh_run_fields,
    keep_started_sequences,
    next_daily_run,
    resolve_timezone,
    with_pending_settings,
)
from .urls import normalize_profile_url, profile_slug

router = APIRouter(prefix="/api/linkedin", tags=["linkedin"])

ACTIVE_STATUSES = ("pending", "queued", "running", "enriching", "processing_submissions")
SORT_FIELDS = {
    "created_at": "created_at",
    "comment_date": "comment.date",
    "name": "lead.name",
    "company": "lead.company",
}
SUCCESS_FORM_STATUSES = ("confirmed", "attempted", "submitted")


def _display_form_status(status) -> str:
    value = status or "not_requested"
    if value in SUCCESS_FORM_STATUSES:
        return "submitted"
    if value == "timeout":
        return "failed"
    if value == "already_submitted":
        return "skipped"
    return value


class LinkedInCampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    brand: BrandId = SOCIALCHAMPS
    target_profile_urls: list[str] = Field(default_factory=list, max_length=1000)
    target_profile_url: Optional[str] = Field(default=None, max_length=400)
    timezone: Optional[str] = Field(default="", max_length=64)
    enrich_contacts: bool = True
    form_fill_enabled: bool = True
    authorized_outreach: bool = False
    email_fallback_enabled: bool = False
    authorized_email_outreach: bool = False
    email_follow_up_days: Optional[list[int] | str] = None
    sender_name: str = Field(default="", max_length=120)
    sender_email: str = Field(default="", max_length=254)
    sender_phone: str = Field(default="", max_length=40)
    sender_company: str = Field(default="", max_length=120)
    sender_website: str = Field(default="", max_length=240)
    message_subject: str = Field(default="Business enquiry", max_length=160)
    message_template: str = Field(default="", max_length=3000)
    ai_prompt: str = Field(default="", max_length=50000)
    email_ai_prompt: str = Field(default="", max_length=50000)


class LinkedInOutreachIn(BaseModel):
    form_fill_enabled: Optional[bool] = None
    authorized_outreach: Optional[bool] = None
    email_fallback_enabled: Optional[bool] = None
    authorized_email_outreach: Optional[bool] = None
    email_follow_up_days: Optional[list[int] | str] = None
    sender_name: Optional[str] = Field(default=None, max_length=120)
    sender_email: Optional[str] = Field(default=None, max_length=254)
    sender_phone: Optional[str] = Field(default=None, max_length=40)
    sender_company: Optional[str] = Field(default=None, max_length=120)
    sender_website: Optional[str] = Field(default=None, max_length=240)
    message_subject: Optional[str] = Field(default=None, max_length=160)
    message_template: Optional[str] = Field(default=None, max_length=3000)
    ai_prompt: Optional[str] = Field(default=None, max_length=50000)
    email_ai_prompt: Optional[str] = Field(default=None, max_length=50000)


class LinkedInScheduleIn(LinkedInOutreachIn):
    enabled: bool


class LinkedInCampaignEditIn(LinkedInOutreachIn):
    name: str = Field(min_length=2, max_length=100)
    target_profile_urls: list[str] = Field(min_length=1, max_length=1000)
    enrich_contacts: Optional[bool] = None


class LinkedInBrandIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    website: str = Field(min_length=4, max_length=240)
    description: str = Field(min_length=10, max_length=5000)


def _brand_view(brand: str, info: dict) -> dict:
    return {"id": brand, "label": info["label"], "website": info["website"],
            "ai_prompt": form_prompt("", brand, info), "email_ai_prompt": email_prompt("", brand, info)}


class LinkedInRelevanceIn(BaseModel):
    relevance: Literal["relevant", "not_relevant", ""]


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


def _utc_iso(value: datetime) -> str:
    # PyMongo returns naive UTC datetimes. Mark them so the browser converts to local time.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def serialize(doc):
    if not doc:
        return doc
    item = dict(doc)
    item["id"] = str(item.pop("_id", ""))
    for key, value in list(item.items()):
        if isinstance(value, datetime):
            item[key] = _utc_iso(value)
        elif isinstance(value, (dict, list)):
            item[key] = serialize_nested(value)
    item.pop("raw", None)
    return item


def serialize_nested(value):
    if isinstance(value, dict):
        return {k: serialize_nested(v) for k, v in value.items() if k != "raw"}
    if isinstance(value, list):
        return [serialize_nested(v) for v in value]
    if isinstance(value, datetime):
        return _utc_iso(value)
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


def _campaign_view(campaign: dict) -> dict:
    """Show saved edits right away, flagged until the next run applies them."""
    view = serialize(with_pending_settings(campaign))
    brand = campaign_brand(campaign)
    return {
        **view,
        "brand": brand,
        "brand_label": brand_info(campaign)["label"],
        "ai_prompt": form_prompt(view.get("ai_prompt"), brand, brand_info(campaign)),
        "email_ai_prompt": email_prompt(view.get("email_ai_prompt"), brand, brand_info(campaign)),
        "pending_changes": bool(campaign.get("pending_settings")),
    }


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


def _scope(query: dict, brand: Optional[str]) -> dict:
    """Limit a lead query to one brand. No brand means every campaign."""
    scope = lead_filter(brand, linkedin_campaigns) if brand else {}
    if scope:
        query["$and"] = list(query.get("$and") or []) + [scope]
    return query


def _lead_query(
    campaign_id: Optional[str] = None,
    q: Optional[str] = None,
    enrichment_status: Optional[str] = None,
    form_submit_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
    relevance: Optional[str] = None,
    industry: Optional[str] = None,
    email_status: Optional[str] = None,
    brand: Optional[str] = None,
):
    query: dict = _scope(visible(), brand)
    if relevance == "unmarked":
        query["relevance"] = {"$in": [None, ""]}
    elif relevance:
        query["relevance"] = relevance
    industry_value = (industry or "").strip()
    if industry_value == "uncategorized":
        query["$and"] = list(query.get("$and") or []) + [{
            "$or": [
                {"industry_category_id": {"$in": [None, "", 0]}},
                {"industry_category_id": {"$exists": False}},
                {"industry_status": {"$in": ["uncategorized", "no_website"]}},
            ]
        }]
    elif industry_value:
        category = category_by_id(industry_value)
        if not category:
            raise HTTPException(400, "Select a valid industry category.")
        query["industry_category_id"] = category["id"]
    slugs = list(dict.fromkeys(s.strip().lower() for s in (profiles or "").split(",") if s.strip()))[:1000]
    if slugs:
        pattern = {"$regex": "^https://www\\.linkedin\\.com/in/(" + "|".join(re.escape(s) for s in slugs) + ")/?$", "$options": "i"}
        query["$and"] = list(query.get("$and") or []) + [{"$or": [{"target_profile.url": pattern}, {"also_commented.url": pattern}]}]
    if campaign_id:
        _require_campaign(campaign_id)
        query["campaign_id"] = {"$in": _id_candidates(campaign_id)}
    if enrichment_status:
        query["enrichment.status"] = enrichment_status
    if form_submit_status:
        if form_submit_status == "not_requested":
            query["$and"] = list(query.get("$and") or []) + [{
                "$or": [
                    {"form_submit_status": {"$in": [None, "", "not_requested"]}},
                    {"form_submit_status": {"$exists": False}},
                ]
            }]
        elif form_submit_status in SUCCESS_FORM_STATUSES:
            query["form_submit_status"] = {"$in": list(SUCCESS_FORM_STATUSES)}
        else:
            query["form_submit_status"] = form_submit_status
    if email_status:
        if email_status == "not_requested":
            query["$and"] = list(query.get("$and") or []) + [{
                "$or": [
                    {"email_status": {"$in": [None, "", "not_requested"]}},
                    {"email_status": {"$exists": False}},
                ]
            }]
        elif email_status == "queued":
            query["email_status"] = {"$in": ["queued", "sending"]}
        elif email_status == "opened":
            query["email_opened_at"] = {"$exists": True, "$nin": [None, ""]}
            query["email_status"] = {"$ne": "bounced"}
        elif email_status == "not_opened":
            query["email_status"] = "sent"
            query["email_track_token"] = {"$exists": True, "$nin": [None, ""]}
            query["$and"] = list(query.get("$and") or []) + [{
                "$or": [
                    {"email_opened_at": {"$in": [None, ""]}},
                    {"email_opened_at": {"$exists": False}},
                ]
            }]
        elif email_status == "profile_clicked":
            query["email_profile_clicked_at"] = {"$exists": True, "$nin": [None, ""]}
            query["email_status"] = {"$ne": "bounced"}
        else:
            query["email_status"] = email_status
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
            {"also_commented.name": pattern},
            {"enrichment.business_email": pattern},
            {"industry_category": pattern},
        ]
    return query


def _sort_spec(sort: str, order: str):
    field = SORT_FIELDS.get(sort or "created_at", "created_at")
    direction = 1 if (order or "desc").lower() == "asc" else -1
    return [(field, direction), ("_id", direction)]


def _flatten_lead(doc, campaign_map=None):
    row = serialize(clean_tracking(doc))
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
    row["crawl_date"] = row.get("crawl_date") or row.get("created_at")
    row["business_email"] = enrichment.get("business_email")
    row["website"] = row.get("outreach_website") or enrichment.get("company_website")
    row["enrichment_status"] = enrichment.get("status")
    row["form_submit_status"] = _display_form_status(row.get("form_submit_status"))
    row["form_submit_message"] = row.get("form_submit_message") or ""
    row["submit_page_message"] = row.get("submit_page_message") or ""
    row["generated_message"] = row.get("generated_message") or ""
    row["ai_message_error"] = row.get("ai_message_error") or ""
    row["outreach_company"] = row.get("outreach_company") or row.get("company")
    row["industry_category_id"] = row.get("industry_category_id") or None
    row["industry_category"] = row.get("industry_category") or ""
    row["industry_status"] = row.get("industry_status") or ""
    row["email_status"] = row.get("email_status") or "not_requested"
    row["email_to"] = row.get("email_to") or ""
    row["email_step"] = int(row.get("email_step") or 0)
    row["email_error"] = row.get("email_error") or ""
    row["email_subject"] = row.get("email_subject") or ""
    row["email_message"] = row.get("email_message") or ""
    history = []
    tracked = bool(row.get("email_track_token"))
    for item in row.get("email_history") or []:
        if item.get("track_token"):
            tracked = True
        history.append({k: v for k, v in item.items() if k != "track_token"})
    row["email_history"] = history
    row["email_tracking"] = tracked and not is_bounced(doc)
    row["email_opened_at"] = row.get("email_opened_at") or None
    row["email_open_count"] = int(row.get("email_open_count") or 0)
    row["email_last_opened_at"] = row.get("email_last_opened_at") or None
    row["email_profile_clicked_at"] = row.get("email_profile_clicked_at") or None
    row["email_profile_click_count"] = int(row.get("email_profile_click_count") or 0)
    row["email_last_profile_clicked_at"] = row.get("email_last_profile_clicked_at") or None
    row.pop("email_track_token", None)
    row["form_tracking"] = form_tracking.is_tracked(doc)
    row["form_clicked_at"] = row.get("form_clicked_at") or None
    row["form_last_clicked_at"] = row.get("form_last_clicked_at") or None
    row["form_click_count"] = int(row.get("form_click_count") or 0)
    row.pop("form_track_token", None)
    row["relevance"] = row.get("relevance") or ""
    return row


def _workbook(rows, filename):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "LinkedIn Leads"
    headers = [
        "Campaign", "Commented By", "Commented By Profile", "Crawl Date", "Comment Date",
        "Name", "LinkedIn Profile", "Job Title", "Company", "Category", "Post Content",
        "Original Post URL", "Business Email", "Website",
        "Business Phone", "Company LinkedIn", "Enrichment Status",
        "Outreach Company", "Form Fill Status", "Page Message", "Form Fill Detail", "AI Message",
        "Email To", "Email Status", "Email Step", "Next Email", "Email Error", "Email Subject", "Email Message",
        "Email Opened", "Opened At", "Open Count", "Profile Link Clicked", "Profile Link Clicked At",
        "Relevance", "Form Link Clicks", "Form Link Clicked At",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="167D5A")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    for lead in rows:
        commenters = [lead.get("target_profile") or {}] + list(lead.get("also_commented") or [])
        sheet.append([
            lead.get("campaign_name", ""),
            ", ".join(c.get("name") or profile_slug(c.get("url") or "") for c in commenters if c.get("name") or c.get("url")),
            "\n".join(c["url"] for c in commenters if c.get("url")),
            str(lead.get("crawl_date") or lead.get("created_at") or "")[:10],
            str(lead.get("comment_date") or "")[:10],
            lead.get("name") or "",
            lead.get("linkedin_profile") or "",
            lead.get("job_title") or "",
            lead.get("company") or "",
            lead.get("industry_category") or "",
            lead.get("post_content") or "",
            lead.get("original_post_url") or "",
            lead.get("business_email") or "",
            lead.get("website") or "",
            (lead.get("enrichment") or {}).get("business_phone") or "",
            (lead.get("enrichment") or {}).get("company_linkedin_url") or "",
            lead.get("enrichment_status") or "",
            lead.get("outreach_company") or "",
            _display_form_status(lead.get("form_submit_status")),
            lead.get("submit_page_message") or "",
            lead.get("form_submit_message") or "",
            lead.get("generated_message") or "",
            lead.get("email_to") or "",
            lead.get("email_status") or "",
            lead.get("email_step") or "",
            str(lead.get("next_email_at") or "")[:19],
            lead.get("email_error") or "",
            lead.get("email_subject") or "",
            lead.get("email_message") or "",
            "Yes" if lead.get("email_opened_at") else ("No" if lead.get("email_tracking") else ""),
            str(lead.get("email_opened_at") or "")[:19],
            lead.get("email_open_count") or "",
            "Yes" if lead.get("email_profile_clicked_at") else ("No" if lead.get("email_tracking") else ""),
            str(lead.get("email_profile_clicked_at") or "")[:19],
            {"relevant": "Relevant", "not_relevant": "Not relevant"}.get(lead.get("relevance"), ""),
            lead.get("form_click_count") or 0 if lead.get("form_tracking") else "",
            str(lead.get("form_clicked_at") or "")[:19],
        ])
    widths = [24, 24, 38, 14, 24, 38, 28, 24, 32, 55, 42, 28, 32, 20, 36, 18, 24, 18, 40, 40, 55, 28, 16, 12, 22, 40, 40, 55, 14, 22, 12, 18, 22, 16, 18, 22]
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
        "follow_up_hour": LINKEDIN_FOLLOW_UP_HOUR,
        "gemini_configured": bool(GEMINI_API_KEY),
        "smtp_configured": smtp_configured(),
        "email_follow_up_days": list(FOLLOW_UP_INTERVAL_DAYS),
        "email_max_sends": len(FOLLOW_UP_INTERVAL_DAYS) + 1,
        "default_ai_prompt": DEFAULT_LINKEDIN_AI_PROMPT,
        "default_email_ai_prompt": DEFAULT_EMAIL_AI_PROMPT,
        "brand_prompts": {
            SOCIALCHAMPS: {"ai_prompt": DEFAULT_LINKEDIN_AI_PROMPT, "email_ai_prompt": DEFAULT_EMAIL_AI_PROMPT},
            SOCIOCREATOR: {"ai_prompt": DEFAULT_SOCIOCREATOR_FORM_PROMPT, "email_ai_prompt": DEFAULT_SOCIOCREATOR_EMAIL_PROMPT},
        },
        "industry_categories": category_options(),
    }


@router.get("/brands")
def list_brands(user=Depends(get_current_user)):
    return [_brand_view(key, info) for key, info in BRANDS.items()] + [
        _brand_view(doc["_id"], custom_info(doc)) for doc in list_custom_brands()
    ]


@router.post("/brands")
def create_brand(payload: LinkedInBrandIn, user=Depends(get_current_user)):
    try:
        doc = add_custom_brand(payload.name, payload.website, payload.description, str(user["_id"]))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _brand_view(doc["_id"], custom_info(doc))


@router.get("/stats")
def linkedin_stats(user=Depends(get_current_user)):
    campaigns = list(linkedin_campaigns.find({}))
    return {
        "total_campaigns": len(campaigns),
        "total_comments": linkedin_leads.count_documents(visible()),
        "total_unique_authors": len([
            value for value in linkedin_leads.distinct("lead.linkedin_url", visible()) if value
        ]),
        "enriched_leads": linkedin_leads.count_documents(visible({"enrichment.status": "enriched"})),
        "forms_filled": linkedin_leads.count_documents(visible({
            "form_submit_status": {"$in": ["confirmed", "attempted", "submitted"]},
        })),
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
    form_fill_enabled = bool(payload.form_fill_enabled)
    custom = {}
    if is_custom(payload.brand):
        saved_brand = find_custom_brand(payload.brand)
        if not saved_brand:
            raise HTTPException(400, "Choose a valid brand for this campaign.")
        custom = {"brand_info": custom_info(saved_brand)}
    ai_prompt = form_prompt(payload.ai_prompt, payload.brand, custom.get("brand_info"))
    email_fallback_enabled = bool(payload.email_fallback_enabled)
    if form_fill_enabled:
        if not payload.authorized_outreach:
            raise HTTPException(400, "Confirm that you are authorized to contact these companies through their websites.")
        if not all([
            payload.sender_name.strip(),
            payload.sender_email.strip(),
            payload.sender_phone.strip(),
            payload.sender_company.strip(),
            payload.sender_website.strip(),
            payload.message_subject.strip(),
        ]):
            raise HTTPException(400, "Sender name, email, phone, company, website, and message subject are required for form filling.")
        if "@" not in payload.sender_email:
            raise HTTPException(400, "Enter a valid sender email address.")
        if not GEMINI_API_KEY and not payload.message_template.strip():
            raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")
    if email_fallback_enabled:
        if not payload.authorized_email_outreach:
            raise HTTPException(400, "Confirm that you are authorized to email these companies.")
        if not smtp_configured():
            raise HTTPException(400, "Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.")
        if not all([
            payload.sender_name.strip(),
            payload.sender_email.strip(),
            payload.sender_company.strip(),
            payload.message_subject.strip(),
        ]):
            raise HTTPException(400, "Sender name, email, company, and message subject are required to email leads.")
        if "@" not in payload.sender_email:
            raise HTTPException(400, "Enter a valid sender email address.")
        if not GEMINI_API_KEY and not payload.message_template.strip():
            raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")
        try:
            email_follow_up_days = parse_follow_up_days(
                payload.email_follow_up_days if payload.email_follow_up_days is not None else list(FOLLOW_UP_INTERVAL_DAYS)
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc))
    else:
        email_follow_up_days = []
    tz_name = resolve_timezone((payload.timezone or "").strip())
    now = datetime.now(timezone.utc)
    campaign_id = str(uuid.uuid4())
    doc = {
        "_id": campaign_id,
        "user_id": str(user["_id"]),
        "name": name,
        "campaign_name": name,
        "brand": payload.brand,
        **custom,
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
        "form_fill_enabled": form_fill_enabled,
        "authorized_outreach": bool(form_fill_enabled and payload.authorized_outreach),
        "email_fallback_enabled": email_fallback_enabled,
        "authorized_email_outreach": bool(email_fallback_enabled and payload.authorized_email_outreach),
        "email_follow_up_days": email_follow_up_days,
        "sender_name": payload.sender_name.strip(),
        "sender_email": payload.sender_email.strip(),
        "sender_phone": payload.sender_phone.strip(),
        "sender_company": payload.sender_company.strip(),
        "sender_website": payload.sender_website.strip(),
        "message_subject": (payload.message_subject or "Business enquiry").strip(),
        "message_template": payload.message_template,
        "ai_prompt": ai_prompt if form_fill_enabled else "",
        "email_ai_prompt": email_prompt(payload.email_ai_prompt, payload.brand, custom.get("brand_info")) if email_fallback_enabled else "",
        "submission_total": 0,
        "submission_completed": 0,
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
        _campaign_view(x)
        for x in linkedin_campaigns.find({}).sort("created_at", -1).limit(200)
    ]


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, user=Depends(get_current_user)):
    return _campaign_view(_require_campaign(campaign_id))


@router.post("/campaigns/{campaign_id}/start")
def start_campaign(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    if campaign.get("status") in ("queued", "running", "enriching", "processing_submissions"):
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
        if fields.get("actor_run_id") == "":
            # A resumed failed run keeps the settings it started with.
            apply_pending_settings(campaign["_id"])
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
        raise HTTPException(400, "Only pending, queued, running, enriching, or form-filling campaigns can be cancelled.")
    if campaign.get("actor_run_id") and campaign.get("status") in ("queued", "running", "enriching"):
        abort_run(campaign["actor_run_id"])
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, {"$set": {
        "status": "cancelled",
        "cancel_requested": True,
        "updated_at": datetime.now(timezone.utc),
    }})
    skip_remaining_form_fills(str(campaign["_id"]), "Campaign was cancelled before this form was filled.")
    return {"id": str(campaign["_id"]), "message": "LinkedIn campaign cancelled"}


def _resume_text(payload_value, campaign_value, fallback="") -> str:
    if payload_value is not None:
        return str(payload_value).strip()
    return str(campaign_value or fallback).strip()


def _outreach_settings(campaign: dict, payload: LinkedInOutreachIn) -> dict:
    form_fill_enabled = campaign.get("form_fill_enabled") if payload.form_fill_enabled is None else bool(payload.form_fill_enabled)
    email_fallback_enabled = (
        campaign.get("email_fallback_enabled") if payload.email_fallback_enabled is None else bool(payload.email_fallback_enabled)
    )
    authorized_outreach = bool(payload.authorized_outreach) if payload.authorized_outreach is not None else bool(campaign.get("authorized_outreach"))
    authorized_email = (
        bool(payload.authorized_email_outreach)
        if payload.authorized_email_outreach is not None
        else bool(campaign.get("authorized_email_outreach"))
    )
    sender_name = _resume_text(payload.sender_name, campaign.get("sender_name"))
    sender_email = _resume_text(payload.sender_email, campaign.get("sender_email"))
    sender_phone = _resume_text(payload.sender_phone, campaign.get("sender_phone"))
    sender_company = _resume_text(payload.sender_company, campaign.get("sender_company"))
    sender_website = _resume_text(payload.sender_website, campaign.get("sender_website"))
    message_subject = _resume_text(payload.message_subject, campaign.get("message_subject"), "Business enquiry")
    message_template = payload.message_template if payload.message_template is not None else (campaign.get("message_template") or "")
    ai_prompt = form_prompt(_resume_text(payload.ai_prompt, campaign.get("ai_prompt")), campaign_brand(campaign), brand_info(campaign))
    email_ai_prompt = email_prompt(_resume_text(payload.email_ai_prompt, campaign.get("email_ai_prompt")), campaign_brand(campaign), brand_info(campaign))
    if form_fill_enabled:
        if not authorized_outreach:
            raise HTTPException(400, "Confirm that you are authorized to contact these companies through their websites.")
        if not all([sender_name, sender_email, sender_phone, sender_company, sender_website, message_subject]):
            raise HTTPException(400, "Sender name, email, phone, company, website, and message subject are required for form filling.")
        if "@" not in sender_email:
            raise HTTPException(400, "Enter a valid sender email address.")
        if not GEMINI_API_KEY and not str(message_template or "").strip():
            raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")
    if email_fallback_enabled:
        if not authorized_email:
            raise HTTPException(400, "Confirm that you are authorized to email these companies.")
        if not smtp_configured():
            raise HTTPException(400, "Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.")
        if not all([sender_name, sender_email, sender_company, message_subject]):
            raise HTTPException(400, "Sender name, email, company, and message subject are required to email leads.")
        if "@" not in sender_email:
            raise HTTPException(400, "Enter a valid sender email address.")
        if not GEMINI_API_KEY and not str(message_template or "").strip():
            raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")
    fields = {
        "form_fill_enabled": bool(form_fill_enabled),
        "authorized_outreach": bool(form_fill_enabled and authorized_outreach),
        "email_fallback_enabled": bool(email_fallback_enabled),
        "authorized_email_outreach": bool(email_fallback_enabled and authorized_email),
        "sender_name": sender_name,
        "sender_email": sender_email,
        "sender_phone": sender_phone,
        "sender_company": sender_company,
        "sender_website": sender_website,
        "message_subject": message_subject,
        "message_template": message_template,
        "ai_prompt": ai_prompt if form_fill_enabled else (campaign.get("ai_prompt") or ""),
        "email_ai_prompt": email_ai_prompt if email_fallback_enabled else (campaign.get("email_ai_prompt") or ""),
    }
    if email_fallback_enabled:
        try:
            fields["email_follow_up_days"] = parse_follow_up_days(
                payload.email_follow_up_days
                if payload.email_follow_up_days is not None
                else (campaign.get("email_follow_up_days") or list(FOLLOW_UP_INTERVAL_DAYS))
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc))
    return fields


def _start_resumed_outreach(campaign_id: str):
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if campaign.get("status") not in IDLE_STATUSES:
        return
    if start_form_filling(campaign_id):
        return
    start_email_outreach(campaign_id)


@router.post("/campaigns/{campaign_id}/schedule")
def update_schedule(campaign_id: str, payload: LinkedInScheduleIn, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    if campaign.get("schedule") != DAILY:
        raise HTTPException(400, "Only daily LinkedIn campaigns have a schedule.")
    now = datetime.now(timezone.utc)
    fields = {"schedule_enabled": payload.enabled, "schedule_hour": LINKEDIN_DAILY_RUN_HOUR, "updated_at": now}
    update = {"$set": fields}
    if payload.enabled:
        fields["next_run_at"] = next_daily_run(now, campaign.get("schedule_timezone") or "")
        fields["cancel_requested"] = False
        # Resuming also applies edits saved while the campaign was paused.
        fields.update(campaign.get("pending_settings") or {})
        fields.update(_outreach_settings(with_pending_settings(campaign), payload))
        update["$unset"] = {"pending_settings": ""}
        keep_started_sequences(campaign, fields.get("email_follow_up_days"))
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, update)
    if payload.enabled:
        _start_resumed_outreach(str(campaign["_id"]))
        return {"id": str(campaign["_id"]), "message": "Campaign resumed"}
    return {"id": str(campaign["_id"]), "message": "Daily schedule paused"}


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_campaign(campaign_id)
    campaign_key = str(campaign["_id"])
    if campaign.get("actor_run_id") and campaign.get("status") in ("queued", "running", "enriching"):
        abort_run(campaign["actor_run_id"])
    stop_email_sequences(campaign_key, "Campaign was deleted.")
    skip_remaining_form_fills(campaign_key, "Campaign was deleted before this form was filled.")
    linkedin_leads.delete_many({"campaign_id": {"$in": _id_candidates(campaign_key)}})
    linkedin_campaigns.delete_one({"_id": campaign["_id"]})
    return {"id": campaign_key, "message": "LinkedIn campaign deleted"}


@router.put("/campaigns/{campaign_id}")
def edit_campaign(campaign_id: str, payload: LinkedInCampaignEditIn, user=Depends(get_current_user)):
    """Save edits without touching the current run. They are applied when the next run starts."""
    campaign = _require_campaign(campaign_id)
    if campaign.get("schedule") != DAILY:
        raise HTTPException(400, "Only daily LinkedIn campaigns can be edited.")
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(400, "Campaign name is required.")
    profile_urls = list(_parse_profiles(payload.target_profile_urls).values())
    if len(profile_urls) > LINKEDIN_MAX_PROFILES:
        raise HTTPException(400, f"A campaign can include up to {LINKEDIN_MAX_PROFILES} LinkedIn profiles.")
    latest = with_pending_settings(campaign)
    pending = {
        **(campaign.get("pending_settings") or {}),
        **_outreach_settings(latest, payload),
        "target_profile_urls": profile_urls,
        "target_profile_url": profile_urls[0],
    }
    if profile_slug(profile_urls[0]) != profile_slug(campaign.get("target_profile_url") or ""):
        pending["target_profile_name"] = ""
    if payload.enrich_contacts is not None:
        pending["enrich_contacts"] = payload.enrich_contacts
    linkedin_campaigns.update_one({"_id": campaign["_id"]}, {"$set": {
        "name": name,
        "campaign_name": name,
        "pending_settings": pending,
        "updated_at": datetime.now(timezone.utc),
    }})
    return {"id": str(campaign["_id"]), "message": "Campaign saved. Changes apply from the next run."}

@router.get("/profiles")
def list_profiles(campaign_id: Optional[str] = None, brand: Optional[BrandId] = None, user=Depends(get_current_user)):
    """Profiles that can be used to filter leads, keyed by LinkedIn slug."""
    if campaign_id:
        campaign_docs = [_require_campaign(campaign_id)]
        match = {"campaign_id": {"$in": _id_candidates(campaign_id)}}
    else:
        campaign_docs = list(linkedin_campaigns.find(
            campaign_filter(brand) if brand else {}, {"target_profile_url": 1, "target_profile_urls": 1, "target_profile_name": 1}
        ))
        match = _scope({}, brand)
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
        {"$match": visible(match)},
        {"$project": {"commenters": {"$concatArrays": [["$target_profile"], {"$ifNull": ["$also_commented", []]}]}}},
        {"$unwind": "$commenters"},
        {"$group": {"_id": "$commenters.url", "name": {"$max": "$commenters.name"}, "count": {"$sum": 1}}},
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
    form_submit_status: Optional[str] = None,
    profiles: Optional[str] = None,
    relevance: Optional[str] = None,
    industry: Optional[str] = None,
    email_status: Optional[str] = None,
    sort: str = Query(default="created_at"),
    order: str = Query(default="desc"),
    user=Depends(get_current_user),
):
    campaign = _require_campaign(campaign_id)
    query = _lead_query(
        campaign_id, q, enrichment_status, form_submit_status,
        profiles=profiles, relevance=relevance, industry=industry, email_status=email_status,
    )
    total = linkedin_leads.count_documents(query)
    skip = (page - 1) * page_size
    rows = [
        _flatten_lead(x, {str(campaign["_id"]): campaign})
        for x in linkedin_leads.find(query).sort(_sort_spec(sort, order)).skip(skip).limit(page_size)
    ]
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


TRACKING_PROJECTION = {field: 1 for field in (
    "lead.name", "lead.company", "post.author_name", "outreach_company", "email_to", "email_subject",
    "email_sent_at", "email_history", "email_track_token", "email_opened_at", "email_last_opened_at",
    "email_open_count", "email_profile_clicked_at", "email_last_profile_clicked_at", "email_profile_click_count",
    "email_status", "email_bounce_reason", "campaign_id",
)}


def _with_campaign_names(report: dict) -> dict:
    campaigns = {str(item["_id"]): item.get("name") or "" for item in linkedin_campaigns.find({}, {"name": 1})}
    for item in report.get("items") or []:
        item["campaign_name"] = campaigns.get(str(item.get("campaign_id") or ""), "")
    return report


def _combined_tracking(query: dict, with_names: bool) -> dict:
    named = _with_campaign_names if with_names else (lambda report: report)
    report = named(tracking_report(linkedin_leads.find({**query, "email_step": {"$gte": 1}}, TRACKING_PROJECTION)))
    forms = linkedin_leads.find({**query, "form_track_token": {"$exists": True}}, form_tracking.REPORT_PROJECTION)
    report["forms"] = named(form_tracking.form_tracking_report(forms))
    return serialize_nested(report)


@router.get("/tracking")
def linkedin_tracking(campaign_id: Optional[str] = None, brand: Optional[BrandId] = None, user=Depends(get_current_user)):
    query = _lead_query(campaign_id, brand=brand)
    return _combined_tracking(query, True)


REPORT_PROJECTION = {**TRACKING_PROJECTION, **{field: 1 for field in (
    "form_submit_status", "relevance", "industry_category", "target_profile", "created_at",
    "email_step", "email_source", "email_sequence_active",
    "form_track_token", "form_link_tracked", "form_clicked_at",
)}}


@router.get("/report")
def linkedin_report(
    campaign_ids: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    brand: Optional[BrandId] = None,
    user=Depends(get_current_user),
):
    query = _lead_query(from_date=from_date, to_date=to_date, brand=brand)
    wanted = [x.strip() for x in (campaign_ids or "").split(",") if x.strip()]
    if wanted:
        query["campaign_id"] = {"$in": [c for x in wanted for c in _id_candidates(x)]}
    names = {str(item["_id"]): item.get("name") or "" for item in linkedin_campaigns.find({}, {"name": 1})}
    return serialize_nested(build_report(linkedin_leads.find(query, REPORT_PROJECTION), names))


@router.get("/campaigns/{campaign_id}/tracking")
def campaign_tracking(campaign_id: str, user=Depends(get_current_user)):
    return _combined_tracking(_lead_query(campaign_id), False)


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
    form_submit_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
    relevance: Optional[str] = None,
    industry: Optional[str] = None,
    email_status: Optional[str] = None,
    brand: Optional[BrandId] = None,
    sort: str = Query(default="created_at"),
    order: str = Query(default="desc"),
    user=Depends(get_current_user),
):
    query = _lead_query(
        campaign_id, q, enrichment_status, form_submit_status, from_date, to_date,
        profiles, relevance, industry, email_status, brand,
    )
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
    form_submit_status: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    profiles: Optional[str] = None,
    relevance: Optional[str] = None,
    industry: Optional[str] = None,
    email_status: Optional[str] = None,
    brand: Optional[BrandId] = None,
    user=Depends(get_current_user),
):
    query = _lead_query(
        campaign_id, q, enrichment_status, form_submit_status, from_date, to_date,
        profiles, relevance, industry, email_status, brand,
    )
    campaign_docs = list(linkedin_campaigns.find({}, {"name": 1, "schedule": 1}))
    campaign_map = {str(item["_id"]): item for item in campaign_docs}
    rows = [_flatten_lead(x, campaign_map) for x in linkedin_leads.find(query).sort("created_at", -1)]
    return _workbook(rows, "leadpilot-linkedin-leads.xlsx")


@router.get("/noise")
def list_noise(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    campaign_id: Optional[str] = None,
    q: Optional[str] = None,
    brand: Optional[BrandId] = None,
    user=Depends(get_current_user),
):
    query = {**_lead_query(campaign_id, q, brand=brand), **NOISE_ONLY}
    campaign_map = {str(c["_id"]): c for c in linkedin_campaigns.find({}, {
        "name": 1, "schedule": 1, "schedule_enabled": 1, "status": 1, "cancel_requested": 1,
        "form_fill_enabled": 1, "authorized_outreach": 1,
        "email_fallback_enabled": 1, "authorized_email_outreach": 1,
    })}
    rows = []
    for doc in linkedin_leads.find(query).sort(_sort_spec("created_at", "desc")).skip((page - 1) * page_size).limit(page_size):
        row = _flatten_lead(doc, campaign_map)
        row["release_outreach"] = _release_outreach(campaign_map.get(str(doc.get("campaign_id")), {}))
        rows.append(row)
    return {"items": rows, "total": linkedin_leads.count_documents(query), "page": page, "page_size": page_size}


def _release_outreach(campaign: dict) -> str:
    """Describe the outreach that follows when a noise lead is released."""
    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        return ""
    if campaign.get("schedule") == DAILY and not campaign.get("schedule_enabled"):
        return ""
    steps = []
    if campaign.get("form_fill_enabled") and campaign.get("authorized_outreach"):
        steps.append("fill its contact form")
    if campaign.get("email_fallback_enabled") and campaign.get("authorized_email_outreach"):
        steps.append("send outreach emails")
    return " and ".join(steps)


@router.post("/leads/{lead_id}/release")
def release_noise_lead(lead_id: str, user=Depends(get_current_user)):
    from ..tasks import process_released_lead_task

    lead = _require_lead(lead_id)
    if not noise.release_lead(lead["_id"]):
        raise HTTPException(409, "This lead is no longer in noise.")
    try:
        process_released_lead_task.apply_async(args=[str(lead["_id"])], queue="discovery")
    except Exception:
        noise.restore_lead(lead["_id"])
        raise HTTPException(503, "Could not queue this lead. Make sure Redis is running and the Celery worker is started.")
    refresh_campaign_stats(lead.get("campaign_id"))
    return {"id": str(lead["_id"]), "message": "Lead marked relevant and queued for processing."}


@router.get("/leads/{lead_id}")
def get_lead(lead_id: str, user=Depends(get_current_user)):
    return serialize(_require_lead(lead_id))

@router.patch("/leads/{lead_id}/relevance")
def set_lead_relevance(lead_id: str, payload: LinkedInRelevanceIn, user=Depends(get_current_user)):
    lead = _require_lead(lead_id)
    linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {
        "relevance": payload.relevance,
        "updated_at": datetime.now(timezone.utc),
    }})
    return {"id": str(lead["_id"]), "relevance": payload.relevance}
