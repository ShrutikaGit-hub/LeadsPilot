from app.mailer import PLAIN_SIGNATURE, SIGNATURE_IMAGE_CIDS, build_email_message, with_signature


def test_signature_is_appended_to_text_and_html():
    text, html = with_signature("Hello there.", "<p>Hello there.</p>")
    assert text.endswith(PLAIN_SIGNATURE)
    assert "Hello there." in text
    assert "Karina Nimkar" in html
    assert "cid:ii_1a2caf8182b01" in html


def test_outreach_message_embeds_signature_images():
    message = build_email_message(
        "lead@acme.example",
        "Hello",
        "Hi there.",
        "<p>Hi there.</p>",
        attach_signature=True,
    )
    plain = [part.get_content() for part in message.walk() if part.get_content_type() == "text/plain"][0]
    html = [part.get_content() for part in message.walk() if part.get_content_type() == "text/html"][0]
    assert PLAIN_SIGNATURE.splitlines()[0] in plain
    assert "Karina Nimkar" in html
    related = [part for part in message.walk() if part.get_content_maintype() == "image"]
    assert len(related) == 7
    attached = {part.get("Content-ID") for part in related}
    for cid in SIGNATURE_IMAGE_CIDS.values():
        assert f"cid:{cid}" in html
        assert f"<{cid}>" in attached


def test_follow_up_keeps_the_thread_headers():
    message = build_email_message(
        "lead@acme.example", "Re: Hello", "Hi again.",
        message_id="<two@leadpilot>", in_reply_to="<one@leadpilot>", references="<one@leadpilot>",
    )
    assert message["Message-ID"] == "<two@leadpilot>"
    assert message["In-Reply-To"] == "<one@leadpilot>"
    assert message["References"] == "<one@leadpilot>"


def test_plain_email_does_not_attach_signature_by_default():
    message = build_email_message("user@acme.example", "Reset", "Code 123", "<p>Code 123</p>")
    html = [part.get_content() for part in message.walk() if part.get_content_type() == "text/html"][0]
    assert "Karina Nimkar" not in html
    assert not [part for part in message.walk() if part.get_content_maintype() == "image"]


if __name__ == "__main__":
    test_signature_is_appended_to_text_and_html()
    test_outreach_message_embeds_signature_images()
    test_follow_up_keeps_the_thread_headers()
    test_plain_email_does_not_attach_signature_by_default()
    print("mailer signature tests passed")
