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

from fastapi import APIRouter, HTTPException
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


def record_open(token: str) -> bool:
    lead = _find_lead_by_token(token)
    if not lead:
        return False
    now = _now()
    history = list(lead.get("email_history") or [])
    item = _history_item({"email_history": history}, clean_token(token))
    if item is not None:
        item["open_count"] = int(item.get("open_count") or 0) + 1
        item["last_opened_at"] = now
        if not item.get("opened_at"):
            item["opened_at"] = now
    updates = {
        "email_history": history,
        "email_open_count": int(lead.get("email_open_count") or 0) + 1,
        "email_last_opened_at": now,
        "updated_at": now,
    }
    if not lead.get("email_opened_at"):
        updates["email_opened_at"] = now
    linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": updates})
    return True


def record_click(token: str) -> str:
    """Record a profile-link click and return the destination URL."""
    lead = _find_lead_by_token(token)
    destination = ""
    if lead:
        item = _history_item(lead, clean_token(token))
        destination = str((item or {}).get("profile_url") or lead.get("email_profile_url") or "").strip()
        now = _now()
        history = list(lead.get("email_history") or [])
        item = _history_item({"email_history": history}, clean_token(token))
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
            "updated_at": now,
        }
        if not lead.get("email_profile_clicked_at"):
            updates["email_profile_clicked_at"] = now
        if not lead.get("email_opened_at"):
            updates["email_opened_at"] = now
            updates["email_open_count"] = max(int(lead.get("email_open_count") or 0), 1)
            updates["email_last_opened_at"] = now
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": updates})
    if is_http_url(destination):
        return destination
    fallback = str(config.COMPANY_PROFILE_URL or "").strip()
    return fallback if is_http_url(fallback) else ""


def _pixel_response() -> Response:
    return Response(content=PIXEL_GIF, media_type="image/gif", headers=PIXEL_HEADERS)


@router.get("/open/{token}")
def track_open(token: str):
    try:
        record_open(token)
    except Exception:
        logger.exception("Could not record email open for token")
    return _pixel_response()


@router.get("/click/{token}")
def track_click(token: str):
    destination = ""
    try:
        destination = record_click(token)
    except Exception:
        logger.exception("Could not record profile link click")
        fallback = str(config.COMPANY_PROFILE_URL or "").strip()
        destination = fallback if is_http_url(fallback) else ""
    if not destination:
        raise HTTPException(404, "Link not found")
    return RedirectResponse(destination, status_code=302)


def _stamp(value) -> float:
    if not isinstance(value, datetime):
        return 0.0
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def _latest(*values):
    present = [v for v in values if isinstance(v, datetime)]
    return max(present, key=_stamp) if present else None


def _rate(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def tracking_report(leads) -> dict:
    """Summarize opens and profile-link clicks for the leads of one campaign."""
    rows, steps = [], {}
    untracked = 0
    for lead in leads:
        history = lead.get("email_history") or []
        tracked = [item for item in history if item.get("track_token")]
        if not tracked and not lead.get("email_track_token"):
            if history or lead.get("email_sent_at"):
                untracked += 1
            continue
        emails = []
        for item in tracked:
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
            "status": "clicked" if clicked_at else "opened" if opened_at else "not_opened",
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
    opened = sum(1 for r in rows if r["opened_at"])
    clicked = sum(1 for r in rows if r["clicked_at"])
    return {
        "enabled": tracking_enabled(),
        "summary": {
            "tracked_leads": total,
            "tracked_emails": sum(s["sent"] for s in steps.values()),
            "untracked_leads": untracked,
            "opened": opened,
            "not_opened": total - opened,
            "clicked": clicked,
            "open_rate": _rate(opened, total),
            "click_rate": _rate(clicked, total),
            "total_opens": sum(r["open_count"] for r in rows),
            "total_clicks": sum(r["click_count"] for r in rows),
        },
        "steps": [
            {**s, "open_rate": _rate(s["opened"], s["sent"]), "click_rate": _rate(s["clicked"], s["sent"])}
            for _, s in sorted(steps.items())
        ],
        "items": rows,
    }
