import hashlib
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, timezone
from urllib.parse import urlparse

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready, worker_shutdown
from pymongo import ReturnDocument
from redis import Redis

from .celery_app import celery_app
from .config import (
    REDIS_URL,
    FORM_DOMAIN_COOLDOWN_SECONDS,
    LEAD_SUBMIT_TIMEOUT_SECONDS,
    DISCOVERY_TASK_TIME_LIMIT_SECONDS,
    LINKEDIN_TASK_TIME_LIMIT_SECONDS,
)
from .linkedin.email_outreach import process_linkedin_lead_email
from .linkedin.outreach import process_linkedin_lead_form
from .linkedin.scheduler import start_scheduler, stop_scheduler
from .linkedin.service import process_linkedin_campaign, process_released_lead
from .db import campaigns, leads
from .services import (
    process_campaign,
    process_direct_website,
    qualify_contact_form,
    generate_personalized_message,
    submit_contact_form,
    find_previous_submission,
    already_submitted_fields,
    exclude_site,
    NO_FORM_STATUSES,
    SUBMITTED_STATUSES,
)

redis_client = Redis.from_url(REDIS_URL, decode_responses=True)
logger = logging.getLogger("leadpilot.submissions")

FAILED_SUBMIT_STATUSES = ("failed", "timeout", "needs_review")


def _dispatch_submission(lead_id, campaign_id, sender, template, subject, city, url, ai_prompt=""):
    campaigns.update_one(
        {"_id": campaign_id},
        {"$inc": {"submission_total": 1}, "$set": {"status": "processing_submissions"}},
    )
    try:
        submit_lead_task.apply_async(
            args=[lead_id, campaign_id, sender, template, subject, city, url, ai_prompt],
            queue="browser",
        )
    except Exception:
        campaigns.update_one({"_id": campaign_id}, {"$inc": {"submission_total": -1}})
        logger.exception("Campaign %s: could not queue form submission for lead %s", campaign_id, lead_id)
        raise


def _finalize_if_ready(campaign_id):
    campaign = campaigns.find_one({"_id": campaign_id})
    if not campaign or not campaign.get("discovery_complete") or campaign.get("status") == "failed":
        return
    total = int(campaign.get("submission_total", 0))
    done = int(campaign.get("submission_completed", 0))
    if done >= total:
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "completed",
            "completed_at": datetime.now(timezone.utc),
        }})


@celery_app.task(
    name="app.tasks.run_campaign_task",
    soft_time_limit=DISCOVERY_TASK_TIME_LIMIT_SECONDS,
    time_limit=DISCOVERY_TASK_TIME_LIMIT_SECONDS + 300,
)
def run_campaign_task(campaign_id, query, city, provider, limit, auto_submit,
                      sender, message_template, subject, ai_prompt=""):
    process_campaign(
        campaign_id, query, city, provider, limit, campaigns, leads,
        auto_submit, sender, message_template, subject,
        submit_dispatcher=_dispatch_submission,
        ai_prompt=ai_prompt,
    )
    _finalize_if_ready(campaign_id)


@celery_app.task(
    name="app.tasks.run_linkedin_campaign_task",
    soft_time_limit=LINKEDIN_TASK_TIME_LIMIT_SECONDS,
    time_limit=LINKEDIN_TASK_TIME_LIMIT_SECONDS + 300,
)
def run_linkedin_campaign_task(campaign_id):
    process_linkedin_campaign(campaign_id)


@celery_app.task(
    name="app.tasks.process_released_lead_task",
    soft_time_limit=LINKEDIN_TASK_TIME_LIMIT_SECONDS,
    time_limit=LINKEDIN_TASK_TIME_LIMIT_SECONDS + 300,
)
def process_released_lead_task(lead_id):
    process_released_lead(lead_id)


