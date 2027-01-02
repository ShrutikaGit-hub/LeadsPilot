"""Industry categorization for LinkedIn leads.

The category comes ONLY from the content of the company website. Never use the
LinkedIn post, the author's profile, the company name, or web search. A lead
without a website keeps an empty category.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..config import CRAWL_TIMEOUT_SECONDS, GEMINI_API_KEY, GEMINI_MODEL
from ..db import linkedin_campaigns, linkedin_industry_cache, linkedin_leads
from ..services import site_key
from .dedupe import visible
from .outreach import known_website, parse_ai_json

logger = logging.getLogger("leadpilot.linkedin.industry")

# Raising this makes older results and cached websites get classified again.
CLASSIFIER_VERSION = 3
CONFIDENT = 0.7
MIN_SITE_TEXT = 300
QUOTA_COOLDOWN_SECONDS = 60
RETRY_INTERVAL_SECONDS = 1800
RETRY_AFTER = timedelta(minutes=25)
BATCH_PAUSE_SECONDS = 1.0

INDUSTRY_CATEGORIES = (
    {"id": 1, "label": "E-commerce & D2C Retail", "includes": "Online stores, consumer and FMCG brands, packaged food and beverages, alcohol brands, pet products, fashion, jewellery, beauty products, home goods, and physical retail chains."},
    {"id": 2, "label": "SaaS & Software", "includes": "Companies selling their own B2B/B2C software, mobile apps, cloud platforms, and AI products."},
    {"id": 3, "label": "IT Services & Tech Consulting", "includes": "Managed service providers (MSPs), custom software and web development shops, AI implementation services, cybersecurity, telecom services, and system integrators."},
    {"id": 4, "label": "Healthcare & Wellness", "includes": "Clinics, hospitals, dental practices, aesthetic/cosmetic centers, salons, pharma, medical devices, fitness, and mental health."},
    {"id": 5, "label": "Real Estate & Construction", "includes": "Property developers, residential/commercial brokers, property management, architects, interior designers, and contractors."},
    {"id": 6, "label": "Financial Services & FinTech", "includes": "Banks, wealth management, investment firms, accounting/CPA firms, tax services, insurance, lending, and payment platforms."},
    {"id": 7, "label": "Legal & Professional Services", "includes": "Law firms, management consultants, HR/staffing and recruitment agencies, outsourcing, translation, and specialized B2B advisors."},
    {"id": 8, "label": "Education & EdTech", "includes": "Universities, K–12 schools, coaching institutes, study-abroad consultants, online courses, and corporate training."},
    {"id": 9, "label": "Hospitality, Travel & Food", "includes": "Hotels, resorts, restaurants, cafes, catering, food delivery, airlines, tour operators, and event venues."},
    {"id": 10, "label": "Home & Local Trades", "includes": "Plumbers, electricians, HVAC, solar installers, roofing, landscaping, cleaning, moving services, security guards, and pest control."},
    {"id": 11, "label": "Manufacturing & Industrial", "includes": "Factories, B2B equipment suppliers, automotive parts, packaging, energy, chemicals, agriculture, logistics, freight, warehousing, import/export, and wholesale distributors."},
    {"id": 12, "label": "Automotive & Mobility", "includes": "Vehicle makers, car dealerships, tyres, auto repair, EV infrastructure, fleet management, taxis, chauffeur and executive car services, and rentals."},
    {"id": 13, "label": "Media, Entertainment & Creators", "includes": "Publishing, gaming, sports, events management, production houses, photography, marketing, advertising, PR and design agencies, and creator-economy businesses."},
    {"id": 14, "label": "Non-Profit, Government & Associations", "includes": "NGOs, charities, religious organisations, trade associations, and public-sector initiatives."},
)

CATEGORY_BY_ID = {item["id"]: item for item in INDUSTRY_CATEGORIES}
CATEGORY_BY_LABEL = {item["label"].lower(): item for item in INDUSTRY_CATEGORIES}
INDUSTRY_FIELDS = (
    "industry_category_id",
    "industry_category",
    "industry_confidence",
    "industry_source",
    "industry_status",
    "industry_site_key",
    "industry_error",
    "industry_reason",
    "industry_version",
    "industry_checked_at",
)
_BACKFILL_LOCK = threading.Lock()
_BACKFILL_STARTED = False
_quota_blocked_until = 0.0
_BLOCK_PAGE = re.compile(r"just a moment|access denied|attention required|captcha|are you a robot|403 forbidden|enable javascript", re.I)
_ABOUT_LINK = re.compile(r"about|who-we-are|who we are|our-story|our story|company|what-we-do|what we do", re.I)

# Used only while Gemini is unavailable. These results are never cached.
KEYWORD_RULES = (
    (1, ("add to cart", "d2c", "ecommerce", "e-commerce", "online store", "fashion brand")),
    (2, ("saas", "software platform", "cloud platform", "ai platform")),
    (3, ("managed services", "cybersecurity", "it consulting", "it services", "system integrator", "custom software")),
    (4, ("dental", "dentist", "clinic", "hospital", "physiotherapy", "mental health")),
    (5, ("real estate", "realtor", "property developer", "construction", "architects", "interior design")),
    (6, ("fintech", "insurance", "wealth management", "accounting", "chartered accountants", "lending")),
    (7, ("law firm", "attorney", "solicitors", "staffing", "recruitment", "management consulting")),
    (8, ("university", "edtech", "online courses", "coaching institute", "high school", "corporate training")),
    (9, ("restaurant", "hotel", "resort", "cafe", "tour operator", "event venue")),
    (10, ("plumber", "plumbing", "hvac", "roofing", "landscaping", "pest control", "cleaning services")),
    (11, ("manufacturer", "manufacturing", "factory", "wholesale", "logistics", "freight")),
    (12, ("car dealer", "car dealership", "automotive", "auto repair", "fleet management", "ev charging", "car rental", "chauffeur")),
    (13, ("media agency", "advertising agency", "marketing agency", "production house", "gaming", "publisher")),
    (14, ("ngo", "non-profit", "nonprofit", "charity", "trade association")),
)


class QuotaExceeded(RuntimeError):
    pass


class InvalidReply(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc)


def _text(value) -> str:
    return str(value or "").strip()


def category_options() -> list[dict]:
    return [{"id": item["id"], "label": item["label"]} for item in INDUSTRY_CATEGORIES]


def category_by_id(value) -> dict:
    try:
        category_id = int(value)
    except (TypeError, ValueError):
        return {}
    return CATEGORY_BY_ID.get(category_id) or {}


def category_by_label(value: str) -> dict:
    return CATEGORY_BY_LABEL.get(_text(value).lower()) or {}


def classification_website(lead: dict) -> str:
    return known_website(lead)


def already_classified(lead: dict, key: str) -> bool:
    if lead.get("industry_error") or lead.get("industry_version") != CLASSIFIER_VERSION:
        return False
    if (lead.get("industry_site_key") or "") != (key or ""):
        return False
    return lead.get("industry_status") in ("classified", "uncategorized", "no_website")


def _save_lead_industry(lead_id, fields: dict):
    linkedin_leads.update_one({"_id": lead_id}, {"$set": {**fields, "updated_at": _now()}})


def _fields_from_result(result: dict, key: str, lead: dict | None = None) -> dict:
    category = category_by_id(result.get("category_id")) or category_by_label(result.get("category") or "")
    error = _text(result.get("error"))[:220]
    lead = lead or {}
    if error and not category and lead.get("industry_category_id") and (lead.get("industry_site_key") or "") == key:
        # Keep the earlier category visible until a retry succeeds.
        return {"industry_error": error, "industry_checked_at": _now()}
    return {
        "industry_category_id": category["id"] if category else None,
        "industry_category": category["label"] if category else "",
        "industry_confidence": result.get("confidence"),
        "industry_source": result.get("source") or "",
        "industry_status": "classified" if category else ("failed" if error else (result.get("status") or "uncategorized")),
        "industry_site_key": key,
        "industry_error": error,
        "industry_reason": _text(result.get("reason"))[:300],
        "industry_version": CLASSIFIER_VERSION,
        "industry_checked_at": _now(),
    }


def _cache_get(key: str) -> dict:
    if not key:
        return {}
    return linkedin_industry_cache.find_one({"_id": key}) or {}


def _cache_set(key: str, result: dict):
    if not key:
        return
    linkedin_industry_cache.update_one(
        {"_id": key},
        {"$set": {
            "category_id": result.get("category_id"),
            "category": result.get("category") or "",
            "confidence": result.get("confidence"),
            "reason": result.get("reason") or "",
            "source": result.get("source") or "",
            "status": result.get("status") or "",
            "version": CLASSIFIER_VERSION,
            "error": "",
            "updated_at": _now(),
        }},
        upsert=True,
    )


def _cached_result(key: str) -> dict:
    cached = _cache_get(key)
    if cached.get("version") != CLASSIFIER_VERSION or cached.get("status") != "classified":
        return {}
    return {
        "category_id": cached.get("category_id") or 0,
        "category": cached.get("category") or "",
        "confidence": cached.get("confidence"),
        "reason": cached.get("reason") or "",
        "source": "cache",
        "status": "classified",
        "error": "",
    }


def _page(html: str):
    soup = BeautifulSoup(html[:2_000_000], "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = (soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
            or soup.find("meta", attrs={"property": "og:description"}))
    summary = _text(meta.get("content")) if meta else ""
    links = [(a.get_text(" ", strip=True), a["href"]) for a in soup.find_all("a", href=True)]
    for node in soup(["script", "style", "noscript", "svg", "nav", "footer", "form", "iframe"]):
        node.decompose()
    root = soup.find("main") or soup.body or soup
    return title, summary, " ".join(root.get_text(" ", strip=True).split()), links


def read_website(url: str) -> dict:
    """Read the homepage and, when linked, the About page."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; LeadPilot/1.0; +public business website research)"}
    try:
        with httpx.Client(timeout=min(CRAWL_TIMEOUT_SECONDS, 10), follow_redirects=True, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            title, summary, text, links = _page(resp.text)
            if _BLOCK_PAGE.search(title) or (len(text) < MIN_SITE_TEXT and _BLOCK_PAGE.search(text)):
                return {}
            about = ""
            host = urlparse(str(resp.url)).netloc
            for label, href in links:
                target = urljoin(str(resp.url), href).split("#")[0]
                parsed = urlparse(target)
                if parsed.netloc != host or target.rstrip("/") == str(resp.url).rstrip("/"):
                    continue
                if _ABOUT_LINK.search(f"{label} {parsed.path}"):
                    try:
                        page = client.get(target, timeout=6)
                        if page.status_code < 400:
                            about = _page(page.text)[2]
                    except Exception:
                        pass
                    break
            return {"title": title[:300], "summary": summary[:600], "text": text[:3500], "about": about[:2000]}
    except Exception as exc:
        logger.info("Could not read %s for categorization: %s", url, str(exc)[:120])
        return {}


def _category_list_text() -> str:
    return "\n".join(
        f"{item['id']}. {item['label']}: {item['includes']}"
        for item in INDUSTRY_CATEGORIES
    )


def _classify_prompt(website: str, site: dict) -> str:
    return f"""
You are a business analyst. Identify what the business behind this website does and classify it into one industry category.

Website: {website}
Website title: {site.get("title") or "(none)"}
Website description: {site.get("summary") or "(none)"}
Homepage text: {site.get("text") or "(not provided)"}
About page text: {site.get("about") or "(none)"}

Categories:
{_category_list_text()}

Rules:
- Base the answer only on the content of this website.
- Classify the main business: what it sells or does for its customers.
- The examples in each category are not exhaustive. Pick the closest fit.
- Return category_id 0 if the website cannot be read, is parked or for sale, or does not show what the business does.
- confidence is a number from 0 to 1. reason is one short sentence saying what the company does.

Return ONLY JSON:
{{"category_id": 0, "confidence": 0.0, "reason": ""}}
"""


def _keyword_classify(blob: str) -> dict:
    text = _text(blob).lower()
    if not text:
        return {}
    hits = [cid for cid, terms in KEYWORD_RULES
            if any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) for term in terms)]
    if len(hits) != 1:
        return {}
    category = CATEGORY_BY_ID[hits[0]]
    return {
        "category_id": category["id"],
        "category": category["label"],
        "confidence": 0.5,
        "reason": "",
        "source": "keywords",
        "status": "classified",
        "error": "",
    }


