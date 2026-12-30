"""Find company/person contact details when Other information has no email.

Uses the Apify actor peakydev/leads-scraper (Email & Phone Finder). A row needs
a LinkedIn profile URL, or a name plus company website. Results are stored on
the lead so Other information can show the email and phone.
"""
from __future__ import annotations

import csv
import io
import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import quote, urlparse

from ..config import APIFY_API_TOKEN, LINKEDIN_LEADS_SCRAPER_ACTOR_ID
from ..providers.apify import APIFY_API_BASE, _auth_headers, _http_client, _request_with_retries
from ..providers.linkedin_apify import actor_configured, run_actor
from .enrichment import _public_email, _website
from .normalize import clean_phone
from .outreach import known_website
from .urls import clean_linkedin_url, profile_slug

logger = logging.getLogger("leadpilot.linkedin.contact_lookup")

STANDBY_URL = "https://peakydev--leads-scraper.apify.actor"
STANDBY_TIMEOUT_SECONDS = 180
LOOKUP_DONE = ("found", "not_found", "skipped")

CancelCheck = Optional[Callable[[], bool]]


def _now():
    return datetime.now(timezone.utc)


def _text(value) -> str:
    return str(value or "").strip()


def stored_other_info_email(lead: dict) -> str:
    enrichment = lead.get("enrichment") or {}
    return _public_email([
        lead.get("email_to"),
        lead.get("business_email"),
        enrichment.get("business_email"),
    ]) or ""


def needs_contact_lookup(lead: dict) -> bool:
    if stored_other_info_email(lead):
        return False
    status = _text((lead.get("enrichment") or {}).get("contact_lookup_status")).lower()
    return status not in LOOKUP_DONE


def split_person_name(name: str) -> tuple[str, str]:
    parts = [part for part in _text(name).split() if part]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def lead_lookup_row(lead: dict) -> Optional[dict]:
    info = lead.get("lead") or {}
    post = lead.get("post") or {}
    name = _text(lead.get("name") or info.get("name") or post.get("author_name"))
    first_name, last_name = split_person_name(name)
    linkedin_url = clean_linkedin_url(
        lead.get("linkedin_profile") or info.get("linkedin_url") or post.get("author_linkedin_url") or ""
    )
    if "/in/" not in (linkedin_url or ""):
        linkedin_url = ""
    website = _website(
        lead.get("outreach_website")
        or lead.get("website")
        or known_website(lead)
        or (lead.get("enrichment") or {}).get("company_website")
        or ""
    ) or ""
    if not linkedin_url and not (name and website):
        return None
    return {
        "first_name": first_name,
        "last_name": last_name,
        "website": website,
        "linkedin_url": linkedin_url,
        "name": name,
    }


def build_lookup_csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["First Name", "Last Name", "Company Website", "LinkedIn URL"])
    for row in rows:
        writer.writerow([
            row.get("first_name") or "",
            row.get("last_name") or "",
            row.get("website") or "",
            row.get("linkedin_url") or "",
        ])
    return buffer.getvalue()


