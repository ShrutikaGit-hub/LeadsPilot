import uuid
from io import BytesIO
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError
from bson import ObjectId
from redis import Redis

from .db import client, campaigns, leads, users
from .config import (
    CORS_ORIGINS,
    MAX_LEADS_PER_CAMPAIGN,
    APIFY_API_TOKEN,
    APIFY_ACTOR_ID,
    REDIS_URL,
    GEMINI_API_KEY,
    LEAD_SUBMIT_TIMEOUT_SECONDS,
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    ADMIN_NAME,
)
from .categories import load_category_tree, find_subcategory, default_search_query
from .default_ai_prompt import DEFAULT_AI_PROMPT
from .tasks import run_campaign_task
from .auth import (
    RegisterIn, LoginIn, get_current_user, hash_password, verify_password,
    create_access_token, serialize_user,
)

# Leads for websites without a contact form are kept for de-duplication but not shown.
VISIBLE = {"hidden": {"$ne": True}}

app = FastAPI(
    title="LeadPilot API",
    version="2.1.0",
    description="Business discovery, AI-assisted website research and controlled contact workflows.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CampaignAuthorizationIn(BaseModel):
    authorized: bool


class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=1, max_length=120)
    subcategory: str = Field(min_length=1, max_length=160)
    query: str = Field(min_length=2, max_length=160)
    country: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    city: str = Field(min_length=2, max_length=100)
    ai_prompt: str = Field(min_length=1, max_length=50000)
    provider: str = Field(default="apify")
    limit: int = Field(default=25, ge=1, le=MAX_LEADS_PER_CAMPAIGN)
    auto_submit: bool = True
    authorized_outreach: bool = False
    sender_name: str = Field(min_length=1, max_length=120)
    sender_email: str = Field(min_length=3, max_length=254)
    sender_phone: str = Field(min_length=1, max_length=40)
    sender_company: str = Field(min_length=1, max_length=120)
    sender_website: str = Field(min_length=1, max_length=240)
    message_template: str = Field(default="", max_length=3000)
    message_subject: str = Field(min_length=1, max_length=160)


@app.get("/api/health")
def health():
    try:
        client.admin.command("ping")
        mongo = "connected"
    except Exception as exc:
        mongo = f"error: {str(exc)[:160]}"

    try:
        Redis.from_url(REDIS_URL, socket_connect_timeout=2).ping()
        redis_status = "connected"
    except Exception as exc:
        redis_status = f"error: {str(exc)[:160]}"

    return {
        "status": "ok" if mongo == "connected" and redis_status == "connected" else "degraded",
        "mongodb": mongo,
        "redis": redis_status,
        "gemini_configured": bool(GEMINI_API_KEY),
        "providers": {
            "apify": bool(APIFY_API_TOKEN and APIFY_ACTOR_ID),
        },
        "queues": {"discovery": "Celery", "browser": "Celery"},
    }


@app.post("/api/auth/register")
def register(payload: RegisterIn):
    email = payload.email.strip().lower()
    user_id = str(uuid.uuid4())
    doc = {
        "_id": user_id,
        "name": payload.name.strip(),
        "email": email,
        "password_hash": hash_password(payload.password),
        "created_at": datetime.now(timezone.utc),
    }
    try:
        users.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(400, "An account with this email already exists.")
    except ServerSelectionTimeoutError as exc:
        raise HTTPException(503, f"MongoDB unavailable: {exc}")
    token = create_access_token(user_id, email)
    return {"token": token, "user": serialize_user(doc)}


@app.post("/api/auth/login")
def login(payload: LoginIn):
    email = payload.email.strip().lower()

    # Admin login using server .env credentials
    if payload.role == "admin":
        import hmac

        if (
            not ADMIN_EMAIL
            or not ADMIN_PASSWORD
            or email != ADMIN_EMAIL
            or not hmac.compare_digest(payload.password, ADMIN_PASSWORD)
        ):
            raise HTTPException(401, "Invalid admin email or password.")

        token = create_access_token("admin", email, role="admin")

        return {
            "token": token,
            "user": {
                "id": "admin",
                "name": ADMIN_NAME,
                "email": ADMIN_EMAIL,
                "role": "admin",
            },
        }

    # Normal user login using MongoDB
    user = users.find_one({"email": email})

    if not user or not verify_password(
        payload.password,
        user.get("password_hash", ""),
    ):
        raise HTTPException(401, "Invalid email or password.")

    token = create_access_token(str(user["_id"]), email, role="user")

    return {
        "token": token,
        "user": {
            **serialize_user(user),
            "role": "user",
        },
    }


