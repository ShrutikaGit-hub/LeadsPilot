"""Industry categorization for LinkedIn leads.

Each unique company website is classified once into one of the 14 SocialChamps
industry categories. Homepage text is crawled locally first; Gemini is called
without search, and URL context is used only when the crawl is empty.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from ..config import GEMINI_API_KEY, GEMINI_MODEL
from ..db import linkedin_industry_cache, linkedin_leads
from ..services import crawl_website, site_key
from .dedupe import visible
from .outreach import (
    extract_urls_from_text,
    is_usable_website,
    known_website,
    normalize_website,
    parse_ai_json,
    post_content,
    profile_company,
)

logger = logging.getLogger("leadpilot.linkedin.industry")

INDUSTRY_CATEGORIES = (
    {"id": 1, "label": "E-commerce & D2C Retail", "includes": "Online stores, consumer brands, fashion, beauty, home goods, and physical retail chains."},
    {"id": 2, "label": "SaaS & Software", "includes": "B2B/B2C software, mobile apps, cloud platforms, and AI tools."},
    {"id": 3, "label": "IT Services & Tech Consulting", "includes": "Managed service providers (MSPs), custom dev shops, cybersecurity, and system integrators."},
    {"id": 4, "label": "Healthcare & Wellness", "includes": "Clinics, hospitals, dental practices, aesthetic/cosmetic centers, fitness, and mental health."},
    {"id": 5, "label": "Real Estate & Construction", "includes": "Property developers, residential/commercial brokers, architects, interior designers, and contractors."},
    {"id": 6, "label": "Financial Services & FinTech", "includes": "Wealth management, accounting/CPA firms, insurance, lending, and payment platforms."},
    {"id": 7, "label": "Legal & Professional Services", "includes": "Law firms, management consultants, HR/staffing agencies, and specialized B2B advisors."},
    {"id": 8, "label": "Education & EdTech", "includes": "Universities, K–12 private schools, coaching institutes, online courses, and corporate training."},
    {"id": 9, "label": "Hospitality, Travel & Food", "includes": "Hotels, resorts, restaurants, cafes, tour operators, and event venues."},
    {"id": 10, "label": "Home & Local Trades", "includes": "Plumbers, HVAC, solar installers, roofing, landscaping, cleaning, and pest control."},
    {"id": 11, "label": "Manufacturing & Industrial", "includes": "Factories, B2B equipment suppliers, automotive parts, packaging, and wholesale distributors."},
    {"id": 12, "label": "Automotive & Mobility", "includes": "Car dealerships, auto repair chains, EV infrastructure, fleet management, and rentals."},
    {"id": 13, "label": "Media, Entertainment & Creators", "includes": "Publishing, gaming, production houses, agencies, and creator-economy businesses."},
    {"id": 14, "label": "Non-Profit, Government & Associations", "includes": "NGOs, charities, trade associations, and public-sector initiatives."},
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
)
_BACKFILL_LOCK = threading.Lock()
_BACKFILL_STARTED = False
KEYWORD_RULES = (
    (1, ("add to cart", "shop now", "d2c", "ecommerce", "e-commerce", "online store", "fashion brand")),
    (2, ("saas", "software platform", "cloud platform", "mobile app", "ai tool")),
    (3, ("managed service", "msp", "cybersecurity", "it consulting", "system integrator", "custom software")),
    (4, ("dental", "dentist", "clinic", "hospital", "wellness", "physiotherapy", "mental health", "cosmetic")),
    (5, ("real estate", "realtor", "property developer", "construction", "architect", "interior design")),
    (6, ("fintech", "insurance", "wealth management", "accounting", "chartered accountant", "lending", "payments")),
    (7, ("law firm", "attorney", "advocate", "staffing", "recruitment", "management consulting", "hr agency")),
    (8, ("university", "edtech", "online course", "coaching institute", "school", "corporate training")),
    (9, ("restaurant", "hotel", "resort", "cafe", "travel", "tour operator", "event venue")),
    (10, ("plumber", "hvac", "roofing", "landscap", "pest control", "solar install", "cleaning service")),
    (11, ("manufactur", "factory", "industrial", "wholesale", "packaging", "equipment supplier")),
    (12, ("car dealer", "automotive", "auto repair", "fleet management", "ev charging", "car rental")),
    (13, ("media agency", "advertising agency", "production house", "gaming", "publisher", "creator")),
    (14, ("ngo", "non-profit", "nonprofit", "charity", "trade association", "government")),
)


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
    for value in (
        lead.get("outreach_website"),
        lead.get("website"),
        known_website(lead),
        (lead.get("enrichment") or {}).get("company_website"),
        (lead.get("post") or {}).get("author_website"),
    ):
        website = normalize_website(value or "")
        if website and is_usable_website(website):
            return website
    for website in extract_urls_from_text(post_content(lead)):
        if is_usable_website(website):
            return website
    return ""


def already_classified(lead: dict, key: str) -> bool:
    if not key:
        return lead.get("industry_status") in ("no_website", "uncategorized")
    if lead.get("industry_error"):
        return False
    if lead.get("industry_site_key") != key:
        return False
    return lead.get("industry_status") in ("classified", "uncategorized")


def _save_lead_industry(lead_id, fields: dict):
    linkedin_leads.update_one({"_id": lead_id}, {"$set": {**fields, "updated_at": _now()}})


def _fields_from_result(result: dict, key: str) -> dict:
    category = category_by_id(result.get("category_id")) or category_by_label(result.get("category") or "")
    if category:
        return {
            "industry_category_id": category["id"],
            "industry_category": category["label"],
            "industry_confidence": result.get("confidence"),
            "industry_source": result.get("source") or "",
            "industry_status": "classified",
            "industry_site_key": key,
            "industry_error": "",
        }
    return {
        "industry_category_id": None,
        "industry_category": "",
        "industry_confidence": result.get("confidence"),
        "industry_source": result.get("source") or "",
        "industry_status": "failed" if result.get("error") else (result.get("status") or "uncategorized"),
        "industry_site_key": key,
        "industry_error": _text(result.get("error"))[:220],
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
            "source": result.get("source") or "",
            "status": result.get("status") or "",
            "error": _text(result.get("error"))[:220],
            "updated_at": _now(),
        }},
        upsert=True,
    )


def _category_list_text() -> str:
    return "\n".join(
        f"{item['id']}. {item['label']}: {item['includes']}"
        for item in INDUSTRY_CATEGORIES
    )


def _classify_prompt(website: str, company: str, title: str, summary: str, text: str) -> str:
    snippet = (text or "")[:1800]
    return f"""