def _domain(value: str) -> str:
    text = _text(value).lower()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    host = (urlparse(text).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _name_key(first: str, last: str, website: str) -> str:
    return "|".join((
        _text(first).lower(),
        _text(last).lower(),
        _domain(website),
    ))


def index_lookup_results(items: list[dict]) -> dict:
    indexed = {"linkedin": {}, "name": {}}
    for item in items:
        if not isinstance(item, dict):
            continue
        email = _public_email(item.get("email") or item.get("Email") or "")
        phone = clean_phone(item.get("phone") or item.get("Phone") or "")
        if not email and not phone:
            continue
        record = {"email": email or "", "phone": phone or ""}
        slug = profile_slug(item.get("linkedinUrl") or item.get("linkedin_url") or "")
        if slug:
            indexed["linkedin"][slug] = record
        name_key = _name_key(
            item.get("firstName") or item.get("first_name") or "",
            item.get("lastName") or item.get("last_name") or "",
            item.get("companyWebsite") or item.get("company_website") or item.get("website") or "",
        )
        if name_key.strip("|"):
            indexed["name"][name_key] = record
    return indexed


def match_lookup_result(row: dict, indexed: dict) -> dict:
    slug = profile_slug(row.get("linkedin_url") or "")
    if slug and slug in indexed.get("linkedin", {}):
        return indexed["linkedin"][slug]
    name_key = _name_key(row.get("first_name") or "", row.get("last_name") or "", row.get("website") or "")
    if name_key.strip("|") and name_key in indexed.get("name", {}):
        return indexed["name"][name_key]
    return {}


def apply_contact_result(lead: dict, result: dict, status: str) -> dict:
    enrichment = dict(lead.get("enrichment") or {})
    email = _public_email(result.get("email") or "")
    phone = clean_phone(result.get("phone") or "")
    if email and not stored_other_info_email({**lead, "enrichment": enrichment}):
        enrichment["business_email"] = email
        lead["business_email"] = email
    if phone and not clean_phone(enrichment.get("business_phone") or ""):
        enrichment["business_phone"] = phone
    sources = [part.strip() for part in _text(enrichment.get("source")).split(",") if part.strip()]
    if (email or phone) and "leads_scraper" not in sources:
        sources.append("leads_scraper")
    enrichment["source"] = ", ".join(sources) if sources else enrichment.get("source")
    if email or phone:
        enrichment["status"] = "enriched"
    enrichment["contact_lookup_status"] = status
    enrichment["contact_lookup_actor"] = LINKEDIN_LEADS_SCRAPER_ACTOR_ID
    lead["enrichment"] = enrichment
    return lead


def _upload_lookup_csv(csv_text: str) -> tuple[str, str]:
    headers = _auth_headers()
    with _http_client() as client:
        created = _request_with_retries(
            client,
            "POST",
            f"{APIFY_API_BASE}/key-value-stores",
            headers=headers,
            json={"name": f"leadpilot-contacts-{uuid.uuid4().hex[:12]}"},
        )
        store_id = (created.json().get("data") or {}).get("id") or ""
        if not store_id:
            raise RuntimeError("Apify did not return a key-value store ID for the contact lookup file.")
        response = client.put(
            f"{APIFY_API_BASE}/key-value-stores/{quote(store_id, safe='')}/records/leads.csv",
            headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
            content=csv_text.encode("utf-8"),
        )
        response.raise_for_status()
    file_url = (
        f"{APIFY_API_BASE}/key-value-stores/{quote(store_id, safe='')}"
        f"/records/leads.csv?token={quote(APIFY_API_TOKEN, safe='')}"
    )
    return store_id, file_url


def _delete_store(store_id: str):
    if not store_id:
        return
    try:
        with _http_client() as client:
            client.delete(
                f"{APIFY_API_BASE}/key-value-stores/{quote(store_id, safe='')}",
                headers=_auth_headers(),
            )
    except Exception as exc:
        logger.warning("Could not delete contact lookup store %s: %s", store_id, exc)


def _standby_lookup(file_url: str) -> list[dict]:
    headers = {**_auth_headers(), "Content-Type": "application/json"}
    with _http_client() as client:
        response = client.post(
            STANDBY_URL,
            headers=headers,
            json={"file": file_url, "includePhone": True},
            timeout=STANDBY_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        leads = payload.get("leads") or payload.get("items") or payload.get("data")
        if isinstance(leads, list):
            return leads
    raise RuntimeError("Leads scraper standby response did not include contact rows.")


def run_leads_scraper(csv_text: str, should_cancel: CancelCheck = None) -> list[dict]:
    store_id = ""
    try:
        store_id, file_url = _upload_lookup_csv(csv_text)
        actor_input = {"file": file_url, "includePhone": True}
        try:
            items = _standby_lookup(file_url)
            logger.info("Leads scraper standby returned %d contact rows", len(items))
            return items
        except Exception as exc:
            logger.warning("Leads scraper standby lookup failed, starting an actor run: %s", exc)
        result = run_actor(
            LINKEDIN_LEADS_SCRAPER_ACTOR_ID,
            actor_input,
            should_cancel=should_cancel,
        )
        items = result.get("items") or []
        logger.info("Leads scraper actor returned %d contact rows", len(items))
        return items
    finally:
        _delete_store(store_id)


def fill_missing_contacts(leads: list[dict], should_cancel: CancelCheck = None) -> dict:
    """Look up email/phone for leads whose Other information has no email."""
    pending = []
    rows = []
    for lead in leads:
        if not needs_contact_lookup(lead):
            continue
        row = lead_lookup_row(lead)
        if not row:
            apply_contact_result(lead, {}, "skipped")
            continue
        pending.append(lead)
        rows.append(row)

    if not pending:
        return {"looked_up": 0, "found": 0}

    if not actor_configured(LINKEDIN_LEADS_SCRAPER_ACTOR_ID):
        logger.warning("Skipping contact lookup because APIFY_API_TOKEN or the leads scraper actor is not configured.")
        for lead in pending:
            apply_contact_result(lead, {}, "failed")
        return {"looked_up": 0, "found": 0}

    try:
        items = run_leads_scraper(build_lookup_csv(rows), should_cancel=should_cancel)
    except Exception:
        logger.exception("Leads scraper contact lookup failed")
        for lead in pending:
            apply_contact_result(lead, {}, "failed")
        return {"looked_up": len(pending), "found": 0}

    indexed = index_lookup_results(items)
    found = 0
    for lead, row in zip(pending, rows):
        result = match_lookup_result(row, indexed)
        status = "found" if result.get("email") or result.get("phone") else "not_found"
        apply_contact_result(lead, result, status)
        if status == "found":
            found += 1
    logger.info("Contact lookup filled %d of %d leads missing an Other information email", found, len(pending))
    return {"looked_up": len(pending), "found": found}


def persist_contact_fields(lead: dict):
    from ..db import linkedin_leads

    lead_id = lead.get("_id")
    if not lead_id:
        return
    enrichment = lead.get("enrichment") or {}
    fields = {
        "enrichment": enrichment,
        "updated_at": _now(),
    }
    if lead.get("business_email"):
        fields["business_email"] = lead.get("business_email")
    linkedin_leads.update_one({"_id": lead_id}, {"$set": fields})


def fill_and_save_missing_contacts(leads: list[dict], should_cancel: CancelCheck = None) -> dict:
    stats = fill_missing_contacts(leads, should_cancel=should_cancel)
    for lead in leads:
        if (lead.get("enrichment") or {}).get("contact_lookup_status"):
            persist_contact_fields(lead)
    return stats