@app.get("/api/auth/me")
def me(user=Depends(get_current_user)):
    return serialize_user(user)


@app.post("/api/campaigns")
def create_campaign(payload: CampaignIn, user=Depends(get_current_user)):
    provider = (payload.provider or "apify").lower()
    if provider != "apify":
        raise HTTPException(400, "Provider must be apify")

    category_meta, subcategory_meta = find_subcategory(payload.category, payload.subcategory)
    if not category_meta or not subcategory_meta:
        raise HTTPException(400, "Select a valid Google Business category and subcategory.")

    country = payload.country.strip()
    state = payload.state.strip()
    city = payload.city.strip()
    if not country or not state or not city:
        raise HTTPException(400, "Country, state, and city are required.")
    category = category_meta["label"]
    subcategory = subcategory_meta["label"]
    query = payload.query.strip() or default_search_query(category, subcategory)
    ai_prompt = payload.ai_prompt.strip() or DEFAULT_AI_PROMPT
    if not ai_prompt:
        raise HTTPException(400, "AI prompt is required.")
    if not query:
        raise HTTPException(400, "Search refinement is required.")

    if not (APIFY_API_TOKEN and APIFY_ACTOR_ID):
        raise HTTPException(400, "Add APIFY_API_TOKEN and APIFY_ACTOR_ID to backend/.env and restart the backend.")

    if not payload.auto_submit:
        raise HTTPException(400, "Automatic contact-form submission must be enabled.")
    if not payload.authorized_outreach:
        raise HTTPException(400, "Confirm that you are authorized to contact businesses in this campaign.")
    if not all([
        payload.sender_name.strip(),
        payload.sender_email.strip(),
        payload.sender_phone.strip(),
        payload.sender_company.strip(),
        payload.sender_website.strip(),
        payload.message_subject.strip(),
    ]):
        raise HTTPException(400, "Sender name, email, phone, company, website, and message subject are required.")
    if "@" not in payload.sender_email:
        raise HTTPException(400, "Enter a valid sender email address.")
    if not GEMINI_API_KEY and not payload.message_template.strip():
        raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")

    campaign_id = str(uuid.uuid4())
    user_id = str(user["_id"])
    doc = {
        "_id": campaign_id,
        "user_id": user_id,
        "name": payload.name,
        "category": category,
        "subcategory": subcategory,
        "category_id": category_meta["id"],
        "subcategory_id": subcategory_meta["id"],
        "query": query,
        "country": country,
        "state": state,
        "city": city,
        "ai_prompt": ai_prompt,
        "provider": provider,
        "website_url": "",
        "limit": payload.limit,
        "auto_submit": True,
        "authorized_outreach": True,
        "authorization_updated_at": datetime.now(timezone.utc),
        "sender_name": payload.sender_name.strip(),
        "sender_email": payload.sender_email.strip(),
        "sender_phone": payload.sender_phone.strip(),
        "sender_company": payload.sender_company.strip(),
        "sender_website": payload.sender_website.strip(),
        "message_template": payload.message_template,
        "message_subject": payload.message_subject.strip(),
        "status": "queued",
        "processed": 0,
        "found": 0,
        "saved": 0,
        "submission_total": 0,
        "submission_completed": 0,
        "discovery_complete": False,
        "created_at": datetime.now(timezone.utc),
        "error": "",
    }
    try:
        campaigns.insert_one(doc)
    except ServerSelectionTimeoutError as exc:
        raise HTTPException(503, f"MongoDB unavailable: {exc}")

    sender = {
        "name": payload.sender_name.strip(),
        "email": payload.sender_email.strip(),
        "phone": payload.sender_phone.strip(),
        "company": payload.sender_company.strip(),
        "website": payload.sender_website.strip(),
    }

    try:
        run_campaign_task.apply_async(
            args=[
                campaign_id, query, city, provider, payload.limit,
                True, sender, payload.message_template,
                payload.message_subject.strip(), ai_prompt,
            ],
            queue="discovery",
        )
    except Exception as exc:
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "failed",
            "error": f"Could not enqueue campaign. Check Redis/Celery worker: {str(exc)[:400]}",
        }})
        raise HTTPException(503, "Could not queue campaign. Make sure Redis is running and the Celery worker is started.")

    return {"id": campaign_id, "message": "Campaign queued"}