Classify this company into exactly one industry category.

Company: {company or "(unknown)"}
Website: {website or "(none)"}
Homepage title: {title or "(none)"}
Homepage description: {summary or "(none)"}
Homepage text:
{snippet or "(no homepage text)"}

Categories:
{_category_list_text()}

Rules:
- Choose the single best matching category for the company's main business.
- Use only the category ids 1 to 14.
- If the business cannot be identified, return category_id 0 and category "Uncategorized".
- Do not invent a category that is not in the list.

Return ONLY JSON:
{{"category_id": 0, "category": "", "confidence": 0.0}}
"""


def _keyword_classify(blob: str) -> dict:
    text = _text(blob).lower()
    if not text:
        return {}
    hits = []
    for category_id, terms in KEYWORD_RULES:
        if any(term in text for term in terms):
            hits.append(category_id)
    if len(hits) != 1:
        return {}
    category = CATEGORY_BY_ID[hits[0]]
    return {
        "category_id": category["id"],
        "category": category["label"],
        "confidence": 0.55,
        "source": "keywords",
        "status": "classified",
        "error": "",
    }


def _gemini_classify(prompt: str, website: str = "", use_url_context: bool = False) -> dict:
    if not GEMINI_API_KEY:
        return {"category_id": 0, "category": "", "confidence": 0, "source": "", "status": "uncategorized", "error": "GEMINI_API_KEY is not configured."}
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    config_kwargs = {
        "temperature": 0,
        "max_output_tokens": 80,
        "response_mime_type": "application/json",
        "response_schema": {
            "type": "object",
            "properties": {
                "category_id": {"type": "integer"},
                "category": {"type": "string"},
                "confidence": {"type": "number"},
            },
            "required": ["category_id", "category", "confidence"],
        },
    }
    try:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    except Exception:
        pass
    if use_url_context and website:
        config_kwargs["tools"] = [types.Tool(url_context=types.UrlContext())]
    last_exc = None
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            break
        except Exception as exc:
            last_exc = exc
            message = str(exc).lower()
            if "thinking" in message and "thinking_config" in config_kwargs:
                config_kwargs.pop("thinking_config", None)
                continue
            if "429" in message or "resource_exhausted" in message or "quota" in message:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    else:
        raise last_exc
    data = parse_ai_json(response.text or "")
    category = category_by_id(data.get("category_id")) or category_by_label(data.get("category") or "")
    if not category:
        return {
            "category_id": 0,
            "category": "",
            "confidence": data.get("confidence") or 0,
            "source": "gemini_url" if use_url_context else "gemini_text",
            "status": "uncategorized",
            "error": "",
        }
    try:
        confidence = float(data.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0
    return {
        "category_id": category["id"],
        "category": category["label"],
        "confidence": confidence,
        "source": "gemini_url" if use_url_context else "gemini_text",
        "status": "classified",
        "error": "",
    }


def classify_website(website: str, company: str = "") -> dict:
    key = site_key(website)
    cached = _cache_get(key)
    if cached.get("status") in ("classified", "uncategorized"):
        return {
            "category_id": cached.get("category_id") or 0,
            "category": cached.get("category") or "",
            "confidence": cached.get("confidence"),
            "source": "cache",
            "status": cached.get("status"),
            "error": cached.get("error") or "",
        }

    crawled = {}
    try:
        crawled = crawl_website(website) or {}
    except Exception as exc:
        crawled = {"crawl_status": "failed", "crawl_error": str(exc)[:220]}

    title = _text(crawled.get("website_title"))
    summary = _text(crawled.get("website_summary"))
    text = _text(crawled.get("website_text"))
    has_text = bool(title or summary or text)
    prompt = _classify_prompt(website, company, title, summary, text)
    result = {}
    try:
        if has_text:
            result = _gemini_classify(prompt, website, use_url_context=False)
        else:
            result = _gemini_classify(
                _classify_prompt(website, company, "", "", "") + f"\nOpen this website with URL context: {website}\n",
                website,
                use_url_context=True,
            )
    except Exception as first_exc:
        message = str(first_exc).lower()
        retry = "429" not in message and "resource_exhausted" not in message and "quota" not in message
        if retry:
            try:
                result = _gemini_classify(prompt, website, use_url_context=False)
            except Exception as exc:
                result = {
                    "category_id": 0,
                    "category": "",
                    "confidence": 0,
                    "source": "",
                    "status": "uncategorized",
                    "error": f"{type(exc).__name__}: {str(exc)[:180] or str(first_exc)[:180]}",
                }
        else:
            result = {
                "category_id": 0,
                "category": "",
                "confidence": 0,
                "source": "",
                "status": "uncategorized",
                "error": f"{type(first_exc).__name__}: {str(first_exc)[:180]}",
            }
    if result.get("error") or not GEMINI_API_KEY:
        fallback = _keyword_classify(" ".join([company, title, summary, text, website]))
        if fallback:
            result = fallback
    if not result.get("error") and result.get("status") in ("classified", "uncategorized"):
        _cache_set(key, result)
    return result


def classify_linkedin_lead(lead: dict) -> dict:
    """Classify one LinkedIn lead and persist the industry fields."""
    if not lead:
        return lead
    lead_id = lead.get("_id")
    website = classification_website(lead)
    key = site_key(website)
    if already_classified(lead, key):
        return lead
    if not website:
        fields = _fields_from_result({"status": "no_website", "source": ""}, "")
        if lead_id:
            _save_lead_industry(lead_id, fields)
        return {**lead, **fields}
    company = _text(lead.get("outreach_company") or profile_company(lead) or (lead.get("lead") or {}).get("company"))
    result = classify_website(website, company)
    fields = _fields_from_result(result, key)
    if lead_id:
        _save_lead_industry(lead_id, fields)
    return {**lead, **fields}


def classify_leads(leads: list[dict], should_cancel=None) -> int:
    """Classify unique websites once, then copy the result onto matching leads."""
    groups: dict[str, list[dict]] = {}
    classified = 0
    for lead in leads:
        if should_cancel and should_cancel():
            break
        website = classification_website(lead)
        key = site_key(website)
        if already_classified(lead, key):
            continue
        if not key:
            classify_linkedin_lead(lead)
            classified += 1
            continue
        groups.setdefault(key, []).append(lead)

    for key, group in groups.items():
        if should_cancel and should_cancel():
            break
        first = group[0]
        website = classification_website(first)
        company = _text(first.get("outreach_company") or profile_company(first) or (first.get("lead") or {}).get("company"))
        result = classify_website(website, company)
        time.sleep(0.35)
        fields = _fields_from_result(result, key)
        for lead in group:
            if lead.get("_id"):
                _save_lead_industry(lead["_id"], fields)
            classified += 1
    return classified


def classify_campaign_leads(campaign_id: str, should_cancel=None) -> int:
    leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
    count = classify_leads(leads, should_cancel=should_cancel)
    if count:
        logger.info("LinkedIn campaign %s classified %d leads", campaign_id, count)
    return count


def classify_uncategorized_linkedin_leads(limit: int = 500) -> int:
    query = visible({
        "$or": [
            {"industry_status": {"$exists": False}},
            {"industry_status": {"$in": [None, "", "pending", "failed"]}},
        ]
    })
    leads = list(linkedin_leads.find(query).limit(max(1, int(limit or 500))))
    if not leads:
        return 0
    logger.info("Classifying %d existing LinkedIn leads", len(leads))
    return classify_leads(leads)


def start_industry_backfill():
    """Classify existing LinkedIn leads in the background after API startup."""
    global _BACKFILL_STARTED
    with _BACKFILL_LOCK:
        if _BACKFILL_STARTED:
            return
        _BACKFILL_STARTED = True

    def run():
        try:
            classify_uncategorized_linkedin_leads()
        except Exception:
            logger.exception("LinkedIn industry backfill failed")

    threading.Thread(target=run, daemon=True, name="linkedin-industry-backfill").start()
