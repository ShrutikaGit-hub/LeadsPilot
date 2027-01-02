"""Email outreach for LinkedIn leads.

When email outreach is enabled, every lead is emailed if a public address can
be found in the LinkedIn post or on the company website. Follow-up delays are
taken from the campaign sequence, defaulting to 2, 2, and 1 days.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from zoneinfo import ZoneInfo

from ..config import COMPANY_PROFILE_URL, GEMINI_API_KEY, LINKEDIN_FOLLOW_UP_HOUR, LINKEDIN_SCHEDULE_TIMEZONE
from ..db import linkedin_campaigns, linkedin_leads
from ..default_linkedin_ai_prompt import apply_company_profile_url, email_prompt
from ..services import EMAIL_RE, crawl_website
from .brands import brand_info, brand_signature, campaign_brand, custom_link, is_socialchamps
from .contact_lookup import LOOKUP_SOURCES, fill_and_save_missing_contacts, stored_other_info_email
from .dedupe import visible
from .enrichment import SKIP_EMAIL_MARKERS, _public_email
from .form_tracking import DEFAULT_SENDER, SIGN_OFF_RE, normalize_profile_link, strip_signature, without_profile_link
from .outreach import (
    final_check,
    _gemini_generate,
    _search_tools,
    companies_match,
    known_website,
    outreach_context,
    parse_ai_json,
    plain_text,
    post_content,
    profile_company,
    resolve_company_and_website,
    website_tools,
)

logger = logging.getLogger("leadpilot.linkedin.email")

FOLLOW_UP_INTERVAL_DAYS = (2, 2, 1)
MAX_FOLLOW_UPS = 50
MAX_FOLLOW_UP_DAYS = 3650
EMAIL_FIELDS = (
    "email_to", "email_source", "email_status", "email_step", "email_subject", "email_message",
    "email_error", "email_sent_at", "next_email_at", "email_sequence_active",
    "email_history", "email_ai_status", "email_ai_error", "email_follow_up_days",
    "email_track_token", "email_profile_url", "email_opened_at", "email_open_count",
    "email_last_opened_at", "email_profile_clicked_at", "email_profile_click_count",
    "email_last_profile_clicked_at", "email_bounce_reason",
)


def _now():
    return datetime.now(timezone.utc)


def _text(value) -> str:
    return str(value or "").strip()


def parse_follow_up_days(value) -> list[int]:
    """Parse a follow-up sequence such as [2, 2, 1] or '2, 2, 1'."""
    if value is None or value == "":
        return list(FOLLOW_UP_INTERVAL_DAYS)
    if isinstance(value, str):
        parts = [part.strip() for part in re.split(r"[,;\s]+", value) if part.strip()]
        if not parts:
            return []
        try:
            days = [int(part) for part in parts]
        except ValueError as exc:
            raise ValueError("Follow-up sequence must be whole days, for example 2, 2, 1.") from exc
    elif isinstance(value, (list, tuple)):
        try:
            days = [int(item) for item in value]
        except (TypeError, ValueError) as exc:
            raise ValueError("Follow-up sequence must be whole days, for example 2, 2, 1.") from exc
    else:
        raise ValueError("Follow-up sequence must be a list of days, for example 2, 2, 1.")
    if len(days) > MAX_FOLLOW_UPS:
        raise ValueError(f"A campaign can include up to {MAX_FOLLOW_UPS} follow-up emails.")
    if any(day < 0 or day > MAX_FOLLOW_UP_DAYS for day in days):
        raise ValueError(f"Each follow-up delay must be between 0 and {MAX_FOLLOW_UP_DAYS} days.")
    return days


def campaign_follow_up_days(campaign: dict) -> list[int]:
    try:
        return parse_follow_up_days(campaign.get("email_follow_up_days"))
    except (TypeError, ValueError):
        return list(FOLLOW_UP_INTERVAL_DAYS)


def campaign_max_emails(campaign: dict) -> int:
    return len(campaign_follow_up_days(campaign)) + 1


def next_email_at(sent_at: datetime, completed_step: int, intervals=None) -> Optional[datetime]:
    """Return the due time for the next send, at the follow-up hour, or None when finished."""
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=timezone.utc)
    days = list(intervals if intervals is not None else FOLLOW_UP_INTERVAL_DAYS)
    if completed_step < 1 or completed_step > len(days):
        return None
    try:
        zone = ZoneInfo(LINKEDIN_SCHEDULE_TIMEZONE or "Asia/Kolkata")
    except Exception:
        zone = timezone.utc
    local = sent_at.astimezone(zone) + timedelta(days=int(days[completed_step - 1]))
    due = local.replace(hour=LINKEDIN_FOLLOW_UP_HOUR, minute=0, second=0, microsecond=0)
    if due <= sent_at.astimezone(zone):
        due += timedelta(days=1)
    return due.astimezone(timezone.utc)


def thread_subject(subject: str, step: int) -> str:
    text = _text(subject)
    if step <= 1 or not text:
        return text
    return text if text.lower().startswith("re:") else f"Re: {text}"


def thread_headers(history) -> tuple[str, str]:
    ids = [_text(item.get("message_id")) for item in history or [] if _text(item.get("message_id"))]
    if not ids:
        return "", ""
    return ids[-1], " ".join(ids)


def _usable_email(value: str) -> str:
    email = _text(value).strip(".,;:()[]<>\"'")
    if not email or not EMAIL_RE.fullmatch(email):
        return ""
    lowered = email.lower()
    if any(marker in lowered for marker in SKIP_EMAIL_MARKERS):
        return ""
    return lowered


def extract_emails_from_text(text: str) -> list[str]:
    found = []
    seen = set()
    for match in EMAIL_RE.findall(text or ""):
        email = _usable_email(match)
        if not email or email in seen:
            continue
        seen.add(email)
        found.append(email)
    return found


def lookup_email_with_ai(lead: dict, website: str, company: str) -> dict:
    """Ask Gemini to find a public email that appears in the post or on the website."""
    if not GEMINI_API_KEY:
        return {"email": "", "source": "", "error": "GEMINI_API_KEY is not configured."}
    content = post_content(lead)
    prompt = f"""
