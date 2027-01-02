from app.linkedin import industry
from app.linkedin.industry import (
    INDUSTRY_CATEGORIES,
    already_classified,
    category_by_id,
    category_options,
    classification_website,
    classify_linkedin_lead,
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
    assert not already_classified(lead, "clinic.example")  # Older classifier version.
    lead["industry_version"] = industry.CLASSIFIER_VERSION
    assert already_classified(lead, "clinic.example")
    assert not already_classified(lead, "other.example")


def test_classify_website_uses_cache(monkeypatch):
    monkeypatch.setattr("app.linkedin.industry._cache_get", lambda key: {
        "status": "classified",
        "category_id": 4,
        "category": "Healthcare & Wellness",
        "confidence": 0.9,
        "version": industry.CLASSIFIER_VERSION,
    })
    monkeypatch.setattr("app.linkedin.industry.read_website", lambda url: (_ for _ in ()).throw(AssertionError("should not crawl")))
    result = classify_website("https://clinic.example")
    assert result["category"] == "Healthcare & Wellness"
    assert result["source"] == "cache"


def _setup(monkeypatch, site, reply):
    saved, calls = {}, []

    def generate(prompt, tool=""):
        calls.append((tool, prompt))
        return reply(tool)

    monkeypatch.setattr("app.linkedin.industry.GEMINI_API_KEY", "key")
    monkeypatch.setattr("app.linkedin.industry._cache_get", lambda key: {})
    monkeypatch.setattr("app.linkedin.industry._cache_set", lambda key, r: saved.update({key: r}))
    monkeypatch.setattr("app.linkedin.industry.read_website", lambda url: site)
    monkeypatch.setattr("app.linkedin.industry._generate", generate)
    return saved, calls


GOOD = '{"category_id": 12, "confidence": 0.95, "reason": "Chauffeur service."}'
SITE = {"title": "Chauffeur hire", "text": "Executive cars. " * 40}


def test_only_website_content_reaches_gemini(monkeypatch):
    saved, calls = _setup(monkeypatch, SITE, lambda tool: GOOD)
    lead = classify_linkedin_lead({
        "outreach_website": "https://cars.example", "outreach_company": "SECRETCORP",
        "lead": {"headline": "SECRETHEADLINE"}, "post": {"content": "SECRETPOST"},
    })
    assert lead["industry_category_id"] == 12 and len(calls) == 1 and saved
    assert calls[0][0] == "" and "SECRET" not in calls[0][1]


def test_unreadable_site_uses_url_context(monkeypatch):
    _, calls = _setup(monkeypatch, {}, lambda tool: f"```json\n{GOOD}\n```")
    assert classify_website("https://cars.example")["source"] == "gemini_url"
    assert [tool for tool, _ in calls] == ["url"]
    assert not industry._url_retrieved(object())


def test_failures_are_retried_later(monkeypatch):
    saved, _ = _setup(monkeypatch, SITE, lambda tool: "")
    result = classify_website("https://cars.example")
    assert result["source"] == "keywords" and result["error"] and not saved
    fields = industry._fields_from_result(result, "cars.example")
    assert not already_classified(fields, "cars.example")
    kept = industry._fields_from_result({"error": "down"}, "k", {"industry_category_id": 4, "industry_site_key": "k"})
    assert "industry_category_id" not in kept


def test_lead_without_website_stays_empty(monkeypatch):
    _, calls = _setup(monkeypatch, {}, lambda tool: GOOD)
    lead = classify_linkedin_lead({
        "outreach_company": "Cars", "post": {"content": "Our chauffeur firm https://cars.example is hiring"},
        "industry_category_id": 12, "industry_category": "Automotive & Mobility",
        "industry_status": "classified", "industry_site_key": "", "industry_version": 2,
    })
    assert not calls
    assert lead["industry_category_id"] is None and lead["industry_category"] == ""
    assert lead["industry_status"] == "no_website" and already_classified(lead, "")


def test_email_context_includes_industry_category():
    text = outreach_context(
        {"industry_category": "SaaS & Software", "post": {"content": "Need a new site"}},
        {},
        "https://acme.example",
        "Acme",
    )
    assert "Industry category: SaaS & Software" in text
