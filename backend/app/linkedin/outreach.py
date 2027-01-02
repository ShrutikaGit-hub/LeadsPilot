"""AI website resolution and contact-form filling for LinkedIn leads.

Runs after a LinkedIn campaign finishes collecting and enriching posts.
The company named in the post takes priority over the author's profile company.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

from ..config import GEMINI_API_KEY, GEMINI_MODEL
from ..db import linkedin_campaigns, linkedin_leads
from ..services import (
    crawl_website,
    generate_personalized_message,
    qualify_contact_form,
    site_key,
    submit_contact_form,
)
from .brands import SOCIOCREATOR, brand_info, campaign_brand, is_socialchamps, lead_filter
from .dedupe import visible
from .form_tracking import TRACKING_FIELDS, finish_form_message, prepare_form_message
from .urls import is_linkedin_url

logger = logging.getLogger("leadpilot.linkedin.outreach")

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
BARE_DOMAIN_RE = re.compile(
    r"(?<![@\w./])(?:www\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}(?:/[^\s<>\"')\]]*)?",
    re.I,
)
COMPANY_SUFFIX_RE = re.compile(
    r"\b(incorporated|corporation|company|limited|private|pvt|ltd|llc|llp|inc|plc|gmbh|co)\b\.?",
    re.I,
)
SKIP_WEBSITE_HOSTS = (
    "linkedin.com", "lnkd.in", "facebook.com", "fb.com", "instagram.com", "twitter.com",
    "x.com", "youtube.com", "youtu.be", "tiktok.com", "google.com", "goo.gl", "bit.ly",
    "wa.me", "whatsapp.com", "t.me", "medium.com",
)
TERMINAL_FORM_STATUSES = (
    "confirmed", "attempted", "submitted", "skipped", "failed", "no_form",
    "no_website", "needs_review", "already_submitted", "timeout",
)
PENDING_FORM_STATUSES = (None, "", "not_requested", "queued")
FORM_FILL_FIELDS = (
    "form_submit_status", "form_submit_message", "submit_page_message",
    "form_qualification_status", "form_qualification_detail", "form_detected_url",
    "captcha_detected", "generated_message", "ai_message_status", "ai_message_error",
    "outreach_company", "outreach_website", "website_source", "company_source",
    "submission_state", "form_fields_filled", "form_fields_missing", "site_key",
    "submission_started_at", "submission_completed_at",
    *TRACKING_FIELDS,
)


def _now():
    return datetime.now(timezone.utc)


def _text(value) -> str:
    return str(value or "").strip()


def normalize_company_name(value: str) -> str:
    text = COMPANY_SUFFIX_RE.sub(" ", _text(value).lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def companies_match(left: str, right: str) -> bool:
    a, b = normalize_company_name(left), normalize_company_name(right)
    if not a or not b:
        return False
    return a == b or a in b or b in a


def companies_differ(post_company: str, profile_company: str) -> bool:
    return bool(normalize_company_name(post_company) and normalize_company_name(profile_company)
                and not companies_match(post_company, profile_company))


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def is_usable_website(url: str) -> bool:
    website = normalize_website(url)
    if not website:
        return False
    host = _host(website)
    if not host or "." not in host:
        return False
    return not any(host == skip or host.endswith("." + skip) for skip in SKIP_WEBSITE_HOSTS)


def normalize_website(value: str) -> str:
    text = _text(value).rstrip(".,);]")
    if not text or is_linkedin_url(text):
        return ""
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or "." not in host:
        return ""
    path = parsed.path or ""
    cleaned = f"{parsed.scheme}://{host}{path}".rstrip("/")
    return cleaned


def extract_urls_from_text(text: str) -> list[str]:
    found = []
    seen = set()
    blob = text or ""
    for match in URL_RE.findall(blob) + BARE_DOMAIN_RE.findall(blob):
        website = normalize_website(match)
        if not website or not is_usable_website(website):
            continue
        key = site_key(website) or website.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(website)
    return found


def profile_company(lead: dict) -> str:
    info = lead.get("lead") or {}
    enrichment = lead.get("enrichment") or {}
    return _text(info.get("company") or enrichment.get("company_name") or lead.get("company"))


def known_website(lead: dict) -> str:
    enrichment = lead.get("enrichment") or {}
    for value in (
        lead.get("outreach_website"),
        lead.get("website"),
        enrichment.get("company_website"),
        (lead.get("post") or {}).get("author_website"),
    ):
        website = normalize_website(value or "")
        if website and is_usable_website(website):
            return website
    return ""


def post_content(lead: dict) -> str:
    return _text(lead.get("post_content") or (lead.get("post") or {}).get("content"))


def parse_ai_json(raw: str) -> dict:
    text = _text(raw)
    if not text:
        return {}
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    blob = fenced.group(1) if fenced else text
    start, end = blob.find("{"), blob.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(blob[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _gemini_generate(prompt: str, tools=None) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    config_kwargs = {"temperature": 0.2}
    if tools:
        config_kwargs["tools"] = tools
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(**config_kwargs),
    )
    return _text(response.text)


def _search_tools():
    from google.genai import types

    try:
        return [types.Tool(google_search=types.GoogleSearch())]
    except Exception:
        return None


def resolve_company_and_website(lead: dict) -> dict:
    """Pick the outreach company and website for one LinkedIn lead.

    Priority:
    1. Company named in the post, even when the profile company is different.
    2. Website already stored on the lead, unless the post names a different company.
    3. A usable URL found in the post content.
    4. Gemini lookup from post content + company name.
    """
    content = post_content(lead)
    profile = profile_company(lead)
    stored_site = known_website(lead)
    post_urls = extract_urls_from_text(content)
    post_company = ""
    ai_website = ""
    ai_error = ""

    if content or profile:
        lookup = lookup_company_from_post(content, profile, stored_site)
        post_company = _text(lookup.get("company_name"))
        ai_website = normalize_website(lookup.get("website") or "")
        if ai_website and not is_usable_website(ai_website):
            ai_website = ""
        ai_error = _text(lookup.get("error"))

    prefer_post = bool(post_company) and (not profile or companies_differ(post_company, profile) or companies_match(post_company, profile))
    outreach_company = post_company or profile
    company_source = "post" if post_company else ("profile" if profile else "")

    website = ""
    website_source = ""
    if post_company and profile and companies_differ(post_company, profile):
        if ai_website:
            website, website_source = ai_website, "ai_post_company"
        elif post_urls:
            website, website_source = post_urls[0], "post_url"
    else:
        if stored_site:
            website, website_source = stored_site, "lead"
        elif post_urls:
            website, website_source = post_urls[0], "post_url"
        elif ai_website:
            website, website_source = ai_website, "ai"

    if website and not _website_reachable(website):
        if ai_website and ai_website != website and _website_reachable(ai_website):
            website, website_source = ai_website, "ai"
        elif post_urls:
            reachable = next((url for url in post_urls if _website_reachable(url)), "")
            if reachable:
                website, website_source = reachable, "post_url"

    return {
        "outreach_company": outreach_company or None,
        "company_source": company_source or None,
        "outreach_website": website or None,
        "website_source": website_source or None,
        "profile_company": profile or None,
        "post_company": post_company or None,
        "prefer_post_company": prefer_post,
        "lookup_error": ai_error or None,
    }


def lookup_company_from_post(content: str, profile_company_name: str, known_site: str = "") -> dict:
    if not GEMINI_API_KEY:
        return {"company_name": "", "website": "", "error": "GEMINI_API_KEY is not configured."}

    prompt = f"""