def _is_quota_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return getattr(exc, "code", None) == 429 or "resource_exhausted" in message or "429" in message[:20]


def _is_transient(exc: Exception) -> bool:
    return getattr(exc, "code", None) in (500, 502, 503, 504) or isinstance(exc, (httpx.TransportError, TimeoutError))


def _url_retrieved(response) -> bool:
    """True only when Gemini actually fetched the page, so it cannot guess from the domain."""
    for candidate in getattr(response, "candidates", None) or []:
        meta = getattr(candidate, "url_context_metadata", None)
        for item in getattr(meta, "url_metadata", None) or []:
            if "SUCCESS" in str(getattr(item, "url_retrieval_status", "")):
                return True
    return False


def _generate(prompt: str, tool: str = "") -> str:
    global _quota_blocked_until
    from google import genai
    from google.genai import types

    if time.monotonic() < _quota_blocked_until:
        raise QuotaExceeded("Gemini quota is exhausted; categorization will retry later.")
    client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=45000))
    # No thinking_config: some Gemini models reject thinking_budget=0 with a generic 400.
    config = {"temperature": 0, "max_output_tokens": 2048}
    if tool == "url":
        config["tools"] = [types.Tool(url_context=types.UrlContext())]
    else:
        config["response_mime_type"] = "application/json"
        config["response_schema"] = {
            "type": "object",
            "properties": {
                "category_id": {"type": "integer"},
                "confidence": {"type": "number"},
                "reason": {"type": "string"},
            },
            "required": ["category_id", "confidence", "reason"],
        }
    delays = (5, 15)
    for attempt in range(len(delays) + 1):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL, contents=prompt, config=types.GenerateContentConfig(**config),
            )
            if tool == "url" and not _url_retrieved(response):
                return '{"category_id": 0, "confidence": 0, "reason": "The website could not be read."}'
            return response.text or ""
        except Exception as exc:
            quota = _is_quota_error(exc)
            if not (quota or _is_transient(exc)):
                raise
            if attempt == len(delays):
                if quota:
                    _quota_blocked_until = time.monotonic() + QUOTA_COOLDOWN_SECONDS
                    raise QuotaExceeded(str(exc)) from exc
                raise
            time.sleep(delays[attempt])
    return ""


