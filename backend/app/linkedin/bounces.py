"""Stop LinkedIn follow-ups when a bounce arrives for an outreach email."""
from __future__ import annotations

import email
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

from ..config import IMAP_FOLDER, IMAP_HOST, IMAP_PASSWORD, IMAP_PORT, IMAP_USERNAME, SMTP_FROM
from ..db import linkedin_leads

logger = logging.getLogger("leadpilot.linkedin.bounces")

EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
BOUNCE_SENDERS = ("mailer-daemon", "postmaster", "mail delivery subsystem")
BOUNCE_SUBJECTS = (
    "undeliverable", "delivery status notification", "delivery failure",
    "returned mail", "mail delivery failed", "failure notice", "undelivered mail",
)
ADDRESS_MISSING = (
    "address not found", "user unknown", "unknown user", "no such user", "does not exist",
    "doesn't exist", "wasn't found", "couldn't be found", "recipient unknown", "unknown recipient",
    "mailbox unavailable", "mailbox not found", "domain name not found", "nxdomain",
)
MESSAGE_BLOCKED = (
    "message blocked", "blocked", "spam", "access denied", "rejected",
    "not authorized", "policy",
)
DELAYED = "Delivery delayed"


def _now():
    return datetime.now(timezone.utc)


def _decode(value) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(str(value))))
    except Exception:
        return str(value)


