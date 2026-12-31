"""Find company/person contact details when Other information has no email.

Leads without an email go through the lookup actors in order, and only those
still missing one move on. Each actor is started once per batch because Apify
charges for every run:
1. Harvest profile scraper in email search mode: needs a LinkedIn profile URL.
2. peakydev/leads-scraper: needs a LinkedIn profile URL, or a name plus company
   website. It also returns phone numbers.
3. memo23/linkedin-email-finder: LinkedIn profile URL.
4. bulkleads/linkedin-email-finder: LinkedIn profile URL.
5. pnda/email-finder: first name and company domain.
6. actor-forge/domain-email-finder: company domain, for a published company mailbox.
Results are stored on the lead so Other information can show them.
"""
from __future__ import annotations

import csv
import io
import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import quote, urlparse

from ..config import (
    APIFY_API_TOKEN,
    LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID,
    LINKEDIN_DOMAIN_EMAIL_ACTOR_ID,
    LINKEDIN_EMAIL_SEARCH_ACTOR_ID,
    LINKEDIN_LEADS_SCRAPER_ACTOR_ID,
    LINKEDIN_MEMO23_EMAIL_ACTOR_ID,
    LINKEDIN_PNDA_EMAIL_ACTOR_ID,
)
from ..providers.apify import APIFY_API_BASE, _auth_headers, _http_client, _request_with_retries
from ..providers.linkedin_apify import actor_configured, run_actor
from .enrichment import _public_email, _website
from .normalize import clean_phone
from .outreach import known_website
from .urls import clean_linkedin_url, profile_slug

logger = logging.getLogger("leadpilot.linkedin.contact_lookup")

STANDBY_URL = "https://peakydev--leads-scraper.apify.actor"
STANDBY_TIMEOUT_SECONDS = 180
HARVEST_EMAIL_MODE = "Profile details + email search ($10 per 1k)"
# Names saved in enrichment.source, in lookup order.
HARVEST_EMAIL = "harvest_email"
LEADS_SCRAPER = "leads_scraper"
MEMO23_EMAIL = "memo23_email"
BULKLEADS_EMAIL = "bulkleads_email"
PNDA_EMAIL = "pnda_email"
DOMAIN_EMAIL = "domain_email"
LOOKUP_SOURCES = (
    HARVEST_EMAIL, LEADS_SCRAPER, MEMO23_EMAIL, BULKLEADS_EMAIL, PNDA_EMAIL, DOMAIN_EMAIL,
)
LINKEDIN_URL_SOURCES = {HARVEST_EMAIL, MEMO23_EMAIL, BULKLEADS_EMAIL}
SKIP_EMAIL_STATUSES = {
    "not-found", "not_found", "not_in_database", "unknown", "no-mail-server",
    "no-company", "no-name", "charge-limit", "no-emails", "no_emails", "blocked",
    "invalid-input", "invalid_input", "no-mx", "no_mx", "error", "failed",
}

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


def tried_lookups(lead: dict) -> list[str]:
    """Lookup actors that already gave an answer for this lead."""
    enrichment = lead.get("enrichment") or {}
    tried = enrichment.get("contact_lookup_tried")
    if tried is None:
        # Leads saved before Harvest email search was added were only looked up by peakydev.
        return [LEADS_SCRAPER] if enrichment.get("contact_lookup_status") in ("found", "not_found") else []
    return list(tried)


def needs_contact_lookup(lead: dict, source: str) -> bool:
    return not stored_other_info_email(lead) and source not in tried_lookups(lead)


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
    if not linkedin_url and not website:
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


