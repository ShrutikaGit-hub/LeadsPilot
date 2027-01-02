"""Daily scheduling for LinkedIn campaigns."""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo import ReturnDocument

from ..config import LINKEDIN_DAILY_RUN_HOUR, LINKEDIN_FOLLOW_UP_HOUR, LINKEDIN_SCHEDULE_TIMEZONE
from ..db import linkedin_campaigns, linkedin_leads
from .dedupe import dedupe_existing_posts

logger = logging.getLogger("leadpilot.linkedin.scheduler")

DAILY = "daily"
IDLE_STATUSES = ("scheduled", "completed", "failed", "cancelled")
CHECK_INTERVAL_SECONDS = 30
BOUNCE_CHECK_SECONDS = 300
_last_bounce_check = None
SENT_COPY_CHECK_SECONDS = 60
_last_sent_copy_check = None

_stop = threading.Event()
_thread = None
_lock = threading.Lock()


def resolve_timezone(name: str = "") -> str:
    for candidate in (name, LINKEDIN_SCHEDULE_TIMEZONE):
        if not candidate:
            continue
        try:
            ZoneInfo(candidate)
            return candidate
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return "UTC"


def next_daily_run(now: datetime, tz_name: str, hour: int = LINKEDIN_DAILY_RUN_HOUR) -> datetime:
    """Return the next occurrence of the daily run hour as a UTC datetime."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    zone = ZoneInfo(resolve_timezone(tz_name))
    local = now.astimezone(zone)
    target = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target = (local + timedelta(days=1)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return target.astimezone(timezone.utc)


def fresh_run_fields(now: datetime) -> dict:
    return {
        "status": "queued",
        "actor_run_id": "",
        "actor_dataset_id": "",
        "actor_status": "",
        "error": "",
        "cancel_requested": False,
        "retry_requested": False,
        "last_run_at": now,
        "updated_at": now,
    }


def with_pending_settings(campaign: dict) -> dict:
    """Return the campaign as it will be once its saved edits are applied."""
    pending = campaign.get("pending_settings") or {}
    merged = {k: v for k, v in campaign.items() if k != "pending_settings"}
    return {**merged, **pending}


def keep_started_sequences(campaign: dict, new_days):
    """Pin the old follow-up sequence on leads that are already part-way through it."""
    from .email_outreach import campaign_follow_up_days

    previous = campaign_follow_up_days(campaign)
    if new_days is None or previous == list(new_days):
        return
    linkedin_leads.update_many(
        {
            "campaign_id": str(campaign["_id"]),
            "email_sequence_active": True,
            "email_follow_up_days": {"$exists": False},
        },
        {"$set": {"email_follow_up_days": previous}},
    )


def apply_pending_settings(campaign_id):
    """Apply edits saved on the campaign. Called when a run starts."""
    campaign = linkedin_campaigns.find_one({"_id": campaign_id}) or {}
    pending = campaign.get("pending_settings")
    if not pending:
        return
    keep_started_sequences(campaign, pending.get("email_follow_up_days"))
    # Matching on the pending value leaves a newer edit in place for the next run.
    linkedin_campaigns.update_one(
        {"_id": campaign_id, "pending_settings": pending},
        {"$set": pending, "$unset": {"pending_settings": ""}},
    )


def _enqueue(campaign_id: str):
    from ..tasks import run_linkedin_campaign_task

    run_linkedin_campaign_task.apply_async(args=[campaign_id], queue="discovery")


def dispatch_due_campaigns(now: datetime = None) -> int:
    now = now or datetime.now(timezone.utc)
    due = linkedin_campaigns.find(
        {
            "schedule": DAILY,
            "schedule_enabled": True,
            "next_run_at": {"$lte": now},
            "status": {"$in": list(IDLE_STATUSES)},
        },
        {"next_run_at": 1, "schedule_timezone": 1},
    )
    started = 0
    for campaign in due:
        fields = fresh_run_fields(now)
        fields["schedule_hour"] = LINKEDIN_DAILY_RUN_HOUR
        fields["next_run_at"] = next_daily_run(now, campaign.get("schedule_timezone") or "")
        claimed = linkedin_campaigns.find_one_and_update(
            {
                "_id": campaign["_id"],
                "schedule_enabled": True,
                "next_run_at": campaign["next_run_at"],
                "status": {"$in": list(IDLE_STATUSES)},
            },
            {"$set": fields},
            return_document=ReturnDocument.AFTER,
        )
        if not claimed:
            continue
        campaign_id = str(claimed["_id"])
        try:
            apply_pending_settings(claimed["_id"])
            _enqueue(campaign_id)
            started += 1
            logger.info("Queued daily LinkedIn campaign %s", campaign_id)
        except Exception as exc:
            logger.exception("Could not queue daily LinkedIn campaign %s", campaign_id)
            linkedin_campaigns.update_one({"_id": claimed["_id"]}, {"$set": {
                "status": "failed",
                "error": f"Could not enqueue the daily run: {str(exc)[:400]}",
                "updated_at": datetime.now(timezone.utc),
            }})
    return started


def dispatch_due_emails(now: datetime = None) -> int:
    """Queue follow-up emails whose campaign wait interval is due."""
    from ..tasks import email_linkedin_lead_task

    now = now or datetime.now(timezone.utc)
    due = list(linkedin_leads.find(
        {
            "email_sequence_active": True,
            "email_status": "sent",
            "next_email_at": {"$lte": now},
        },
        {"campaign_id": 1, "next_email_at": 1},
    ).limit(50))
    started = 0
    for lead in due:
        claimed = linkedin_leads.find_one_and_update(
            {
                "_id": lead["_id"],
                "email_sequence_active": True,
                "email_status": "sent",
                "next_email_at": lead.get("next_email_at"),
            },
            {"$set": {"email_status": "queued", "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if not claimed:
            continue
        campaign_id = str(claimed.get("campaign_id") or "")
        try:
            email_linkedin_lead_task.apply_async(
                args=[str(claimed["_id"]), campaign_id], queue="discovery",
            )
            started += 1
            logger.info("Queued LinkedIn follow-up email for lead %s", claimed["_id"])
        except Exception:
            logger.exception("Could not queue LinkedIn follow-up email for lead %s", claimed["_id"])
            linkedin_leads.update_one({"_id": claimed["_id"]}, {"$set": {
                "email_status": "failed",
                "email_sequence_active": False,
                "next_email_at": None,
                "email_error": "Could not queue the follow-up email.",
                "updated_at": datetime.now(timezone.utc),
            }})
    return started


def sync_schedule_hour(now: datetime = None) -> int:
    """Move existing daily campaigns to the currently configured run hour."""
    now = now or datetime.now(timezone.utc)
    stale = linkedin_campaigns.find(
        {"schedule": DAILY, "schedule_hour": {"$ne": LINKEDIN_DAILY_RUN_HOUR}},
        {"schedule_timezone": 1},
    )
    updated = 0
    for campaign in stale:
        result = linkedin_campaigns.update_one(
            {"_id": campaign["_id"], "schedule_hour": {"$ne": LINKEDIN_DAILY_RUN_HOUR}},
            {"$set": {
                "schedule_hour": LINKEDIN_DAILY_RUN_HOUR,
                "next_run_at": next_daily_run(now, campaign.get("schedule_timezone") or ""),
                "updated_at": now,
            }},
        )
        updated += result.modified_count
    if updated:
        logger.info("Updated run hour for %d daily LinkedIn campaigns", updated)
    return updated


def reschedule_follow_ups_to_hour(now: datetime = None) -> int:
    """Move pending follow-ups onto the configured local hour."""
    from .email_outreach import campaign_follow_up_days, next_email_at

    now = now or datetime.now(timezone.utc)
    moved = 0
    for lead in linkedin_leads.find(
        {"email_sequence_active": True, "email_status": "sent", "next_email_at": {"$ne": None}},
        {"email_sent_at": 1, "email_step": 1, "email_follow_up_days": 1, "campaign_id": 1, "next_email_at": 1},
    ):
        sent = lead.get("email_sent_at")
        step = int(lead.get("email_step") or 0)
        if not sent or step < 1:
            continue
        campaign = linkedin_campaigns.find_one({"_id": lead.get("campaign_id")}, {"email_follow_up_days": 1}) or {}
        intervals = lead.get("email_follow_up_days")
        if intervals is None:
            intervals = campaign_follow_up_days(campaign)
        due = next_email_at(sent, step, intervals)
        if not due:
            continue
        current = lead.get("next_email_at")
        if current and current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        if current and abs((current - due).total_seconds()) < 60:
            continue
        linkedin_leads.update_one({"_id": lead["_id"]}, {"$set": {"next_email_at": due, "updated_at": now}})
        moved += 1
    if moved:
        logger.info("Moved %d pending LinkedIn follow-ups to %02d:00", moved, LINKEDIN_FOLLOW_UP_HOUR)
    return moved


def _loop():
    global _last_bounce_check, _last_sent_copy_check
    try:
        sync_schedule_hour()
    except Exception:
        logger.exception("Could not update LinkedIn daily run hour")
    try:
        reschedule_follow_ups_to_hour()
    except Exception:
        logger.exception("Could not move LinkedIn follow-ups to the send hour")
    try:
        dedupe_existing_posts()
    except Exception:
        logger.exception("Could not remove duplicate LinkedIn posts")
    while not _stop.is_set():
        try:
            dispatch_due_campaigns()
        except Exception:
            logger.exception("LinkedIn daily scheduler check failed")
        # Bounces are checked first so a bounced lead is not sent another follow-up.
        if _last_bounce_check is None or time.monotonic() - _last_bounce_check >= BOUNCE_CHECK_SECONDS:
            _last_bounce_check = time.monotonic()
            try:
                from .bounces import check_bounces
                check_bounces()
            except Exception:
                logger.exception("LinkedIn bounce check failed")
            try:
                from ..email_tracking import clean_stored_tracking
                clean_stored_tracking()
            except Exception:
                logger.exception("Could not clean email tracking data")
        try:
            dispatch_due_emails()
        except Exception:
            logger.exception("LinkedIn email follow-up check failed")
        if _last_sent_copy_check is None or time.monotonic() - _last_sent_copy_check >= SENT_COPY_CHECK_SECONDS:
            _last_sent_copy_check = time.monotonic()
            try:
                from .sent_copy import clean_sent_copies
                clean_sent_copies()
            except Exception:
                logger.exception("LinkedIn Sent copy cleanup failed")
        _stop.wait(CHECK_INTERVAL_SECONDS)


def start_scheduler():
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="linkedin-daily-scheduler", daemon=True)
        _thread.start()
        logger.info("LinkedIn daily scheduler started")


def stop_scheduler():
    _stop.set()
