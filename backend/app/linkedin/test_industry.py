from app.linkedin.industry import (
    INDUSTRY_CATEGORIES,
    already_classified,
    category_by_id,
    category_options,
    classification_website,
    classify_website,
)
from app.linkedin.outreach import outreach_context


def test_fourteen_industry_categories():
    assert len(INDUSTRY_CATEGORIES) == 14
    assert [item["id"] for item in INDUSTRY_CATEGORIES] == list(range(1, 15))
    assert category_options()[0]["label"] == "E-commerce & D2C Retail"
    assert category_by_id("4")["label"] == "Healthcare & Wellness"
    assert category_by_id("99") == {}


def test_classification_website_prefers_outreach_site():
    lead = {
        "outreach_website": "https://clinic.example",
        "enrichment": {"company_website": "https://other.example"},
        "post": {"content": "Visit https://post.example"},
    }
    assert classification_website(lead) == "https://clinic.example"


def test_already_classified_retries_after_error():
    lead = {
        "industry_status": "failed",
        "industry_site_key": "clinic.example",
        "industry_error": "timeout",
    }
    assert not already_classified(lead, "clinic.example")
    lead = {"industry_status": "classified", "industry_site_key": "clinic.example"}
    assert already_classified(lead, "clinic.example")
    assert not already_classified(lead, "other.example")


def test_classify_website_uses_cache(monkeypatch):
    monkeypatch.setattr("app.linkedin.industry._cache_get", lambda key: {
        "status": "classified",
        "category_id": 4,
        "category": "Healthcare & Wellness",
        "confidence": 0.9,
    })
    monkeypatch.setattr("app.linkedin.industry.crawl_website", lambda url: (_ for _ in ()).throw(RuntimeError("should not crawl")))
    result = classify_website("https://clinic.example", "City Clinic")
    assert result["category"] == "Healthcare & Wellness"
    assert result["source"] == "cache"


def test_email_context_includes_industry_category():
    text = outreach_context(
        {"industry_category": "SaaS & Software", "post": {"content": "Need a new site"}},
        {},
        "https://acme.example",
        "Acme",
    )
    assert "Industry category: SaaS & Software" in text
