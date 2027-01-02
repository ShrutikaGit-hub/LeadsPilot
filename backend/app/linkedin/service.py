import logging
import uuid
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from ..config import LINKEDIN_APIFY_ACTOR_ID
from ..db import linkedin_campaigns, linkedin_leads
from ..providers.linkedin_actors import build_actor_input, build_daily_actor_input, detect_provider
from ..providers.linkedin_apify import (
    ActorCancelled,
    abort_run,
    collect_run_items,
    fetch_run_output,
    get_run,
    start_actor_run,
    wait_for_run,
)
from .dedupe import add_commenter, dedupe_campaign, find_post_lead, lead_post_key, refresh_campaign_stats, visible
from .contact_lookup import fill_and_save_missing_contacts
from .enrichment import enrich_authors
from .normalize import empty_enrichment, normalize_batch_record, normalize_comment_record
from .email_outreach import (
    EMAIL_FIELDS, _email_enabled, _ensure_outreach_target, maybe_queue_email_outreach, start_email_outreach,
)
from .industry import classify_campaign_leads, classify_linkedin_lead
from .noise import PENDING as NOISE_PENDING, RELEASED as NOISE_RELEASED, filter_campaign_noise
from .outreach import FORM_FILL_FIELDS, queue_released_lead_form, skip_remaining_form_fills, start_form_filling
from .scheduler import DAILY
from .urls import profile_slug

logger = logging.getLogger("leadpilot.linkedin")

ACTIVE_STATUSES = ("queued", "running", "enriching", "processing_submissions")
TERMINAL_CAMPAIGN = ("completed", "failed", "cancelled")


def _now():
    return datetime.now(timezone.utc)


def _campaign(campaign_id: str):
    return linkedin_campaigns.find_one({"_id": campaign_id})


def _cancelled(campaign_id: str) -> bool:
    doc = _campaign(campaign_id) or {}
    return doc.get("status") == "cancelled" or bool(doc.get("cancel_requested"))


def _set_campaign(campaign_id: str, **fields):
    fields["updated_at"] = _now()
    linkedin_campaigns.update_one({"_id": campaign_id}, {"$set": fields})


_refresh_stats = refresh_campaign_stats


def _save_lead(campaign: dict, record: dict) -> bool:
    now = _now()
    doc = {
        "campaign_id": campaign["_id"],
        "user_id": campaign["user_id"],
        "dedupe_key": record["dedupe_key"],
        "post_key": lead_post_key(record),
        "target_profile": record["target_profile"],
        "comment": record["comment"],
        "post": record["post"],
        "lead": record["lead"],
        "enrichment": record.get("enrichment") or empty_enrichment(),
        "source": {
            **(record.get("source") or {}),
            "actor_id": campaign.get("actor_id"),
            "actor_run_id": campaign.get("actor_run_id"),
            "provider": detect_provider(campaign.get("actor_id") or ""),
        },
        "updated_at": now,
        "crawl_date": campaign.get("current_run_at") or campaign.get("last_run_at") or now,
    }
    existing = linkedin_leads.find_one({"campaign_id": campaign["_id"], "dedupe_key": record["dedupe_key"]})
    if existing:
        # Keep previously enriched contact fields on retries.
        if (existing.get("enrichment") or {}).get("status") == "enriched":
            doc["enrichment"] = existing["enrichment"]
            doc["lead"] = {**(existing.get("lead") or {}), **{k: v for k, v in doc["lead"].items() if v}}
        if existing.get("submission_state") == "done" or existing.get("form_submit_status") not in (None, "", "not_requested", "queued"):
            for key in (*FORM_FILL_FIELDS, *EMAIL_FIELDS):
                if key in existing:
                    doc[key] = existing[key]
        if existing.get("crawl_date"):
            doc["crawl_date"] = existing["crawl_date"]
        linkedin_leads.update_one({"_id": existing["_id"]}, {"$set": doc})
        return False
    doc["_id"] = str(uuid.uuid4())
    doc["created_at"] = now
    primary = find_post_lead(campaign["_id"], doc["post_key"])
    if not primary:
        doc["noise_status"] = NOISE_PENDING
    if primary:
        doc["duplicate_of"] = primary["_id"]
        doc["enrichment"] = empty_enrichment()
    try:
        linkedin_leads.insert_one(doc)
        if primary:
            add_commenter(primary, doc["target_profile"])
            return False
        return True
    except DuplicateKeyError:
        linkedin_leads.update_one(
            {"campaign_id": campaign["_id"], "dedupe_key": record["dedupe_key"]},
            {"$set": doc},
        )
        return False


