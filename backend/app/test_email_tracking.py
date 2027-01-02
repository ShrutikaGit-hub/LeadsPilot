from app.email_tracking import (
    PIXEL_GIF,
    click_tracking_url,
    clean_token,
    new_track_token,
    open_tracking_url,
    record_click,
    record_open,
    rewrite_profile_link_html,
    rewrite_profile_link_text,
    tracking_enabled,
    tracking_pixel_html,
)
from app.mailer import build_email_message


DRIVE_URL = "https://drive.google.com/file/d/abc123/view?usp=drive_link"


class FakeLeads:
    def __init__(self, docs):
        self.docs = {doc["_id"]: dict(doc) for doc in docs}

    def find_one(self, query):
        token = None
        for clause in query.get("$or") or []:
            token = clause.get("email_history.track_token") or clause.get("email_track_token")
            if token:
                break
        for doc in self.docs.values():
            if doc.get("email_track_token") == token:
                return dict(doc)
            if any(item.get("track_token") == token for item in doc.get("email_history") or []):
                return {**doc, "email_history": [dict(item) for item in doc.get("email_history") or []]}
        return None

    def update_one(self, query, update):
        doc = self.docs[query["_id"]]
        doc.update(update.get("$set") or {})
        self.docs[query["_id"]] = doc


class Dummy:
    def setattr(self, target, value):
        module, name = target.rsplit(".", 1)
        import importlib
        setattr(importlib.import_module(module), name, value)


def _lead(token="tracktokenvalue123456"):
    return {
        "_id": "lead-1",
        "email_track_token": token,
        "email_history": [{
            "step": 1,
            "track_token": token,
            "profile_url": DRIVE_URL,
            "open_count": 0,
            "profile_click_count": 0,
        }],
    }


def test_tracking_urls_need_public_base(monkeypatch):
    monkeypatch.setattr("app.config.PUBLIC_BASE_URL", "")
    token = new_track_token()
    assert tracking_enabled() is False
    assert open_tracking_url(token) == ""
    assert tracking_pixel_html(token) == ""
    monkeypatch.setattr("app.config.PUBLIC_BASE_URL", "https://leadpilot.example.com")
    assert tracking_enabled() is True
    assert open_tracking_url(token) == f"https://leadpilot.example.com/api/track/open/{token}"
    assert click_tracking_url(token) == f"https://leadpilot.example.com/api/track/click/{token}"
    assert f"/api/track/open/{token}" in tracking_pixel_html(token)


def test_profile_link_is_rewritten_for_text_and_html(monkeypatch):
    monkeypatch.setattr("app.config.PUBLIC_BASE_URL", "https://leadpilot.example.com")
    token = "tracktokenvalue123456"
    text = f"See our company profile here: {DRIVE_URL}."
    html = f"See our company profile here: {DRIVE_URL}."
    rewritten_text = rewrite_profile_link_text(text, token, DRIVE_URL)
    rewritten_html = rewrite_profile_link_html(html, token, DRIVE_URL)
    click = f"https://leadpilot.example.com/api/track/click/{token}"
    assert click in rewritten_text
    assert DRIVE_URL not in rewritten_text
    assert f'href="{click}"' in rewritten_html
    assert DRIVE_URL in rewritten_html


def test_open_and_click_are_recorded(monkeypatch):
    token = "tracktokenvalue123456"
    store = FakeLeads([_lead(token)])
    monkeypatch.setattr("app.email_tracking.linkedin_leads", store)
    monkeypatch.setattr("app.config.COMPANY_PROFILE_URL", DRIVE_URL)
    assert record_open(token) is True
    saved = store.docs["lead-1"]
    assert saved["email_open_count"] == 1
    assert saved["email_opened_at"]
    assert saved["email_history"][0]["open_count"] == 1
    assert record_click(token) == DRIVE_URL
    saved = store.docs["lead-1"]
    assert saved["email_profile_click_count"] == 1
    assert saved["email_history"][0]["profile_clicked_at"]
    assert saved["email_opened_at"]


def test_invalid_token_is_rejected():
    assert clean_token("short") == ""
    assert clean_token("../etc/passwd") == ""
    assert PIXEL_GIF.startswith(b"GIF89a")


def test_tracking_pixel_is_appended_after_signature():
    message = build_email_message(
        "lead@acme.example",
        "Hello",
        "Hi there.",
        "<p>Hi there.</p>",
        attach_signature=True,
        tracking_html='<img src="https://leadpilot.example.com/api/track/open/abc" width="1" height="1" alt="" />',
    )
    html = [part.get_content() for part in message.walk() if part.get_content_type() == "text/html"][0]
    assert "Karina Nimkar" in html
    assert html.index("Karina Nimkar") < html.index("/api/track/open/abc")