Find a public business email address for this LinkedIn outreach.

Company: {company or "(unknown)"}
Company website: {website or "(none)"}
LinkedIn post content:
{content or "(no post content)"}

Rules:
- Look in the LinkedIn post first. If the post itself contains an email, use that.
- Then look on the company website, including contact, about, and footer pages.
- Return only an email that is actually written in the post or published on the website.
- Do not guess, invent, or construct an email from a person's name.
- Skip noreply, privacy, and example.com addresses.
- If no real email is present, leave email empty.

Return ONLY JSON:
{{"email": "", "source": "post"|"website"|"none", "reason": ""}}
"""
    tools = None
    if website:
        try:
            from google.genai import types
            tools = [types.Tool(url_context=types.UrlContext())]
        except Exception:
            tools = _search_tools()
    try:
        raw = _gemini_generate(prompt, tools=tools)
    except Exception:
        try:
            raw = _gemini_generate(prompt, tools=_search_tools() if not website else None)
        except Exception as exc:
            return {"email": "", "source": "", "error": f"{type(exc).__name__}: {str(exc)[:220]}"}
    data = parse_ai_json(raw)
    email = _usable_email(data.get("email") or "")
    source = _text(data.get("source")).lower()
    if source not in ("post", "website"):
        source = "ai" if email else ""
    if not email:
        return {"email": "", "source": "", "error": ""}
    return {"email": email, "source": source if source.startswith("ai") else f"ai_{source}", "error": ""}


def resolve_recipient_email(lead: dict) -> dict:
    """Find a public business email from the post, website, AI lookup, or enrichment."""
    content = post_content(lead)
    post_emails = extract_emails_from_text(content)
    if post_emails:
        return {"email": post_emails[0], "source": "post"}

    website = _text(lead.get("outreach_website") or known_website(lead))
    company = _text(lead.get("outreach_company") or profile_company(lead))
    profile = profile_company(lead)
    stored = _text(
        (lead.get("enrichment") or {}).get("business_email")
        or lead.get("business_email")
    )
    if website:
        try:
            crawled = crawl_website(website) or {}
            email = _usable_email(_public_email(crawled.get("emails") or []) or "")
            if email:
                return {"email": email, "source": "website_crawl"}
        except Exception:
            logger.exception("Could not crawl %s for an outreach email", website)

    ai_lookup = lookup_email_with_ai(lead, website, company)
    if ai_lookup.get("email"):
        return {"email": ai_lookup["email"], "source": ai_lookup.get("source") or "ai"}

    stored_email = _usable_email(stored)
    lookup_source = _text((lead.get("enrichment") or {}).get("source"))
    for name in LOOKUP_SOURCES:
        if stored_email and name in lookup_source:
            return {"email": stored_email, "source": name}
    if stored_email and (not company or not profile or companies_match(company, profile)):
        return {"email": stored_email, "source": "enrichment"}
    return {"email": "", "source": ""}


def find_previous_linkedin_email(campaign_id: str, email: str, exclude_id=None) -> Optional[dict]:
    address = _text(email).lower()
    if not address:
        return None
    query = {
        "campaign_id": campaign_id,
        "email_to": address,
        "email_status": {"$in": ["sent", "queued", "sending", "bounced"]},
        "email_step": {"$gte": 1},
    }
    if exclude_id:
        query["_id"] = {"$ne": exclude_id}
    return linkedin_leads.find_one(visible(query), sort=[("email_sent_at", -1)])


def split_email(raw: str) -> tuple[str, str]:
    """Split 'Subject: ...' plus body text. The subject is empty when it is missing."""
    text = re.sub(r"^```\w*\s*\n|\n\s*```$", "", _text(raw)).strip()
    # Searching (not matching at the start) also drops a stray intro line before the subject.
    match = re.search(r"^[*_# \t]*subject[*_]*[ \t]*:[*_ \t]*([^\n]*)(?:\n|\Z)", text, re.I | re.M)
    if not match:
        return "", text
    subject = match.group(1).strip().strip("*_").strip(" \"'")
    if subject.startswith("[") and subject.endswith("]"):
        subject = subject[1:-1].strip()
    return subject[:200], text[match.end():].strip()


def _profile_url(campaign: dict) -> str:
    return _text(COMPANY_PROFILE_URL) if is_socialchamps(campaign) else custom_link(campaign)


# "Best regards, Karina Nimkar" on one line, or after the last sentence.
_INLINE_SIGN_OFF_RE = re.compile(
    r"(?:^|(?<=[.!?])[ \t]+)[ \t*_]*((?:(?:best|kind|kindest|warm|warmest|many)[ \t]+)?regards|sincerely|yours sincerely|"
    r"yours truly|yours faithfully|cheers|with best wishes|best wishes|warm wishes)[ \t]*[,.!:–—-][ \t*_]*",
    re.I | re.M,
)


def _email_core(body: str, sender: str = "", campaign: dict = None) -> str:
    """Return the email text without any sign-off or typed signature."""
    text = _text(body).replace("\r\n", "\n")
    name = _text(sender) or DEFAULT_SENDER
    info = brand_info(campaign or {})
    marks = [m.lower() for m in (name, name.split()[0], info.get("company"), info.get("label")) if m]
    lines = text.split("\n")
    filled = [i for i, line in enumerate(lines) if line.strip()]
    tail = filled[-12:]
    for pos, index in enumerate(tail):
        line = lines[index].strip().strip("*_ ")
        rest = [lines[i].strip() for i in tail[pos + 1:]]
        # Long signature lines are allowed when they are links.
        if index and len(line) <= 60 and SIGN_OFF_RE.match(line) and all(
            len(r) <= 80 or "http" in r for r in rest
        ):
            return "\n".join(lines[:index]).strip()
    for match in reversed(list(_INLINE_SIGN_OFF_RE.finditer(text))):
        rest = text[match.end():].strip()
        if match.start() and len(rest) <= 400 and (
            len(rest) <= 120 or any(m in rest.lower() for m in marks)
        ):
            return text[:match.start()].strip()
    core = strip_signature(text, name)
    # A signature with no sign-off, such as "Karina | SocialChamps Media Pvt. Ltd.".
    lines = core.split("\n")
    cut = len(lines)
    for index in range(len(lines) - 1, max(0, len(lines) - 8), -1):
        line = lines[index].strip().lstrip("-–— ").lower()
        if not line:
            continue
        if len(line) > 100 or len(line.split()) > 10 or not (
            any(line.startswith(m) for m in marks) or (index == cut - 1 and cut < len(lines) and len(line.split()) <= 6)
            or re.match(r"(?:team\s+|\[?sender)", line) or re.search(r"https?://|www\.|@|\+?\d[\d\s-]{8,}", line)
        ):
            break
        cut = index
    block = "\n".join(lines[cut:]).lower()
    if any(m in block for m in marks):
        core = "\n".join(lines[:cut]).strip()
    return core or text


def with_sign_off(body: str, sender: str = "", campaign: dict = None) -> str:
    """End the email with 'Best regards,' only. The mailer adds the HTML signature."""
    profile = _profile_url(campaign or {})
    text = normalize_profile_link(_text(body).replace("\r\n", "\n"), profile)
    core = _email_core(text, sender, campaign)
    # Every email carries the profile link, which click tracking also needs.
    if profile and profile not in core:
        core = f"{core}\n\n{brand_info(campaign)['intro']}\n{profile}"
    return f"{core}\n\nBest regards,"


def _fallback_email(lead: dict, campaign: dict, company: str) -> str:
    author = _text((lead.get("lead") or {}).get("name") or (lead.get("post") or {}).get("author_name"))
    template = _text(campaign.get("message_template")) or (
        "Hello {{business_name}},\n\nI read your recent LinkedIn post and would like to discuss "
        "a potential collaboration."
    )
    return template.replace("{{business_name}}", company or author or "there").replace("{{city}}", "")


def generate_linkedin_email(lead: dict, campaign: dict, website: str, company: str, step: int):
    """Write one outreach email. Returns (subject, body, ai_status, ai_error)."""
    default_subject = _text(campaign.get("message_subject")) or "Business enquiry"
    previous = _text(lead.get("email_message"))
    saved_subject = _text(lead.get("email_subject"))
    if step <= 1 and previous and saved_subject and lead.get("email_ai_status") in ("generated", "reused"):
        # An earlier attempt wrote this email but could not send it.
        return saved_subject, with_sign_off(previous, campaign.get("sender_name"), campaign), "reused", ""

    notes = ""
    brand = campaign_brand(campaign)
    profile = _profile_url(campaign)

    def history_text(message):
        # Earlier messages may hold a typed signature that Gemini would copy.
        return _email_core(without_profile_link(_text(message), profile), campaign.get("sender_name"), campaign)

    if step > 1:
        notes = (
            f"\nThis is follow-up email {step} of {campaign_max_emails(campaign)}. "
            "For this email, these rules replace any conflicting campaign instruction:\n"
            "- Write 40-70 words. Do not repeat the full original pitch.\n"
            "- Mention briefly that you emailed earlier. Do not claim they replied.\n"
            "- Keep one CTA, the sign-off, and the required output format.\n"
            f"Previous email:\n{history_text(previous) or '(not available)'}\n"
        )
    elif lead.get("form_submit_status") in ("confirmed", "attempted", "submitted") and _text(lead.get("generated_message")):
        notes = (
            "\nSubmission history: this message was already sent through the company's contact form. "
            f"Do not repeat its wording:\n{history_text(lead.get('generated_message'))}\n"
        )
    link_rule = f"- Include this exact link once, before the sign-off: {profile}\n" if profile else ""
    prompt = f"""