def _payload(part) -> str:
    data = part.get_payload(decode=True)
    if not data:
        return ""
    try:
        return data.decode(part.get_content_charset() or "utf-8", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def _notice_parts(part):
    """Yield the parts of the notice itself, skipping the attached original email."""
    kind = part.get_content_type()
    if kind in ("message/rfc822", "text/rfc822-headers", "message/global", "message/global-headers"):
        return
    if "delivery-status" in kind:
        yield part
    elif part.is_multipart():
        for child in part.get_payload():
            yield from _notice_parts(child)
    else:
        yield part


def _body(message) -> str:
    plain, markup = [], []
    for part in _notice_parts(message):
        kind = part.get_content_type()
        if kind == "text/plain":
            plain.append(_payload(part))
        elif kind == "text/html":
            markup.append(_payload(part))
    if any(chunk.strip() for chunk in plain):
        return "\n".join(plain)
    text = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", " ", "\n".join(markup))
    return re.sub(r"<[^>]+>", " ", text)


def _status_blocks(message) -> list[dict]:
    blocks = []
    for part in _notice_parts(message):
        if "delivery-status" not in part.get_content_type():
            continue
        if part.is_multipart():
            blocks.extend({k.lower(): str(v) for k, v in block.items()} for block in part.get_payload())
            continue
        for chunk in re.split(r"\r?\n\s*\r?\n", _payload(part)):
            parsed = email.message_from_string(chunk.strip())
            blocks.append({k.lower(): str(v) for k, v in parsed.items()})
    return blocks


def bounce_reason(subject: str, body: str, status: str = "") -> str:
    text = f"{subject}\n{body}".lower().replace("\u2019", "'")
    # Gmail's headline is the clearest label.
    if "message blocked" in text or "has been blocked" in text:
        return "Message blocked"
    if "address not found" in text:
        return "Address not found"
    if status.startswith("5.1."):
        return "Address not found"
    if any(marker in text for marker in ADDRESS_MISSING) or re.search(r"\b5\.1\.[0-9]\b", text):
        return "Address not found"
    if status.startswith("5.7.") or re.search(r"\b5\.7\.[0-9]+\b", text) or any(m in text for m in MESSAGE_BLOCKED):
        return "Message blocked"
    if status or any(marker in text for marker in BOUNCE_SUBJECTS) or "delivery has failed" in text:
        return "Delivery failed"
    return ""


def is_bounce_message(message) -> bool:
    sender = _decode(message.get("From")).lower()
    subject = _decode(message.get("Subject")).lower()
    if any(marker in sender for marker in BOUNCE_SENDERS):
        return True
    return any(marker in subject for marker in BOUNCE_SUBJECTS)


def _own_addresses() -> set:
    return {parseaddr(SMTP_FROM or "")[1].lower(), (IMAP_USERNAME or "").lower()}


def _clean_addresses(values) -> list[str]:
    own = _own_addresses()
    found = []
    for value in values:
        for addr in EMAIL_RE.findall(value or ""):
            addr = addr.lower()
            if addr not in own and addr not in found and not addr.startswith(("mailer-daemon@", "postmaster@")):
                found.append(addr)
    return found


def bounced_addresses(message) -> list[str]:
    found = _clean_addresses([message.get("X-Failed-Recipients") or ""])
    if not found:
        found = _clean_addresses([
            b.get("original-recipient") or b.get("final-recipient") or "" for b in _status_blocks(message)
        ])
    body = _body(message)
    if not found:
        found = _clean_addresses(re.findall(r"(?:final-recipient|original-recipient)\s*:\s*(?:rfc822\s*;\s*)?([^\s;]+)", body, re.I))
    return found or _clean_addresses([body])


def bounced_message_ids(message) -> list[str]:
    values = [_decode(message.get("In-Reply-To")), _decode(message.get("References"))]
    values += [b.get("x-original-message-id") or b.get("original-message-id") or "" for b in _status_blocks(message)]
    return list(dict.fromkeys(re.findall(r"<[^>\s]+>", " ".join(values))))


def parse_bounce(message) -> dict | None:
    """Return {reason, addresses, message_ids, at} for a failed or delayed delivery notice."""
    if not is_bounce_message(message):
        return None
    subject = _decode(message.get("Subject"))
    body = _body(message)
    blocks = [b for b in _status_blocks(message) if b.get("action") or b.get("status")]
    failed = [b for b in blocks if b.get("action", "").lower().startswith("failed")
              or (not b.get("action") and b.get("status", "").startswith("5"))]
    delayed = [b for b in blocks if b.get("action", "").lower().startswith("delayed")]
    if blocks and not failed and not delayed:
        return None  # A success or relay notice.
    if failed:
        chosen = failed
        detail = " ".join(b.get("diagnostic-code", "") for b in failed)
        reason = bounce_reason(subject, f"{body}\n{detail}", failed[0].get("status", "").strip()) or "Delivery failed"
    elif delayed or "(delay)" in subject.lower():
        chosen, reason = delayed, DELAYED
    else:
        chosen = []
        reason = bounce_reason(subject, body)
        if not reason:
            return None
    addresses = _clean_addresses([message.get("X-Failed-Recipients") or ""]) or _clean_addresses(
        [b.get("original-recipient") or b.get("final-recipient") or "" for b in chosen]
    ) or bounced_addresses(message)
    try:
        at = parsedate_to_datetime(message.get("Date"))
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    except Exception:
        at = None
    return {"reason": reason, "addresses": addresses, "message_ids": bounced_message_ids(message), "at": at}


def stop_follow_ups_for(addresses: list[str], reason: str, message_ids: list[str] = None, at=None) -> int:
    clauses = [{"email_to": {"$in": list(addresses)}}] if addresses else []
    if message_ids:
        clauses.append({"email_history.message_id": {"$in": message_ids}})
    if not clauses:
        return 0
    now = _now()
    fields = {
        "email_sequence_active": False,
        "email_status": "bounced",
        "next_email_at": None,
        "email_error": f"{reason}. Follow-up emails were stopped.",
        "email_bounce_reason": reason,
        "updated_at": now,
    }
    base = {"$or": clauses, "email_step": {"$gte": 1}}
    if at:
        # Ignore notices about mail sent before this lead was first emailed.
        base["email_history.sent_at"] = {"$lte": at + timedelta(minutes=10)}
    result = linkedin_leads.update_many(
        {**base, "email_status": {"$in": ["queued", "sending", "sent"]}}, {"$set": fields},
    )
    if reason != DELAYED:
        # Keep the saved reason in line with the notice, and upgrade an earlier delay.
        linkedin_leads.update_many(
            {**base, "email_status": "bounced", "email_bounce_reason": {"$ne": reason}},
            {"$set": {"email_bounce_reason": reason, "email_error": fields["email_error"]}},
        )
    else:
        linkedin_leads.update_many(
            {**base, "email_status": "bounced", "email_bounce_reason": "Delivery failed", "email_bounce_checked": {"$ne": True}},
            {"$set": {"email_bounce_reason": reason, "email_error": fields["email_error"]}},
        )
    if reason != DELAYED:
        linkedin_leads.update_many(
            {**base, "email_status": "bounced", "email_bounce_checked": {"$ne": True}},
            {"$set": {"email_bounce_checked": True}},
        )
    return int(result.modified_count or 0)


def check_bounces(since_days: int = 7) -> int:
    """Read recent bounce notices and stop follow-ups for those recipients."""
    if not (IMAP_HOST and IMAP_USERNAME and IMAP_PASSWORD):
        return 0
    stopped = 0
    mailbox = None
    try:
        mailbox = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=30)
        mailbox.login(IMAP_USERNAME, IMAP_PASSWORD)
        mailbox.select(IMAP_FOLDER, readonly=True)
        since = (datetime.now(timezone.utc) - timedelta(days=since_days)).strftime("%d-%b-%Y")
        ids = set()
        for criteria in (
            'FROM "mailer-daemon"', 'FROM "postmaster"', 'SUBJECT "Delivery Status"',
            'SUBJECT "Undeliverable"', 'SUBJECT "Mail delivery failed"',
        ):
            status, data = mailbox.search(None, f"(SINCE {since} {criteria})")
            if status == "OK":
                ids.update((data[0] or b"").split())
        notices = []
        for msg_id in sorted(ids, key=int)[-200:]:
            status, fetched = mailbox.fetch(msg_id, "(BODY.PEEK[])")
            if status != "OK" or not fetched or not isinstance(fetched[0], tuple):
                continue
            notice = parse_bounce(email.message_from_bytes(fetched[0][1]))
            if notice:
                notices.append(notice)
        # Permanent failures win over delays for the same address.
        notices.sort(key=lambda n: n["reason"] == DELAYED)
        for notice in notices:
            changed = stop_follow_ups_for(notice["addresses"], notice["reason"], notice["message_ids"], notice["at"])
            if changed:
                stopped += changed
                logger.info("Stopped %d LinkedIn follow-up sequence(s) after bounce: %s", changed, notice["reason"])
    except Exception:
        logger.exception("Could not check the outreach inbox for bounced emails")
    finally:
        if mailbox is not None:
            try:
                mailbox.logout()
            except Exception:
                pass
    return stopped