@celery_app.task(
    bind=True,
    name="app.tasks.submit_linkedin_lead_task",
    max_retries=100,
    default_retry_delay=20,
    acks_late=False,
    soft_time_limit=LEAD_SUBMIT_TIMEOUT_SECONDS,
    time_limit=LEAD_SUBMIT_TIMEOUT_SECONDS + 60,
)
def submit_linkedin_lead_task(self, lead_id, campaign_id):
    """Resolve the company website, generate a post-based message, and fill the contact form."""
    from hashlib import sha256
    from urllib.parse import urlparse

    from .db import linkedin_campaigns, linkedin_leads
    from .linkedin.outreach import _complete_lead, known_website

    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    lead = linkedin_leads.find_one({"_id": lead_id}) or {}
    website = lead.get("outreach_website") or known_website(lead)
    host = (urlparse(website).hostname or "").lower() if website else ""
    if host:
        lock_key = "leadpilot:form-domain:" + sha256(host.encode()).hexdigest()
        lock_value = self.request.id or "worker"
        lock_acquired = redis_client.set(
            lock_key, lock_value, nx=True, ex=max(5, FORM_DOMAIN_COOLDOWN_SECONDS)
        )
        if not lock_acquired:
            raise self.retry(countdown=max(10, FORM_DOMAIN_COOLDOWN_SECONDS // 2))

    logger.info("LinkedIn campaign %s lead %s: contact-form fill starting", campaign_id, lead_id)
    try:
        return process_linkedin_lead_form(lead_id, campaign_id)
    except SoftTimeLimitExceeded:
        result = {
            "form_submit_status": "failed",
            "form_submit_message": "Stopped after the form-fill time limit; moved on to the next lead.",
            "ai_message_status": "not_generated",
        }
        _complete_lead(lead_id, campaign_id, result)
        return result
    except Exception as exc:
        result = {
            "form_submit_status": "failed",
            "form_submit_message": f"Form fill error: {type(exc).__name__}: {str(exc)[:200]}",
            "ai_message_status": "not_generated",
        }
        _complete_lead(lead_id, campaign_id, result)
        raise


@celery_app.task(name="app.tasks.email_linkedin_lead_task", max_retries=0)
def email_linkedin_lead_task(lead_id, campaign_id):
    """Find a public email and send LinkedIn outreach or a follow-up."""
    from .db import linkedin_leads

    logger.info("LinkedIn campaign %s lead %s: outreach email starting", campaign_id, lead_id)
    try:
        return process_linkedin_lead_email(lead_id, campaign_id)
    except Exception as exc:
        logger.exception("LinkedIn fallback email failed for lead %s", lead_id)
        linkedin_leads.update_one(
            {"_id": lead_id, "email_status": {"$in": ["queued", "sending"]}},
            {"$set": {
                "email_status": "failed",
                "email_sequence_active": False,
                "next_email_at": None,
                "email_error": f"Email error: {type(exc).__name__}: {str(exc)[:200]}",
                "updated_at": datetime.now(timezone.utc),
            }},
        )
        return {
            "email_status": "failed",
            "email_error": f"{type(exc).__name__}: {str(exc)[:200]}",
        }


@worker_ready.connect
def _start_linkedin_scheduler(**_kwargs):
    start_scheduler()


@worker_shutdown.connect
def _stop_linkedin_scheduler(**_kwargs):
    stop_scheduler()


@celery_app.task(name="app.tasks.run_direct_campaign_task")
def run_direct_campaign_task(campaign_id, website_url, city, auto_submit,
                             sender, message_template, subject, ai_prompt=""):
    process_direct_website(
        campaign_id, website_url, city, campaigns, leads, auto_submit,
        sender, message_template, subject,
        submit_dispatcher=_dispatch_submission,
        ai_prompt=ai_prompt,
    )
    _finalize_if_ready(campaign_id)


def _complete_lead(lead_id, campaign_id, result):
    leads.update_one({"_id": lead_id}, {"$set": {
        **result,
        "submission_state": "done",
        "submission_completed_at": datetime.now(timezone.utc),
    }})
    status = result.get("form_submit_status", "")
    outcome = (
        "submission_succeeded" if status in SUBMITTED_STATUSES
        else "submission_failed" if status in FAILED_SUBMIT_STATUSES
        else "submission_skipped"
    )
    campaigns.update_one({"_id": campaign_id}, {"$inc": {"submission_completed": 1, outcome: 1}})
    logger.info("Campaign %s lead %s: form submission %s (status=%s)",
                campaign_id, lead_id, outcome.removeprefix("submission_"), status)
    _finalize_if_ready(campaign_id)


def _timeout_result(minutes=None):
    minutes = minutes if minutes is not None else max(1, LEAD_SUBMIT_TIMEOUT_SECONDS // 60)
    return {
        "form_qualification_status": "timeout",
        "form_qualification_detail": f"Lead processing exceeded the {minutes}-minute limit.",
        "form_submit_status": "timeout",
        "form_submit_message": (
            f"Stopped after {minutes} minutes without completing this lead; "
            "moved on to the next lead."
        ),
        "ai_message_status": "not_generated",
        "ai_message_error": "Timed out before message generation/submission finished.",
        "form_fields_filled": [],
        "form_fields_missing": [],
    }


def _run_submission_steps(lead_id, campaign_id, sender, template, subject, city, submit_url, ai_prompt, lead,
                          state="", country=""):
    """
    Qualify -> Gemini -> fill/submit. Returns the final result dict.
    Does not mark the lead done; the caller completes it.
    """
    qualification = qualify_contact_form(submit_url)
    found_on = qualification.get("form_page_url")
    update = dict(qualification)
    if found_on:
        update["form_detected_url"] = found_on
        update["has_contact_form"] = True
        if not lead.get("contact_page"):
            update["contact_page"] = found_on
    leads.update_one({"_id": lead_id}, {"$set": update})

    if qualification["form_qualification_status"] != "qualified":
        status = qualification["form_qualification_status"]
        submit_status = (
            "skipped" if status == "captcha_manual_review"
            else "needs_review" if status == "inspection_error"
            else "failed" if status == "site_unreachable"
            else "no_form"
        )
        result = {
            **qualification,
            "form_submit_status": submit_status,
            "form_submit_message": qualification["form_qualification_detail"],
            "ai_message_status": "not_generated",
            "ai_message_error": "Gemini generation skipped because form qualification did not pass.",
            "generated_message": "",
            "form_fields_filled": [],
            "form_fields_missing": [],
        }
        if status in NO_FORM_STATUSES:
            exclude_site(
                lead.get("website") or submit_url,
                status,
                qualification.get("form_qualification_detail", ""),
                lead_id,
            )
            result["hidden"] = True
            # A missing form is a submission outcome; the scraped lead still counts as saved.
            campaigns.update_one({"_id": campaign_id}, {"$inc": {"excluded_no_form": 1}})
        return result

    location_label = ", ".join(x for x in (city, state, country) if x) or city
    message, ai_status, ai_error = generate_personalized_message(
        website_url=lead.get("website") or submit_url,
        business_name=lead.get("name") or "your business",
        city=location_label,
        sender=sender or {},
        fallback_template=template,
        subject=subject,
        ai_prompt=ai_prompt,
    )
    leads.update_one({"_id": lead_id}, {"$set": {
        "generated_message": message,
        "ai_message_status": ai_status,
        "ai_message_error": ai_error,
        "ai_model": "Gemini URL Context",
    }})

    result = submit_contact_form(
        found_on or submit_url, sender or {}, message, subject,
        qualification=qualification, city=city or "", state=state or "", country=country or "",
    )
    return {"ai_message_status": ai_status, **qualification, **result}


def _run_steps_with_hard_timeout(kwargs, timeout_seconds):
    """
    Run lead submission with a hard wall-clock budget.

    Uses a worker thread + future timeout so this works on Windows Celery
    --pool=solo (process spawn was failing with ModuleNotFoundError: app).
    On timeout the task returns immediately so the next lead can start.
    """
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(_run_submission_steps, **kwargs)
    try:
        result = future.result(timeout=max(30, timeout_seconds))
        executor.shutdown(wait=False, cancel_futures=True)
        return result, False
    except FuturesTimeout:
        executor.shutdown(wait=False, cancel_futures=True)
        return _timeout_result(), True
    except Exception as exc:
        executor.shutdown(wait=False, cancel_futures=True)
        return {
            "form_qualification_status": "processing_error",
            "form_qualification_detail": f"{type(exc).__name__}: {str(exc)[:200]}",
            "form_submit_status": "failed",
            "form_submit_message": f"Browser worker error: {type(exc).__name__}: {str(exc)[:200]}",
            "ai_message_status": "not_generated",
            "form_fields_filled": [],
            "form_fields_missing": [],
            "_traceback": traceback.format_exc()[-500:],
        }, False


@celery_app.task(
    bind=True,
    name="app.tasks.submit_lead_task",
    max_retries=100,
    default_retry_delay=20,
    acks_late=False,
    soft_time_limit=LEAD_SUBMIT_TIMEOUT_SECONDS,
    time_limit=LEAD_SUBMIT_TIMEOUT_SECONDS + 60,
)
def submit_lead_task(self, lead_id, campaign_id, sender, template, subject, city, submit_url, ai_prompt=""):
    """
    Authorization -> domain cooldown -> claim -> qualification -> Gemini
    -> fill/submit. Each lead has a hard 5-minute wall-clock budget; on timeout
    the worker kills that lead's process and moves to the next queued lead.
    """
    campaign = campaigns.find_one({"_id": campaign_id}) or {}
    if not ai_prompt:
        ai_prompt = campaign.get("ai_prompt") or ""
    if not campaign.get("authorized_outreach"):
        result = {
            "form_qualification_status": "not_checked",
            "form_qualification_detail": "Campaign authorization was not confirmed.",
            "form_submit_status": "skipped",
            "form_submit_message": "No form was submitted.",
            "ai_message_status": "not_generated",
            "ai_message_error": "",
            "form_fields_filled": [],
            "form_fields_missing": [],
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    host = (urlparse(submit_url).hostname or "").lower()
    if not host:
        result = {
            "form_qualification_status": "not_qualified",
            "form_qualification_detail": "No valid contact page URL was available.",
            "form_submit_status": "no_form",
            "form_submit_message": "No valid contact page URL was available for inspection.",
            "ai_message_status": "not_generated",
            "ai_message_error": "",
            "form_fields_filled": [],
            "form_fields_missing": [],
        }
        _complete_lead(lead_id, campaign_id, result)
        return result

    lock_key = "leadpilot:form-domain:" + hashlib.sha256(host.encode()).hexdigest()
    lock_value = self.request.id or "worker"
    lock_acquired = redis_client.set(
        lock_key, lock_value, nx=True, ex=max(5, FORM_DOMAIN_COOLDOWN_SECONDS)
    )
    if not lock_acquired:
        raise self.retry(countdown=max(10, FORM_DOMAIN_COOLDOWN_SECONDS // 2))

    lead = leads.find_one_and_update(
        {"_id": lead_id, "submission_state": {"$nin": ["processing", "done"]}},
        {"$set": {
            "submission_state": "processing",
            "submission_started_at": datetime.now(timezone.utc),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not lead:
        return {"status": "already_claimed"}

    # Another campaign may have filled this website's form after discovery queued it.
    previous = find_previous_submission(leads, lead.get("website") or submit_url, exclude_id=lead_id)
    if previous:
        result = {k: v for k, v in already_submitted_fields(previous).items()
                  if k not in ("emails", "phones", "contact_page", "submission_state")}
        result.setdefault("form_fields_filled", previous.get("form_fields_filled") or [])
        result.setdefault("form_fields_missing", previous.get("form_fields_missing") or [])
        _complete_lead(lead_id, campaign_id, result)
        return result

    work_kwargs = {
        "lead_id": lead_id,
        "campaign_id": campaign_id,
        "sender": sender or {},
        "template": template,
        "subject": subject,
        "city": city or campaign.get("city") or "",
        "state": campaign.get("state") or "",
        "country": campaign.get("country") or "",
        "submit_url": submit_url,
        "ai_prompt": ai_prompt,
        "lead": {
            "website": lead.get("website"),
            "name": lead.get("name"),
            "contact_page": lead.get("contact_page"),
        },
    }

    logger.info("Campaign %s lead %s: form submission attempt url=%s", campaign_id, lead_id, submit_url)
    campaigns.update_one({"_id": campaign_id}, {"$inc": {"submission_attempts": 1}})
    try:
        result, timed_out = _run_steps_with_hard_timeout(
            work_kwargs,
            max(30, LEAD_SUBMIT_TIMEOUT_SECONDS),
        )
        result.pop("_traceback", None)
        _complete_lead(lead_id, campaign_id, result)
        return result
    except SoftTimeLimitExceeded:
        result = _timeout_result()
        _complete_lead(lead_id, campaign_id, result)
        return result
    except Exception as exc:
        result = {
            "form_qualification_status": "processing_error",
            "form_qualification_detail": f"{type(exc).__name__}: {str(exc)[:200]}",
            "form_submit_status": "failed",
            "form_submit_message": f"Browser worker error: {type(exc).__name__}: {str(exc)[:200]}",
            "ai_message_status": "not_generated",
            "form_fields_filled": [],
            "form_fields_missing": [],
        }
        _complete_lead(lead_id, campaign_id, result)
        raise