Identify the company this LinkedIn outreach should target and its official website.

LinkedIn post content:
{content or "(no post content)"}

Author profile company (may be empty or different from the post):
{profile_company_name or "(none)"}

Website already stored on the lead (may be empty or belong to the profile company):
{known_site or "(none)"}

Rules:
- If the post names or clearly refers to a company, that company wins even when the profile company is different.
- If the post does not name a company, use the profile company when available.
- Return the official company website, not a LinkedIn, Facebook, Instagram, X, YouTube, or directory URL.
- If you cannot identify a real official website, leave website empty.
- Do not invent a company that is not supported by the post or profile.

Return ONLY JSON:
{{"company_name": "", "website": "", "company_source": "post"|"profile"|"unknown", "reason": ""}}
"""
    try:
        raw = _gemini_generate(prompt, tools=_search_tools())
    except Exception as first_exc:
        try:
            raw = _gemini_generate(prompt)
        except Exception as exc:
            return {"company_name": "", "website": "", "error": f"{type(exc).__name__}: {str(exc)[:220] or str(first_exc)[:220]}"}
    data = parse_ai_json(raw)
    website = normalize_website(data.get("website") or "")
    if website and not is_usable_website(website):
        website = ""
    source = _text(data.get("company_source")).lower()
    company = _text(data.get("company_name"))
    if source == "profile" and profile_company_name and not company:
        company = profile_company_name
    return {
        "company_name": company,
        "website": website,
        "company_source": source or ("post" if company else "unknown"),
        "reason": _text(data.get("reason")),
        "error": "",
    }


def _website_reachable(url: str) -> bool:
    try:
        crawled = crawl_website(url) or {}
        return crawled.get("crawl_status") == "completed"
    except Exception:
        return False


def outreach_context(lead: dict, campaign: dict, website: str, company: str, for_email: bool = False) -> str:
    """Recipient, post, and sender details given to Gemini with the campaign prompt."""
    info = lead.get("lead") or {}
    post = lead.get("post") or {}
    enrichment = lead.get("enrichment") or {}
    brand = brand_info(campaign)
    details = [
        ("Company to address", company or "(unknown)"),
        ("Company website", website or "(none)"),
        ("Industry category", lead.get("industry_category") or "(unknown)"),
        ("Post author name", info.get("name") or post.get("author_name") or "(unknown)"),
        ("Post author designation", info.get("job_title") or enrichment.get("job_title") or "(unknown)"),
        ("Post author LinkedIn headline", info.get("headline") or post.get("author_headline") or "(unknown)"),
        ("Post author profile company", profile_company(lead) or "(unknown)"),
        ("LinkedIn post content", "\n" + (post_content(lead) or "(no post content)")),
        ("Sender name", campaign.get("sender_name") or ""),
        ("Sender company", brand["company"]),
        ("Sender website", brand["website"]),
        ("Sender email", campaign.get("sender_email") or ""),
        ("Lead relevance", lead.get("relevance") or "unmarked"),
        ("Previous form status", lead.get("form_submit_status") or "not_requested"),
        ("Previous email status", lead.get("email_status") or "not_requested"),
        ("Previous email step", str(lead.get("email_step") or 0)),
        ("Previous email subject", lead.get("email_subject") or "(none)"),
    ]
    if for_email:
        # The email signature is added later, so Gemini is not shown details to copy into one.
        details = [d for d in details if d[0] not in ("Sender name", "Sender website", "Sender email")]
    elif lead.get("form_submit_status") in ("confirmed", "attempted", "submitted") and lead.get("generated_message"):
        details.append(("Previous form message", lead.get("generated_message")))
    return "\n".join(f"{label}: {value}" for label, value in details)


# Repeated after the campaign prompt because Gemini tends to miss these rules in long prompts.
FINAL_CHECK = """Before returning, check that:
- The text is plain text with no Markdown. Write links as bare https:// URLs.
- SocialChamps Media Pvt. Ltd. is the only brand in the message. Do not mention GoVISIBLE, SocioCreator, or govisible.ai.
- Use only these company credentials: established 2011, 15+ years, 1,200+ brands across 20+ countries, 80+ professionals, 180+ years of cumulative team experience.
- It only offers services listed in the campaign instructions. If the post asks for something that is not listed, do not say or imply that the sender provides it. Offer the closest listed service instead."""

SOCIOCREATOR_FINAL_CHECK = """Before returning, check that:
- The text is plain text with no Markdown. Write links as bare https:// URLs.
- SocioCreator is the only brand in the message. Do not mention SocialChamps, GoVISIBLE, or govisible.ai.
- Use only credentials and statistics stated in the campaign instructions. If none are stated, use none.
- It only offers capabilities listed in the campaign instructions. If the post asks for something that is not listed, do not say or imply that the sender provides it."""


def final_check(campaign: dict) -> str:
    if is_socialchamps(campaign):
        return FINAL_CHECK
    if campaign_brand(campaign) == SOCIOCREATOR:
        return SOCIOCREATOR_FINAL_CHECK
    return SOCIOCREATOR_FINAL_CHECK.replace(
        "SocioCreator is the only brand in the message. Do not mention SocialChamps, GoVISIBLE, or govisible.ai.",
        f"{brand_info(campaign)['label']} is the only brand in the message. Do not mention any other sender brand.")


def plain_text(text: str) -> str:
    """Turn Markdown links and bold into plain text, since forms and emails show them literally."""
    def link(match):
        label, url = match.group(1).strip(), match.group(2)
        same = label.rstrip("/").lower() in (url.rstrip("/").lower(), _host(url))
        return url if same else f"{label} ({url})"

    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", link, text or "")
    return re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text).strip()


def website_tools(website: str):
    if not website:
        return None
    from google.genai import types
    return [types.Tool(url_context=types.UrlContext())]


def generate_linkedin_message(lead: dict, campaign: dict, website: str, company: str) -> tuple[str, str, str]:
    """Write the contact-form message. Emails use generate_linkedin_email."""
    from ..default_linkedin_ai_prompt import form_prompt

    sender = {
        "name": campaign.get("sender_name") or "",
        "email": campaign.get("sender_email") or "",
        "phone": campaign.get("sender_phone") or "",
        "company": campaign.get("sender_company") or "",
        "website": campaign.get("sender_website") or "",
    }
    subject = campaign.get("message_subject") or "Business enquiry"
    template = campaign.get("message_template") or ""
    ai_prompt = form_prompt(campaign.get("ai_prompt"), campaign_brand(campaign), brand_info(campaign))
    author = _text((lead.get("lead") or {}).get("name") or (lead.get("post") or {}).get("author_name"))
    fallback_name = company or author or "your team"

    if not GEMINI_API_KEY:
        message, status, error = generate_personalized_message(
            website_url=website,
            business_name=fallback_name,
            city="",
            sender=sender,
            fallback_template=template,
            subject=subject,
            ai_prompt=ai_prompt,
        )
        return message, status, error

    prompt = f"""
