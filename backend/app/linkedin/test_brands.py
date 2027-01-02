from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import mailer
from app.auth import get_current_user
from app.default_linkedin_ai_prompt import DEFAULT_EMAIL_AI_PROMPT, DEFAULT_LINKEDIN_AI_PROMPT, email_prompt, form_prompt
from app.linkedin import brands, email_outreach, form_tracking, outreach, routes

CAMPAIGN = {"_id": "s1", "brand": "sociocreator", "sender_name": "Asha", "sender_email": "asha@example.org"}
SCOPE = {"campaign_id": {"$in": ["s1"]}}


def _campaigns():
    mock = MagicMock()
    mock.find.side_effect = lambda *a, **k: [{"_id": "s1"}]
    return mock


def test_lead_scope():
    assert brands.campaign_brand({}) == "socialchamps"
    assert brands.lead_filter("sociocreator", _campaigns()) == SCOPE
    assert brands.lead_filter("socialchamps", _campaigns()) == {"campaign_id": {"$nin": ["s1"]}}


def test_routes_scope_by_brand():
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: {"_id": "u"}
    client = TestClient(app)
    leads = MagicMock()
    leads.count_documents.return_value = 0
    leads.find.return_value.sort.return_value.skip.return_value.limit.return_value = []
    with patch.multiple(routes, linkedin_campaigns=_campaigns(), linkedin_leads=leads):
        for path in ("leads", "noise"):
            assert client.get(f"/api/linkedin/{path}?brand=sociocreator").status_code == 200
            assert SCOPE in leads.count_documents.call_args[0][0]["$and"]
        leads.find.return_value = []
        leads.find.side_effect = lambda *a, **k: []
        assert client.get("/api/linkedin/report?brand=sociocreator&campaign_ids=other").status_code == 200
        assert SCOPE in leads.find.call_args[0][0]["$and"]
        assert client.get("/api/linkedin/tracking?brand=sociocreator").status_code == 200
        assert SCOPE in leads.find.call_args[0][0]["$and"]
        assert client.get("/api/linkedin/leads?brand=nope").status_code == 422


def test_create_saves_brand():
    campaigns = MagicMock()
    payload = routes.LinkedInCampaignIn(name="Test", brand="sociocreator", form_fill_enabled=False,
                                        target_profile_urls=["https://www.linkedin.com/in/someone/"])
    with patch.multiple(routes, linkedin_campaigns=campaigns, APIFY_API_TOKEN="t", LINKEDIN_APIFY_ACTOR_ID="a",
                        supports_daily_schedule=lambda _: True):
        routes.create_campaign(payload, user={"_id": "u"})
    doc = campaigns.insert_one.call_args[0][0]
    assert doc["brand"] == "sociocreator"
    assert "representing SocioCreator" in routes._campaign_view(doc)["ai_prompt"]


def test_prompts_follow_brand():
    assert "representing SocioCreator" in form_prompt(DEFAULT_LINKEDIN_AI_PROMPT, "sociocreator")
    assert "representing SocioCreator" in email_prompt(DEFAULT_EMAIL_AI_PROMPT, "sociocreator")
    assert "SocialChamps" not in form_prompt("Custom", "sociocreator")
    assert form_prompt("") == DEFAULT_LINKEDIN_AI_PROMPT


def test_outreach_uses_sociocreator():
    with patch.object(outreach, "GEMINI_API_KEY", "k"), patch.object(outreach, "_gemini_generate", return_value="Hi") as gen:
        outreach.generate_linkedin_message({}, CAMPAIGN, "", "Acme")
    prompt = gen.call_args[0][0]
    assert "Sender company: SocioCreator" in prompt and "1,200+" not in prompt
    with patch.object(email_outreach, "_gemini_generate", return_value="Subject: Hi\n\nHello") as gen:
        email_outreach.generate_linkedin_email({}, CAMPAIGN, "", "Acme", 1)
    prompt = gen.call_args[0][0]
    assert "Configured SocioCreator" in prompt and "1,200+" not in prompt
    with patch("app.config.PUBLIC_BASE_URL", ""):
        stored = form_tracking.prepare_form_message({}, CAMPAIGN, "Hello there")["stored"]
    assert "SocioCreator" in stored and "SocialChamps" not in stored
    leads = MagicMock()
    with patch.multiple(outreach, linkedin_campaigns=_campaigns(), linkedin_leads=leads):
        outreach.find_previous_linkedin_submission("https://acme.com", brand="sociocreator")
    assert leads.find_one.call_args[0][0]["campaign_id"] == {"$in": ["s1"]}


def test_custom_signature():
    with patch.object(mailer, "smtp_configured", return_value=True), patch.object(mailer, "send_email") as send:
        mailer.send_linkedin_outreach_email("a@b.co", "Hi", "Hello", signature=brands.brand_signature(CAMPAIGN))
    assert send.call_args.kwargs["attach_signature"] is False
    assert "Asha\nSocioCreator" in send.call_args[0][2]


def test_custom_brand():
    store = MagicMock()
    with patch.object(brands, "linkedin_brands", store):
        view = routes.create_brand(routes.LinkedInBrandIn(
            name="Acme Labs", website="acme.io", description="We build payroll software."), user={"_id": "u"})
        assert view["id"] == "custom-acme-labs" and view["website"] == "https://acme.io"
        assert "payroll software" in view["ai_prompt"] and "SocioCreator" not in view["email_ai_prompt"]
        doc = store.insert_one.call_args[0][0]
        store.find_one.return_value = doc
        campaigns = MagicMock()
        payload = routes.LinkedInCampaignIn(name="Test", brand=view["id"], form_fill_enabled=False,
                                            target_profile_urls=["https://www.linkedin.com/in/someone/"])
        with patch.multiple(routes, linkedin_campaigns=campaigns, APIFY_API_TOKEN="t", LINKEDIN_APIFY_ACTOR_ID="a",
                            supports_daily_schedule=lambda _: True):
            routes.create_campaign(payload, user={"_id": "u"})
    campaign = campaigns.insert_one.call_args[0][0]
    assert routes._campaign_view(campaign)["brand_label"] == "Acme Labs"
    assert "Acme Labs is the only brand" in outreach.final_check(campaign)
    with patch("app.config.PUBLIC_BASE_URL", ""):
        stored = form_tracking.prepare_form_message({}, campaign, "Hello there")["stored"]
    assert "Acme Labs" in stored and "SocialChamps" not in stored
    with patch.object(email_outreach, "_gemini_generate", return_value="Subject: Hi\n\nHello") as gen:
        email_outreach.generate_linkedin_email({}, campaign, "", "X", 1)
    assert "Configured Acme Labs company profile URL: https://acme.io" in gen.call_args[0][0]
    try:
        brands.add_custom_brand("Social Champs", "a.com", "Something long enough", "u")
        raise AssertionError("expected duplicate")
    except ValueError:
        pass