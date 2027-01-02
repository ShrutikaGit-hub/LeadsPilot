import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid
from html import escape as html_escape
from pathlib import Path

from .config import (
    SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_SECURITY, SMTP_USERNAME,
)

logger = logging.getLogger("leadpilot.mailer")

SIGNATURE_DIR = Path(__file__).resolve().parent / "email_signature"
SIGNATURE_ASSETS = SIGNATURE_DIR / "assets"
SIGNATURE_IMAGE_CIDS = {
    "signature_image_1.png": "ii_1a2caf8182b01",
    "signature_image_2.png": "ii_1a2caf8183102",
    "signature_image_3.png": "ii_1a2caf8183203",
    "signature_image_4.png": "ii_1a2caf8183204",
    "signature_image_5.png": "ii_1a2caf8183305",
    "signature_image_6.png": "ii_1a2caf8183306",
    "signature_image_7.png": "ii_1a2caf8183307",
}
PLAIN_SIGNATURE = (
    "Karina Nimkar\n"
    "Business Development Executive\n"
    "+91 7410001361\n"
    "karina.nimkar@socialchamps.com\n"
    "https://socialchamps.com/"
)


def smtp_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM)


def signature_html() -> str:
    path = SIGNATURE_DIR / "signature.html"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def with_signature(text: str, html: str = "") -> tuple[str, str]:
    """Append the SocialChamps signature to the plain-text and HTML bodies."""
    body = (text or "").rstrip()
    signed_text = f"{body}\n\n{PLAIN_SIGNATURE}" if body else PLAIN_SIGNATURE
    markup = signature_html()
    if html:
        signed_html = f"{html.rstrip()}\n{markup}"
    else:
        escaped = html_escape(body).replace("\n", "<br>\n")
        signed_html = (
            '<div style="font-family:Arial,sans-serif;max-width:640px;margin:auto;'
            f'color:#1f2933;line-height:1.5"><p>{escaped}</p><br><br>\n{markup}</div>'
        )
    return signed_text, signed_html


def build_email_message(
    to: str,
    subject: str,
    text: str,
    html: str = "",
    reply_to: str = "",
    attach_signature: bool = False,
    tracking_html: str = "",
    message_id: str = "",
    in_reply_to: str = "",
    references: str = "",
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = to
    message["Subject"] = subject
    if message_id:
        message["Message-ID"] = message_id
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
    if references:
        message["References"] = references
    if reply_to and reply_to.strip() and reply_to.strip() != SMTP_FROM:
        message["Reply-To"] = reply_to.strip()
    if attach_signature:
        text, html = with_signature(text, html)
    if tracking_html:
        html = f"{html.rstrip()}\n{tracking_html}" if html else tracking_html
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
        if attach_signature:
            html_part = message.get_payload()[-1]
            for filename, cid in SIGNATURE_IMAGE_CIDS.items():
                image_path = SIGNATURE_ASSETS / filename
                html_part.add_related(
                    image_path.read_bytes(),
                    maintype="image",
                    subtype="png",
                    cid=f"<{cid}>",
                    filename=filename,
                    disposition="inline",
                )
    return message


def send_email(
    to: str,
    subject: str,
    text: str,
    html: str = "",
    reply_to: str = "",
    attach_signature: bool = False,
    tracking_html: str = "",
    message_id: str = "",
    in_reply_to: str = "",
    references: str = "",
) -> str:
    message = build_email_message(
        to, subject, text, html, reply_to=reply_to, attach_signature=attach_signature,
        tracking_html=tracking_html, message_id=message_id, in_reply_to=in_reply_to,
        references=references,
    )

    context = ssl.create_default_context()
    if SMTP_SECURITY == "ssl":
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=20)
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20)
    with server:
        if SMTP_SECURITY == "starttls":
            server.starttls(context=context)
        if SMTP_USERNAME:
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(message)
    return message.get("Message-ID") or message_id


def send_password_reset_otp(to: str, name: str, otp: str, minutes: int) -> None:
    if not smtp_configured():
        # Development fallback so the flow can be tested without an SMTP account.
        logger.warning("SMTP is not configured. Password reset OTP for %s: %s", to, otp)
        print(f"[LeadPilot] SMTP not configured. Password reset OTP for {to}: {otp}", flush=True)
        return
    greeting = f"Hi {name}," if name else "Hi,"
    text = (
        f"{greeting}\n\n"
        f"Your LeadPilot password reset code is: {otp}\n\n"
        f"This code expires in {minutes} minutes. If you did not request a password reset, "
        "you can ignore this email.\n"
    )
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;color:#1f2933">
      <h2 style="color:#167D5A">LeadPilot password reset</h2>
      <p>{html_escape(greeting)}</p>
      <p>Use this code to reset your password:</p>
      <p style="font-size:28px;font-weight:bold;letter-spacing:6px;background:#f1f5f4;
                padding:12px 18px;border-radius:8px;display:inline-block">{otp}</p>
      <p>This code expires in {minutes} minutes.</p>
      <p style="color:#6b7280;font-size:13px">If you did not request a password reset, you can ignore this email.</p>
    </div>
    """
    send_email(to, "Your LeadPilot password reset code", text, html)


def send_linkedin_outreach_email(
    to: str,
    subject: str,
    body: str,
    reply_to: str = "",
    track_token: str = "",
    profile_url: str = "",
    in_reply_to: str = "",
    references: str = "",
    signature: str = "",
) -> str:
    """Send an outreach email. A custom plain signature replaces the SocialChamps one."""
    if not smtp_configured():
        raise RuntimeError("SMTP is not configured.")
    from .email_tracking import (
        rewrite_profile_link_html,
        rewrite_profile_link_text,
        tracking_enabled,
        tracking_pixel_html,
    )

    text_body = body or ""
    html_source = text_body
    tracking_html = ""
    if tracking_enabled() and track_token:
        text_body = rewrite_profile_link_text(text_body, track_token, profile_url)
        tracking_html = tracking_pixel_html(track_token)
    escaped = html_escape(html_source).replace("\n", "<br>\n")
    if tracking_enabled() and track_token:
        escaped = rewrite_profile_link_html(escaped, track_token, profile_url)
    html = f"""
    <div style="font-family:Arial,sans-serif;color:#1f2933;line-height:1.5">
      <p style="margin:0 0 16px">{escaped}</p>
    </div>
    """
    if signature:
        text_body = f"{text_body.rstrip()}\n\n{signature}"
        lines = "<br>\n".join(html_escape(line) for line in signature.split("\n"))
        html += f'<div style="font-family:Arial,sans-serif;color:#1f2933;line-height:1.5">{lines}</div>'
    domain = (SMTP_FROM or "").rsplit("@", 1)[-1] or "localhost"
    message_id = make_msgid(domain=domain)
    return send_email(
        to, subject, text_body, html, reply_to=reply_to, attach_signature=not signature,
        tracking_html=tracking_html, message_id=message_id,
        in_reply_to=in_reply_to, references=references,
    )