def process_linkedin_campaign(campaign_id: str):
    campaign = _campaign(campaign_id)
    if not campaign:
        logger.error("LinkedIn campaign %s was not found", campaign_id)
        return
    if linkedin_leads.find_one({"campaign_id": campaign_id, "post_key": {"$exists": False}}, {"_id": 1}):
        dedupe_campaign(campaign_id)
    if campaign.get("schedule") == DAILY:
        _process_daily_campaign(campaign)
        return
    if campaign.get("status") == "cancelled":
        logger.info("LinkedIn campaign %s is cancelled; skipping", campaign_id)
        return
    if campaign.get("status") == "completed" and not campaign.get("retry_requested"):
        logger.info("LinkedIn campaign %s already completed; skipping", campaign_id)
        return

    actor_id = campaign.get("actor_id") or LINKEDIN_APIFY_ACTOR_ID
    profile_url = campaign.get("target_profile_url")
    stored_limit = campaign.get("max_results")
    max_results = 20 if stored_limit is None else int(stored_limit)
    date_range = campaign.get("date_range") or ""

    try:
        _set_campaign(campaign_id, status="running", error="", retry_requested=False, current_run_at=_now())
        campaign = _campaign(campaign_id) or campaign
        actor_input = build_actor_input(profile_url, max_results, date_range, actor_id)
        logger.info("LinkedIn campaign %s starting actor=%s input_keys=%s", campaign_id, actor_id, list(actor_input))

        run_id = (campaign.get("actor_run_id") or "").strip()
        run_data = get_run(run_id) if run_id else {}
        status = str(run_data.get("status", "")).upper()
        if not run_id or status in {"FAILED", "ABORTED", "TIMED-OUT"}:
            started = start_actor_run(actor_id, actor_input)
            run_id = started.get("id") or ""
            _set_campaign(campaign_id, actor_run_id=run_id, actor_status=started.get("status") or "READY")
        if _cancelled(campaign_id):
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        if status not in {"SUCCEEDED"}:
            run_data = wait_for_run(run_id, should_cancel=lambda: _cancelled(campaign_id))
        result = collect_run_items(run_data if str(run_data.get("status", "")).upper() == "SUCCEEDED" else get_run(run_id))
        _set_campaign(
            campaign_id,
            actor_run_id=result.get("run_id") or run_id,
            actor_dataset_id=result.get("dataset_id"),
            actor_status=result.get("status"),
        )
        if _cancelled(campaign_id):
            _set_campaign(campaign_id, status="cancelled")
            return

        items = result.get("items") or []
        if not items and detect_provider(actor_id) == "khadinakbar":
            output = fetch_run_output(run_data)
            outcome = str(output.get("outcome") or "").upper()
            if outcome in {"INVALID_INPUT", "UPSTREAM_FAILED", "CONFIG_ERROR"}:
                # Drop the run so a retry starts a fresh one.
                _set_campaign(campaign_id, actor_run_id="")
                raise RuntimeError(output.get("message") or f"LinkedIn actor reported {outcome}.")
        saved = 0
        skipped = 0
        target_name = campaign.get("target_profile_name") or ""
        for item in items:
            if _cancelled(campaign_id):
                _set_campaign(campaign_id, status="cancelled")
                return
            record = normalize_comment_record(item, profile_url, target_name)
            if not record:
                skipped += 1
                continue
            if record["target_profile"].get("name") and not target_name:
                target_name = record["target_profile"]["name"]
                _set_campaign(campaign_id, target_profile_name=target_name)
            if not campaign.get("enrich_contacts"):
                record["enrichment"] = empty_enrichment()
            _save_lead(_campaign(campaign_id) or campaign, record)
            saved += 1
        logger.info(
            "LinkedIn campaign %s normalized %d comments (%d actor rows, %d skipped)",
            campaign_id, saved, len(items), skipped,
        )
        filter_campaign_noise(campaign_id)
        _refresh_stats(campaign_id)

        campaign = _campaign(campaign_id) or campaign
        if campaign.get("enrich_contacts"):
            _set_campaign(campaign_id, status="enriching")
            leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
            pending = [lead for lead in leads if (lead.get("enrichment") or {}).get("status") != "enriched"]
            if pending:
                enrich_authors(pending, should_cancel=lambda: _cancelled(campaign_id))
                for lead in pending:
                    linkedin_leads.update_one(
                        {"_id": lead["_id"]},
                        {"$set": {
                            "lead": lead.get("lead"),
                            "enrichment": lead.get("enrichment"),
                            "updated_at": _now(),
                        }},
                    )
            leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
            fill_and_save_missing_contacts(leads, should_cancel=lambda: _cancelled(campaign_id))
            if _cancelled(campaign_id):
                _set_campaign(campaign_id, status="cancelled")
                return
            _refresh_stats(campaign_id)

        elif not _cancelled(campaign_id):
            leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
            if leads:
                _set_campaign(campaign_id, status="enriching")
                fill_and_save_missing_contacts(leads, should_cancel=lambda: _cancelled(campaign_id))
                if _cancelled(campaign_id):
                    _set_campaign(campaign_id, status="cancelled")
                    return
                _refresh_stats(campaign_id)

        if not _cancelled(campaign_id):
            classify_campaign_leads(campaign_id, should_cancel=lambda: _cancelled(campaign_id))

        if start_form_filling(campaign_id):
            logger.info("LinkedIn campaign %s started contact-form filling", campaign_id)
            return
        if start_email_outreach(campaign_id):
            logger.info("LinkedIn campaign %s started email outreach", campaign_id)
        _set_campaign(campaign_id, status="completed", completed_at=_now(), error="")
        logger.info("LinkedIn campaign %s completed", campaign_id)
    except ActorCancelled:
        skip_remaining_form_fills(campaign_id, "Campaign was cancelled before this form was filled.")
        _set_campaign(campaign_id, status="cancelled", error="")
        logger.info("LinkedIn campaign %s cancelled", campaign_id)
    except Exception as exc:
        logger.exception("LinkedIn campaign %s failed", campaign_id)
        if _cancelled(campaign_id):
            skip_remaining_form_fills(campaign_id, "Campaign was cancelled before this form was filled.")
            _set_campaign(campaign_id, status="cancelled")
            return
        _set_campaign(campaign_id, status="failed", error=str(exc)[:500])


