from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.linkedin import dedupe, industry, noise, outreach, routes, service


def test_hiring_posts_are_noise():
    assert noise.match_keywords("🚀 We’re Hiring! Shopify Developer") == ["we're hiring"]
    assert "ctc" in noise.match_keywords("Digital Marketing Executive. CTC 6 LPA. Send your resume.")
    assert noise.match_keywords("𝗪𝗘 𝗔𝗥𝗘 𝗛𝗜𝗥𝗜𝗡𝗚 a designer") == ["we are hiring"]
    assert noise.match_keywords("We are a digital agency and we're hiring a designer")
    assert noise.match_keywords("Full-time role at our agency") == ["full time role"]


def test_keywords_apply_without_exceptions():
    assert noise.match_keywords("Looking to Hire an SEO Expert / Agency!") == ["looking to hire"]
    assert noise.match_keywords("#Hiring We need a design partner for our event") == ["hiring"]


def test_posts_without_keywords_are_kept():
    for text in ("", "Looking for a marketing agency for our brand",
                 "Need a website developer to build our company site"):
        assert noise.match_keywords(text) == [], text


def test_noise_is_hidden_but_still_deduplicated():
    assert dedupe.visible()["noise_status"] == {"$ne": "noise"}
    store = MagicMock()
    with patch.object(dedupe, "linkedin_leads", store):
        dedupe.find_post_lead("c", "k")
    assert "noise_status" not in store.find_one.call_args[0][0]
    lead = {"_id": "1", "noise_status": "noise", "website": "https://acme.example"}
    assert industry.classify_linkedin_lead(lead) is lead


def test_filter_marks_only_pending_leads():
    store = MagicMock()
    store.find.return_value = [{"_id": "a", "post": {"content": "We are hiring"}}, {"_id": "b", "post": {"content": "Hello"}}]
    store.update_one.return_value.modified_count = 1
    with patch.object(noise, "linkedin_leads", store):
        assert noise.filter_campaign_noise("c") == 1
    assert store.find.call_args[0][0]["noise_status"] == "pending"
    assert [c[0][1]["$set"]["noise_status"] for c in store.update_one.call_args_list] == ["noise", "clean"]


def _release(campaign):
    lead = {"_id": "l", "campaign_id": "c", "noise_status": "released", "enrichment": {"status": "pending"}}
    leads, campaigns = MagicMock(), MagicMock()
    leads.find_one.return_value = lead
    campaigns.find_one.return_value = {"_id": "c", **campaign}
    names = ("enrich_authors", "fill_and_save_missing_contacts", "_refresh_stats", "classify_linkedin_lead",
             "queue_released_lead_form", "maybe_queue_email_outreach", "_ensure_outreach_target")
    mocks = {n: MagicMock(return_value=lead) for n in names}
    with patch.multiple(service, linkedin_leads=leads, linkedin_campaigns=campaigns, **mocks):
        service.process_released_lead("l")
    return {n for n, m in mocks.items() if m.called}


def test_released_lead_continues_processing():
    base = {"enrich_contacts": True, "status": "completed"}
    email = {"email_fallback_enabled": True, "authorized_email_outreach": True}
    called = _release({**base, **email})
    assert {"enrich_authors", "classify_linkedin_lead", "maybe_queue_email_outreach"} <= called
    assert "queue_released_lead_form" in _release({**base, "form_fill_enabled": True, "authorized_outreach": True})
    paused = _release({**base, **email, "schedule": "daily", "schedule_enabled": False})
    assert "classify_linkedin_lead" in paused and "maybe_queue_email_outreach" not in paused


def test_released_form_joins_running_batch():
    campaigns, leads, task = MagicMock(), MagicMock(), MagicMock()
    campaigns.find_one.return_value = {"form_fill_enabled": True, "authorized_outreach": True}
    campaigns.update_one.return_value.modified_count = 1
    with patch.multiple(outreach, linkedin_campaigns=campaigns, linkedin_leads=leads), \
            patch("app.tasks.submit_linkedin_lead_task", task):
        assert outreach.queue_released_lead_form({"_id": "l"}, "c")
    assert campaigns.update_one.call_args[0][1]["$inc"] == {"submission_total": 1}
    task.apply_async.assert_called_once()


def test_released_batch_emails_only_released_leads():
    campaigns, leads = MagicMock(), MagicMock()
    campaigns.find_one.return_value = {"status": "processing_submissions", "submission_total": 1,
                                       "submission_completed": 1, "released_batch_only": True}
    leads.find.return_value = []
    pending = [{"_id": "old"}, {"_id": "l", "released_batch_pending": True}]
    with patch.multiple(outreach, linkedin_campaigns=campaigns, linkedin_leads=leads), \
            patch("app.linkedin.email_outreach.pending_email_leads", return_value=pending), \
            patch("app.linkedin.email_outreach.maybe_queue_email_outreach") as queue, \
            patch("app.linkedin.email_outreach.start_email_outreach") as start:
        outreach.finalize_form_filling("c")
    queue.assert_called_once_with("l", "c")
    start.assert_not_called()


def test_release_rolls_back_when_queue_fails():
    task = MagicMock()
    task.apply_async.side_effect = RuntimeError("down")
    with patch.object(routes, "_require_lead", return_value={"_id": "l"}), \
            patch.object(noise, "release_lead", return_value=True), \
            patch.object(noise, "restore_lead") as restore, \
            patch("app.tasks.process_released_lead_task", task):
        try:
            routes.release_noise_lead("l", user={})
            raise AssertionError("expected 503")
        except HTTPException as exc:
            assert exc.status_code == 503
        restore.assert_called_once_with("l")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("noise tests passed")
