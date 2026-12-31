from app.linkedin.contact_lookup import (
    apply_contact_result,
    build_lookup_csv,
    fill_missing_contacts,
    index_lookup_results,
    lead_lookup_row,
    lookup_harvest_email,
    match_lookup_result,
    needs_contact_lookup,
    split_person_name,
    stored_other_info_email,
)


def test_other_info_email_skips_lookup():
    lead = {"enrichment": {"business_email": "hello@acme.example"}}
    assert stored_other_info_email(lead) == "hello@acme.example"
    assert needs_contact_lookup(lead, "harvest_email") is False


def test_missing_other_info_email_needs_lookup():
    lead = {
        "lead": {"name": "Jane Smith", "linkedin_url": "https://www.linkedin.com/in/janesmith"},
        "enrichment": {"business_email": None},
    }
    assert stored_other_info_email(lead) == ""
    assert needs_contact_lookup(lead, "harvest_email") is True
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
    apply_contact_result(lead, {"email": "hello@acme.example", "phone": "+1 555 010 2030"}, "leads_scraper")
    assert lead["enrichment"]["business_email"] == "hello@acme.example"
    assert lead["enrichment"]["business_phone"] == "+1 555 010 2030"
    assert "leads_scraper" in lead["enrichment"]["source"]
    assert lead["enrichment"]["contact_lookup_status"] == "found"


def test_fill_missing_contacts_uses_actor_rows(monkeypatch):
    monkeypatch.setattr("app.linkedin.contact_lookup.actor_configured", lambda actor_id: "peakydev" in actor_id)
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


def _person(slug, **enrichment):
    return {
        "lead": {"name": slug.title(), "linkedin_url": f"https://www.linkedin.com/in/{slug}"},
        "enrichment": {"business_email": None, **enrichment},
    }


def _mock_lookups(monkeypatch, harvest, peakydev):
    """Record the profiles sent to each actor. A None answer is a failed lookup."""
    sent = {"harvest_email": [], "peakydev": []}

    def lookup(name, answers):
        def run(rows, should_cancel=None):
            slugs = [row["linkedin_url"].rstrip("/").split("/")[-1] for row in rows]
            sent[name].extend(slugs)
            return [answers.get(slug, {}) for slug in slugs]
        return run

    monkeypatch.setattr("app.linkedin.contact_lookup.actor_configured", lambda actor_id: True)
    monkeypatch.setattr("app.linkedin.contact_lookup.lookup_harvest_email", lookup("harvest_email", harvest))
    monkeypatch.setattr("app.linkedin.contact_lookup.lookup_leads_scraper", lookup("peakydev", peakydev))
    return sent


def test_only_leads_still_missing_email_reach_the_next_actor(monkeypatch):
    sent = _mock_lookups(monkeypatch, {"ann": {"email": "ann@acme.example"}}, {
        "bob": {"email": "bob@acme.example"}, "cat": {"phone": "+1 555 010 2030"},
    })
    ann, bob, cat = leads = [_person("ann"), _person("bob"), _person("cat")]
    stats = fill_missing_contacts(leads)
    assert sent == {"harvest_email": ["ann", "bob", "cat"], "peakydev": ["bob", "cat"]}
    assert stats == {"looked_up": 3, "found": 2}
    assert ann["enrichment"]["source"] == "harvest_email"
    assert bob["enrichment"]["source"] == "leads_scraper"
    # A phone number alone is saved but does not count as a found email.
    assert cat["enrichment"]["business_phone"] == "+1 555 010 2030"
    assert cat["enrichment"]["contact_lookup_status"] == "not_found"
    # Nobody is looked up (or paid for) twice.
    fill_missing_contacts(leads)
    assert len(sent["harvest_email"]) == 3 and len(sent["peakydev"]) == 2


def test_failed_lookup_moves_on_and_is_retried(monkeypatch):
    sent = _mock_lookups(monkeypatch, {"ann": None}, {})
    ann = _person("ann")
    fill_missing_contacts([ann])
    assert ann["enrichment"]["contact_lookup_status"] == "failed"
    fill_missing_contacts([ann])
    assert sent == {"harvest_email": ["ann", "ann"], "peakydev": ["ann"]}


def test_older_leads_only_try_the_new_actor(monkeypatch):
    sent = _mock_lookups(monkeypatch, {}, {})
    fill_missing_contacts([_person("ann", contact_lookup_status="not_found")])
    assert sent == {"harvest_email": ["ann"], "peakydev": []}


def test_harvest_searches_each_person_once_and_picks_best_email(monkeypatch):
    calls = []

    def run(actor_id, actor_input, should_cancel=None):
        calls.append(actor_input)
        return {"items": [
            {"linkedinUrl": "https://www.linkedin.com/in/ann-new", "originalQuery": {"query": "https://www.linkedin.com/in/ann"},
             "emails": [{"email": "a@acme.example", "status": "risky", "qualityScore": 60},
                        {"email": "ann@acme.example", "status": "valid", "deliverable": True, "qualityScore": 80}]},
            {"linkedinUrl": "https://www.linkedin.com/in/bob", "emails": [{"email": "bob@acme.example", "status": "risky"}]},
            {"linkedinUrl": "https://www.linkedin.com/in/cat", "emails": [{"email": "cat@acme.example", "status": "invalid"}]},
            {"linkedinUrl": "https://www.linkedin.com/in/dan", "emails": None},
        ]}

    monkeypatch.setattr("app.linkedin.contact_lookup.run_actor", run)
    rows = [{"linkedin_url": f"https://www.linkedin.com/in/{slug}"} for slug in ("ann", "ann", "bob", "cat", "dan")]
    emails = [result["email"] for result in lookup_harvest_email(rows)]
    assert emails == ["ann@acme.example", "ann@acme.example", "bob@acme.example", "", ""]
    assert len(calls) == 1 and len(calls[0]["queries"]) == 4
    assert "email search" in calls[0]["profileScraperMode"]


def test_harvest_failure_is_reported_as_failed(monkeypatch):
    def down(*args, **kwargs):
        raise RuntimeError("down")

    row = {"linkedin_url": "https://www.linkedin.com/in/ann"}
    monkeypatch.setattr("app.linkedin.contact_lookup.run_actor", down)
    assert lookup_harvest_email([row]) == [None]
    monkeypatch.setattr("app.linkedin.contact_lookup.run_actor", lambda *args, **kwargs: {"items": []})
    assert lookup_harvest_email([row]) == [None]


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
    test_harvest_searches_each_person_once_and_picks_best_email(dummy)
    test_harvest_failure_is_reported_as_failed(dummy)
    test_only_leads_still_missing_email_reach_the_next_actor(dummy)
    test_failed_lookup_moves_on_and_is_retried(dummy)
    test_older_leads_only_try_the_new_actor(dummy)
    test_split_person_name()
    print("linkedin contact lookup tests passed")
