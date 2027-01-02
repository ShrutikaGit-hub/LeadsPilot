"""Remove tracking from the sender's own copy of outreach emails.

Gmail stores the exact message that was sent in the Sent folder, tracking pixel
included. Replacing that copy with one without tracking means the sending team
can read sent mail without adding opens or clicks. The recipient's copy is untouched.
"""
from __future__ import annotations

import email
import imaplib
import logging
import quopri
import re
from datetime import datetime, timedelta, timezone
from email import policy
from html import escape as html_escape

from .. import config
from pymongo.errors import DuplicateKeyError

from ..db import db, linkedin_leads

logger = logging.getLogger("leadpilot.linkedin.sent_copy")

PIXEL_RE = re.compile(r'\n?<img src="[^"]*/api/track/open/([A-Za-z0-9_-]{16,64})"[^>]*>')
CLICK_RE = re.compile(r'https?://[^\s"<>]+/api/track/click/([A-Za-z0-9_-]{16,64})')
# Each swap takes several seconds, so keep runs short to avoid holding up the scheduler.
MAX_PER_RUN = 10
MAX_ATTEMPTS = 5
# Holds the original message while it is being swapped, and a lock shared by all schedulers.
backups = db["email_sent_copy_backups"]


def enabled() -> bool:
    return bool(config.EMAIL_CLEAN_SENT_COPY and config.IMAP_HOST and config.IMAP_USERNAME and config.IMAP_PASSWORD)


