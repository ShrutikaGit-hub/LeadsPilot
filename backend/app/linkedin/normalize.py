import hashlib
import ast
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from .urls import clean_linkedin_url, is_linkedin_url, profile_slug, same_profile


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def pick(item: dict, *keys) -> Any:
    for key in keys:
        if not isinstance(item, dict):
            return None
        if key in item and item.get(key) not in (None, ""):
            return item.get(key)
        if "." in key:
            current: Any = item
            for part in key.split("."):
                current = current.get(part) if isinstance(current, dict) else None
            if current not in (None, ""):
                return current
    return None


def _nested(item: dict, *paths) -> dict:
    for path in paths:
        value = pick(item, path)
        if isinstance(value, dict):
            return value
    return {}


def _int_or_none(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _iso_date(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.isoformat()
    if isinstance(value, (int, float)):
        number = float(value)
        if number > 10_000_000_000:
            number = number / 1000.0
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.isoformat()
    except ValueError:
        return text


def _reaction_count(item: dict) -> Optional[int]:
    engagement = _as_dict(item.get("engagement"))
    for value in (
        item.get("commentLikeCount"),
        item.get("commentReactions"),
        item.get("comment_likes"),
        item.get("likes"),
        engagement.get("likes"),
        pick(item, "engagement.likes"),
    ):
        count = _int_or_none(value)
        if count is not None:
            return count
    reactions = item.get("comment_reactions") or engagement.get("reactions")
    if isinstance(reactions, list):
        total = 0
        found = False
        for row in reactions:
            count = _int_or_none(_as_dict(row).get("count"))
            if count is not None:
                total += count
                found = True
        if found:
            return total
    return None


def _stable_hash(*parts: str) -> str:
    payload = "|".join((p or "").strip().lower() for p in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def dedupe_key(target_profile_url: str, comment_id: str, comment_url: str, comment_text: str, post_url: str) -> str:
    identity = comment_id or comment_url or _stable_hash(comment_text, post_url)
    return _stable_hash(profile_slug(target_profile_url) or target_profile_url, identity)


POST_ID_RE = re.compile(r"(activity|ugcPost|share)(?::|%3A|-)(\d{10,})", re.I)


def post_key(post_url: str, comment_url: str = "", post_id: str = "") -> str:
    """Stable identity for the post a comment was written on."""
    for url in (post_url, comment_url):
        match = POST_ID_RE.search(url or "")
        if match:
            return f"{match.group(1).lower()}:{match.group(2)}"
    if post_id:
        return f"activity:{post_id}" if post_id.isdigit() else post_id.lower()
    return (post_url or "").split("?")[0].split("#")[0].rstrip("/").lower()


def _commenter(item: dict) -> dict:
    actor = _nested(item, "actor", "commenter", "author")
    return {
        "name": _as_text(
            pick(actor, "name") or pick(item, "commenter_name", "commentAuthorName", "commenterName", "profileName")
        ),
        "linkedin_url": clean_linkedin_url(
            _as_text(
                pick(actor, "linkedinUrl", "url")
                or pick(item, "commenter_linkedin_url", "commenterProfileUrl", "profileUrl")
            )
        ),
        "headline": _as_text(
            pick(actor, "position", "headline", "info") or pick(item, "commenter_headline", "profileHeadline")
        ),
    }


def _author_url(value: str) -> str:
    url = clean_linkedin_url(value)
    # Some actors append a tab such as /posts to company links.
    match = re.match(r"^(https://www\.linkedin\.com/company/[^/]+)", url)
    return match.group(1) if match else url


def _post_block(item: dict) -> dict:
    post = _nested(item, "post", "originalPost", "parentPost")
    author = _nested(post, "author") or _nested(item, "postAuthor", "post_author")
    posted_at = _as_dict(post.get("postedAt"))
    return {
        "url": _as_text(
            pick(post, "linkedinUrl", "url", "shareUrl")
            or pick(item, "post_url", "postUrl", "originalPostUrl")
        ),
        "content": _as_text(pick(post, "content", "text") or pick(item, "post_text", "postText", "postTextPreview")),
        "date": _iso_date(
            pick(posted_at, "date", "timestamp")
            or pick(post, "createdAt", "postedAt")
            or pick(item, "post_created_at", "publishedAt")
        ),
        "author_name": _as_text(
            pick(author, "name") or pick(item, "post_author_name", "postAuthorName", "authorName")
        ),
        "author_linkedin_url": _author_url(
            _as_text(
                pick(author, "linkedinUrl", "url")
                or pick(item, "post_author_linkedin_url", "postAuthorUrl", "authorUrl")
            )
        ),
        "author_headline": _as_text(
            pick(author, "info", "headline", "position")
            or pick(item, "post_author_headline", "postAuthorHeadline", "authorHeadline")
        ),
        "author_website": _as_text(pick(author, "website") or pick(item, "post_author_website")),
        "author_type": _as_text(pick(author, "type") or pick(item, "post_author_type", "postAuthorType")),
    }


def normalize_comment_record(item: dict, target_profile_url: str, target_profile_name: str = "") -> Optional[dict]:
    """Map one actor dataset row into the LinkedIn lead shape.

    Returns None when the row is not a comment written by the target profile
    on another author's post.
    """
    if not isinstance(item, dict):
        return None
    mode = _as_text(pick(item, "scraperMode", "recordType")).lower()
    if mode and mode not in {"comments", "comment"}:
        return None

    commenter = _commenter(item)
    post = _post_block(item)
    comment_text = _as_text(
        pick(item, "commentary", "comment_text", "commentText", "text", "comment")
    )
    comment_url = _as_text(pick(item, "linkedinUrl", "activityUrl", "comment_url", "commentUrl", "url"))
    comment_id = _as_text(pick(item, "id", "activityId", "comment_id", "commentUrn", "urn", "commentId"))
    comment_date = _iso_date(
        pick(item, "createdAt", "comment_created_at", "commentPublishedAt", "createdAtTimestamp")
    )

    if commenter["linkedin_url"] and not same_profile(commenter["linkedin_url"], target_profile_url):
        return None
    if post["author_linkedin_url"] and same_profile(post["author_linkedin_url"], target_profile_url):
        return None
    if not comment_text and not comment_url and not comment_id:
        return None

    website = post["author_website"] if post["author_website"] and not is_linkedin_url(post["author_website"]) else ""
    key = dedupe_key(target_profile_url, comment_id, comment_url, comment_text, post["url"])
    return {
        "dedupe_key": key,
        "post_key": post_key(post["url"], comment_url, _as_text(item.get("postId"))) or key,
        "target_profile": {
            "url": target_profile_url,
            "name": target_profile_name or commenter["name"] or None,
        },
        "comment": {
            "id": comment_id or None,
            "text": comment_text or None,
            "url": comment_url or None,
            "date": comment_date,
            "reaction_count": _reaction_count(item),
        },
        "post": {
            "url": post["url"] or None,
            "content": post["content"] or None,
            "date": post["date"],
            "author_name": post["author_name"] or None,
            "author_linkedin_url": post["author_linkedin_url"] or None,
            "author_headline": post["author_headline"] or None,
        },
        "lead": {
            "name": post["author_name"] or None,
            "linkedin_url": post["author_linkedin_url"] or None,
            "headline": post["author_headline"] or None,
            "job_title": None,
            "company": None,
        },
        "enrichment": {
            "status": "pending",
            "company_name": None,
            "job_title": None,
            "company_website": website or None,
            "business_email": None,
            "business_phone": None,
            "company_linkedin_url": post["author_linkedin_url"]
            if post["author_type"] == "company" or "/company/" in (post["author_linkedin_url"] or "")
            else None,
            "source": None,
        },
        "source": {
            "provider_record_id": comment_id or None,
            "raw_keys": sorted(str(k) for k in item.keys())[:40],
        },
    }


def normalize_batch_record(item: dict, targets: dict) -> Optional[dict]:
    """Map one row from a multi-profile run. `targets` maps profile slug to URL."""
    if not isinstance(item, dict):
        return None
    commenter_url = _commenter(item)["linkedin_url"]
    handle = _as_text(item.get("profileHandle")).lower()
    target = targets.get(profile_slug(commenter_url)) or targets.get(handle)
    if not target:
        if len(targets) == 1:
            target = next(iter(targets.values()))
        elif profile_slug(commenter_url):
            # The actor may return a canonical alias of a requested profile.
            target = commenter_url
        else:
            return None
    elif commenter_url and not same_profile(commenter_url, target):
        item = {**item, "profileUrl": target}
    return normalize_comment_record(item, target)


def clean_phone(values) -> Optional[str]:
    """Return the first usable phone number from strings or {'number': ...} records."""
    phones = values if isinstance(values, list) else [values]
    for item in phones:
        if isinstance(item, str) and item.strip().startswith("{"):
            try:
                item = ast.literal_eval(item.strip())
            except (ValueError, SyntaxError):
                continue
        if isinstance(item, dict):
            item = item.get("number") or item.get("phone") or item.get("phoneNumber")
        text = str(item or "").strip()
        if sum(ch.isdigit() for ch in text) >= 8:
            return text
    return None


def empty_enrichment() -> dict:
    return {
        "status": "skipped",
        "company_name": None,
        "job_title": None,
        "company_website": None,
        "business_email": None,
        "business_phone": None,
        "company_linkedin_url": None,
        "source": None,
    }


def compact_source_preview(item: dict) -> str:
    try:
        return json.dumps({k: item.get(k) for k in list(item)[:8]}, default=str)[:400]
    except Exception:
        return ""