Write an outreach email for this LinkedIn lead.

{outreach_context(lead, campaign, website, company, for_email=True)}

Personalize from the post first. Use the website only as supporting context.

Follow these campaign instructions exactly:
{apply_company_profile_url(email_prompt(campaign.get("email_ai_prompt"), brand, brand_info(campaign)), profile)}
Configured {brand_info(campaign)["label"]} company profile URL: {profile or "(unavailable)"}
{notes}
{final_check(campaign)}
{link_rule}- End the email with "Best regards," on its own line. Write nothing after it: no name, title, company, phone, email, or website. The email signature is added automatically. This overrides any conflicting campaign instruction.
"""
    try:
        subject, body = split_email(plain_text(_gemini_generate(prompt, tools=website_tools(website))))
        if not body:
            raise RuntimeError("Gemini returned an empty email.")
        status, error = "generated", ""
    except Exception as exc:
        subject, body = "", _fallback_email(lead, campaign, company)
        status, error = "fallback_error", f"{type(exc).__name__}: {str(exc)[:220]}"
    if step > 1:
        # Follow-ups keep the first email's subject.
        history = lead.get("email_history") or [{}]
        subject = saved_subject or _text(history[-1].get("subject"))
    return subject or default_subject, with_sign_off(body[:5000], campaign.get("sender_name"), campaign), status, error


def _email_enabled(campaign: dict) -> bool:
    return bool(campaign.get("email_fallback_enabled") and campaign.get("authorized_email_outreach"))


def maybe_queue_email_outreach(lead_id: str, campaign_id: str) -> bool:
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if not _email_enabled(campaign):
        return False
    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        return False
    lead = linkedin_leads.find_one({"_id": lead_id}, {"relevance": 1, "email_status": 1, "email_step": 1, "email_bounce_reason": 1, "noise_status": 1}) or {}
    if lead.get("noise_status") == "noise":
        return False
    if lead.get("relevance") == "not_relevant":
        _save_email(lead_id, {
            "email_status": "skipped",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "Lead was marked not relevant, so no email was sent.",
        })
        return False

    if lead.get("email_status") == "bounced" or lead.get("email_bounce_reason"):
        return False

    claimed = linkedin_leads.find_one_and_update(
        {"_id": lead_id, "email_status": {"$nin": ["queued", "sending", "sent", "bounced"]}},
        {"$set": {
            "email_status": "queued",
            "email_error": "",
            "email_sequence_active": False,
            "updated_at": _now(),
        }},
    )
    if not claimed:
        return False
    from ..tasks import email_linkedin_lead_task
    try:
        email_linkedin_lead_task.apply_async(args=[str(lead_id), str(campaign_id)], queue="discovery")
    except Exception as exc:
        logger.exception("Could not queue LinkedIn outreach email for lead %s", lead_id)
        _save_email(lead_id, {
            "email_status": "failed",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": f"Could not queue email: {str(exc)[:200]}",
        })
        return False
    logger.info("LinkedIn campaign %s queued outreach email for lead %s", campaign_id, lead_id)
    return True


def maybe_queue_email_fallback(lead_id: str, campaign_id: str, form_status: str = "", form_message: str = "") -> bool:
    """Queue email for every lead. Form-fill status is ignored."""
    return maybe_queue_email_outreach(lead_id, campaign_id)


def pending_email_leads(campaign_id: str) -> list[dict]:
    leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
    pending = []
    for lead in leads:
        status = lead.get("email_status")
        if status in ("queued", "sending", "sent", "stopped", "skipped", "bounced"):
            continue
        if int(lead.get("email_step") or 0) >= 1:
            continue
        pending.append(lead)
    return pending


def start_email_outreach(campaign_id: str) -> bool:
    """Queue first-touch emails for leads that have not been emailed yet."""
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if not _email_enabled(campaign):
        return False
    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        return False
    pending = pending_email_leads(campaign_id)
    missing = []
    for lead in pending:
        if stored_other_info_email(lead):
            continue
        missing.append(_ensure_outreach_target(str(lead["_id"]), lead))
    if missing:
        fill_and_save_missing_contacts(missing)
        pending = pending_email_leads(campaign_id)
    queued = 0
    for lead in pending:
        if maybe_queue_email_outreach(str(lead["_id"]), campaign_id):
            queued += 1
    if queued:
        logger.info("LinkedIn campaign %s queued %d outreach emails", campaign_id, queued)
    return queued > 0


def stop_email_sequences(campaign_id: str, reason: str):
    now = _now()
    linkedin_leads.update_many(
        visible({
            "campaign_id": campaign_id,
            "$or": [
                {"email_sequence_active": True},
                {"email_status": {"$in": ["queued", "sending"]}},
            ],
        }),
        {"$set": {
            "email_sequence_active": False,
            "email_status": "stopped",
            "next_email_at": None,
            "email_error": reason,
            "updated_at": now,
        }},
    )


def _save_email(lead_id: str, result: dict):
    fields = {k: v for k, v in result.items() if k in EMAIL_FIELDS}
    fields["updated_at"] = _now()
    linkedin_leads.update_one({"_id": lead_id}, {"$set": fields})


def _ensure_outreach_target(lead_id: str, lead: dict) -> dict:
    if lead.get("outreach_website") or lead.get("outreach_company"):
        return lead
    resolved = resolve_company_and_website(lead)
    website = resolved.get("outreach_website") or ""
    linkedin_leads.update_one({"_id": lead_id}, {"$set": {
        "outreach_company": resolved.get("outreach_company"),
        "company_source": resolved.get("company_source"),
        "outreach_website": website or None,
        "website_source": resolved.get("website_source"),
        "updated_at": _now(),
        **({"website": website} if website else {}),
    }})
    return linkedin_leads.find_one({"_id": lead_id}) or lead


def process_linkedin_lead_email(lead_id: str, campaign_id: str) -> dict:
    from ..mailer import send_linkedin_outreach_email, smtp_configured

    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    lead = linkedin_leads.find_one({"_id": lead_id})
    if not lead:
        return {"email_status": "failed", "email_error": "Lead was not found."}
    if lead.get("noise_status") == "noise":
        return {"status": "noise"}

    claimed = linkedin_leads.find_one_and_update(
        {"_id": lead_id, "email_status": "queued"},
        {"$set": {"email_status": "sending", "updated_at": _now()}},
    )
    if not claimed:
        return {"status": "already_claimed"}
    lead = linkedin_leads.find_one({"_id": lead_id}) or lead
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or campaign

    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        result = {
            "email_status": "stopped",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "Campaign was cancelled before this email was sent.",
        }
        _save_email(lead_id, result)
        return result

    if not _email_enabled(campaign):
        result = {
            "email_status": "skipped",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "Email outreach is not enabled for this campaign.",
        }
        _save_email(lead_id, result)
        return result

    if lead.get("relevance") == "not_relevant":
        result = {
            "email_status": "skipped",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "Lead was marked not relevant, so no email was sent.",
        }
        _save_email(lead_id, result)
        return result

    if lead.get("email_status") == "bounced" or lead.get("email_bounce_reason"):
        result = {
            "email_status": "bounced",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": lead.get("email_error") or "The previous email bounced, so follow-ups were stopped.",
        }
        _save_email(lead_id, result)
        return result

    if not smtp_configured():
        result = {
            "email_status": "failed",
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "SMTP is not configured.",
        }
        _save_email(lead_id, result)
        return result

    lead = _ensure_outreach_target(lead_id, lead)
    recipient = _text(lead.get("email_to")).lower()
    source = _text(lead.get("email_source"))
    if not recipient:
        resolved = resolve_recipient_email(lead)
        recipient = _text(resolved.get("email")).lower()
        source = _text(resolved.get("source"))

    if not recipient:
        result = {
            "email_status": "no_email",
            "email_to": "",
            "email_source": source,
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": "No public email was found in Other information, the LinkedIn post, the company website, or the email lookup actors.",
        }
        _save_email(lead_id, result)
        return result

    step = int(lead.get("email_step") or 0) + 1
    if step == 1:
        previous = find_previous_linkedin_email(campaign_id, recipient, exclude_id=lead_id)
        if previous:
            result = {
                "email_status": "skipped",
                "email_to": recipient,
                "email_source": source,
                "email_sequence_active": False,
                "next_email_at": None,
                "email_error": "This email address was already contacted in this campaign.",
            }
            _save_email(lead_id, result)
            return result

    # A lead keeps the sequence it started with, even if the campaign is edited later.
    if lead.get("email_follow_up_days") is not None:
        campaign = {**campaign, "email_follow_up_days": lead["email_follow_up_days"]}

    from .industry import classify_linkedin_lead

    lead = classify_linkedin_lead(lead)
    website = _text(lead.get("outreach_website") or known_website(lead))
    company = _text(lead.get("outreach_company") or profile_company(lead))
    subject, message, ai_status, ai_error = generate_linkedin_email(
        lead, campaign, website, company, step,
    )

    from ..email_tracking import new_track_token, tracking_enabled

    track_token = new_track_token() if tracking_enabled() else ""
    if not track_token:
        logger.warning(
            "PUBLIC_BASE_URL is not set; LinkedIn outreach email for lead %s will be sent without open or click tracking.",
            lead_id,
        )
    profile_url = _profile_url(campaign)
    signature = {} if is_socialchamps(campaign) else {"signature": brand_signature(campaign)}
    history = list(lead.get("email_history") or [])
    in_reply_to, references = thread_headers(history)
    if step > 1 and not in_reply_to:
        from .bounces import recover_thread_ids
        recovered = recover_thread_ids(recipient)
        if recovered:
            in_reply_to, references = recovered[-1], " ".join(recovered)
            if history:
                history[-1]["message_id"] = history[-1].get("message_id") or recovered[-1]
    subject = thread_subject(subject, step)
    message_id = ""
    try:
        message_id = send_linkedin_outreach_email(
            recipient, subject, message, reply_to=_text(campaign.get("sender_email")),
            track_token=track_token, profile_url=profile_url,
            in_reply_to=in_reply_to, references=references, **signature,
        ) or ""
    except Exception as exc:
        result = {
            "email_status": "failed",
            "email_to": recipient,
            "email_source": source,
            "email_subject": subject,
            "email_message": message,
            "email_ai_status": ai_status,
            "email_ai_error": ai_error,
            "email_sequence_active": False,
            "next_email_at": None,
            "email_error": f"{type(exc).__name__}: {str(exc)[:220]}",
        }
        _save_email(lead_id, result)
        return result

    now = _now()
    intervals = campaign_follow_up_days(campaign)
    nxt = next_email_at(now, step, intervals)
    history.append({
        "step": step,
        "sent_at": now,
        "to": recipient,
        "subject": subject,
        "status": "sent",
        "message_id": message_id,
        **({
            "track_token": track_token,
            "profile_url": profile_url,
            "open_count": 0,
            "profile_click_count": 0,
        } if track_token else {}),
    })
    result = {
        "email_status": "sent",
        "email_to": recipient,
        "email_source": source,
        "email_subject": subject,
        "email_message": message,
        "email_step": step,
        "email_sent_at": now,
        "email_error": "",
        "email_ai_status": ai_status,
        "email_ai_error": ai_error,
        "email_history": history[-20:],
        "email_follow_up_days": intervals,
        "email_sequence_active": bool(nxt),
        "next_email_at": nxt,
        "email_track_token": track_token or None,
        "email_profile_url": profile_url or None,
    }
    _save_email(lead_id, result)
    logger.info(
        "LinkedIn campaign %s sent email %s/%s to %s for lead %s",
        campaign_id, step, campaign_max_emails(campaign), recipient, lead_id,
    )
    return result
