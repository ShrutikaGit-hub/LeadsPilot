"""Daily scheduling for LinkedIn campaigns."""
import logging
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo import ReturnDocument

from ..config import LINKEDIN_DAILY_RUN_HOUR, LINKEDIN_SCHEDULE_TIMEZONE
from ..db import linkedin_campaigns

logger = logging.getLogger("leadpilot.linkedin.scheduler")

DAILY = "daily"
IDLE_STATUSES = ("scheduled", "completed", "failed", "cancelled")
CHECK_INTERVAL_SECONDS = 30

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


def _loop():
    try:
        sync_schedule_hour()
    except Exception:
        logger.exception("Could not update LinkedIn daily run hour")
    while not _stop.is_set():
        try:
            dispatch_due_campaigns()
        except Exception:
            logger.exception("LinkedIn daily scheduler check failed")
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