def test_tracking_report_summarizes_campaign():
    from datetime import datetime
    from app.email_tracking import tracking_report

    sent, seen = datetime(2027, 1, 1, 10), datetime(2027, 1, 1, 11)
    cold = {"_id": "a", "email_sent_at": seen, "email_history": [{"step": 1, "track_token": "t1", "sent_at": seen}]}
    hot = {
        "_id": "b", "email_sent_at": sent, "email_opened_at": seen, "email_open_count": 2,
        "email_profile_clicked_at": seen, "email_profile_click_count": 1,
        "email_history": [{"step": 1}, {"step": 2, "track_token": "t2", "opened_at": seen, "profile_clicked_at": seen}],
    }
    report = tracking_report([cold, hot, {"_id": "c", "email_history": [{"step": 1}]}])
    summary = report["summary"]
    assert (summary["tracked_leads"], summary["untracked_leads"], summary["tracked_emails"]) == (2, 1, 2)
    assert summary["open_rate"] == 50.0 and summary["total_opens"] == 2
    assert [r["status"] for r in report["items"]] == ["clicked", "not_opened"]
    assert report["steps"][1]["click_rate"] == 100.0
    assert "track_token" not in str(report)
    assert tracking_report([])["summary"]["open_rate"] == 0.0


def test_false_opens_are_filtered(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.email_tracking import clean_tracking, tracking_report
    from app.linkedin.report import build_report

    token = "tracktokenvalue123456"
    now = datetime.now(timezone.utc)
    fresh = _lead(token)
    fresh["email_history"][0]["sent_at"] = now - timedelta(seconds=5)
    store = FakeLeads([fresh])
    monkeypatch.setattr("app.email_tracking.linkedin_leads", store)
    assert record_open(token) is False
    assert store.docs["lead-1"]["email_history"][0]["filtered_open_count"] == 1
    store.docs["lead-1"]["email_history"][0]["sent_at"] = now - timedelta(hours=1)
    assert record_open(token, "python-requests/2.0") is False
    gmail = "Mozilla/5.0 (Windows NT 5.1; rv:11.0) Gecko Firefox/11.0 (via ggpht.com GoogleImageProxy)"
    assert record_open(token, gmail) is True
    assert record_open(token, gmail) is False
    assert store.docs["lead-1"]["email_open_count"] == 1
    store.docs["lead-1"]["email_status"] = "bounced"
    assert record_open(token, gmail) is False
    assert record_click(token) == DRIVE_URL
    assert not store.docs["lead-1"].get("email_profile_click_count")

    sent = datetime(2027, 1, 1, 10)
    early, late = sent + timedelta(seconds=3), sent + timedelta(hours=2)

    def lead(key, first, last, count, **extra):
        return {"_id": key, "campaign_id": "c1", "email_step": 1, "email_status": "sent", "created_at": sent,
                "email_sent_at": sent, "email_opened_at": first, "email_last_opened_at": last, "email_open_count": count,
                "email_history": [{"step": 1, "track_token": key, "sent_at": sent, "opened_at": first,
                                   "last_opened_at": last, "open_count": count}], **extra}

    leads = [lead("a", early, early, 2), lead("b", early, late, 3), lead("c", late, late, 5, email_status="bounced", email_bounce_reason="Address not found")]
    assert clean_tracking(leads[1])["email_open_count"] == 2
    summary = tracking_report(leads)["summary"]
    assert (summary["opened"], summary["not_opened"], summary["bounced"], summary["total_opens"]) == (1, 1, 1, 2)
    assert summary["open_rate"] == 50.0 and summary["filtered_opens"] == 8
    report = build_report(leads + [{"_id": "d", "campaign_id": "c1", "form_submit_status": "confirmed"}], {"c1": "One"})
    assert (report["leads"], report["reached"], report["bounced"]) == (4, 3, 1)
    assert report["by_campaign"][0]["name"] == "One" and report["trend"][0]["emails"] == 3


if __name__ == "__main__":
    test_false_opens_are_filtered(Dummy())
    test_tracking_report_summarizes_campaign()
    dummy = Dummy()
    test_tracking_urls_need_public_base(dummy)
    test_profile_link_is_rewritten_for_text_and_html(dummy)
    test_open_and_click_are_recorded(dummy)
    test_invalid_token_is_rejected()
    test_tracking_pixel_is_appended_after_signature()
    print("email tracking tests passed")