Write the outreach message for this LinkedIn lead. It will be submitted through the company's website contact form.

{outreach_context(lead, campaign, website, company)}
Message subject (for context only, do not include in output): {subject}

Personalize from the post first. Use the website only as supporting context.

Follow these campaign instructions exactly:
{ai_prompt}

{final_check(campaign)}
- End with the call to action. Leave out the sign-off, signature, company profile link, and all other links; the link and signature are added automatically. This overrides any conflicting campaign instruction.
"""
    try:
        message = plain_text(_gemini_generate(prompt, tools=website_tools(website)))
        if not message:
            raise RuntimeError("Gemini returned an empty message.")
        return message[:3000], "generated", ""
    except Exception as exc:
        fallback = (template or
                    "Hello {{business_name}} team,\n\nI read your recent LinkedIn post and would like to discuss a potential collaboration.\n\nRegards")
        fallback = fallback.replace("{{business_name}}", fallback_name).replace("{{city}}", "")
        return fallback, "fallback_error", f"{type(exc).__name__}: {str(exc)[:220]}"


def pending_form_leads(campaign_id: str) -> list[dict]:
    leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
    pending = []
    for lead in leads:
        status = lead.get("form_submit_status")
        state = lead.get("submission_state")
        if state == "done" or status in TERMINAL_FORM_STATUSES:
            continue
        pending.append(lead)
    return pending


def queue_released_lead_form(lead: dict, campaign_id: str) -> bool:
    """Queue form filling for one lead released from noise."""
    from ..tasks import submit_linkedin_lead_task

    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if not campaign.get("form_fill_enabled") or not campaign.get("authorized_outreach"):
        return False
    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        return False
    if lead.get("submission_state") in ("queued", "processing", "done"):
        return False
    now = _now()
    # Join a batch in progress, or start a new one when the campaign is idle.
    joined = linkedin_campaigns.update_one(
        {"_id": campaign_id, "status": "processing_submissions"},
        {"$inc": {"submission_total": 1}, "$set": {"updated_at": now}},
    ).modified_count
    if not joined and not linkedin_campaigns.update_one(
        {"_id": campaign_id, "status": {"$in": ["completed", "scheduled"]}},
        {"$set": {"status": "processing_submissions", "submission_total": 1, "submission_completed": 0,
                  "released_batch_only": True, "updated_at": now, "error": ""}},
    ).modified_count:
        return False  # A run in progress, or the next one, picks the lead up.
    linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {
        "submission_state": "queued",
        "form_submit_status": "queued",
        "form_submit_message": "Waiting to fill the company contact form.",
        "released_batch_pending": True,
        "updated_at": now,
    }})
    try:
        submit_linkedin_lead_task.apply_async(args=[str(lead["_id"]), campaign_id], queue="browser")
    except Exception as exc:
        logger.exception("Could not queue LinkedIn form fill for lead %s", lead["_id"])
        _complete_lead(str(lead["_id"]), campaign_id, {
            "form_submit_status": "failed",
            "form_submit_message": f"Could not queue form filling: {str(exc)[:200]}",
            "ai_message_status": "not_generated",
        })
        return False
    return True


def start_form_filling(campaign_id: str) -> bool:
    """Queue form filling for unfinished leads. Returns True when work was queued."""
    from ..tasks import submit_linkedin_lead_task

    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if not campaign.get("form_fill_enabled") or not campaign.get("authorized_outreach"):
        return False
    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        return False

    pending = pending_form_leads(campaign_id)
    if not pending:
        linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "completed",
            "completed_at": _now(),
            "error": "",
            "updated_at": _now(),
        }})
        return False

    now = _now()
    linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {
        "status": "processing_submissions",
        "submission_total": len(pending),
        "submission_completed": 0,
        "released_batch_only": False,
        "updated_at": now,
        "error": "",
    }})
    queued = 0
    for lead in pending:
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {
            "submission_state": "queued",
            "form_submit_status": "queued",
            "form_submit_message": "Waiting to fill the company contact form.",
            "updated_at": now,
        }})
        try:
            submit_linkedin_lead_task.apply_async(args=[str(lead["_id"]), campaign_id], queue="browser")
            queued += 1
        except Exception as exc:
            logger.exception("Could not queue LinkedIn form fill for lead %s", lead["_id"])
            _complete_lead(str(lead["_id"]), campaign_id, {
                "form_submit_status": "failed",
                "form_submit_message": f"Could not queue form filling: {str(exc)[:200]}",
                "ai_message_status": "not_generated",
            })
    if not queued:
        finalize_form_filling(campaign_id)
        return False
    logger.info("LinkedIn campaign %s queued %d contact-form fills", campaign_id, queued)
    return True


def finalize_form_filling(campaign_id: str):
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    if not campaign or campaign.get("status") in ("failed", "cancelled"):
        return
    total = int(campaign.get("submission_total") or 0)
    done = int(campaign.get("submission_completed") or 0)
    if campaign.get("status") == "processing_submissions" and done >= total:
        from .contact_lookup import fill_and_save_missing_contacts, stored_other_info_email
        from .dedupe import visible
        from .email_outreach import maybe_queue_email_outreach, pending_email_leads, start_email_outreach

        # A batch started by releasing noise leads must not contact other leads.
        released_only = bool(campaign.get("released_batch_only"))
        scope = {"campaign_id": campaign_id, **({"released_batch_pending": True} if released_only else {})}
        leads = list(linkedin_leads.find(visible(scope)))
        missing = [lead for lead in leads if not stored_other_info_email(lead)]
        if missing:
            fill_and_save_missing_contacts(missing)
        if released_only:
            for lead in pending_email_leads(campaign_id):
                if lead.get("released_batch_pending"):
                    maybe_queue_email_outreach(str(lead["_id"]), campaign_id)
        else:
            start_email_outreach(campaign_id)
        linkedin_leads.update_many({"campaign_id": campaign_id, "released_batch_pending": True},
                                   {"$unset": {"released_batch_pending": ""}})
        linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "completed",
            "completed_at": _now(),
            "error": "",
            "updated_at": _now(),
        }})


def _complete_lead(lead_id: str, campaign_id: str, result: dict):
    existing = linkedin_leads.find_one({"_id": lead_id}, {"submission_state": 1}) or {}
    already_done = existing.get("submission_state") == "done"
    fields = {k: v for k, v in result.items() if k in FORM_FILL_FIELDS or k in (
        "form_qualification_status", "form_qualification_detail", "form_pages_checked",
        "qualified_form_count", "has_contact_form", "contact_page",
    )}
    fields.update({
        "submission_state": "done",
        "submission_completed_at": _now(),
        "updated_at": _now(),
    })
    if result.get("outreach_website"):
        fields["site_key"] = site_key(result["outreach_website"])
        fields["website"] = result["outreach_website"]
    linkedin_leads.update_one({"_id": lead_id}, {"$set": fields})
    if not already_done:
        linkedin_campaigns.update_one({"_id": campaign_id}, {"$inc": {"submission_completed": 1}})
    finalize_form_filling(campaign_id)


def find_previous_linkedin_submission(website: str, exclude_id=None, brand: str = "") -> Optional[dict]:
    key = site_key(website)
    if not key:
        return None
    query = {
        "form_submit_status": {"$in": ["confirmed", "attempted", "submitted"]},
        "site_key": key,
    }
    if exclude_id:
        query["_id"] = {"$ne": exclude_id}
    if brand:
        # Each brand may contact the same website once.
        query.update(lead_filter(brand, linkedin_campaigns))
    return linkedin_leads.find_one(query, sort=[("submission_completed_at", -1)])


def skip_remaining_form_fills(campaign_id: str, reason: str):
    now = _now()
    linkedin_leads.update_many(
        visible({
            "campaign_id": campaign_id,
            "submission_state": {"$in": ["queued", "processing"]},
        }),
        {"$set": {
            "submission_state": "done",
            "form_submit_status": "skipped",
            "form_submit_message": reason,
            "updated_at": now,
        }},
    )
    from .email_outreach import stop_email_sequences
    stop_email_sequences(campaign_id, reason)


def process_linkedin_lead_form(lead_id: str, campaign_id: str) -> dict:
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    lead = linkedin_leads.find_one({"_id": lead_id})
    if not lead:
        return {"form_submit_status": "failed", "form_submit_message": "Lead was not found."}
    if lead.get("noise_status") == "noise":
        return {"status": "noise"}

    if campaign.get("status") == "cancelled" or campaign.get("cancel_requested"):
        result = {
            "form_submit_status": "skipped",
            "form_submit_message": "Campaign was cancelled before this form was filled.",
            "ai_message_status": "not_generated",
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    if not campaign.get("authorized_outreach"):
        result = {
            "form_submit_status": "skipped",
            "form_submit_message": "Campaign authorization was not confirmed.",
            "ai_message_status": "not_generated",
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    if lead.get("relevance") == "not_relevant":
        result = {
            "form_submit_status": "skipped",
            "form_submit_message": "Lead was marked not relevant, so no contact form was filled.",
            "ai_message_status": "not_generated",
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    claimed = linkedin_leads.find_one_and_update(
        {"_id": lead_id, "submission_state": {"$nin": ["processing", "done"]}},
        {"$set": {
            "submission_state": "processing",
            "form_submit_status": "queued",
            "form_submit_message": "Resolving company website and contact form.",
            "submission_started_at": _now(),
            "updated_at": _now(),
        }},
    )
    if not claimed:
        return {"status": "already_claimed"}
    lead = linkedin_leads.find_one({"_id": lead_id}) or lead

    resolved = resolve_company_and_website(lead)
    website = resolved.get("outreach_website") or ""
    company = resolved.get("outreach_company") or profile_company(lead) or _text((lead.get("lead") or {}).get("name"))
    linkedin_leads.update_one({"_id": lead_id}, {"$set": {
        "outreach_company": resolved.get("outreach_company"),
        "company_source": resolved.get("company_source"),
        "outreach_website": website or None,
        "website_source": resolved.get("website_source"),
        "updated_at": _now(),
        **({"website": website} if website else {}),
    }})
    from .industry import classify_linkedin_lead
    lead = classify_linkedin_lead(linkedin_leads.find_one({"_id": lead_id}) or lead)

    if not website:
        result = {
            **resolved,
            "form_qualification_status": "not_qualified",
            "form_qualification_detail": "No company website was available from the lead, the post, or AI lookup.",
            "form_submit_status": "no_website",
            "form_submit_message": "No company website was found, so no contact form was filled.",
            "ai_message_status": "not_generated",
            "generated_message": "",
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    previous = find_previous_linkedin_submission(website, exclude_id=lead_id, brand=campaign_brand(campaign))
    if previous:
        result = {
            **resolved,
            "form_submit_status": "skipped",
            "form_submit_message": (
                f"This website was already submitted earlier "
                f"(status: {previous.get('form_submit_status')})."
            ),
            "generated_message": previous.get("generated_message") or "",
            "ai_message_status": previous.get("ai_message_status") or "not_generated",
            "outreach_website": website,
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    qualification = qualify_contact_form(website)
    found_on = qualification.get("form_page_url") or website
    if qualification.get("form_qualification_status") != "qualified":
        status = qualification.get("form_qualification_status")
        submit_status = (
            "skipped" if status == "captcha_manual_review"
            else "needs_review" if status == "inspection_error"
            else "failed" if status == "site_unreachable"
            else "no_form"
        )
        result = {
            **resolved,
            **qualification,
            "form_detected_url": found_on,
            "form_submit_status": submit_status,
            "form_submit_message": qualification.get("form_qualification_detail") or "No contact form was filled.",
            "ai_message_status": "not_generated",
            "generated_message": "",
            "outreach_website": website,
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    message, ai_status, ai_error = generate_linkedin_message(lead, campaign, website, company)
    sender = {
        "name": campaign.get("sender_name") or "",
        "email": campaign.get("sender_email") or "",
        "phone": campaign.get("sender_phone") or "",
        "company": campaign.get("sender_company") or "",
        "website": campaign.get("sender_website") or "",
    }
    prepared = prepare_form_message(lead, campaign, message)
    message = prepared["stored"]
    submit = submit_contact_form(
        found_on, sender, prepared["submitted"], campaign.get("message_subject") or "Business enquiry",
        qualification=qualification, fit_message=prepared["fit"],
    )
    finish_form_message(lead_id, prepared)
    result = {
        **resolved,
        **qualification,
        **submit,
        "form_detected_url": found_on,
        "generated_message": message,
        "ai_message_status": ai_status,
        "ai_message_error": ai_error,
        "outreach_website": website,
        "outreach_company": company,
    }
    _complete_lead(lead_id, campaign_id, result)
    return result