@app.get("/api/campaigns")
def list_campaigns(user=Depends(get_current_user)):
    user_id = str(user["_id"])
    return [
        serialize(x)
        for x in campaigns.find({"user_id": user_id}).sort("created_at", -1).limit(100)
    ]


def campaign_id_query(campaign_id: str, user_id: Optional[str] = None):
    candidates = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        candidates.append(ObjectId(campaign_id))
    query = {"_id": {"$in": candidates}}
    if user_id is not None:
        query["user_id"] = user_id
    return query


def _require_user_campaign(campaign_id: str, user_id: str):
    item = campaigns.find_one(campaign_id_query(campaign_id, user_id))
    if not item:
        raise HTTPException(404, "Campaign not found")
    return item


@app.get("/api/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, user=Depends(get_current_user)):
    return serialize(_require_user_campaign(campaign_id, str(user["_id"])))


@app.patch("/api/campaigns/{campaign_id}/authorization")
def update_campaign_authorization(
    campaign_id: str,
    payload: CampaignAuthorizationIn,
    user=Depends(get_current_user),
):
    campaign = _require_user_campaign(campaign_id, str(user["_id"]))
    if payload.authorized and not campaign.get("auto_submit"):
        raise HTTPException(
            400,
            "Automatic form submission is disabled for this campaign. Create a campaign with automatic submission enabled first.",
        )
    campaigns.update_one(
        {"_id": campaign["_id"]},
        {"$set": {
            "authorized_outreach": bool(payload.authorized),
            "authorization_updated_at": datetime.now(timezone.utc) if payload.authorized else None,
        }},
    )
    return {
        "id": str(campaign["_id"]),
        "authorized_outreach": bool(payload.authorized),
        "message": "Campaign authorization updated.",
    }


@app.get("/api/campaigns/{campaign_id}/leads")
def campaign_leads(
    campaign_id: str,
    limit: int = Query(default=1000, ge=1, le=10000),
    user=Depends(get_current_user),
):
    item = _require_user_campaign(campaign_id, str(user["_id"]))
    lead_ids = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        lead_ids.append(ObjectId(campaign_id))
    return [
        serialize(x)
        for x in leads.find({"campaign_id": {"$in": lead_ids}, **VISIBLE})
        .sort("created_at", -1).limit(limit)
    ]


def _join_list(value):
    if isinstance(value, list):
        return "; ".join(str(x) for x in value if x)
    return str(value or "")


def _location_label(row):
    parts = [
        row.get("city") or row.get("campaign_city") or "",
        row.get("state") or row.get("campaign_state") or "",
        row.get("country") or row.get("campaign_country") or "",
    ]
    return ", ".join(p for p in parts if p)


def _lead_workbook(rows, filename):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Leads"
    headers = [
        "Campaign", "Category", "Subcategory", "Location", "Business", "Maps Category", "Website", "Contact Page",
        "Emails", "Phones", "Address", "Contact Form Detected",
        "Gemini Message", "AI Message Status", "AI Message Error",
        "Submission Status", "Submission Detail", "Submit Page Message / Error",
        "Form Fields Filled", "Form Fields Missing",
        "Crawl Status", "Created At",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="167D5A")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    for lead in rows:
        sheet.append([
            lead.get("campaign_name", ""),
            lead.get("category", "") or lead.get("branch", ""),
            lead.get("subcategory", ""),
            _location_label(lead),
            lead.get("name", ""),
            lead.get("maps_category") or lead.get("business_category") or "",
            lead.get("website", ""),
            lead.get("contact_page", ""),
            "; ".join(lead.get("emails") or []),
            "; ".join(lead.get("phones") or []),
            lead.get("address", ""),
            "Yes" if lead.get("has_contact_form") else "No",
            lead.get("generated_message", ""),
            lead.get("ai_message_status", ""),
            lead.get("ai_message_error", ""),
            lead.get("form_submit_status", ""),
            lead.get("form_submit_message", ""),
            lead.get("submit_page_message") or lead.get("form_submit_message", ""),
            _join_list(lead.get("form_fields_filled")),
            _join_list(lead.get("form_fields_missing")),
            lead.get("crawl_status", ""),
            str(lead.get("created_at", "")),
        ])
    widths = [24, 18, 22, 28, 30, 24, 38, 38, 32, 24, 38, 18, 75, 22, 45, 20, 55, 55, 45, 40, 18, 24]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _user_campaign_ids(user_id: str):
    return [item["_id"] for item in campaigns.find({"user_id": user_id}, {"_id": 1})]


@app.get("/api/leads")
def all_leads(limit: int = Query(default=1000, ge=1, le=10000), user=Depends(get_current_user)):
    ids = _user_campaign_ids(str(user["_id"]))
    if not ids:
        return []
    return [
        serialize(x)
        for x in leads.find({"campaign_id": {"$in": ids}, **VISIBLE}).sort("created_at", -1).limit(limit)
    ]


@app.get("/api/campaigns/{campaign_id}/leads/export.xlsx")
def export_campaign_leads(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_user_campaign(campaign_id, str(user["_id"]))
    campaign_ids = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        campaign_ids.append(ObjectId(campaign_id))
    rows = list(leads.find({"campaign_id": {"$in": campaign_ids}, **VISIBLE}).sort("created_at", -1))
    for row in rows:
        row["campaign_name"] = campaign.get("name", "")
        row["maps_category"] = row.get("category", "")
        row["category"] = campaign.get("category") or campaign.get("branch", "")
        row["subcategory"] = campaign.get("subcategory", "")
        row["campaign_city"] = campaign.get("city", "")
        row["campaign_state"] = campaign.get("state", "")
        row["campaign_country"] = campaign.get("country", "")
    safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in campaign.get("name", "campaign"))
    return _lead_workbook(rows, f"{safe_name}-leads.xlsx")


@app.get("/api/leads/export.xlsx")
def export_all_leads(user=Depends(get_current_user)):
    user_id = str(user["_id"])
    campaign_docs = list(campaigns.find(
        {"user_id": user_id},
        {"_id": 1, "name": 1, "category": 1, "subcategory": 1, "branch": 1, "city": 1, "state": 1, "country": 1},
    ))
    ids = [item["_id"] for item in campaign_docs]
    if not ids:
        return _lead_workbook([], "leadpilot-all-leads.xlsx")
    meta = {
        str(item.get("_id")): item
        for item in campaign_docs
    }
    rows = list(leads.find({"campaign_id": {"$in": ids}, **VISIBLE}).sort("created_at", -1))
    for row in rows:
        info = meta.get(str(row.get("campaign_id", "")), {})
        row["campaign_name"] = info.get("name", "")
        row["maps_category"] = row.get("category", "")
        row["category"] = info.get("category") or info.get("branch", "")
        row["subcategory"] = info.get("subcategory", "")
        row["campaign_city"] = info.get("city", "")
        row["campaign_state"] = info.get("state", "")
        row["campaign_country"] = info.get("country", "")
    return _lead_workbook(rows, "leadpilot-all-leads.xlsx")


@app.get("/api/config")
def config():
    return {
        "default_provider": "apify",
        "max_leads": MAX_LEADS_PER_CAMPAIGN,
        "gemini_configured": bool(GEMINI_API_KEY),
        "categories": load_category_tree(),
        "lead_submit_timeout_seconds": LEAD_SUBMIT_TIMEOUT_SECONDS,
        "default_ai_prompt": DEFAULT_AI_PROMPT,
        "providers": {
            "apify": bool(APIFY_API_TOKEN and APIFY_ACTOR_ID),
        },
    }


def serialize(doc):
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id", ""))
    for key, value in list(doc.items()):
        if hasattr(value, "isoformat"):
            doc[key] = value.isoformat()
    doc.pop("raw", None)
    doc.pop("password_hash", None)
    return doc


@app.on_event("shutdown")
def shutdown():
    client.close()