def _parse_time(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _enrich_daily_leads(campaign_id: str):
    """Enrich only leads that are still pending, reusing authors already enriched."""
    pending = list(linkedin_leads.find(visible({"campaign_id": campaign_id, "enrichment.status": "pending"})))
    if not pending:
        return
    authors = list({(lead.get("lead") or {}).get("linkedin_url") for lead in pending} - {None, ""})
    known = {}
    if authors:
        for doc in linkedin_leads.find(
            {"campaign_id": campaign_id, "enrichment.status": "enriched", "lead.linkedin_url": {"$in": authors}},
            {"lead": 1, "enrichment": 1},
        ):
            known[doc["lead"]["linkedin_url"]] = doc

    remaining = []
    for lead in pending:
        info = lead.get("lead") or {}
        previous = known.get(info.get("linkedin_url"))
        if previous:
            before = previous.get("lead") or {}
            lead["lead"] = {**info, "job_title": before.get("job_title"), "company": before.get("company")}
            lead["enrichment"] = dict(previous["enrichment"])
        else:
            remaining.append(lead)

    if remaining:
        _set_campaign(campaign_id, status="enriching")
        enrich_authors(remaining, should_cancel=lambda: _cancelled(campaign_id))
        if _cancelled(campaign_id):
            # Leave unfinished leads pending for the next run.
            pending = [lead for lead in pending if (lead.get("enrichment") or {}).get("status") == "enriched"]
    for lead in pending:
        linkedin_leads.update_one(
            {"_id": lead["_id"]},
            {"$set": {"lead": lead.get("lead"), "enrichment": lead.get("enrichment"), "updated_at": _now()}},
        )


def process_released_lead(lead_id: str):
    """Run the steps a lead skipped while it was in noise."""
    lead = linkedin_leads.find_one({"_id": lead_id, "noise_status": NOISE_RELEASED})
    campaign = _campaign(lead["campaign_id"]) if lead else None
    if not campaign:
        return
    campaign_id = str(campaign["_id"])
    if campaign.get("enrich_contacts") and (lead.get("enrichment") or {}).get("status") != "enriched":
        enrich_authors([lead])
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {
            "lead": lead.get("lead"), "enrichment": lead.get("enrichment"), "updated_at": _now(),
        }})
    fill_and_save_missing_contacts([lead])
    _refresh_stats(campaign_id)
    lead = linkedin_leads.find_one({"_id": lead_id}) or lead
    campaign = _campaign(campaign_id) or campaign

    forms = bool(campaign.get("form_fill_enabled") and campaign.get("authorized_outreach"))
    stopped = campaign.get("status") == "cancelled" or campaign.get("cancel_requested")
    paused = campaign.get("schedule") == DAILY and not campaign.get("schedule_enabled")
    if stopped or paused:
        classify_linkedin_lead(lead)
        return
    if forms:
        # Form filling finds the company website and then categorizes the lead.
        if not queue_released_lead_form(lead, campaign_id):
            classify_linkedin_lead(lead)
        return
    if _email_enabled(campaign):
        lead = _ensure_outreach_target(lead_id, lead)
        fill_and_save_missing_contacts([lead])
    classify_linkedin_lead(linkedin_leads.find_one({"_id": lead_id}) or lead)
    maybe_queue_email_outreach(lead_id, campaign_id)