def _gemini_classify(prompt: str, tool: str = "") -> dict:
    data = {}
    for _ in range(2):
        data = parse_ai_json(_generate(prompt, tool))
        if "category_id" in data:
            break
    else:
        raise InvalidReply("Gemini returned an empty or invalid category.")
    try:
        confidence = float(data.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence > 1:
        confidence /= 100
    category = category_by_id(data.get("category_id"))
    return {
        "category_id": category["id"] if category else 0,
        "category": category["label"] if category else "",
        "confidence": max(0.0, min(confidence, 1.0)),
        "reason": _text(data.get("reason"))[:300],
        "source": f"gemini_{tool or 'text'}",
        "status": "classified" if category else "uncategorized",
        "error": "",
    }


def _confident(result: dict) -> bool:
    return bool(result.get("category_id")) and (result.get("confidence") or 0) >= CONFIDENT


def classify_website(website: str) -> dict:
    key = site_key(website) if website else ""
    if not key:
        return {"status": "no_website", "source": ""}
    cached = _cached_result(key)
    if cached:
        return cached

    site = {}
    try:
        if not GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        if time.monotonic() < _quota_blocked_until:
            raise QuotaExceeded("Gemini quota is exhausted; categorization will retry later.")
        site = read_website(website)
        readable = len(site.get("text") or "") + len(site.get("about") or "") >= MIN_SITE_TEXT
        if readable:
            result = _gemini_classify(_classify_prompt(website, site))
        else:
            prompt = f"{_classify_prompt(website, site)}\nOpen this website and read it first: {website}\n"
            result = _gemini_classify(prompt, "url")
            if not result["category_id"] and (site.get("title") or site.get("summary")):
                result = _gemini_classify(_classify_prompt(website, site))
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:180]}"
        logger.warning("Categorization failed for %s: %s", website, error)
        fallback = _keyword_classify(" ".join([site.get("title") or "", site.get("summary") or ""]))
        if fallback:
            return {**fallback, "error": error}
        return {"category_id": 0, "category": "", "confidence": 0, "source": "", "status": "uncategorized", "error": error}

    if _confident(result):
        _cache_set(key, result)
    return result


