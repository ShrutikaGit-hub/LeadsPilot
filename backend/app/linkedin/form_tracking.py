"""Signature and tracked company profile link for LinkedIn contact-form messages.

Contact forms accept plain text only, so opens cannot be tracked with a pixel.
Each submission gets a unique link that records a click and then redirects to
the company profile. Activity is stored apart from email tracking.
"""
from __future__ import annotations

import logging
import re
import secrets
import string
from datetime import datetime, timezone

from .. import config
from .brands import BRANDS, SOCIALCHAMPS, brand_info, custom_link, is_socialchamps
from ..db import linkedin_leads
from ..email_tracking import BOT_AGENT_RE, _rate, _stamp, _too_soon, clean_token, click_tracking_url, is_http_url

logger = logging.getLogger("leadpilot.linkedin.form_tracking")

DEFAULT_SENDER = "Karina Nimkar"
COMPANY = "SocialChamps Media Pvt. Ltd."
WEBSITE = "https://socialchamps.com/"
PROFILE_INTRO = "You can explore our company profile here:"
SUBMITTED = ("confirmed", "attempted", "submitted")
REPEAT_SECONDS = 10
MIN_BODY = 80

TRACKING_FIELDS = (
    "form_track_token", "form_profile_url", "form_link_sent_at", "form_link_tracked",
    "form_clicked_at", "form_last_clicked_at", "form_click_count", "form_filtered_click_count",
)
REPORT_PROJECTION = {field: 1 for field in (
    *TRACKING_FIELDS, "lead.name", "lead.company", "post.author_name", "outreach_company",
    "outreach_website", "campaign_id", "form_submit_status",
)}

SIGN_OFF_RE = re.compile(
    r"^(?:(?:best|kind|warm|warmest|many|with|thanks and|thank you and)[ ,&]*)?"
    r"(?:regards|wishes|thanks|thank you|best|sincerely|yours sincerely|yours truly|cheers|respectfully)"
    r"\s*(?:[,.!]|$)",
    re.I,
)
SIGNATURE_LINE_RE = re.compile(r"socialchamps|govisible|sociocreator|https?://|www\.|@", re.I)


def _now():
    return datetime.now(timezone.utc)


def _new_token() -> str:
    # Letters and digits only, so mail apps never cut the link short.
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(20))


def strip_signature(message: str, sender: str = "") -> str:
    """Remove a closing sign-off so the fixed signature is not repeated."""
    lines = (message or "").replace("\r\n", "\n").strip().split("\n")
    filled = [i for i, line in enumerate(lines) if line.strip()]
    tail = filled[-8:]
    for pos, index in enumerate(tail):
        line = lines[index].strip()
        rest = [lines[i].strip() for i in tail[pos + 1:]]
        if index and len(line) <= 60 and SIGN_OFF_RE.match(line) and all(len(r) <= 80 for r in rest):
            return "\n".join(lines[:index]).strip()
    # A bare name or company block without a sign-off.
    name = (sender or DEFAULT_SENDER).lower()
    cut = len(lines)
    for index in reversed(tail):
        line = lines[index].strip().lstrip("-–— ").strip()
        if not index or len(line) > 80 or not (line.lower().startswith(name) or SIGNATURE_LINE_RE.search(line)):
            break
        if not line.lower().startswith(name) and len(line.split()) > 6:
            break
        cut = index
    return "\n".join(lines[:cut]).strip()


def compose(body: str, sender: str = "", link: str = "", brand: str = SOCIALCHAMPS) -> str:
    info = brand if isinstance(brand, dict) else BRANDS[brand]
    signature = "\n".join(["Best regards,", (sender or "").strip() or DEFAULT_SENDER, info["company"], info["website"]])
    profile = f"{info['intro']}\n{link}" if link else ""
    return "\n\n".join(part for part in (body.strip(), profile, signature) if part)


def fit_message(body: str, sender: str, link: str, limit: int, brand: str = SOCIALCHAMPS) -> tuple[str, bool]:
    """Shorten the body to fit a field limit. Returns the text and whether the link survived."""
    full = compose(body, sender, link, brand)
    if limit <= 0 or len(full) <= limit:
        return full, bool(link)
    for candidate in ([link, ""] if link else [""]):
        room = limit - len(compose("", sender, candidate, brand)) - 2
        if room < min(MIN_BODY, len(body)):
            continue
        short = body
        if len(short) > room:
            short = short[:room - 3]
            short = (short.rsplit(None, 1)[0] if " " in short else short).rstrip(" .,;:-") + "..."
        return compose(short, sender, candidate, brand), bool(candidate)
    return compose(body, sender, "", brand)[:limit], False