def _process_daily_campaign(campaign: dict):
    campaign_id = campaign["_id"]
    if campaign.get("status") not in ACTIVE_STATUSES or campaign.get("cancel_requested"):
        logger.info("Daily LinkedIn campaign %s has no pending run; skipping", campaign_id)
        return

    actor_id = campaign.get("actor_id") or LINKEDIN_APIFY_ACTOR_ID
    profiles = campaign.get("target_profile_urls") or [campaign.get("target_profile_url")]
    targets = {profile_slug(url): url for url in profiles if url}

    try:
        _set_campaign(campaign_id, status="running", error="", retry_requested=False, current_run_at=_now())
        actor_input = build_daily_actor_input(list(targets.values()), f"leadpilot-{campaign_id}", actor_id)

        run_id = (campaign.get("actor_run_id") or "").strip()
        run_data = get_run(run_id) if run_id else {}
        status = str(run_data.get("status", "")).upper()
        if not run_id or status in {"FAILED", "ABORTED", "TIMED-OUT"}:
            started = start_actor_run(actor_id, actor_input)
            run_id = started.get("id") or ""
            _set_campaign(campaign_id, actor_run_id=run_id, actor_status=started.get("status") or "READY")
            status = ""
        if _cancelled(campaign_id):
            abort_run(run_id)
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        if status != "SUCCEEDED":
            run_data = wait_for_run(run_id, should_cancel=lambda: _cancelled(campaign_id))
        result = collect_run_items(run_data)
        _set_campaign(
            campaign_id,
            actor_run_id=result.get("run_id") or run_id,
            actor_dataset_id=result.get("dataset_id"),
            actor_status=result.get("status"),
        )

        items = result.get("items") or []
        if not items:
            output = fetch_run_output(run_data)
            outcome = str(output.get("outcome") or "").upper()
            if outcome in {"INVALID_INPUT", "UPSTREAM_FAILED", "CONFIG_ERROR"}:
                _set_campaign(campaign_id, actor_run_id="")
                raise RuntimeError(output.get("message") or f"LinkedIn actor reported {outcome}.")

        run_started = _parse_time(run_data.get("startedAt")) or _now()
        cutoff = run_started - timedelta(hours=24, minutes=5)
        campaign = _campaign(campaign_id) or campaign
        added = 0
        for index, item in enumerate(items):
            if index % 25 == 0 and _cancelled(campaign_id):
                raise ActorCancelled("LinkedIn campaign was cancelled.")
            record = normalize_batch_record(item, targets)
            if not record:
                continue
            commented_at = _parse_time(record["comment"].get("date"))
            if commented_at and commented_at < cutoff:
                continue
            if linkedin_leads.find_one({"campaign_id": campaign_id, "dedupe_key": record["dedupe_key"]}, {"_id": 1}):
                continue
            if not campaign.get("enrich_contacts"):
                record["enrichment"] = empty_enrichment()
            if _save_lead(campaign, record):
                added += 1
            if len(targets) == 1 and record["target_profile"].get("name") and not campaign.get("target_profile_name"):
                campaign["target_profile_name"] = record["target_profile"]["name"]
                _set_campaign(campaign_id, target_profile_name=campaign["target_profile_name"])

        logger.info("Daily LinkedIn campaign %s added %d comments from %d actor rows", campaign_id, added, len(items))
        noisy = filter_campaign_noise(campaign_id)
        _set_campaign(campaign_id, last_run_added=max(0, added - noisy))
        _refresh_stats(campaign_id)

        if campaign.get("enrich_contacts"):
            _enrich_daily_leads(campaign_id)
            _refresh_stats(campaign_id)
        if _cancelled(campaign_id):
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        leads = list(linkedin_leads.find(visible({"campaign_id": campaign_id})))
        if leads:
            _set_campaign(campaign_id, status="enriching")
            fill_and_save_missing_contacts(leads, should_cancel=lambda: _cancelled(campaign_id))
            _refresh_stats(campaign_id)
        if _cancelled(campaign_id):
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        classify_campaign_leads(campaign_id, should_cancel=lambda: _cancelled(campaign_id))
        if _cancelled(campaign_id):
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        if start_form_filling(campaign_id):
            logger.info("Daily LinkedIn campaign %s started contact-form filling", campaign_id)
            return
        if start_email_outreach(campaign_id):
            logger.info("Daily LinkedIn campaign %s started email outreach", campaign_id)
        _set_campaign(campaign_id, status="completed", completed_at=_now(), error="")
    except ActorCancelled:
        skip_remaining_form_fills(campaign_id, "Campaign was cancelled before this form was filled.")
        _set_campaign(campaign_id, status="cancelled", error="")
    except Exception as exc:
        logger.exception("Daily LinkedIn campaign %s failed", campaign_id)
        if _cancelled(campaign_id):
            skip_remaining_form_fills(campaign_id, "Campaign was cancelled before this form was filled.")
            _set_campaign(campaign_id, status="cancelled", error="")
            return
        _set_campaign(campaign_id, status="failed", error=str(exc)[:500])
