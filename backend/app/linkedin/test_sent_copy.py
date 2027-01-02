import email
from unittest import mock

from app.email_tracking import rewrite_profile_link_html, rewrite_profile_link_text, tracking_pixel_html
from app.linkedin import sent_copy
from app.mailer import build_email_message

TOKEN = "tracktokenvalue1234567890"
DRIVE = "https://drive.google.com/file/d/abc/view?usp=sharing&x=1"


def _raw():
    with mock.patch("app.config.PUBLIC_BASE_URL", "https://leadpilot.example.com"):
        body = f"Hello there — see {DRIVE}"
        message = build_email_message(
            "lead@acme.example", "Hello", rewrite_profile_link_text(body, TOKEN, DRIVE),
            f"<p>{rewrite_profile_link_html(body.replace('&', '&amp;'), TOKEN, DRIVE)}</p>",
            attach_signature=True, tracking_html=tracking_pixel_html(TOKEN), message_id="<one@leadpilot>",
        )
    return message.as_bytes()


class FakeBackups(dict):
    def replace_one(self, query, doc, upsert=False):
        self[query["_id"]] = doc

    def delete_one(self, query):
        self.pop(query["_id"], None)


class FakeGmail:
    """Keeps one message per Message-ID, like Gmail."""
    capabilities = ("IMAP4REV1", "MOVE", "UIDPLUS")

    def __init__(self, raw, fail_first_append=False):
        self.boxes = {"sent": {b"1": raw}, "trash": {}}
        self.box, self.next, self.fail = "sent", 2, fail_first_append

    def select(self, box):
        self.box = box

    def append(self, box, flags, date, raw):
        if self.fail:
            self.fail = False
            return "NO", [b""]
        if not any(self.boxes.values()):
            self.boxes[box][str(self.next).encode()] = raw
            self.next += 1
        return "OK", [b""]

    def uid(self, command, *args):
        box = self.boxes[self.box]
        if command == "search":
            return "OK", [b" ".join(box)]
        if command == "fetch":
            return "OK", [(b'1 (FLAGS (\\Seen) INTERNALDATE "01-Jan-2027 11:40:31 +0000" BODY[] {1}', box[args[0]]), b")"]
        if command == "MOVE":
            self.boxes[args[1]][args[0]] = box.pop(args[0])
        if command == "expunge":
            box.pop(args[0])
        return "OK", [b""]


def _images(message):
    return [p.get_payload(decode=True) for p in message.walk() if p.get_content_maintype() == "image"]


def test_strip_tracking_keeps_the_rest():
    raw = _raw()
    assert sent_copy.pixel_tokens(raw) == {TOKEN}
    before, after = email.message_from_bytes(raw), email.message_from_bytes(sent_copy.strip_tracking(raw, DRIVE))
    texts = [sent_copy._text(p) for p in sent_copy._text_parts(after)]
    assert all("/api/track/" not in t and "Hello there —" in t for t in texts)
    assert DRIVE in texts[0]
    assert _images(before) == _images(after) and len(_images(after)) == 7
    assert after["Message-ID"] == "<one@leadpilot>" and after["To"] == "lead@acme.example"


def test_replace_and_restore():
    with mock.patch.object(sent_copy, "backups", FakeBackups()) as backups:
        gmail = FakeGmail(_raw())
        assert sent_copy.replace_sent_copy(gmail, "sent", "trash", sent_copy._fetch(gmail, b"1"), DRIVE)
        (kept,) = gmail.boxes["sent"].values()
        assert not sent_copy.pixel_tokens(kept) and not backups

        gmail = FakeGmail(_raw(), fail_first_append=True)
        assert not sent_copy.replace_sent_copy(gmail, "sent", "trash", sent_copy._fetch(gmail, b"1"), DRIVE)
        (kept,) = gmail.boxes["sent"].values()
        assert sent_copy.pixel_tokens(kept) == {TOKEN} and not backups


if __name__ == "__main__":
    test_strip_tracking_keeps_the_rest()
    test_replace_and_restore()
    print("sent copy tests passed")