def classify_linkedin_lead(lead: dict) -> dict:
    """Classify one LinkedIn lead and persist the industry fields."""
    if not lead or lead.get("noise_status") == "noise":
        return lead
    website = classification_website(lead)
    key = site_key(website) if website else ""
    if already_classified(lead, key):
        return lead
    result = classify_website(website)
    fields = _fields_from_result(result, key, lead)
    if lead.get("_id"):
        _save_lead_industry(lead["_id"], fields)
    return {**lead, **fields}


def classify_leads(leads: list[dict], should_cancel=None) -> int:
    """Classify leads one by one, reusing cached results for repeated websites."""
    classified = 0
    for lead in leads:
        if should_cancel and should_cancel():
            break
        website = classification_website(lead)
        key = site_key(website) if website else ""
        if already_classified(lead, key):
            continue
        needs_call = bool(key) and not _cached_result(key)
        if needs_call and time.monotonic() < _quota_blocked_until:
            logger.warning("Gemini quota exhausted; skipping %s for now.", website)
            continue
        classify_linkedin_lead(lead)
        classified += 1
        if needs_call:
            time.sleep(BATCH_PAUSE_SECONDS)
    return classified


def _awaits_outreach(lead: dict, campaign: dict) -> bool:
    """True when outreach will resolve the company and then classify this lead."""
    if lead.get("relevance") == "not_relevant" or lead.get("outreach_company") or lead.get("outreach_website"):
        return False
    from .outreach import TERMINAL_FORM_STATUSES
    if (campaign.get("form_fill_enabled") and campaign.get("authorized_outreach")
            and lead.get("submission_state") != "done"
            and lead.get("form_submit_status") not in TERMINAL_FORM_STATUSES):
        return True
    return False


