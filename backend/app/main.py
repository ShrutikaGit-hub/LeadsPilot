import re
import uuid
from io import BytesIO
from datetime import datetime, timedelta, timezone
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

from .db import client, campaigns, leads, users, password_resets
from .email_tracking import router as email_tracking_router
from .linkedin.routes import router as linkedin_router
from .linkedin.scheduler import start_scheduler, stop_scheduler
from .config import (
    CORS_ORIGINS,
    MAX_LEADS_PER_CAMPAIGN,
    APIFY_API_TOKEN,
    APIFY_ACTOR_ID,
    LINKEDIN_APIFY_ACTOR_ID,
    REDIS_URL,
    GEMINI_API_KEY,
    LEAD_SUBMIT_TIMEOUT_SECONDS,
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    PASSWORD_RESET_OTP_MINUTES,
    PASSWORD_RESET_MAX_ATTEMPTS,
    PASSWORD_RESET_RESEND_SECONDS,
)
from .mailer import send_password_reset_otp
from .categories import load_category_tree, find_subcategory, default_search_query
from .default_ai_prompt import DEFAULT_AI_PROMPT
from .tasks import run_campaign_task
from .auth import (
    RegisterIn, LoginIn, ForgotPasswordIn, ResetPasswordIn, get_current_user, get_admin_user,
    hash_password, verify_password, create_access_token, serialize_user,
    verify_admin_credentials, admin_configured, admin_user_doc, ADMIN_USER_ID,
    generate_otp, hash_otp, otp_matches,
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
app.include_router(linkedin_router)
app.include_router(email_tracking_router)


@app.middleware("http")
async def strip_leadpilot_prefix(request, call_next):
    # Reverse proxies may forward /leadpilot/api/... unchanged; routes are defined under /api/...
    path = request.scope.get("path", "")
    if path.startswith("/leadpilot/api"):
        request.scope["path"] = path[len("/leadpilot"):]
    return await call_next(request)


class CampaignAuthorizationIn(BaseModel):
    authorized: bool


class CampaignDuplicateIn(BaseModel):
    limit: int = Field(ge=1, le=MAX_LEADS_PER_CAMPAIGN)
    # Optional: leave out to keep the original campaign's location.
    country: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    city: Optional[str] = Field(default=None, max_length=100)


class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=1, max_length=120)
    subcategory: str = Field(min_length=1, max_length=160)
    query: str = Field(min_length=2, max_length=5000)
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
            "linkedin_apify": bool(APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID),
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
    token = create_access_token(user_id, email, role="user")
    return {"token": token, "user": serialize_user(doc)}


@app.post("/api/auth/login")
def login(payload: LoginIn):
    email = payload.email.strip().lower()
    role = (payload.role or "user").lower()

    # Admin login: authenticated ONLY against ADMIN_EMAIL / ADMIN_PASSWORD in .env
    if role == "admin":
        if not (ADMIN_EMAIL and ADMIN_PASSWORD):
            raise HTTPException(
                503,
                "Admin login is not configured. Set ADMIN_EMAIL and ADMIN_PASSWORD in backend/.env and restart the backend.",
            )
        if not verify_admin_credentials(email, payload.password):
            raise HTTPException(401, "Invalid admin email or password.")
        admin = admin_user_doc()
        token = create_access_token(ADMIN_USER_ID, ADMIN_EMAIL, role="admin")
        return {"token": token, "user": serialize_user(admin)}

    # Normal user login using MongoDB
    user = users.find_one({"email": email})
    if not user or not verify_password(payload.password, user.get("password_hash", "")):
        raise HTTPException(401, "Invalid email or password.")
    token = create_access_token(str(user["_id"]), email, role="user")
    return {"token": token, "user": serialize_user(user)}


@app.get("/api/auth/me")
def me(user=Depends(get_current_user)):
    return serialize_user(user)


