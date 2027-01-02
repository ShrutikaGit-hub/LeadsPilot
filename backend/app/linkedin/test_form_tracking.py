from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import email_tracking
from app.linkedin import form_tracking as ft

DRIVE = "https://drive.google.com/file/d/abc123/view?usp=drive_link"
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"
BODY = "Hi Asha,\n\n" + "We noticed your post about SEO support and would be glad to help. " * 6 + "\n\nOpen to a short chat?"
CAMPAIGN = {"sender_name": "Karina Nimkar"}


class Store:
    def __init__(self, doc):
        self.doc = doc

    def find_one(self, query):
        return dict(self.doc) if all(self.doc.get(k) == v for k, v in query.items()) else None

    def update_one(self, query, update):
        self.doc.update(update.get("$set", {}))
        for k, v in update.get("$inc", {}).items():
            self.doc[k] = self.doc.get(k, 0) + v
        for k, v in update.get("$min", {}).items():
            self.doc.setdefault(k, v)


def setup(monkeypatch, base="https://lp.example.com", profile=DRIVE):
    store = Store({"_id": "l1", "form_submit_status": "confirmed", "email_status": "bounced"})
    monkeypatch.setattr("app.linkedin.form_tracking.linkedin_leads", store)
    monkeypatch.setattr("app.config.PUBLIC_BASE_URL", base)
    monkeypatch.setattr("app.config.COMPANY_PROFILE_URL", profile)
    monkeypatch.setattr("app.config.EMAIL_OPEN_MIN_DELAY_SECONDS", 60)
    return store


def test_signature_is_replaced_once():
    for ending in ("", "\n\nRegards", "\n\nBest regards,\nKarina Nimkar\nSocialChamps Media Pvt. Ltd.\nhttps://socialchamps.com/",
                   "\n\nKarina Nimkar\nSocialChamps Media Pvt. Ltd."):
        assert ft.strip_signature(BODY + ending, "Karina Nimkar") == BODY


def test_link_is_tracked_and_counted(monkeypatch):
    store = setup(monkeypatch)
    prepared = ft.prepare_form_message(dict(store.doc), CAMPAIGN, BODY)
    token = store.doc["form_track_token"]
    assert DRIVE in prepared["stored"] and token not in prepared["stored"]
    assert f"https://lp.example.com/api/track/click/{token}" in prepared["submitted"]
    assert prepared["submitted"].endswith("Best regards,\nKarina Nimkar\nSocialChamps Media Pvt. Ltd.\nhttps://socialchamps.com/")
    ft.finish_form_message("l1", prepared)

    assert ft.record_form_click(token, BROWSER) == DRIVE
    assert "form_click_count" not in store.doc
    store.doc["form_link_sent_at"] = datetime.now(timezone.utc) - timedelta(hours=1)
    ft.record_form_click(token, "curl/8")

    app = FastAPI()
    app.include_router(email_tracking.router)
    response = TestClient(app).get(f"/api/track/click/{token}", headers={"user-agent": BROWSER}, follow_redirects=False)
    assert response.status_code == 302 and response.headers["location"] == DRIVE
    ft.record_form_click(token, BROWSER)
    assert store.doc["form_click_count"] == 1
    first = store.doc["form_clicked_at"]
    store.doc["form_last_clicked_at"] -= timedelta(minutes=1)
    ft.record_form_click(token, BROWSER)
    assert store.doc["form_click_count"] == 2 and store.doc["form_clicked_at"] == first
    assert "email_profile_click_count" not in store.doc

    report = ft.form_tracking_report([store.doc, {"_id": "x", "form_track_token": "t", "form_link_tracked": True, "form_submit_status": "failed"}])
    assert report["summary"]["tracked_leads"] == 1 and report["summary"]["total_clicks"] == 2
    assert report["summary"]["filtered_clicks"] == 2 and token not in str(report)

    from app.linkedin.report import build_report
    waiting = {"_id": "l2", "form_track_token": "t", "form_link_tracked": True, "form_submit_status": "confirmed"}
    chart = build_report([store.doc, waiting, {"_id": "l3"}], {})["form_engagement_chart"]
    assert chart["total"] == 2 and {s["status"]: s["count"] for s in chart["statuses"]} == {"clicked": 1, "not_clicked": 1}


def test_length_limits_keep_or_drop_whole_link(monkeypatch):
    store = setup(monkeypatch)
    prepared = ft.prepare_form_message(dict(store.doc), CAMPAIGN, BODY)
    link = email_tracking.click_tracking_url(store.doc["form_track_token"])
    text = prepared["fit"](400)
    assert len(text) <= 400 and link in text and text.endswith(ft.WEBSITE) and prepared["state"]["tracked"]
    text = prepared["fit"](200)
    assert len(text) <= 200 and link in text
    text = prepared["fit"](150)
    assert len(text) <= 150 and "/api/track" not in text
    ft.finish_form_message("l1", prepared)
    assert not ft.is_tracked(store.doc)


def test_inline_link_is_moved_and_kept_once(monkeypatch):
    store = setup(monkeypatch)
    expected = ft.compose(BODY, "Karina Nimkar", DRIVE)
    for extra in (f"\n\nSee our profile: {DRIVE}.", f"\n\n{ft.PROFILE_INTRO}\n{DRIVE}",
                  "\n\nView our work here (https://drive.google.com/file/d/abc123/view?usp=sharing)"):
        assert ft.prepare_form_message(dict(store.doc), CAMPAIGN, BODY + extra)["stored"] == expected, extra


def test_without_config(monkeypatch):
    store = setup(monkeypatch, base="")
    prepared = ft.prepare_form_message(dict(store.doc), CAMPAIGN, BODY)
    assert prepared["submitted"] == prepared["stored"] and DRIVE in prepared["submitted"]
    store = setup(monkeypatch, profile="")
    prepared = ft.prepare_form_message(dict(store.doc), CAMPAIGN, BODY)
    assert ft.PROFILE_INTRO not in prepared["submitted"] and "form_track_token" not in store.doc


if __name__ == "__main__":
    from app.test_email_tracking import Dummy
    test_signature_is_replaced_once()
    test_link_is_tracked_and_counted(Dummy())
    test_length_limits_keep_or_drop_whole_link(Dummy())
    test_without_config(Dummy())
    test_inline_link_is_moved_and_kept_once(Dummy())
    print("form tracking tests passed")