def apply_contact_result(lead: dict, result: dict, source: str) -> dict:
    """Store one actor's answer, which may be empty."""
    tried = tried_lookups(lead)
    enrichment = dict(lead.get("enrichment") or {})
    email = _public_email(result.get("email") or "")
    phone = clean_phone(result.get("phone") or "")
    if email and not stored_other_info_email({**lead, "enrichment": enrichment}):
        enrichment["business_email"] = email
        lead["business_email"] = email
    if phone and not clean_phone(enrichment.get("business_phone") or ""):
        enrichment["business_phone"] = phone
    sources = [part.strip() for part in _text(enrichment.get("source")).split(",") if part.strip()]
    if (email or phone) and source not in sources:
        sources.append(source)
    enrichment["source"] = ", ".join(sources) if sources else enrichment.get("source")
    if email or phone:
        enrichment["status"] = "enriched"
    enrichment["contact_lookup_status"] = "found" if email else "not_found"
    enrichment["contact_lookup_tried"] = tried + [source]
    lead["enrichment"] = enrichment
    return lead


def _set_lookup_status(lead: dict, status: str):
    lead["enrichment"] = {**(lead.get("enrichment") or {}), "contact_lookup_status": status}


def _best_harvest_email(emails) -> str:
    """Prefer valid emails, then risky ones (the mail server cannot confirm the mailbox)."""
    usable = [
        item for item in emails or []
        if isinstance(item, dict) and _text(item.get("status")).lower() != "invalid" and item.get("deliverable") is not False
    ]
    usable.sort(key=lambda item: (_text(item.get("status")).lower() == "valid", item.get("qualityScore") or 0), reverse=True)
    return _public_email(usable) or ""


