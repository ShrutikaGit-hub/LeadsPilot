from app.linkedin.contact_lookup import (
    apply_contact_result,
    build_lookup_csv,
    fill_missing_contacts,
    index_lookup_results,
    lead_lookup_row,
    match_lookup_result,
    needs_contact_lookup,
    split_person_name,
    stored_other_info_email,
)


def test_other_info_email_skips_lookup():
    lead = {"enrichment": {"business_email": "hello@acme.example"}}
    assert stored_other_info_email(lead) == "hello@acme.example"
    assert needs_contact_lookup(lead) is False


def test_missing_other_info_email_needs_lookup():
    lead = {
        "lead": {"name": "Jane Smith", "linkedin_url": "https://www.linkedin.com/in/janesmith"},
        "enrichment": {"business_email": None},
    }
    assert stored_other_info_email(lead) == ""
    assert needs_contact_lookup(lead) is True
    row = lead_lookup_row(lead)
    assert row["first_name"] == "Jane"
    assert row["last_name"] == "Smith"
    assert "janesmith" in row["linkedin_url"]


def test_csv_and_result_matching():
    csv_text = build_lookup_csv([{
        "first_name": "Jane",
        "last_name": "Smith",
        "website": "https://acme.example",
        "linkedin_url": "https://www.linkedin.com/in/janesmith",
    }])
    assert "First Name,Last Name,Company Website,LinkedIn URL" in csv_text
    assert "janesmith" in csv_text
    indexed = index_lookup_results([{
        "firstName": "Jane",
        "lastName": "Smith",
        "companyWebsite": "acme.example",
        "linkedinUrl": "https://www.linkedin.com/in/janesmith",
        "email": "jane.smith@acme.example",
        "phone": "+1 555 010 2030",
    }])
    matched = match_lookup_result({
        "first_name": "Jane",
        "last_name": "Smith",
        "website": "https://www.acme.example",
        "linkedin_url": "https://www.linkedin.com/in/janesmith",
    }, indexed)
    assert matched["email"] == "jane.smith@acme.example"
    assert matched["phone"] == "+1 555 010 2030"


def test_apply_contact_result_fills_other_info():
    lead = {"enrichment": {"status": "not_found", "business_email": None, "business_phone": None}}
    apply_contact_result(lead, {"email": "hello@acme.example", "phone": "+1 555 010 2030"}, "found")
    assert lead["enrichment"]["business_email"] == "hello@acme.example"
    assert lead["enrichment"]["business_phone"] == "+1 555 010 2030"
    assert "leads_scraper" in lead["enrichment"]["source"]
    assert lead["enrichment"]["contact_lookup_status"] == "found"


def test_fill_missing_contacts_uses_actor_rows(monkeypatch):
    monkeypatch.setattr("app.linkedin.contact_lookup.actor_configured", lambda actor_id: True)
    monkeypatch.setattr(
        "app.linkedin.contact_lookup.run_leads_scraper",
        lambda csv_text, should_cancel=None: [{
            "firstName": "Jane",
            "lastName": "Smith",
            "companyWebsite": "acme.example",
            "linkedinUrl": "https://www.linkedin.com/in/janesmith",
            "email": "jane.smith@acme.example",
            "phone": None,
        }],
    )
    lead = {
        "lead": {"name": "Jane Smith", "linkedin_url": "https://www.linkedin.com/in/janesmith"},
        "outreach_website": "https://acme.example",
        "enrichment": {"business_email": None},
    }
    skipped = {
        "lead": {"name": "Has Email", "linkedin_url": "https://www.linkedin.com/in/hasemail"},
        "enrichment": {"business_email": "keep@acme.example"},
    }
    stats = fill_missing_contacts([lead, skipped])
    assert stats["looked_up"] == 1
    assert stats["found"] == 1
    assert lead["enrichment"]["business_email"] == "jane.smith@acme.example"
    assert skipped["enrichment"]["business_email"] == "keep@acme.example"


def test_split_person_name():
    assert split_person_name("Jane Smith") == ("Jane", "Smith")
    assert split_person_name("Madonna") == ("Madonna", "")


if __name__ == "__main__":
    class Dummy:
        def setattr(self, target, value):
            module, name = target.rsplit(".", 1)
            import importlib
            setattr(importlib.import_module(module), name, value)

    dummy = Dummy()
    test_other_info_email_skips_lookup()
    test_missing_other_info_email_needs_lookup()
    test_csv_and_result_matching()
    test_apply_contact_result_fills_other_info()
    test_fill_missing_contacts_uses_actor_rows(dummy)
    test_split_person_name()
    print("linkedin contact lookup tests passed")