def recover_thread_ids(recipient: str) -> list[str]:
    """Find Message-IDs of earlier emails sent to this recipient, oldest first."""
    address = (recipient or "").strip().lower()
    if not address or not (IMAP_HOST and IMAP_USERNAME and IMAP_PASSWORD):
        return []
    mailbox = None
    ids = []
    folders = ['"[Gmail]/Sent Mail"', "Sent", IMAP_FOLDER]
    try:
        mailbox = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=20)
        mailbox.login(IMAP_USERNAME, IMAP_PASSWORD)
        selected = False
        for folder in folders:
            status, _ = mailbox.select(folder, readonly=True)
            if status == "OK":
                selected = True
                break
        if not selected:
            return []
        status, data = mailbox.search(None, f'(TO "{address}")')
        if status != "OK":
            return []
        for msg_id in (data[0] or b"").split()[-8:]:
            status, fetched = mailbox.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
            if status != "OK" or not fetched or not fetched[0]:
                continue
            raw = fetched[0][1] if isinstance(fetched[0], tuple) else b""
            header = email.message_from_bytes(raw or b"")
            value = _decode(header.get("Message-ID")).strip()
            if value and value not in ids:
                ids.append(value)
    except Exception:
        logger.exception("Could not look up earlier Message-IDs for %s", address)
    finally:
        if mailbox is not None:
            try:
                mailbox.logout()
            except Exception:
                pass
    return ids
