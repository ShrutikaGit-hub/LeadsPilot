"""Aggregated numbers for the LinkedIn Report page."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..config import LINKEDIN_SCHEDULE_TIMEZONE
from ..email_tracking import clean_tracking, is_bounced, tracking_report
from .form_tracking import is_tracked as form_is_tracked

FORM_LABELS = {
    "confirmed": "Confirmed", "attempted": "Attempted", "submitted": "Submitted", "failed": "Failed",
    "skipped": "Skipped", "needs_review": "Needs review", "no_form": "No form",
    "no_website": "No website", "not_requested": "Not requested", "queued": "Queued",
}
FORM_ALIASES = {"timeout": "failed", "already_submitted": "skipped"}
FORM_SUCCESS = ("confirmed", "attempted", "submitted")
EMAIL_LABELS = {
    "sent": "Delivered", "bounced": "Bounced", "email_failed": "Failed", "no_email": "No email found",
    "skipped": "Skipped", "stopped": "Stopped", "queued": "Queued", "not_requested": "Not requested",
}
ENGAGEMENT_LABELS = {
    "clicked": "Profile clicked", "opened": "Opened only", "not_opened": "Not opened", "bounced": "Bounced",
}
FORM_ENGAGEMENT_LABELS = {"clicked": "Profile clicked", "not_clicked": "Not clicked"}
RELEVANCE_LABELS = {"relevant": "Relevant", "not_relevant": "Not relevant", "unmarked": "Not marked"}


def _label(labels: dict, key: str) -> str:
    return labels.get(key) or key.replace("_", " ").capitalize()


def _chart(counts: Counter, labels: dict = None) -> dict:
    return {
        "total": sum(counts.values()),
        "statuses": [
            {"status": key, "label": _label(labels or {}, key), "count": count}
            for key, count in counts.most_common() if count
        ],
    }


def _rate(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def _zone():
    try:
        return ZoneInfo(LINKEDIN_SCHEDULE_TIMEZONE or "Asia/Kolkata")
    except Exception:
        return timezone.utc


def _day(value, zone):
    if not isinstance(value, datetime):
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(zone).date()


def _form_status(lead) -> str:
    value = lead.get("form_submit_status") or "not_requested"
    return FORM_ALIASES.get(value, value)


def _emailed(lead) -> bool:
    return int(lead.get("email_step") or 0) >= 1


def _email_status(lead) -> str:
    if is_bounced(lead):
        return "bounced"
    if _emailed(lead):
        # A lead skipped or stopped after an email went out was still emailed.
        return "sent"
    value = lead.get("email_status") or "not_requested"
    return {"sending": "queued", "failed": "email_failed"}.get(value, value)


def _group(name: str) -> dict:
    return {"name": name, "leads": 0, "forms": 0, "emailed": 0, "bounced": 0, "tracked": 0, "opened": 0, "clicked": 0}


def _add(group: dict, lead: dict, tracked: dict | None):
    group["leads"] += 1
    group["forms"] += _form_status(lead) in FORM_SUCCESS
    group["emailed"] += _emailed(lead)
    group["bounced"] += is_bounced(lead)
    if tracked and tracked["status"] != "bounced":
        group["tracked"] += 1
        group["opened"] += bool(tracked["opened_at"])
        group["clicked"] += bool(tracked["clicked_at"])


def _finish(groups) -> list[dict]:
    rows = sorted(groups, key=lambda g: -g["leads"])
    return [{**g, "open_rate": _rate(g["opened"], g["tracked"])} for g in rows]


def build_report(leads, campaign_names: dict) -> dict:
    zone = _zone()
    leads = [clean_tracking(lead) for lead in leads]
    emailed = [lead for lead in leads if _emailed(lead)]
    tracking = tracking_report(emailed)
    tracked = {row["id"]: row for row in tracking["items"]}
    for row in tracking["items"]:
        row["campaign_name"] = campaign_names.get(row["campaign_id"], "")

    forms, emails, relevance, bounces, sources = Counter(), Counter(), Counter(), Counter(), Counter()
    campaigns, categories, profiles = {}, {}, {}
    daily: dict = {}

    def bump(value, key):
        day = _day(value, zone)
        if day:
            daily.setdefault(day, Counter())[key] += 1

    for lead in leads:
        row = tracked.get(str(lead.get("_id")))
        forms[_form_status(lead)] += 1
        emails[_email_status(lead)] += 1
        relevance[lead.get("relevance") or "unmarked"] += 1
        cid = str(lead.get("campaign_id") or "")
        _add(campaigns.setdefault(cid, {"id": cid, **_group(campaign_names.get(cid) or "Unknown campaign")}), lead, row)
        category = (lead.get("industry_category") or "").strip() or "No category"
        _add(categories.setdefault(category, _group(category)), lead, row)
        profile = lead.get("target_profile") or {}
        url = (profile.get("url") or "").rstrip("/")
        if url:
            name = profile.get("name") or url.rsplit("/", 1)[-1]
            _add(profiles.setdefault(url.lower(), _group(name)), lead, row)
        bump(lead.get("created_at"), "leads")
        if not _emailed(lead):
            continue
        sources[lead.get("email_source") or "unknown"] += 1
        if is_bounced(lead):
            bounces[lead.get("email_bounce_reason") or "Delivery failed"] += 1
        for item in lead.get("email_history") or []:
            bump(item.get("sent_at"), "emails")
            bump(item.get("opened_at"), "opens")

    trend = []
    if daily:
        end = max(daily)
        start = max(min(daily), end - timedelta(days=29))
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            counts = daily.get(day, Counter())
            trend.append({"date": day.isoformat(), **{k: counts[k] for k in ("leads", "emails", "opens")}})

    bounced = sum(bounces.values())
    total_forms = sum(forms[s] for s in FORM_SUCCESS)
    reached = sum(1 for lead in leads if _form_status(lead) in FORM_SUCCESS or _email_status(lead) == "sent")
    summary = tracking["summary"]
    return {
        "campaigns": len(campaigns),
        "leads": len(leads),
        "reached": reached,
        "reach_rate": _rate(reached, len(leads)),
        "forms_filled": total_forms,
        "form_rate": _rate(total_forms, len(leads)),
        "emails_sent": len(emailed),
        "total_emails": sum(max(len(l.get("email_history") or []), int(l.get("email_step") or 0)) for l in emailed),
        "bounced": bounced,
        "bounce_rate": _rate(bounced, len(emailed)),
        "sequences_active": sum(1 for lead in leads if lead.get("email_sequence_active")),
        "funnel": [
            {"label": "Leads collected", "count": len(leads)},
            {"label": "Emailed", "count": len(emailed)},
            {"label": "Delivered", "count": len(emailed) - bounced},
            {"label": "Delivered with tracking", "count": summary["delivered_leads"]},
            {"label": "Opened", "count": summary["opened"]},
            {"label": "Profile clicked", "count": summary["clicked"]},
        ],
        "form_chart": _chart(forms, FORM_LABELS),
        "form_engagement_chart": _chart(Counter(
            "clicked" if lead.get("form_clicked_at") else "not_clicked" for lead in leads if form_is_tracked(lead)
        ), FORM_ENGAGEMENT_LABELS),
        "email_chart": _chart(emails, EMAIL_LABELS),
        "engagement_chart": _chart(Counter(r["status"] for r in tracking["items"]), ENGAGEMENT_LABELS),
        "relevance_chart": _chart(relevance, RELEVANCE_LABELS),
        "bounce_chart": _chart(bounces),
        "source_chart": _chart(sources),
        "trend": trend,
        "by_campaign": _finish(campaigns.values()),
        "by_category": _finish(categories.values()),
        "by_profile": _finish(profiles.values()),
        "tracking": tracking,
    }
