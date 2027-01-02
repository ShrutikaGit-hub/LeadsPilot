"""Open and click tracking for LinkedIn outreach emails.

Each send gets a unique token. The HTML body includes a 1x1 pixel that records
an open, and the company profile URL is rewritten to a tracked redirect that
records a click before sending the recipient to the original Drive link.
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timezone
from html import escape as html_escape
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from . import config
from .db import linkedin_leads

logger = logging.getLogger("leadpilot.email_tracking")

router = APIRouter(prefix="/api/track", tags=["email-tracking"])

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
PIXEL_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00"
    b"!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01"
    b"\x00\x00\x02\x02D\x01\x00;"
)
PIXEL_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


def _now():
    return datetime.now(timezone.utc)


def public_base_url() -> str:
    return str(config.PUBLIC_BASE_URL or "").strip().rstrip("/")


def tracking_enabled() -> bool:
    return bool(public_base_url())


def new_track_token() -> str:
    return secrets.token_urlsafe(24)


def clean_token(value: str) -> str:
    token = str(value or "").strip()
    return token if TOKEN_RE.fullmatch(token) else ""


def open_tracking_url(token: str) -> str:
    base = public_base_url()
    token = clean_token(token)
    if not base or not token:
        return ""
    return f"{base}/api/track/open/{token}"


def click_tracking_url(token: str) -> str:
    base = public_base_url()
    token = clean_token(token)
    if not base or not token:
        return ""
    return f"{base}/api/track/click/{token}"


def tracking_pixel_html(token: str) -> str:
    url = open_tracking_url(token)
    if not url:
        return ""
    return (
        f'<img src="{html_escape(url, quote=True)}" width="1" height="1" alt="" '
        'style="display:none;border:0;outline:none;width:1px;height:1px" />'
    )


def is_http_url(value: str) -> bool:
    parsed = urlparse(str(value or "").strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def rewrite_profile_link_text(text: str, token: str, profile_url: str) -> str:
    """Point the plain-text company profile URL at the tracked redirect."""
    click_url = click_tracking_url(token)
    original = str(profile_url or "").strip()
    body = text or ""
    if not click_url or not original or original not in body:
        return body
    return body.replace(original, click_url)


def rewrite_profile_link_html(html: str, token: str, profile_url: str) -> str:
    """Keep the original profile URL visible, but send clicks through LeadPilot."""
    click_url = click_tracking_url(token)
    original = str(profile_url or "").strip()
    markup = html or ""
    if not click_url or not original:
        return markup
    escaped_url = html_escape(original)
    if escaped_url not in markup:
        return markup
    anchor = (
        f'<a href="{html_escape(click_url, quote=True)}" target="_blank" '
        f'rel="noopener noreferrer">{escaped_url}</a>'
    )
    return markup.replace(escaped_url, anchor)


def _history_item(lead: dict, token: str) -> Optional[dict]:
    for item in lead.get("email_history") or []:
        if item.get("track_token") == token:
            return item
    return None


def _find_lead_by_token(token: str) -> Optional[dict]:
    token = clean_token(token)
    if not token:
        return None
    return linkedin_leads.find_one({
        "$or": [
            {"email_history.track_token": token},
            {"email_track_token": token},
        ]
    })


ITEM_FIELDS = ("opened_at", "last_opened_at", "profile_clicked_at", "last_profile_clicked_at")
ITEM_COUNTS = ("open_count", "profile_click_count")
LEAD_FIELDS = ("email_opened_at", "email_last_opened_at", "email_profile_clicked_at", "email_last_profile_clicked_at")
LEAD_COUNTS = ("email_open_count", "email_profile_click_count")
BOT_AGENT_RE = re.compile(
    r"bot\b|crawler|spider|scanner|barracuda|mimecast|proofpoint|python-requests|python-urllib|"
    r"curl/|wget/|go-http-client|headless|java/|libwww|okhttp|scrapy|safelinks|urlscan",
    re.I,
)


def _stamp(value) -> float:
    if not isinstance(value, datetime):
        return 0.0
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def _latest(*values):
    present = [v for v in values if isinstance(v, datetime)]
    return max(present, key=_stamp) if present else None


def _earliest(*values):
    present = [v for v in values if isinstance(v, datetime)]
    return min(present, key=_stamp) if present else None


def is_bounced(lead: dict) -> bool:
    return lead.get("email_status") == "bounced" or bool(lead.get("email_bounce_reason"))


def _too_soon(sent_at, opened_at) -> bool:
    if not isinstance(sent_at, datetime) or not isinstance(opened_at, datetime):
        return False
    return _stamp(opened_at) - _stamp(sent_at) < config.EMAIL_OPEN_MIN_DELAY_SECONDS


def _drop_opens(item: dict):
    item["filtered_open_count"] = int(item.get("filtered_open_count") or 0) + int(item.get("open_count") or 0)
    item["open_count"] = 0
    item.pop("opened_at", None)
    item.pop("last_opened_at", None)


def clean_tracking(lead: dict) -> dict:
    """Return a copy without bounced activity or opens recorded too soon after sending."""
    history = [dict(item) for item in lead.get("email_history") or []]
    cleaned = {**lead, "email_history": history}
    if is_bounced(lead):
        for item in history:
            if item.get("opened_at") or item.get("open_count"):
                _drop_opens(item)
            for field in ITEM_FIELDS:
                item.pop(field, None)
            if "profile_click_count" in item:
                item["profile_click_count"] = 0
        for field in LEAD_FIELDS:
            cleaned[field] = None
        for field in LEAD_COUNTS:
            cleaned[field] = 0
        return cleaned

    changed = False
    for item in history:
        first, sent = item.get("opened_at"), item.get("sent_at")
        if not _too_soon(sent, first):
            continue
        changed = True
        last = item.get("last_opened_at") or first
        clicked = item.get("profile_clicked_at")
        count = max(int(item.get("open_count") or 0), 1)
        if not _too_soon(sent, last) and isinstance(last, datetime):
            # Older records keep only the first and last open, so drop just the early one.
            item["filtered_open_count"] = int(item.get("filtered_open_count") or 0) + 1
            item["open_count"] = max(count - 1, 1)
            item["opened_at"] = _earliest(clicked, last)
        elif clicked:
            item["filtered_open_count"] = int(item.get("filtered_open_count") or 0) + max(count - 1, 0)
            item["open_count"] = 1
            item["opened_at"] = item["last_opened_at"] = clicked
        else:
            item["open_count"] = count
            _drop_opens(item)
    if changed:
        cleaned["email_opened_at"] = _earliest(*(i.get("opened_at") for i in history))
        cleaned["email_last_opened_at"] = _latest(*(i.get("last_opened_at") or i.get("opened_at") for i in history))
        cleaned["email_open_count"] = sum(int(i.get("open_count") or 0) for i in history)
    return cleaned


def _tracking_update(lead: dict) -> dict:
    return {
        "email_history": lead.get("email_history") or [],
        **{field: lead.get(field) for field in LEAD_FIELDS},
        **{field: int(lead.get(field) or 0) for field in LEAD_COUNTS},
    }


def clean_stored_tracking() -> int:
    """Apply the open filters to activity that is already saved."""
    updated = 0
    query = {"$or": [{"email_opened_at": {"$ne": None}}, {"email_profile_clicked_at": {"$ne": None}}]}
    for lead in linkedin_leads.find(query):
        cleaned = _tracking_update(clean_tracking(lead))
        if cleaned == _tracking_update(lead):
            continue
        result = linkedin_leads.update_one(
            {"_id": lead["_id"], "email_open_count": lead.get("email_open_count")}, {"$set": cleaned},
        )
        updated += int(getattr(result, "modified_count", 0) or 0)
    return updated


def _ignore_reason(lead, item, now, user_agent="", ip="") -> str:
    if is_bounced(lead):
        return "bounced"
    if user_agent and BOT_AGENT_RE.search(user_agent):
        return "bot"
    if ip and ip in config.EMAIL_TRACKING_IGNORED_IPS:
        return "own_network"
    source = item if item is not None else {}
    if _too_soon(source.get("sent_at") or lead.get("email_sent_at"), now):
        return "too_soon"
    last = source.get("last_opened_at") if item is not None else lead.get("email_last_opened_at")
    if isinstance(last, datetime) and _stamp(now) - _stamp(last) < config.EMAIL_OPEN_REPEAT_SECONDS:
        return "repeat"
    return ""


def record_open(token: str, user_agent: str = "", ip: str = "") -> bool:
    lead = _find_lead_by_token(token)
    if not lead:
        return False
    now = _now()
    lead = clean_tracking(lead)
    history = lead["email_history"]
    item = _history_item(lead, clean_token(token))
    reason = _ignore_reason(lead, item, now, user_agent, ip)
    if reason:
        if item is not None and reason != "repeat":
            item["filtered_open_count"] = int(item.get("filtered_open_count") or 0) + 1
            linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {"email_history": history}})
        return False
    if item is not None:
        item["open_count"] = int(item.get("open_count") or 0) + 1
        item["last_opened_at"] = now
        if not item.get("opened_at"):
            item["opened_at"] = now
    updates = {
        "email_history": history,
        "email_open_count": int(lead.get("email_open_count") or 0) + 1,
        "email_opened_at": lead.get("email_opened_at") or now,
        "email_last_opened_at": now,
        "updated_at": now,
    }
    linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": updates})
    return True


def record_click(token: str, user_agent: str = "") -> str:
    """Record a profile-link click and return the destination URL."""
    lead = _find_lead_by_token(token)
    destination = ""
    if lead:
        item = _history_item(lead, clean_token(token))
        destination = str((item or {}).get("profile_url") or lead.get("email_profile_url") or "").strip()
    if lead and not is_bounced(lead) and not (user_agent and BOT_AGENT_RE.search(user_agent)):
        now = _now()
        lead = clean_tracking(lead)
        history = lead["email_history"]
        item = _history_item(lead, clean_token(token))
        if item is not None:
            item["profile_click_count"] = int(item.get("profile_click_count") or 0) + 1
            item["last_profile_clicked_at"] = now
            if not item.get("profile_clicked_at"):
                item["profile_clicked_at"] = now
            item["open_count"] = int(item.get("open_count") or 0)
            if not item.get("opened_at"):
                item["opened_at"] = now
                item["open_count"] = max(item["open_count"], 1)
        updates = {
            "email_history": history,
            "email_profile_click_count": int(lead.get("email_profile_click_count") or 0) + 1,
            "email_last_profile_clicked_at": now,
            "email_opened_at": lead.get("email_opened_at") or now,
            "email_open_count": max(int(lead.get("email_open_count") or 0), 1),
            "email_last_opened_at": lead.get("email_last_opened_at") or now,
            "updated_at": now,
        }
        if not lead.get("email_profile_clicked_at"):
            updates["email_profile_clicked_at"] = now
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": updates})
    if is_http_url(destination):
        return destination
    fallback = str(config.COMPANY_PROFILE_URL or "").strip()
    return fallback if is_http_url(fallback) else ""


def _pixel_response() -> Response:
    return Response(content=PIXEL_GIF, media_type="image/gif", headers=PIXEL_HEADERS)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "")


@router.get("/open/{token}")
def track_open(token: str, request: Request):
    try:
        record_open(token, request.headers.get("user-agent", ""), _client_ip(request))
    except Exception:
        logger.exception("Could not record email open for token")
    return _pixel_response()


@router.get("/click/{token}")
def track_click(token: str, request: Request):
    destination = ""
    try:
        # Form links share this path, so servers without form tracking still redirect them.
        from .linkedin.form_tracking import record_form_click
        destination = record_form_click(token, request.headers.get("user-agent", ""), _client_ip(request))
    except Exception:
        logger.exception("Could not record form link click")
    if destination:
        return RedirectResponse(destination, status_code=302, headers={"Cache-Control": "no-store"})
    try:
        destination = record_click(token, request.headers.get("user-agent", ""))
    except Exception:
        logger.exception("Could not record profile link click")
        fallback = str(config.COMPANY_PROFILE_URL or "").strip()
        destination = fallback if is_http_url(fallback) else ""
    if not destination:
        raise HTTPException(404, "Link not found")
    return RedirectResponse(destination, status_code=302)


def _rate(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def tracking_report(leads) -> dict:
    """Summarize opens and profile-link clicks. Bounced leads are listed but left out of the rates."""
    rows, steps = [], {}
    untracked = filtered = 0
    for raw in leads:
        lead = clean_tracking(raw)
        bounced = is_bounced(lead)
        history = lead.get("email_history") or []
        tracked = [item for item in history if item.get("track_token")]
        if not tracked and not lead.get("email_track_token"):
            if history or lead.get("email_sent_at"):
                untracked += 1
            continue
        emails = []
        for item in tracked:
            filtered += int(item.get("filtered_open_count") or 0)
            email = {
                "step": int(item.get("step") or 1),
                "sent_at": item.get("sent_at"),
                "subject": item.get("subject") or "",
                "opened_at": item.get("opened_at"),
                "last_opened_at": item.get("last_opened_at") or item.get("opened_at"),
                "open_count": int(item.get("open_count") or 0),
                "clicked_at": item.get("profile_clicked_at"),
                "last_clicked_at": item.get("last_profile_clicked_at") or item.get("profile_clicked_at"),
                "click_count": int(item.get("profile_click_count") or 0),
            }
            emails.append(email)
            if bounced:
                continue
            step = steps.setdefault(email["step"], {"step": email["step"], "sent": 0, "opened": 0, "clicked": 0})
            step["sent"] += 1
            step["opened"] += 1 if email["opened_at"] else 0
            step["clicked"] += 1 if email["clicked_at"] else 0
        info = lead.get("lead") or {}
        post = lead.get("post") or {}
        opened_at = lead.get("email_opened_at")
        clicked_at = lead.get("email_profile_clicked_at")
        last_opened = lead.get("email_last_opened_at") or opened_at
        last_clicked = lead.get("email_last_profile_clicked_at") or clicked_at
        rows.append({
            "id": str(lead.get("_id")),
            "name": info.get("name") or post.get("author_name") or "",
            "company": lead.get("outreach_company") or info.get("company") or "",
            "email": lead.get("email_to") or "",
            "subject": lead.get("email_subject") or "",
            "status": "bounced" if bounced else "clicked" if clicked_at else "opened" if opened_at else "not_opened",
            "bounce_reason": lead.get("email_bounce_reason") or "",
            "campaign_id": str(lead.get("campaign_id") or ""),
            "sent_at": lead.get("email_sent_at"),
            "opened_at": opened_at,
            "last_opened_at": last_opened,
            "open_count": int(lead.get("email_open_count") or 0),
            "clicked_at": clicked_at,
            "last_clicked_at": last_clicked,
            "click_count": int(lead.get("email_profile_click_count") or 0),
            "last_activity_at": _latest(last_opened, last_clicked),
            "emails": emails,
        })
    rows.sort(key=lambda r: (_stamp(r["last_activity_at"]), _stamp(r["sent_at"])), reverse=True)
    total = len(rows)
    bounced_count = sum(1 for r in rows if r["status"] == "bounced")
    delivered = total - bounced_count
    opened = sum(1 for r in rows if r["opened_at"])
    clicked = sum(1 for r in rows if r["clicked_at"])
    return {
        "enabled": tracking_enabled(),
        "min_open_delay_seconds": config.EMAIL_OPEN_MIN_DELAY_SECONDS,
        "summary": {
            "tracked_leads": total,
            "delivered_leads": delivered,
            "bounced": bounced_count,
            "tracked_emails": sum(len(r["emails"]) for r in rows),
            "untracked_leads": untracked,
            "filtered_opens": filtered,
            "opened": opened,
            "not_opened": delivered - opened,
            "clicked": clicked,
            "open_rate": _rate(opened, delivered),
            "click_rate": _rate(clicked, delivered),
            "total_opens": sum(r["open_count"] for r in rows),
            "total_clicks": sum(r["click_count"] for r in rows),
        },
        "steps": [
            {**s, "open_rate": _rate(s["opened"], s["sent"]), "click_rate": _rate(s["clicked"], s["sent"])}
            for _, s in sorted(steps.items())
        ],
        "items": rows,
    }
