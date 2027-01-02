import email
from email.message import EmailMessage

from app.linkedin.bounces import bounce_reason, bounced_addresses, bounced_message_ids, is_bounce_message, parse_bounce


def _bounce(subject: str, body: str, sender: str = "Mail Delivery Subsystem <mailer-daemon@googlemail.com>"):
    message = EmailMessage()
    message["From"] = sender
    message["To"] = "sender@example.com"
    message["Subject"] = subject
    message["In-Reply-To"] = "<one@leadpilot>"
    message.set_content(body)
    return message


def _dsn(subject, text, action, status):
    raw = (
        f"From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\nSubject: {subject}\n"
        "Date: Fri, 01 Jan 2027 10:00:00 +0000\nMIME-Version: 1.0\n"
        'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
        f"--b\nContent-Type: text/plain\n\n{text}\n"
        "--b\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; googlemail.com\n\n"
        f"Final-Recipient: rfc822; lead@acme.example\nAction: {action}\nStatus: {status}\n\n"
        "--b\nContent-Type: message/rfc822\n\nTo: lead@acme.example\nSubject: Hi\n\n"
        "We stop spam. Write to other@acme.example\n--b--\n"
    )
    return email.message_from_string(raw)


def test_address_not_found_stops_follow_ups():
    message = _bounce(
        "Delivery Status Notification (Failure)",
        "Address not found\nYour message wasn't delivered to missing@acme.example because the address couldn't be found.\nFinal-Recipient: rfc822; missing@acme.example",
    )
    assert is_bounce_message(message)
    assert bounce_reason(message["Subject"], message.get_content()) == "Address not found"
    assert bounced_addresses(message) == ["missing@acme.example"]
    assert "<one@leadpilot>" in bounced_message_ids(message)


def test_message_blocked_stops_follow_ups():
    message = _bounce(
        "Undeliverable: Business enquiry",
        "Message blocked\nYour message to blocked@acme.example has been blocked.\nFinal-Recipient: rfc822; blocked@acme.example",
    )
    assert bounce_reason(message["Subject"], message.get_content()) == "Message blocked"
    assert bounced_addresses(message) == ["blocked@acme.example"]


def test_delivery_status_decides_the_reason():
    blocked = parse_bounce(_dsn("Delivery Status Notification (Failure)",
                                "** Message blocked ** 550 5.4.1 Recipient address rejected: Access denied.", "failed", "5.4.1"))
    assert blocked["reason"] == "Message blocked" and blocked["addresses"] == ["lead@acme.example"]
    delayed = parse_bounce(_dsn("Delivery Status Notification (Delay)", "Delivery incomplete", "delayed", "4.4.1"))
    assert delayed["reason"] == "Delivery delayed"
    other = parse_bounce(_dsn("Delivery Status Notification (Failure)", "Inbox full", "failed", "5.2.2"))
    assert other["reason"] == "Delivery failed"
    assert parse_bounce(_dsn("Delivery Status Notification (Success)", "Delivered", "delivered", "2.0.0")) is None


if __name__ == "__main__":
    test_address_not_found_stops_follow_ups()
    test_message_blocked_stops_follow_ups()
    test_delivery_status_decides_the_reason()
    print("linkedin bounce tests passed")
