from app.linkedin.outreach import (
    companies_differ,
    companies_match,
    extract_urls_from_text,
    is_usable_website,
    parse_ai_json,
    plain_text,
    resolve_company_and_website,
)


def test_extract_urls_skips_social_links():
    text = "We're hiring at https://acme.example/careers and posting on https://www.linkedin.com/posts/abc"
    urls = extract_urls_from_text(text)
    assert urls == ["https://acme.example/careers"]


def test_company_priority_helpers():
    assert companies_match("Acme Pvt Ltd", "Acme")
    assert companies_differ("Northwind", "Contoso Ltd")
    assert not companies_differ("Acme Inc", "Acme")
    assert is_usable_website("https://acme.example")
    assert not is_usable_website("https://www.linkedin.com/company/acme")


def test_parse_ai_json_from_fenced_block():
    data = parse_ai_json('```json\n{"company_name": "Acme", "website": "https://acme.example"}\n```')
    assert data["company_name"] == "Acme"
    assert data["website"] == "https://acme.example"


def test_resolve_prefers_stored_website_when_post_has_no_conflict(monkeypatch):
    monkeypatch.setattr("app.linkedin.outreach.lookup_company_from_post", lambda *args, **kwargs: {
        "company_name": "Acme",
        "website": "",
        "error": "",
    })
    monkeypatch.setattr("app.linkedin.outreach._website_reachable", lambda url: True)
    lead = {
        "lead": {"company": "Acme"},
        "enrichment": {"company_website": "https://acme.example", "company_name": "Acme"},
        "post": {"content": "Proud of the team this quarter."},
    }
    resolved = resolve_company_and_website(lead)
    assert resolved["outreach_website"] == "https://acme.example"
    assert resolved["website_source"] == "lead"
    assert resolved["outreach_company"] == "Acme"


def test_resolve_prefers_post_company_over_profile_website(monkeypatch):
    monkeypatch.setattr("app.linkedin.outreach.lookup_company_from_post", lambda *args, **kwargs: {
        "company_name": "Northwind",
        "website": "https://northwind.example",
        "error": "",
    })
    monkeypatch.setattr("app.linkedin.outreach._website_reachable", lambda url: True)
    lead = {
        "lead": {"company": "Contoso"},
        "enrichment": {"company_website": "https://contoso.example", "company_name": "Contoso"},
        "post": {"content": "Excited to join Northwind as their new marketing lead."},
    }
    resolved = resolve_company_and_website(lead)
    assert resolved["outreach_company"] == "Northwind"
    assert resolved["company_source"] == "post"
    assert resolved["outreach_website"] == "https://northwind.example"
    assert resolved["website_source"] == "ai_post_company"


def test_plain_text_removes_markdown():
    assert plain_text("At [Acme](https://acme.example/), **we** help") == "At Acme (https://acme.example/), we help"
    assert plain_text("See [https://acme.example](https://acme.example/)") == "See https://acme.example/"
    assert plain_text("See [acme.example](https://acme.example/)") == "See https://acme.example/"
    assert plain_text("Hi [Name], see https://acme.example/") == "Hi [Name], see https://acme.example/"


if __name__ == "__main__":
    test_plain_text_removes_markdown()
    test_extract_urls_skips_social_links()
    test_company_priority_helpers()
    test_parse_ai_json_from_fenced_block()

    class Dummy:
        def setattr(self, target, value):
            module, name = target.rsplit(".", 1)
            import importlib
            setattr(importlib.import_module(module), name, value)

    dummy = Dummy()
    test_resolve_prefers_stored_website_when_post_has_no_conflict(dummy)
    test_resolve_prefers_post_company_over_profile_website(dummy)
    print("linkedin outreach tests passed")
