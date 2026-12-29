"""Public business-contact enrichment for original post authors.

Extraction and enrichment stay separate. Missing values are stored as null;
nothing is guessed. Email-search / SMTP guessing modes are not used.
"""
import logging
from typing import Optional
from urllib.parse import urlparse

from ..config import LINKEDIN_COMPANY_ACTOR_ID, LINKEDIN_ENRICHMENT_ACTOR_ID
from ..providers.linkedin_actors import build_company_enrichment_input, build_profile_enrichment_input
from ..providers.linkedin_apify import actor_configured, run_actor
from ..services import crawl_website
from .urls import clean_linkedin_url, is_linkedin_url, profile_slug

logger = logging.getLogger("leadpilot.linkedin.enrichment")

SKIP_EMAIL_MARKERS = ("noreply", "no-reply", "donotreply", "privacy@", "example.com", "sentry.", "wixpress")


def _null_if_blank(value) -> Optional[str]:
    text = str(value or "").strip()
    return text or None


def _current_experience(profile: dict) -> dict:
    current = profile.get("currentPosition")
    if isinstance(current, list) and current and isinstance(current[0], dict):
        company_name = current[0].get("companyName")
    else:
        company_name = None
    experience = profile.get("experience")
    if isinstance(experience, list):
        for row in experience:
            if isinstance(row, dict) and (not company_name or row.get("companyName") == company_name):
                return row
        if experience and isinstance(experience[0], dict):
            return experience[0]
    return {"companyName": company_name} if company_name else {}


def _public_email(values) -> Optional[str]:
    emails = values if isinstance(values, list) else [values]
    for item in emails:
        text = item.get("email") if isinstance(item, dict) else item
        email = str(text or "").strip()
        if not email or "@" not in email:
            continue
        lowered = email.lower()
        if any(marker in lowered for marker in SKIP_EMAIL_MARKERS):
            continue
        return email
    return None


def _public_phone(values) -> Optional[str]:
    phones = values if isinstance(values, list) else [values]
    for item in phones:
        text = str(item or "").strip()
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) >= 8:
            return text
    return None


def _website(value: str) -> Optional[str]:
    text = str(value or "").strip()
    if not text or is_linkedin_url(text):
        return None
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    host = (urlparse(text).hostname or "").lower()
    if not host or "." not in host:
        return None
    return text


def _index_profiles(items: list[dict]) -> dict:
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in (
            profile_slug(item.get("linkedinUrl") or ""),
            str(item.get("publicIdentifier") or "").lower(),
            str(item.get("id") or ""),
        ):
            if key:
                indexed[key] = item
    return indexed


def _index_companies(items: list[dict]) -> dict:
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        url = clean_linkedin_url(item.get("linkedinUrl") or "")
        slug = url.rstrip("/").split("/")[-1].lower() if url else ""
        for key in (url.lower(), slug, str(item.get("universalName") or "").lower(), str(item.get("id") or "")):
            if key:
                indexed[key] = item
    return indexed


def enrich_authors(leads: list[dict], should_cancel=None) -> dict:
    """Enrich unique original-post authors and return stats."""
    authors = {}
    for lead in leads:
        url = ((lead.get("lead") or {}).get("linkedin_url") or (lead.get("post") or {}).get("author_linkedin_url") or "")
        if url:
            authors[url] = True
    profile_urls = [url for url in authors if "/company/" not in url]
    profiles = {}
    companies = {}

    if profile_urls and actor_configured(LINKEDIN_ENRICHMENT_ACTOR_ID):
        try:
            result = run_actor(
                LINKEDIN_ENRICHMENT_ACTOR_ID,
                build_profile_enrichment_input(profile_urls),
                should_cancel=should_cancel,
            )
            profiles = _index_profiles(result.get("items") or [])
            logger.info("LinkedIn profile enrichment returned %d records", len(result.get("items") or []))
        except Exception:
            logger.exception("LinkedIn profile enrichment actor failed")

    company_urls = []
    for profile in profiles.values():
        experience = _current_experience(profile)
        company_url = clean_linkedin_url(experience.get("companyLinkedinUrl") or "")
        if company_url and "/company/" in company_url and company_url not in company_urls:
            company_urls.append(company_url)
    for lead in leads:
        existing = ((lead.get("enrichment") or {}).get("company_linkedin_url") or "")
        if existing and existing not in company_urls:
            company_urls.append(existing)

    if company_urls and actor_configured(LINKEDIN_COMPANY_ACTOR_ID):
        try:
            result = run_actor(
                LINKEDIN_COMPANY_ACTOR_ID,
                build_company_enrichment_input(company_urls),
                should_cancel=should_cancel,
            )
            companies = _index_companies(result.get("items") or [])
            logger.info("LinkedIn company enrichment returned %d records", len(result.get("items") or []))
        except Exception:
            logger.exception("LinkedIn company enrichment actor failed")

    website_cache = {}
    enriched = 0
    for lead in leads:
        enrichment = dict(lead.get("enrichment") or {})
        lead_info = dict(lead.get("lead") or {})
        author_url = lead_info.get("linkedin_url") or (lead.get("post") or {}).get("author_linkedin_url") or ""
        profile = profiles.get(profile_slug(author_url)) or {}
        experience = _current_experience(profile) if profile else {}
        company_url = clean_linkedin_url(
            experience.get("companyLinkedinUrl") or enrichment.get("company_linkedin_url") or ""
        )
        company = {}
        if company_url:
            company = (
                companies.get(company_url.lower())
                or companies.get(company_url.rstrip("/").split("/")[-1].lower())
                or {}
            )

        company_name = _null_if_blank(
            experience.get("companyName") or company.get("name") or enrichment.get("company_name")
        )
        job_title = _null_if_blank(
            experience.get("position") or profile.get("headline") or lead_info.get("headline") or enrichment.get("job_title")
        )
        website = _website(
            company.get("website")
            or enrichment.get("company_website")
            or ""
        )
        email = None
        phone = _null_if_blank(company.get("phone"))
        crawl_source = None
        if website:
            if website not in website_cache:
                website_cache[website] = crawl_website(website)
            crawled = website_cache[website] or {}
            email = _public_email(crawled.get("emails") or [])
            phone = phone or _public_phone(crawled.get("phones") or [])
            crawl_source = "company_website" if crawled.get("crawl_status") == "completed" else None

        sources = []
        if profile:
            sources.append("linkedin_profile")
        if company:
            sources.append("linkedin_company")
        if crawl_source:
            sources.append(crawl_source)

        found_any = any([company_name, website, email, phone, company_url])
        enrichment.update({
            "status": "enriched" if found_any else "not_found",
            "company_name": company_name,
            "job_title": job_title,
            "company_website": website,
            "business_email": email,
            "business_phone": phone,
            "company_linkedin_url": company_url or None,
            "source": ", ".join(sources) if sources else None,
        })
        lead_info["job_title"] = job_title
        lead_info["company"] = company_name
        if profile.get("headline") and not lead_info.get("headline"):
            lead_info["headline"] = profile.get("headline")
        lead["lead"] = lead_info
        lead["enrichment"] = enrichment
        if found_any:
            enriched += 1
    return {"enriched_count": enriched, "unique_authors": len(authors)}
