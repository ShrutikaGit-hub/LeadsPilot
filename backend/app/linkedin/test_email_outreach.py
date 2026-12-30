from datetime import datetime, timedelta, timezone

from app.linkedin.email_outreach import (
    FOLLOW_UP_INTERVAL_DAYS,
    extract_emails_from_text,
    next_email_at,
    parse_follow_up_days,
    resolve_recipient_email,
)


def test_default_follow_up_sequence_is_two_two_one():
    assert FOLLOW_UP_INTERVAL_DAYS == (2, 2, 1)
    sent = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    assert next_email_at(sent, 1) == sent + timedelta(days=2)
    assert next_email_at(sent, 2) == sent + timedelta(days=2)
    assert next_email_at(sent, 3) == sent + timedelta(days=1)
    assert next_email_at(sent, 4) is None
    assert next_email_at(sent, 1, [3, 5]) == sent + timedelta(days=3)
    assert next_email_at(sent, 2, [3, 5]) == sent + timedelta(days=5)
    assert next_email_at(sent, 3, [3, 5]) is None
    assert next_email_at(sent, 1, []) is None


def test_parse_follow_up_days():
    assert parse_follow_up_days(None) == [2, 2, 1]
    assert parse_follow_up_days("2, 2, 1") == [2, 2, 1]
    assert parse_follow_up_days([3, 1]) == [3, 1]
    assert parse_follow_up_days("1 3 7 14") == [1, 3, 7, 14]
    assert parse_follow_up_days([0, 2, 5]) == [0, 2, 5]
    assert parse_follow_up_days("") == [2, 2, 1]
    assert parse_follow_up_days([]) == []


def test_extract_email_from_post():
    assert extract_emails_from_text("Write to hiring@acme.example for details.") == ["hiring@acme.example"]
    assert extract_emails_from_text("No contact listed.") == []


def test_recipient_prefers_post_email(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.lookup_email_with_ai", lambda *args, **kwargs: {"email": "", "source": ""})
    monkeypatch.setattr("app.linkedin.email_outreach.crawl_website", lambda url: {"emails": ["hello@northwind.example"]})
    lead = {
        "post": {"content": "Reach me at founder@northwind.example"},
        "outreach_company": "Northwind",
        "outreach_website": "https://northwind.example",
        "lead": {"company": "Contoso"},
        "enrichment": {"business_email": "sales@contoso.example", "company_name": "Contoso"},
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == "founder@northwind.example"
    assert resolved["source"] == "post"


def test_recipient_prefers_outreach_website(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.lookup_email_with_ai", lambda *args, **kwargs: {"email": "", "source": ""})
    monkeypatch.setattr(
        "app.linkedin.email_outreach.crawl_website",
        lambda url: {"emails": ["hello@northwind.example"]},
    )
    lead = {
        "outreach_company": "Northwind",
        "outreach_website": "https://northwind.example",
        "lead": {"company": "Contoso"},
        "enrichment": {"business_email": "sales@contoso.example", "company_name": "Contoso"},
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == "hello@northwind.example"
    assert resolved["source"] == "website_crawl"


def test_recipient_uses_ai_when_post_and_crawl_miss(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.crawl_website", lambda url: {"emails": []})
    monkeypatch.setattr(
        "app.linkedin.email_outreach.lookup_email_with_ai",
        lambda *args, **kwargs: {"email": "hello@northwind.example", "source": "ai_website"},
    )
    lead = {
        "post": {"content": "We are hiring in Pune."},
        "outreach_company": "Northwind",
        "outreach_website": "https://northwind.example",
        "lead": {"company": "Northwind"},
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == "hello@northwind.example"
    assert resolved["source"] == "ai_website"


def test_recipient_skips_profile_email_when_company_differs(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.crawl_website", lambda url: {"emails": []})
    monkeypatch.setattr("app.linkedin.email_outreach.lookup_email_with_ai", lambda *args, **kwargs: {"email": "", "source": ""})
    lead = {
        "outreach_company": "Northwind",
        "outreach_website": "https://northwind.example",
        "lead": {"company": "Contoso"},
        "enrichment": {"business_email": "sales@contoso.example", "company_name": "Contoso"},
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == ""


def test_recipient_uses_enrichment_when_companies_match(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.known_website", lambda lead: "")
    monkeypatch.setattr("app.linkedin.email_outreach.lookup_email_with_ai", lambda *args, **kwargs: {"email": "", "source": ""})
    lead = {
        "outreach_company": "Acme",
        "lead": {"company": "Acme Pvt Ltd"},
        "enrichment": {"business_email": "team@acme.example"},
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == "team@acme.example"
    assert resolved["source"] == "enrichment"


def test_recipient_uses_leads_scraper_email(monkeypatch):
    monkeypatch.setattr("app.linkedin.email_outreach.known_website", lambda lead: "")
    monkeypatch.setattr("app.linkedin.email_outreach.lookup_email_with_ai", lambda *args, **kwargs: {"email": "", "source": ""})
    lead = {
        "outreach_company": "Northwind",
        "lead": {"company": "Contoso"},
        "enrichment": {
            "business_email": "jane.smith@northwind.example",
            "source": "leads_scraper",
        },
    }
    resolved = resolve_recipient_email(lead)
    assert resolved["email"] == "jane.smith@northwind.example"
    assert resolved["source"] == "leads_scraper"


if __name__ == "__main__":
    test_default_follow_up_sequence_is_two_two_one()
    test_parse_follow_up_days()
    test_extract_email_from_post()

    class Dummy:
        def setattr(self, target, value):
            module, name = target.rsplit(".", 1)
            import importlib
            setattr(importlib.import_module(module), name, value)

    dummy = Dummy()
    test_recipient_prefers_post_email(dummy)
    test_recipient_prefers_outreach_website(dummy)
    test_recipient_uses_ai_when_post_and_crawl_miss(dummy)
    test_recipient_skips_profile_email_when_company_differs(dummy)
    test_recipient_uses_enrichment_when_companies_match(dummy)
    test_recipient_uses_leads_scraper_email(dummy)
    print("linkedin email outreach tests passed")