def _as_utc(value: datetime) -> datetime:
    # PyMongo returns naive datetimes (in UTC) unless the client is tz_aware.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@app.post("/api/auth/forgot-password")
def forgot_password(payload: ForgotPasswordIn):
    email = payload.email.strip().lower()
    generic = {"message": "If an account exists for this email, a 6-digit code has been sent."}
    try:
        user = users.find_one({"email": email})
    except ServerSelectionTimeoutError as exc:
        raise HTTPException(503, f"MongoDB unavailable: {exc}")
    if not user:
        return generic

    now = datetime.now(timezone.utc)
    existing = password_resets.find_one({"_id": email})
    if existing and existing.get("created_at"):
        wait = PASSWORD_RESET_RESEND_SECONDS - (now - _as_utc(existing["created_at"])).total_seconds()
        if wait > 0:
            raise HTTPException(429, f"Please wait {int(wait) + 1} seconds before requesting another code.")

    otp = generate_otp()
    password_resets.replace_one(
        {"_id": email},
        {
            "_id": email,
            "user_id": user["_id"],
            "otp_hash": hash_otp(email, otp),
            "attempts": 0,
            "created_at": now,
            "expires_at": now + timedelta(minutes=PASSWORD_RESET_OTP_MINUTES),
        },
        upsert=True,
    )
    try:
        send_password_reset_otp(email, user.get("name", ""), otp, PASSWORD_RESET_OTP_MINUTES)
    except Exception as exc:
        password_resets.delete_one({"_id": email})
        raise HTTPException(502, f"Could not send the reset email: {str(exc)[:160]}")
    return generic


