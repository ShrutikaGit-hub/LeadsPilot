from datetime import datetime, timedelta, timezone

from app.default_linkedin_ai_prompt import (
    DEFAULT_EMAIL_AI_PROMPT,
    DEFAULT_LINKEDIN_AI_PROMPT,
    IMPLEMENTATION_HEADER,
    apply_company_profile_url,
    email_prompt,
    form_prompt,
)
from app.linkedin.email_outreach import (
    FOLLOW_UP_INTERVAL_DAYS,
    extract_emails_from_text,
    generate_linkedin_email,
    next_email_at,
    parse_follow_up_days,
    resolve_recipient_email,
    with_sign_off,
    split_email,
    thread_headers,
    thread_subject,
)


def test_default_follow_up_sequence_is_two_two_one():
    assert FOLLOW_UP_INTERVAL_DAYS == (2, 2, 1)
    from zoneinfo import ZoneInfo
    sent = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    zone = ZoneInfo("Asia/Kolkata")
    def at_three(days):
        local = (sent.astimezone(zone) + timedelta(days=days)).replace(hour=15, minute=0, second=0, microsecond=0)
        return local.astimezone(timezone.utc)
    assert next_email_at(sent, 1) == at_three(2)
    assert next_email_at(sent, 2) == at_three(2)
    assert next_email_at(sent, 3) == at_three(1)
    assert next_email_at(sent, 4) is None
    assert next_email_at(sent, 1, [3, 5]) == at_three(3)
    assert next_email_at(sent, 2, [3, 5]) == at_three(5)
    assert next_email_at(sent, 3, [3, 5]) is None
    assert next_email_at(sent, 1, []) is None
    assert thread_subject("SEO support", 1) == "SEO support"
    assert thread_subject("SEO support", 2) == "Re: SEO support"
    assert thread_subject("Re: SEO support", 3) == "Re: SEO support"
    assert thread_headers([{"message_id": "<one@leadpilot>"}, {"message_id": "<two@leadpilot>"}]) == ("<two@leadpilot>", "<one@leadpilot> <two@leadpilot>")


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


def test_split_email():
    assert split_email("Subject: SEO support\n\nHi Asha,\n\nBody") == ("SEO support", "Hi Asha,\n\nBody")
    assert split_email("**Subject:** [SEO support]\nHi") == ("SEO support", "Hi")
    assert split_email("```\nSubject: SEO\n\nHi\n```") == ("SEO", "Hi")
    assert split_email("Here is the email:\nSubject: SEO\n\nHi") == ("SEO", "Hi")
    assert split_email("Hi Asha,\n\nBody") == ("", "Hi Asha,\n\nBody")
    assert split_email("Subject:\n\nHi") == ("", "Hi")


def test_first_email_uses_email_prompt_not_form_message(monkeypatch):
    prompts = []

    def fake_generate(prompt, tools=None):
        prompts.append(prompt)
        return "Subject: SEO support\n\nHi Asha"

    monkeypatch.setattr("app.linkedin.email_outreach._gemini_generate", fake_generate)
    monkeypatch.setattr("app.linkedin.email_outreach.COMPANY_PROFILE_URL", "")
    lead = {"generated_message": "FORM TEXT", "form_submit_status": "confirmed", "post": {"content": "Need SEO"}}
    campaign = {"ai_prompt": "FORM PROMPT", "email_ai_prompt": "EMAIL PROMPT", "message_subject": "Business enquiry"}
    assert generate_linkedin_email(lead, campaign, "", "Acme", 1) == ("SEO support", "Hi Asha\n\nBest regards,", "generated", "")
    assert "EMAIL PROMPT" in prompts[0] and "FORM PROMPT" not in prompts[0]
    assert "Submission history" in prompts[0] and "FORM TEXT" in prompts[0]

    # A form that was never submitted is not submission history.
    generate_linkedin_email({**lead, "form_submit_status": "failed"}, campaign, "", "Acme", 1)
    assert "FORM TEXT" not in prompts[1]


def test_follow_up_keeps_first_subject(monkeypatch):
    prompts = []

    def fake_generate(prompt, tools=None):
        prompts.append(prompt)
        return "Subject: Something new\n\nShort follow-up"

    monkeypatch.setattr("app.linkedin.email_outreach._gemini_generate", fake_generate)
    monkeypatch.setattr("app.linkedin.email_outreach.COMPANY_PROFILE_URL", "")
    lead = {"email_subject": "SEO support", "email_message": "FIRST EMAIL\n\nBest regards,\nKarina Nimkar", "email_ai_status": "generated"}
    subject, body, _, _ = generate_linkedin_email(lead, {}, "", "Acme", 2)
    assert (subject, body) == ("SEO support", "Short follow-up\n\nBest regards,")
    assert "Karina" not in prompts[0] and "Sender name" not in prompts[0]
    assert "FIRST EMAIL" in prompts[0] and "follow-up email 2 of 4" in prompts[0]