def _text(part) -> str:
    return (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", errors="strict")


def _text_parts(message):
    for part in message.walk():
        if part.get_content_type() in ("text/plain", "text/html") and not part.get_filename():
            yield part


def pixel_tokens(raw: bytes) -> set[str]:
    message = email.message_from_bytes(raw)
    return {token for part in _text_parts(message) for token in PIXEL_RE.findall(_text(part))}


def strip_tracking(raw: bytes, profile_url: str = "") -> bytes:
    """Return the same message without the open pixel or tracked profile link."""
    message = email.message_from_bytes(raw, policy=policy.compat32)
    for part in _text_parts(message):
        body = _text(part)
        cleaned = PIXEL_RE.sub("", body)
        if profile_url:
            target = html_escape(profile_url, quote=True) if part.get_content_type() == "text/html" else profile_url
            cleaned = CLICK_RE.sub(lambda _: target, cleaned)
        if cleaned == body:
            continue
        encoded = quopri.encodestring(cleaned.encode("utf-8")).decode("ascii")
        part.set_payload(encoded)
        del part["Content-Transfer-Encoding"]
        part["Content-Transfer-Encoding"] = "quoted-printable"
        part.set_param("charset", "utf-8")
    return message.as_bytes(policy=policy.SMTP.clone(max_line_length=0))


def _folders(mailbox) -> tuple[str, str]:
    sent = trash = ""
    _, rows = mailbox.list()
    for row in rows or []:
        line = row.decode("utf-8", errors="replace") if isinstance(row, bytes) else ""
        match = re.match(r'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$', line)
        if not match:
            continue
        flags = match["flags"].lower()
        if "\\sent" in flags:
            sent = match["name"]
        elif "\\trash" in flags:
            trash = match["name"]
    return sent, trash


def _fetch(mailbox, uid: bytes):
    gmail = "X-GM-EXT-1" in mailbox.capabilities
    extra = " X-GM-LABELS X-GM-THRID" if gmail else ""
    status, data = mailbox.uid("fetch", uid, f"(FLAGS INTERNALDATE{extra} BODY.PEEK[])")
    if status != "OK":
        return None
    meta, raw = b"", b""
    for item in data or []:
        if isinstance(item, tuple):
            meta += item[0] + b" "
            raw = item[1]
        elif isinstance(item, bytes):
            meta += item + b" "
    if not raw:
        return None
    text = meta.decode("utf-8", errors="replace")
    date = re.search(r'INTERNALDATE ("[^"]+")', text)
    flags = re.search(r"FLAGS \(([^)]*)\)", text)
    labels = re.search(r'X-GM-LABELS (\((?:"(?:[^"\\]|\\.)*"|[^)])*\))', text)
    thread = re.search(r"X-GM-THRID (\d+)", text)
    return {
        "uid": uid, "raw": raw,
        "date": date[1] if date else None,
        "flags": " ".join(f for f in (flags[1].split() if flags else []) if f.lower() in ("\\seen", "\\flagged", "\\answered")),
        "labels": labels[1] if labels else "()",
        "thread": thread[1] if thread else "",
        "message_id": str(email.message_from_bytes(raw).get("Message-ID") or "").strip(),
    }


def _same_id(mailbox, message_id: str) -> list[dict]:
    status, data = mailbox.uid("search", None, "HEADER", "Message-ID", f'"{message_id}"')
    if status != "OK":
        return []
    found = [_fetch(mailbox, uid) for uid in (data[0] or b"").split()]
    return [item for item in found if item and item["message_id"] == message_id]


def _move(mailbox, uid: bytes, folder: str) -> bool:
    status, _ = mailbox.uid("MOVE", uid, folder)
    return status == "OK"


def _append(mailbox, folder: str, original: dict, raw: bytes) -> bool:
    try:
        status, _ = mailbox.append(folder, f"({original['flags']})", original["date"], raw)
    except imaplib.IMAP4.error:
        logger.warning("Could not save the untracked Sent copy")
        return False
    return status == "OK"


def _clean_copy(mailbox, original: dict):
    return next((m for m in _same_id(mailbox, original["message_id"]) if not pixel_tokens(m["raw"])), None)


def _purge(mailbox, sent: str, trash: str, original: dict) -> bool:
    """Permanently delete the tracked original. Gmail keeps its Message-ID reserved otherwise."""
    if not _move(mailbox, original["uid"], trash):
        return False
    try:
        mailbox.select(trash)
        for item in _same_id(mailbox, original["message_id"]):
            if pixel_tokens(item["raw"]):
                mailbox.uid("store", item["uid"], "+FLAGS", "(\\Deleted)")
                status, _ = mailbox.uid("expunge", item["uid"])
                return status == "OK"
        return False
    finally:
        mailbox.select(sent)


def _finish(mailbox, sent: str, trash: str, original: dict, cleaned: bytes) -> bool:
    """Put the clean copy in Sent, falling back to the original."""
    copy = _clean_copy(mailbox, original)
    if not copy and _append(mailbox, sent, original, cleaned):
        copy = _clean_copy(mailbox, original)
    if not copy:
        if not _same_id(mailbox, original["message_id"]):
            mailbox.select(trash)
            for item in _same_id(mailbox, original["message_id"]):
                _move(mailbox, item["uid"], sent)
            mailbox.select(sent)
        if not _same_id(mailbox, original["message_id"]):
            _append(mailbox, sent, original, original["raw"])
        if _same_id(mailbox, original["message_id"]):
            backups.delete_one({"_id": original["message_id"]})
        else:
            logger.error("Sent message %s is missing; its backup will be retried", original["message_id"])
        return False
    if original["labels"] != "()":
        mailbox.uid("store", copy["uid"], "+X-GM-LABELS", original["labels"])
    backups.delete_one({"_id": original["message_id"]})
    return True


def replace_sent_copy(mailbox, sent: str, trash: str, original: dict, profile_url: str = "") -> bool:
    """Swap one Sent message for an untracked copy with the same Message-ID."""
    message_id = original["message_id"]
    if not message_id:
        return False
    cleaned = strip_tracking(original["raw"], profile_url)
    if pixel_tokens(cleaned):
        return False
    saved = {k: original[k] for k in ("raw", "date", "flags", "labels", "message_id")}
    backups.replace_one({"_id": message_id}, {"_id": message_id, **saved, "cleaned": cleaned}, upsert=True)
    if not _purge(mailbox, sent, trash, original):
        if _same_id(mailbox, message_id):
            backups.delete_one({"_id": message_id})
        return False
    return _finish(mailbox, sent, trash, original, cleaned)


def _recover(mailbox, sent: str, trash: str):
    """Finish swaps interrupted by a crash or restart."""
    for saved in list(backups.find({"message_id": {"$exists": True}})):
        original = {k: saved[k] for k in ("raw", "date", "flags", "labels", "message_id")}
        if any(pixel_tokens(m["raw"]) for m in _same_id(mailbox, original["message_id"])):
            backups.delete_one({"_id": saved["_id"]})
            continue
        _finish(mailbox, sent, trash, original, saved["cleaned"])


def _pending(since: datetime) -> dict:
    pending = {}
    query = {"email_history": {"$elemMatch": {
        "track_token": {"$exists": True}, "sent_at": {"$gte": since}, "sent_copy_cleaned": {"$ne": True},
    }}}
    for lead in linkedin_leads.find(query, {"email_history": 1, "email_profile_url": 1, "email_to": 1}):
        for item in lead.get("email_history") or []:
            token = item.get("track_token")
            if not token or item.get("sent_copy_cleaned") or int(item.get("sent_copy_attempts") or 0) >= MAX_ATTEMPTS:
                continue
            sent_at = item.get("sent_at")
            if isinstance(sent_at, datetime) and sent_at.replace(tzinfo=timezone.utc) >= since:
                pending[token] = {
                    "lead_id": lead["_id"],
                    "to": item.get("to") or lead.get("email_to") or "",
                    "profile_url": item.get("profile_url") or lead.get("email_profile_url") or "",
                }
    return pending


def _mark(lead_id, token: str, update: dict):
    linkedin_leads.update_one({"_id": lead_id, "email_history.track_token": token}, update)


def _lock() -> bool:
    now = datetime.now(timezone.utc)
    try:
        backups.find_one_and_update(
            {"_id": "lock", "until": {"$lt": now}}, {"$set": {"until": now + timedelta(minutes=10)}}, upsert=True,
        )
        return True
    except DuplicateKeyError:
        return False


def _find(mailbox, token: str, to: str, day: str):
    status, data = mailbox.uid("search", None, f'(SINCE {day} TO "{to}")')
    if status != "OK":
        return None
    for uid in reversed((data[0] or b"").split()):
        item = _fetch(mailbox, uid)
        try:
            if item and token in pixel_tokens(item["raw"]):
                return item
        except (UnicodeError, LookupError):
            continue
    return None


def clean_sent_copies(since_days: int = 7, limit: int = MAX_PER_RUN) -> int:
    """Replace tracked Sent copies of recent LeadPilot emails."""
    if not enabled():
        return 0
    since = datetime.now(timezone.utc) - timedelta(days=since_days)
    pending = _pending(since)
    if not pending and not backups.find_one({"message_id": {"$exists": True}}):
        return 0
    if not _lock():
        return 0
    done = 0
    mailbox = None
    try:
        mailbox = imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT, timeout=30)
        mailbox.login(config.IMAP_USERNAME, config.IMAP_PASSWORD)
        mailbox.capabilities = tuple(mailbox.capability()[1][0].decode().upper().split())
        sent, trash = _folders(mailbox)
        if not sent or not trash or not {"MOVE", "UIDPLUS"} <= set(mailbox.capabilities):
            logger.warning("This mailbox does not support replacing Sent copies")
            return 0
        mailbox.select(sent)
        _recover(mailbox, sent, trash)
        day = (since - timedelta(days=1)).strftime("%d-%b-%Y")
        for token, info in list(pending.items())[:limit]:
            if not info["to"] or '"' in info["to"]:
                continue
            original = _find(mailbox, token, info["to"], day)
            if original and replace_sent_copy(mailbox, sent, trash, original, info["profile_url"]):
                done += 1
                _mark(info["lead_id"], token, {"$set": {
                    "email_history.$.sent_copy_cleaned": True,
                    # Keep the Message-ID the mail server actually used, for threading.
                    "email_history.$.message_id": original["message_id"],
                }})
                continue
            _mark(info["lead_id"], token, {"$inc": {"email_history.$.sent_copy_attempts": 1}})
            if original:
                break
    except Exception:
        logger.exception("Could not clean tracking from Sent copies")
    finally:
        backups.delete_one({"_id": "lock"})
        if mailbox is not None:
            try:
                mailbox.logout()
            except Exception:
                pass
    if done:
        logger.info("Removed tracking from %d Sent copies", done)
    return done