@app.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordIn):
    email = payload.email.strip().lower()
    invalid = "Invalid or expired code. Please request a new one."
    record = password_resets.find_one({"_id": email})
    if not record or _as_utc(record["expires_at"]) <= datetime.now(timezone.utc):
        raise HTTPException(400, invalid)
    if record.get("attempts", 0) >= PASSWORD_RESET_MAX_ATTEMPTS:
        password_resets.delete_one({"_id": email})
        raise HTTPException(400, "Too many incorrect attempts. Please request a new code.")
    if not otp_matches(email, payload.otp, record.get("otp_hash", "")):
        password_resets.update_one({"_id": email}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Incorrect code. Please check your email and try again.")

    result = users.update_one(
        {"_id": record["user_id"], "email": email},
        {"$set": {
            "password_hash": hash_password(payload.new_password),
            "password_changed_at": datetime.now(timezone.utc),
        }},
    )
    password_resets.delete_one({"_id": email})
    if result.matched_count == 0:
        raise HTTPException(400, invalid)
    return {"message": "Password updated. Please sign in with your new password."}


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
    _insert_and_queue_campaign(doc)
    return {"id": campaign_id, "message": "Campaign queued"}


def _insert_and_queue_campaign(doc):
    try:
        campaigns.insert_one(doc)
    except ServerSelectionTimeoutError as exc:
        raise HTTPException(503, f"MongoDB unavailable: {exc}")

    sender = {
        "name": doc["sender_name"],
        "email": doc["sender_email"],
        "phone": doc["sender_phone"],
        "company": doc["sender_company"],
        "website": doc["sender_website"],
    }

    try:
        run_campaign_task.apply_async(
            args=[
                doc["_id"], doc["query"], doc["city"], doc["provider"], doc["limit"],
                True, sender, doc["message_template"],
                doc["message_subject"], doc["ai_prompt"],
            ],
            queue="discovery",
        )
    except Exception as exc:
        campaigns.update_one({"_id": doc["_id"]}, {"$set": {
            "status": "failed",
            "error": f"Could not enqueue campaign. Check Redis/Celery worker: {str(exc)[:400]}",
        }})
        raise HTTPException(503, "Could not queue campaign. Make sure Redis is running and the Celery worker is started.")


DUPLICATED_CAMPAIGN_FIELDS = (
    "category", "subcategory", "category_id", "subcategory_id", "query",
    "country", "state", "city", "provider", "website_url",
    "sender_name", "sender_email", "sender_phone", "sender_company", "sender_website",
    "message_template", "message_subject",
)


@app.post("/api/campaigns/{campaign_id}/duplicate")
def duplicate_campaign(campaign_id: str, payload: CampaignDuplicateIn, user=Depends(get_current_user)):
    source = _require_user_campaign(campaign_id, str(user["_id"]))
    if not (APIFY_API_TOKEN and APIFY_ACTOR_ID):
        raise HTTPException(400, "Add APIFY_API_TOKEN and APIFY_ACTOR_ID to backend/.env and restart the backend.")

    doc = {field: source.get(field) or "" for field in DUPLICATED_CAMPAIGN_FIELDS}
    doc["provider"] = doc["provider"] or "apify"
    doc["ai_prompt"] = source.get("ai_prompt") or DEFAULT_AI_PROMPT
    for field in ("country", "state", "city"):
        override = (getattr(payload, field) or "").strip()
        if override:
            doc[field] = override
    if not all(doc[f] for f in ("query", "city", "sender_name", "sender_email", "sender_phone",
                                "sender_company", "sender_website", "message_subject")):
        raise HTTPException(400, "This campaign is missing search or sender details and cannot be duplicated.")
    if not GEMINI_API_KEY and not doc["message_template"].strip():
        raise HTTPException(400, "Configure GEMINI_API_KEY or provide a fallback message template.")

    now = datetime.now(timezone.utc)
    new_id = str(uuid.uuid4())
    doc.update({
        "_id": new_id,
        "user_id": str(user["_id"]),
        "name": f"{source.get('name', 'Campaign')} (copy)",
        "limit": payload.limit,
        "auto_submit": True,
        "authorized_outreach": True,
        "authorization_updated_at": now,
        "duplicated_from": str(source["_id"]),
        "status": "queued",
        "processed": 0,
        "found": 0,
        "saved": 0,
        "submission_total": 0,
        "submission_completed": 0,
        "discovery_complete": False,
        "created_at": now,
        "error": "",
    })
    _insert_and_queue_campaign(doc)
    return {"id": new_id, "message": "Campaign duplicated and queued"}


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
            _display_status(lead.get("form_submit_status")) if lead.get("form_submit_status") else "",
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


CAMPAIGN_META_FIELDS = {
    "_id": 1, "name": 1, "category": 1, "subcategory": 1, "branch": 1,
    "city": 1, "state": 1, "country": 1, "created_at": 1, "query": 1,
}

STATUS_LABELS = {
    "confirmed": "Confirmed",
    "attempted": "Attempted",
    "failed": "Failed",
    "skipped": "Skipped",
    "needs_review": "Needs review",
    "no_form": "No form",
    "no_website": "No website",
    "not_requested": "Not requested",
    "dry_run": "Dry run",
    "submitted": "Submitted",
}

# "Timed out" and "Already submitted" are no longer shown as separate statuses. Leads that still
# carry them are treated as Failed / Skipped in filters, reports and exports (stored data is untouched).
STATUS_ALIASES = {"timeout": "failed", "already_submitted": "skipped"}


def _display_status(status) -> str:
    value = status or "not_requested"
    return STATUS_ALIASES.get(value, value)


def _expand_status_filter(statuses):
    """Selecting 'failed' / 'skipped' must also match the legacy statuses folded into them."""
    expanded = set(statuses)
    for legacy, shown in STATUS_ALIASES.items():
        if shown in expanded:
            expanded.add(legacy)
    return list(expanded)


def _parse_day(value: Optional[str], end: bool = False):
    if not value or not str(value).strip():
        return None
    try:
        day = datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(400, "Dates must use YYYY-MM-DD.")
    return day + timedelta(days=1) if end else day


def _campaign_id_candidates(campaign_id: str):
    ids = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        ids.append(ObjectId(campaign_id))
    return ids


def _user_lead_query(
    user_id: str,
    campaign_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    campaign_ids: Optional[str] = None,
    status: Optional[str] = None,
):
    campaign_docs = list(campaigns.find({"user_id": user_id}, CAMPAIGN_META_FIELDS))
    campaign_map = {str(item["_id"]): item for item in campaign_docs}
    ids = [item["_id"] for item in campaign_docs]
    if campaign_id:
        if campaign_id not in campaign_map:
            raise HTTPException(404, "Campaign not found")
        ids = _campaign_id_candidates(campaign_id)
    elif campaign_ids and campaign_ids.strip():
        # Comma-separated list; only campaigns owned by this user are honoured.
        wanted = [x.strip() for x in campaign_ids.split(",") if x.strip()]
        ids = [campaign_map[x]["_id"] for x in wanted if x in campaign_map]
    query: dict = {"campaign_id": {"$in": ids}, **VISIBLE} if ids else {"_id": {"$in": []}}
    if status and status.strip():
        statuses = [x.strip() for x in status.split(",") if x.strip()]
        conditions = [{"form_submit_status": {"$in": _expand_status_filter(statuses)}}]
        if "not_requested" in statuses:
            conditions.append({"form_submit_status": {"$in": [None, ""]}})
            conditions.append({"form_submit_status": {"$exists": False}})
        query["$or"] = conditions
    created = {}
    start = _parse_day(from_date)
    end = _parse_day(to_date, end=True)
    if start:
        created["$gte"] = start
    if end:
        created["$lt"] = end
    if created:
        query["created_at"] = created
    return query, campaign_map


def _enrich_lead(doc, campaign_map):
    row = serialize(doc)
    campaign = campaign_map.get(str(doc.get("campaign_id", "")), {})
    row["campaign_name"] = campaign.get("name", "")
    row["campaign_category"] = campaign.get("category") or campaign.get("branch", "")
    row["campaign_subcategory"] = campaign.get("subcategory", "")
    row["campaign_city"] = campaign.get("city", "")
    row["campaign_state"] = campaign.get("state", "")
    row["campaign_country"] = campaign.get("country", "")
    created = campaign.get("created_at")
    row["campaign_created_at"] = created.isoformat() if hasattr(created, "isoformat") else created
    return row


@app.get("/api/leads")
def all_leads(
    limit: int = Query(default=1000, ge=1, le=10000),
    campaign_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    campaign_ids: Optional[str] = None,
    status: Optional[str] = None,
    user=Depends(get_current_user),
):
    query, campaign_map = _user_lead_query(str(user["_id"]), campaign_id, from_date, to_date, campaign_ids, status)
    return [
        _enrich_lead(x, campaign_map)
        for x in leads.find(query).sort("created_at", -1).limit(limit)
    ]


@app.get("/api/leads/report")
def leads_report(
    campaign_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    campaign_ids: Optional[str] = None,
    user=Depends(get_current_user),
):
    query, _campaign_map = _user_lead_query(str(user["_id"]), campaign_id, from_date, to_date, campaign_ids)
    grouped = list(leads.aggregate([
        {"$match": query},
        {"$group": {"_id": {"$ifNull": ["$form_submit_status", "not_requested"]}, "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]))
    counts: dict = {}
    total = 0
    for row in grouped:
        status = _display_status(str(row.get("_id") or "not_requested"))
        count = int(row.get("count") or 0)
        total += count
        counts[status] = counts.get(status, 0) + count
    statuses = [
        {
            "status": status,
            "label": STATUS_LABELS.get(status, status.replace("_", " ").title()),
            "count": count,
        }
        for status, count in sorted(counts.items(), key=lambda item: -item[1])
    ]
    return {"total": total, "statuses": statuses}


def _apply_campaign_meta(row, campaign):
    row["campaign_name"] = campaign.get("name", "")
    row["maps_category"] = row.get("category", "")
    row["category"] = campaign.get("category") or campaign.get("branch", "")
    row["subcategory"] = campaign.get("subcategory", "")
    row["campaign_city"] = campaign.get("city", "")
    row["campaign_state"] = campaign.get("state", "")
    row["campaign_country"] = campaign.get("country", "")


def _export_single_campaign(campaign_id: str, campaign: dict):
    campaign_ids = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        campaign_ids.append(ObjectId(campaign_id))
    rows = list(leads.find({"campaign_id": {"$in": campaign_ids}, **VISIBLE}).sort("created_at", -1))
    for row in rows:
        _apply_campaign_meta(row, campaign)
    safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in campaign.get("name", "campaign"))
    return _lead_workbook(rows, f"{safe_name}-leads.xlsx")


def _export_campaigns(campaign_filter: dict, filename: str):
    campaign_docs = list(campaigns.find(
        campaign_filter,
        {"_id": 1, "name": 1, "category": 1, "subcategory": 1, "branch": 1, "city": 1, "state": 1, "country": 1},
    ))
    ids = [item["_id"] for item in campaign_docs]
    if not ids:
        return _lead_workbook([], filename)
    meta = {str(item.get("_id")): item for item in campaign_docs}
    rows = list(leads.find({"campaign_id": {"$in": ids}, **VISIBLE}).sort("created_at", -1))
    for row in rows:
        _apply_campaign_meta(row, meta.get(str(row.get("campaign_id", "")), {}))
    return _lead_workbook(rows, filename)


@app.get("/api/campaigns/{campaign_id}/leads/export.xlsx")
def export_campaign_leads(campaign_id: str, user=Depends(get_current_user)):
    campaign = _require_user_campaign(campaign_id, str(user["_id"]))
    return _export_single_campaign(campaign_id, campaign)


@app.get("/api/leads/export.xlsx")
def export_all_leads(
    campaign_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    campaign_ids: Optional[str] = None,
    status: Optional[str] = None,
    user=Depends(get_current_user),
):
    query, campaign_map = _user_lead_query(str(user["_id"]), campaign_id, from_date, to_date, campaign_ids, status)
    rows = list(leads.find(query).sort("created_at", -1))
    for row in rows:
        _apply_campaign_meta(row, campaign_map.get(str(row.get("campaign_id", "")), {}))
    return _lead_workbook(rows, "leadpilot-all-leads.xlsx")


# ---------------------------------------------------------------- Admin
# These endpoints power the Admin dashboard. Without them the UI shows "Not Found".

def _owner_map(user_ids):
    docs = users.find({"_id": {"$in": list(set(user_ids))}}, {"name": 1, "email": 1})
    return {str(d["_id"]): d for d in docs}


def _campaign_with_owner(doc, owners):
    item = serialize(doc)
    owner = owners.get(str(doc.get("user_id", "")), {})
    item["owner_name"] = owner.get("name", "")
    item["owner_email"] = owner.get("email", "")
    return item


def _require_any_campaign(campaign_id: str):
    item = campaigns.find_one(campaign_id_query(campaign_id))
    if not item:
        raise HTTPException(404, "Campaign not found")
    return item


@app.get("/api/admin/stats")
def admin_stats(admin=Depends(get_admin_user)):
    saved = list(campaigns.aggregate([{"$group": {"_id": None, "saved": {"$sum": "$saved"}}}]))
    return {
        "users": users.count_documents({}),
        "campaigns": campaigns.count_documents({}),
        "active_campaigns": campaigns.count_documents(
            {"status": {"$in": ["running", "queued", "processing_submissions"]}}
        ),
        "leads_saved": saved[0]["saved"] if saved else 0,
    }


@app.get("/api/admin/users")
def admin_users(admin=Depends(get_admin_user)):
    per_user = {
        row["_id"]: row
        for row in campaigns.aggregate([
            {"$group": {
                "_id": "$user_id",
                "campaigns": {"$sum": 1},
                "saved": {"$sum": "$saved"},
                "last_campaign_at": {"$max": "$created_at"},
            }},
        ])
    }
    result = []
    for doc in users.find({}, {"password_hash": 0}).sort("created_at", -1):
        item = serialize_user(doc)
        stats = per_user.get(str(doc["_id"]), {})
        item["campaigns"] = stats.get("campaigns", 0)
        item["leads_saved"] = stats.get("saved", 0)
        last = stats.get("last_campaign_at")
        item["last_campaign_at"] = last.isoformat() if hasattr(last, "isoformat") else last
        result.append(item)
    return result


@app.get("/api/admin/campaigns")
def admin_campaigns(
    user_id: Optional[str] = None,
    q: Optional[str] = Query(default=None, max_length=100),
    limit: int = Query(default=500, ge=1, le=2000),
    admin=Depends(get_admin_user),
):
    query: dict = {}
    if user_id:
        query["user_id"] = user_id
    if q and q.strip():
        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [
            {"name": pattern},
            {"category": pattern},
            {"subcategory": pattern},
            {"city": pattern},
        ]
    docs = list(campaigns.find(query).sort("created_at", -1).limit(limit))
    owners = _owner_map([d.get("user_id", "") for d in docs])
    return [_campaign_with_owner(d, owners) for d in docs]


@app.get("/api/admin/campaigns/{campaign_id}")
def admin_campaign(campaign_id: str, admin=Depends(get_admin_user)):
    doc = _require_any_campaign(campaign_id)
    return _campaign_with_owner(doc, _owner_map([doc.get("user_id", "")]))


@app.get("/api/admin/campaigns/{campaign_id}/leads")
def admin_campaign_leads(
    campaign_id: str,
    limit: int = Query(default=1000, ge=1, le=10000),
    admin=Depends(get_admin_user),
):
    _require_any_campaign(campaign_id)
    lead_ids = [campaign_id]
    if ObjectId.is_valid(campaign_id):
        lead_ids.append(ObjectId(campaign_id))
    return [
        serialize(x)
        for x in leads.find({"campaign_id": {"$in": lead_ids}, **VISIBLE}).sort("created_at", -1).limit(limit)
    ]


@app.get("/api/admin/campaigns/{campaign_id}/leads/export.xlsx")
def admin_export_campaign_leads(campaign_id: str, admin=Depends(get_admin_user)):
    return _export_single_campaign(campaign_id, _require_any_campaign(campaign_id))


@app.get("/api/admin/leads/export.xlsx")
def admin_export_all_leads(user_id: Optional[str] = None, admin=Depends(get_admin_user)):
    query = {"user_id": user_id} if user_id else {}
    return _export_campaigns(query, "leadpilot-admin-leads.xlsx")


@app.get("/api/config")
def config():
    return {
        "default_provider": "apify",
        "max_leads": MAX_LEADS_PER_CAMPAIGN,
        "gemini_configured": bool(GEMINI_API_KEY),
        "categories": load_category_tree(),
        "lead_submit_timeout_seconds": LEAD_SUBMIT_TIMEOUT_SECONDS,
        "default_ai_prompt": DEFAULT_AI_PROMPT,
        "admin_login_configured": admin_configured(),
        "providers": {
            "apify": bool(APIFY_API_TOKEN and APIFY_ACTOR_ID),
            "linkedin_apify": bool(APIFY_API_TOKEN and LINKEDIN_APIFY_ACTOR_ID),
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


@app.on_event("startup")
def startup():
    start_scheduler()
    from .linkedin.industry import start_industry_backfill
    start_industry_backfill()


@app.on_event("shutdown")
def shutdown():
    stop_scheduler()
    client.close()
