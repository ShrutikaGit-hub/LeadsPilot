import logging
import smtplib
import ssl
from email.message import EmailMessage
from html import escape as html_escape

from .config import (
    SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_SECURITY, SMTP_USERNAME,
)

logger = logging.getLogger("leadpilot.mailer")


def smtp_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM)


def send_email(to: str, subject: str, text: str, html: str = "", reply_to: str = "") -> None:
    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = to
    message["Subject"] = subject
    if reply_to and reply_to.strip() and reply_to.strip() != SMTP_FROM:
        message["Reply-To"] = reply_to.strip()
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")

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


def send_linkedin_outreach_email(to: str, subject: str, body: str, reply_to: str = "") -> None:
    if not smtp_configured():
        raise RuntimeError("SMTP is not configured.")
    escaped = html_escape(body or "").replace("\n", "<br>\n")
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:640px;margin:auto;color:#1f2933;line-height:1.5">
      <p>{escaped}</p>
    </div>
    """
    send_email(to, subject, body, html, reply_to=reply_to)