def lookup_harvest_email(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row: {} when nothing was found, None when the lookup failed."""
    # One search per person, even when they wrote several posts.
    urls = list(dict.fromkeys(row["linkedin_url"] for row in rows))
    try:
        items = run_actor(
            LINKEDIN_EMAIL_SEARCH_ACTOR_ID,
            {"profileScraperMode": HARVEST_EMAIL_MODE, "queries": urls},
            should_cancel=should_cancel,
        ).get("items") or []
    except Exception:
        logger.exception("Harvest email search failed")
        return [None] * len(rows)
    if not items:
        logger.warning("Harvest email search returned no profiles")
        return [None] * len(rows)
    emails = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        # The profile's own URL can differ from the one we sent, so index both.
        query = item.get("originalQuery")
        sent = query.get("query") if isinstance(query, dict) else ""
        for url in (item.get("linkedinUrl"), sent):
            slug = profile_slug(url or "")
            if slug:
                emails[slug] = _best_harvest_email(item.get("emails"))
    return [{"email": emails.get(profile_slug(row["linkedin_url"])) or ""} for row in rows]


def lookup_leads_scraper(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row: {} when nothing was found, None when the lookup failed."""
    try:
        items = run_leads_scraper(build_lookup_csv(rows), should_cancel=should_cancel)
    except Exception:
        logger.exception("Leads scraper contact lookup failed")
        return [None] * len(rows)
    indexed = index_lookup_results(items)
    return [match_lookup_result(row, indexed) for row in rows]


def _status(item: dict) -> str:
    return _text(item.get("status") or item.get("emailStatus") or "").lower()


def _item_email(item: dict) -> str:
    if _status(item) in SKIP_EMAIL_STATUSES:
        return ""
    values = [
        item.get("email"),
        item.get("Email"),
        item.get("primaryEmail"),
        item.get("workEmail"),
        item.get("work_email"),
    ]
    extra = item.get("emails")
    if isinstance(extra, list):
        values.extend(extra)
    elif extra:
        values.extend(part.strip() for part in str(extra).split(","))
    return _public_email(values) or ""


def _profile_url(value) -> str:
    text = _text(value)
    if not text:
        return ""
    return text.split(",")[0].split()[0]


def _item_url(item: dict) -> str:
    query = item.get("originalQuery")
    sent = query.get("query") if isinstance(query, dict) else ""
    incoming = item.get("input")
    incoming_url = incoming if isinstance(incoming, str) else ""
    return _profile_url(
        item.get("linkedinUrl")
        or item.get("linkedin_url")
        or item.get("input_url")
        or item.get("inputUrl")
        or item.get("profileUrl")
        or sent
        or incoming_url
        or ""
    )


def _unique_rows(rows: list[dict], key_fn) -> list[dict]:
    unique = []
    seen = set()
    for row in rows:
        key = key_fn(row)
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _run_email_actor(actor_id: str, actor_input: dict, should_cancel: CancelCheck = None) -> list[dict]:
    return run_actor(actor_id, actor_input, should_cancel=should_cancel).get("items") or []


def _index_by_slug(items: list[dict]) -> dict:
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        email = _item_email(item)
        if not email:
            continue
        for url in (_item_url(item), item.get("linkedinUrl"), item.get("input_url"), item.get("input")):
            slug = profile_slug(_profile_url(url) if not isinstance(url, dict) else "")
            if slug:
                indexed[slug] = {"email": email}
    return indexed


def lookup_memo23_email(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row from a single memo23 run of the remaining profiles."""
    unique = _unique_rows(rows, lambda row: profile_slug(row.get("linkedin_url") or ""))
    urls = []
    for row in unique:
        domain = _domain(row.get("website") or "")
        urls.append(f"{row['linkedin_url']}, {domain}" if domain else row["linkedin_url"])
    if not urls:
        return [{}] * len(rows)
    try:
        items = _run_email_actor(
            LINKEDIN_MEMO23_EMAIL_ACTOR_ID,
            {"linkedinUrls": urls, "maxItems": max(len(urls), 1), "smtpCheck": True},
            should_cancel=should_cancel,
        )
    except Exception:
        logger.exception("memo23 email finder failed")
        return [None] * len(rows)
    indexed = _index_by_slug(items)
    return [indexed.get(profile_slug(row.get("linkedin_url") or ""), {}) for row in rows]


def lookup_bulkleads_email(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row from a single bulkleads run of the remaining profiles."""
    unique = _unique_rows(rows, lambda row: profile_slug(row.get("linkedin_url") or ""))
    urls = [row["linkedin_url"] for row in unique]
    if not urls:
        return [{}] * len(rows)
    try:
        items = _run_email_actor(
            LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID,
            {"profileUrls": urls, "maxWaitMinutes": 17},
            should_cancel=should_cancel,
        )
    except Exception:
        logger.exception("bulkleads email finder failed")
        return [None] * len(rows)
    indexed = _index_by_slug(items)
    return [indexed.get(profile_slug(row.get("linkedin_url") or ""), {}) for row in rows]


def lookup_pnda_email(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row from a single pnda run of remaining name-and-domain pairs."""
    unique = _unique_rows(
        rows,
        lambda row: _name_key(row.get("first_name") or "", row.get("last_name") or "", row.get("website") or ""),
    )
    persons = [
        {
            "firstName": row.get("first_name") or "",
            "lastName": row.get("last_name") or "",
            "domain": _domain(row.get("website") or ""),
        }
        for row in unique
        if row.get("first_name") and _domain(row.get("website") or "")
    ]
    if not persons:
        return [{}] * len(rows)
    try:
        items = _run_email_actor(
            LINKEDIN_PNDA_EMAIL_ACTOR_ID,
            {"persons": persons},
            should_cancel=should_cancel,
        )
    except Exception:
        logger.exception("pnda email finder failed")
        return [None] * len(rows)
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        email = _item_email(item)
        if not email:
            continue
        incoming = item.get("input") if isinstance(item.get("input"), dict) else {}
        key = _name_key(
            item.get("firstName") or incoming.get("firstName") or "",
            item.get("lastName") or incoming.get("lastName") or "",
            item.get("domain") or incoming.get("domain") or incoming.get("companyDomain") or "",
        )
        if key.strip("|"):
            indexed[key] = {"email": email}
    return [
        indexed.get(_name_key(row.get("first_name") or "", row.get("last_name") or "", row.get("website") or ""), {})
        for row in rows
    ]


def lookup_domain_email(rows: list[dict], should_cancel: CancelCheck = None) -> list[Optional[dict]]:
    """Return one result per row from a single domain-email run of remaining websites."""
    unique = _unique_rows(rows, lambda row: _domain(row.get("website") or ""))
    domains = [_domain(row.get("website") or "") for row in unique]
    if not domains:
        return [{}] * len(rows)
    try:
        items = _run_email_actor(
            LINKEDIN_DOMAIN_EMAIL_ACTOR_ID,
            {"domains": domains, "maxDomains": max(len(domains), 1), "maxPagesPerDomain": 5},
            should_cancel=should_cancel,
        )
    except Exception:
        logger.exception("Domain email finder failed")
        return [None] * len(rows)
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        email = _item_email(item)
        if not email:
            continue
        for value in (item.get("input"), item.get("domain"), item.get("website"), item.get("url")):
            domain = _domain(str(value or ""))
            if domain:
                indexed[domain] = {"email": email}
    return [indexed.get(_domain(row.get("website") or ""), {}) for row in rows]


def row_ready_for(source: str, row: dict) -> bool:
    if source in LINKEDIN_URL_SOURCES:
        return bool(row.get("linkedin_url"))
    if source == LEADS_SCRAPER:
        return bool(row.get("linkedin_url") or (row.get("name") and row.get("website")))
    if source == PNDA_EMAIL:
        return bool(row.get("first_name") and _domain(row.get("website") or ""))
    if source == DOMAIN_EMAIL:
        return bool(_domain(row.get("website") or ""))
    return True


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
    """Send leads without an email through each lookup actor, in order."""
    steps = (
        (HARVEST_EMAIL, LINKEDIN_EMAIL_SEARCH_ACTOR_ID, lookup_harvest_email),
        (LEADS_SCRAPER, LINKEDIN_LEADS_SCRAPER_ACTOR_ID, lookup_leads_scraper),
        (MEMO23_EMAIL, LINKEDIN_MEMO23_EMAIL_ACTOR_ID, lookup_memo23_email),
        (BULKLEADS_EMAIL, LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID, lookup_bulkleads_email),
        (PNDA_EMAIL, LINKEDIN_PNDA_EMAIL_ACTOR_ID, lookup_pnda_email),
        (DOMAIN_EMAIL, LINKEDIN_DOMAIN_EMAIL_ACTOR_ID, lookup_domain_email),
    )
    missing = []
    for lead in leads:
        if stored_other_info_email(lead):
            continue
        row = lead_lookup_row(lead)
        if row:
            missing.append((lead, row))
        else:
            _set_lookup_status(lead, "skipped")

    looked_up = set()
    failed = set()
    for source, actor_id, lookup in steps:
        if should_cancel and should_cancel():
            break
        if not actor_configured(actor_id):
            logger.info("Skipping the %s contact lookup because it is not configured.", source)
            continue
        batch = [
            (lead, row) for lead, row in missing
            if needs_contact_lookup(lead, source) and row_ready_for(source, row)
        ]
        if not batch:
            continue
        results = lookup([row for _, row in batch], should_cancel=should_cancel)
        for (lead, _), result in zip(batch, results):
            looked_up.add(id(lead))
            if result is None:
                failed.add(id(lead))
            else:
                apply_contact_result(lead, result, source)
        found = sum(bool(stored_other_info_email(lead)) for lead, _ in batch)
        logger.info("Contact lookup %s: found %d of %d emails", source, found, len(batch))

    for lead, _ in missing:
        # A failed actor is not marked as tried, so the next run tries it again.
        if id(lead) in failed and not stored_other_info_email(lead):
            _set_lookup_status(lead, "failed")
    return {
        "looked_up": len(looked_up),
        "found": sum(bool(stored_other_info_email(lead)) for lead, _ in missing),
    }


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