def test_email_fallback_and_retry(monkeypatch):
    def broken(prompt, tools=None):
        raise RuntimeError("down")

    monkeypatch.setattr("app.linkedin.email_outreach._gemini_generate", broken)
    monkeypatch.setattr("app.linkedin.email_outreach.COMPANY_PROFILE_URL", "")
    campaign = {"message_subject": "Business enquiry", "message_template": "Hi {{business_name}}"}
    subject, body, status, _ = generate_linkedin_email({}, campaign, "", "Acme", 1)
    assert (subject, body, status) == ("Business enquiry", "Hi Acme\n\nBest regards,", "fallback_error")
    # An AI email that failed to send is reused; fallback text is not.
    unsent = {"email_subject": "SEO", "email_message": "Hi", "email_ai_status": "generated"}
    assert generate_linkedin_email(unsent, campaign, "", "Acme", 1) == ("SEO", "Hi\n\nBest regards,", "reused", "")


def test_email_ends_with_sign_off_only(monkeypatch):
    profile = "https://drive.google.com/file/d/" + "x" * 80 + "/view"
    monkeypatch.setattr("app.linkedin.email_outreach.COMPANY_PROFILE_URL", profile)
    body = f"Hi Asha,\n\nSee our profile: {profile}\n\nOpen to a chat?"
    expected = f"{body}\n\nBest regards,"
    for ending in ("", "\n\nBest regards,", "\n\nRegards",
                   "\n\nBest regards,\nKarina Nimkar\nSocialChamps Media Pvt. Ltd.\nhttps://socialchamps.com/",
                   "\n\nKarina Nimkar\nSocialChamps Media Pvt. Ltd.",
                   "\n\nBest regards, Karina Nimkar, SocialChamps Media Pvt. Ltd.",
                   " Best regards,\nKarina Nimkar",
                   "\n\nKarina | SocialChamps Media Pvt. Ltd."):
        assert with_sign_off(body + ending, "Karina Nimkar") == expected, ending
    assert profile in with_sign_off("Hi Asha,\n\nOpen to a chat?")
    other = profile.replace("/view", "/view?usp=sharing")
    assert with_sign_off(body.replace(profile, other) + "", "Karina Nimkar") == expected
    moved = with_sign_off(f"Hi Asha,\n\nOpen to a chat?\n\nBest regards,\nKarina Nimkar\n{profile}")
    assert profile in moved and "Karina" not in moved and moved.endswith("Best regards,")


def test_lead_times_are_marked_utc():
    from datetime import datetime
    from app.linkedin.routes import serialize

    row = serialize({
        "_id": "lead",
        "email_sent_at": datetime(2026, 12, 31, 3, 58),
        "next_email_at": datetime(2027, 1, 2, 3, 58),
        "email_history": [{"step": 1, "sent_at": datetime(2026, 12, 31, 3, 58)}],
    })
    assert row["email_sent_at"].endswith("+00:00")
    assert row["next_email_at"].endswith("+00:00")
    assert row["email_history"][0]["sent_at"].endswith("+00:00")


def test_prompt_defaults():
    assert form_prompt("") == DEFAULT_LINKEDIN_AI_PROMPT
    assert IMPLEMENTATION_HEADER in DEFAULT_LINKEDIN_AI_PROMPT
    assert IMPLEMENTATION_HEADER in DEFAULT_EMAIL_AI_PROMPT
    custom_form = form_prompt(" My prompt ")
    custom_email = email_prompt("Mine")
    assert custom_form.startswith("My prompt")
    assert custom_email.startswith("Mine")
    assert custom_form.count(IMPLEMENTATION_HEADER) == 1
    assert custom_email.count(IMPLEMENTATION_HEADER) == 1
    assert email_prompt(None) == DEFAULT_EMAIL_AI_PROMPT
    assert "The email must include" not in custom_form and "The email must include" in custom_email
    old = email_prompt("Mine\nSignature:\nBest regards,\n[Sender Name]\nSocialChamps Media Pvt. Ltd.\n \nSTEP 10: CHECK")
    assert "[Sender Name]" not in old and "STEP 10: CHECK" in old
    filled = apply_company_profile_url("See {{company_profile_url}}", "https://socialchamps.com/profile")
    assert "https://socialchamps.com/profile" in filled
    assert "{{company_profile_url}}" not in filled
    missing = apply_company_profile_url("See {{company_profile_url}}", "")
    assert "{{company_profile_url}}" not in missing
    assert "not configured" in missing


if __name__ == "__main__":
    test_split_email()
    test_lead_times_are_marked_utc()
    test_prompt_defaults()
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
    test_first_email_uses_email_prompt_not_form_message(dummy)
    test_follow_up_keeps_first_subject(dummy)
    test_email_fallback_and_retry(dummy)
    test_email_ends_with_sign_off_only(dummy)
    print("linkedin email outreach tests passed")