def prepare_form_message(lead: dict, campaign: dict, message: str) -> dict:
    """Build the stored and submitted versions of a message, saving the token first."""
    sender = str(campaign.get("sender_name") or "").strip()
    brand = brand_info(campaign)
    profile = str(config.COMPANY_PROFILE_URL or "").strip() if is_socialchamps(campaign) else custom_link(campaign)
    profile = profile if is_http_url(profile) else ""
    body = strip_signature(message, sender) or (message or "").strip()
    inline = bool(profile) and profile in body
    appended = "" if inline else profile

    token, link = "", ""
    if profile and config.PUBLIC_BASE_URL:
        try:
            # Reusing the token keeps links from an earlier attempt working.
            token = clean_token(lead.get("form_track_token")) or _new_token()
            linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {
                "form_track_token": token,
                "form_profile_url": profile,
                "form_link_sent_at": _now(),
                "form_link_tracked": True,
            }})
            link = click_tracking_url(token)
        except Exception:
            logger.exception("Could not save form tracking token for lead %s", lead.get("_id"))
            token = ""
    if not token and lead.get("form_link_tracked"):
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {"form_link_tracked": False}})

    sent_body = body.replace(profile, link) if inline and link else body
    sent_link = link if appended and link else appended
    state = {"tracked": bool(link)}

    def fit(limit: int) -> str:
        text, kept = fit_message(sent_body, sender, sent_link, limit, brand)
        if link:
            state["tracked"] = (link in text) if inline else kept
        return text

    return {
        "stored": compose(body, sender, appended, brand),
        "submitted": compose(sent_body, sender, sent_link, brand),
        "fit": fit,
        "state": state,
    }


def finish_form_message(lead_id, prepared: dict):
    if prepared["submitted"] != prepared["stored"]:
        linkedin_leads.update_one({"_id": lead_id}, {"$set": {
            "form_link_sent_at": _now(),
            "form_link_tracked": prepared["state"]["tracked"],
        }})


def is_tracked(lead: dict) -> bool:
    if not lead.get("form_track_token"):
        return False
    # A click proves delivery even when the submission looked unsuccessful.
    return bool(lead.get("form_clicked_at")) or (
        bool(lead.get("form_link_tracked")) and lead.get("form_submit_status") in SUBMITTED
    )


def _ignored(lead: dict, now, user_agent: str, ip: str) -> str:
    if not user_agent or BOT_AGENT_RE.search(user_agent):
        return "bot"
    if ip and ip in config.EMAIL_TRACKING_IGNORED_IPS:
        return "own_network"
    if lead.get("submission_state") == "processing" or _too_soon(lead.get("form_link_sent_at"), now):
        return "too_soon"
    last = lead.get("form_last_clicked_at")
    if isinstance(last, datetime) and _stamp(now) - _stamp(last) < REPEAT_SECONDS:
        return "repeat"
    return ""


def record_form_click(token: str, user_agent: str = "", ip: str = "") -> str:
    """Record a click on a form link. Returns "" when the token is not a form token."""
    token = clean_token(token)
    lead = linkedin_leads.find_one({"form_track_token": token}) if token else None
    if not lead:
        return ""
    now = _now()
    reason = _ignored(lead, now, user_agent, ip)
    if not reason:
        linkedin_leads.update_one({"_id": lead["_id"]}, {
            "$inc": {"form_click_count": 1},
            "$min": {"form_clicked_at": now},
            "$set": {"form_last_clicked_at": now},
        })
    elif reason != "repeat":
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$inc": {"form_filtered_click_count": 1}})
    for url in (lead.get("form_profile_url"), config.COMPANY_PROFILE_URL):
        if is_http_url(url):
            return str(url).strip()
    return ""


def form_tracking_report(leads) -> dict:
    rows, filtered = [], 0
    for lead in leads:
        filtered += int(lead.get("form_filtered_click_count") or 0)
        if not is_tracked(lead):
            continue
        info, post = lead.get("lead") or {}, lead.get("post") or {}
        first = lead.get("form_clicked_at")
        rows.append({
            "id": str(lead.get("_id")),
            "name": info.get("name") or post.get("author_name") or "",
            "company": lead.get("outreach_company") or info.get("company") or "",
            "website": lead.get("outreach_website") or "",
            "campaign_id": str(lead.get("campaign_id") or ""),
            "sent_at": lead.get("form_link_sent_at"),
            "clicked_at": first,
            "last_clicked_at": lead.get("form_last_clicked_at") or first,
            "click_count": int(lead.get("form_click_count") or 0),
        })
    rows.sort(key=lambda r: (_stamp(r["last_clicked_at"]), _stamp(r["sent_at"])), reverse=True)
    clicked = sum(1 for r in rows if r["clicked_at"])
    return {
        "summary": {
            "tracked_leads": len(rows),
            "clicked": clicked,
            "not_clicked": len(rows) - clicked,
            "click_rate": _rate(clicked, len(rows)),
            "total_clicks": sum(r["click_count"] for r in rows),
            "filtered_clicks": filtered,
        },
        "items": rows,
    }