def classify_campaign_leads(campaign_id: str, should_cancel=None) -> int:
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    leads = [lead for lead in linkedin_leads.find(visible({"campaign_id": campaign_id}))
             if not _awaits_outreach(lead, campaign)]
    count = classify_leads(leads, should_cancel=should_cancel)
    if count:
        logger.info("LinkedIn campaign %s classified %d leads", campaign_id, count)
    return count


def classify_uncategorized_linkedin_leads(limit: int = 500) -> int:
    # Leave leads in a running campaign to that run, unless the run looks stuck.
    busy = [c["_id"] for c in linkedin_campaigns.find(
        {"status": {"$in": ["pending", "queued", "running", "enriching", "processing_submissions"]},
         "updated_at": {"$gt": _now() - timedelta(hours=3)}}, {"_id": 1})]
    # Clear categories on leads without a website first; this needs no Gemini call.
    for lead in linkedin_leads.find(visible({"industry_category_id": {"$nin": [None, "", 0]}})):
        if not classification_website(lead):
            classify_linkedin_lead(lead)
    query = visible({
        "campaign_id": {"$nin": busy},
        "$and": [
            {"$or": [
                {"industry_version": {"$ne": CLASSIFIER_VERSION}},
                {"industry_error": {"$nin": [None, ""]}},
            ]},
            {"$or": [
                {"industry_checked_at": None},
                {"industry_checked_at": {"$lt": _now() - RETRY_AFTER}},
            ]},
        ],
    })
    leads = list(linkedin_leads.find(query).sort("created_at", -1).limit(max(1, int(limit or 500))))
    if not leads:
        return 0
    logger.info("Classifying %d existing LinkedIn leads", len(leads))
    return classify_leads(leads)


def start_industry_backfill():
    """Classify existing leads after API startup and retry failures periodically."""
    global _BACKFILL_STARTED
    with _BACKFILL_LOCK:
        if _BACKFILL_STARTED:
            return
        _BACKFILL_STARTED = True

    def run():
        while True:
            try:
                classify_uncategorized_linkedin_leads()
            except Exception:
                logger.exception("LinkedIn industry backfill failed")
            time.sleep(RETRY_INTERVAL_SECONDS)

    threading.Thread(target=run, daemon=True, name="linkedin-industry-backfill").start()
