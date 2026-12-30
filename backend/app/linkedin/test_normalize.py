from app.linkedin.normalize import normalize_comment_record, post_key
from app.linkedin.urls import normalize_profile_url
from datetime import datetime, timezone

from app.linkedin.normalize import normalize_batch_record
from app.linkedin.scheduler import next_daily_run
from app.providers.linkedin_actors import all_comments_cap, build_actor_input, build_daily_actor_input, detect_provider


HARVEST_SAMPLE = {
    "id": "7348473344318504960",
    "linkedinUrl": "https://www.linkedin.com/feed/update/urn:li:activity:7348370815530258432?commentUrn=abc",
    "commentary": "Looking forward to partnering with you.",
    "createdAt": "2025-07-08T22:09:33.318Z",
    "engagement": {"likes": 120, "comments": 13, "shares": 0},
    "actor": {
        "name": "Satya Nadella",
        "linkedinUrl": "https://www.linkedin.com/in/satyanadella",
        "position": "Chairman and CEO at Microsoft",
    },
    "post": {
        "linkedinUrl": "https://www.linkedin.com/posts/amjadmasad_replit-microsoft-vibecoding-activity-7348370815530258432-zCV8",
        "content": "Excited to team up with Microsoft.",
        "author": {
            "type": "profile",
            "name": "Amjad Masad",
            "linkedinUrl": "https://www.linkedin.com/in/amjadmasad?miniProfileUrn=xyz",
            "info": "Founder at Replit",
            "website": None,
        },
        "postedAt": {"date": "2025-07-08T22:09:39.348Z"},
    },
}


def test_profile_url_validation():
    assert normalize_profile_url("https://www.linkedin.com/in/username/") == "https://www.linkedin.com/in/username"
    try:
        normalize_profile_url("https://www.linkedin.com/company/microsoft")
        raise AssertionError("company URLs must be rejected")
    except ValueError:
        pass


def test_harvest_payload_and_normalization():
    assert detect_provider("harvestapi~linkedin-profile-comments") == "harvestapi"
    payload = build_actor_input("https://www.linkedin.com/in/satyanadella", 20, "week", "harvestapi~linkedin-profile-comments")
    assert payload == {"profiles": ["https://www.linkedin.com/in/satyanadella"], "maxItems": 20, "postedLimit": "week"}
    record = normalize_comment_record(HARVEST_SAMPLE, "https://www.linkedin.com/in/satyanadella")
    assert record is not None
    assert record["comment"]["text"].startswith("Looking forward")
    assert record["post"]["author_name"] == "Amjad Masad"
    assert record["lead"]["linkedin_url"] == "https://www.linkedin.com/in/amjadmasad"
    own_post = dict(HARVEST_SAMPLE)
    own_post["post"] = {**HARVEST_SAMPLE["post"], "author": {**HARVEST_SAMPLE["post"]["author"], "linkedinUrl": "https://www.linkedin.com/in/satyanadella"}}
    assert normalize_comment_record(own_post, "https://www.linkedin.com/in/satyanadella") is None


def test_all_comments_payload():
    url = "https://www.linkedin.com/in/satyanadella"
    assert all_comments_cap("harvestapi~linkedin-profile-comments") == 2000
    assert build_actor_input(url, 0, "", "harvestapi~linkedin-profile-comments")["maxItems"] == 0
    assert all_comments_cap("api-ninja~linkedin-profile-scraper") == 0
    assert build_actor_input(url, 0, "", "api-ninja~linkedin-profile-scraper")["maxResults"] == 20


def test_khadinakbar_payload_and_normalization():
    actor = "khadinakbar/linkedin-user-comments-reactions-scraper"
    url = "https://www.linkedin.com/in/satyanadella"
    assert detect_provider(actor) == "khadinakbar"
    assert build_actor_input(url, 10, "week", actor) == {
        "profiles": [url], "scrapeType": "comments", "commentsLimit": 25, "maxResults": 10, "postedLimit": "week",
    }
    assert build_actor_input(url, 500, "", actor)["commentsLimit"] == 500
    assert all_comments_cap(actor) == 2000
    assert build_actor_input(url, 0, "", actor) == {
        "profiles": [url], "scrapeType": "comments", "commentsLimit": 2000, "maxResults": 2000,
    }
    row = {
        "recordType": "comment",
        "profileUrl": url,
        "profileName": "Satya Nadella",
        "activityUrl": HARVEST_SAMPLE["linkedinUrl"],
        "activityId": HARVEST_SAMPLE["id"],
        "commentText": HARVEST_SAMPLE["commentary"],
        "commentLikeCount": 0,
        "createdAt": HARVEST_SAMPLE["createdAt"],
        "postUrl": HARVEST_SAMPLE["post"]["linkedinUrl"],
        "postAuthorName": "Amjad Masad",
        "postAuthorUrl": "https://www.linkedin.com/in/amjadmasad",
        "postAuthorHeadline": "Founder at Replit",
        "postAuthorType": "profile",
        "postTextPreview": "Excited to team up with Microsoft.",
    }
    record = normalize_comment_record(row, url)
    assert record["target_profile"]["name"] == "Satya Nadella"
    assert record["lead"]["name"] == "Amjad Masad"
    assert record["lead"]["linkedin_url"] == "https://www.linkedin.com/in/amjadmasad"
    assert record["post"]["content"] == "Excited to team up with Microsoft."
    assert record["comment"]["reaction_count"] == 0
    assert record["dedupe_key"] == normalize_comment_record(HARVEST_SAMPLE, url)["dedupe_key"]
    company = normalize_comment_record(
        {**row, "postAuthorType": "company", "postAuthorUrl": "https://www.linkedin.com/company/acme/posts"}, url
    )
    assert company["enrichment"]["company_linkedin_url"] == "https://www.linkedin.com/company/acme"
    assert normalize_comment_record({**row, "recordType": "reaction"}, url) is None


def test_daily_campaign_helpers():
    actor = "khadinakbar/linkedin-user-comments-reactions-scraper"
    payload = build_daily_actor_input(["https://www.linkedin.com/in/a", "https://www.linkedin.com/in/b"], "leadpilot-1", actor)
    assert payload["postedLimit"] == "24h" and payload["onlyNewSinceLastRun"] is True
    assert payload["profiles"] == ["https://www.linkedin.com/in/a", "https://www.linkedin.com/in/b"]
    targets = {"a-user": "https://www.linkedin.com/in/a-user", "b-user": "https://www.linkedin.com/in/b-user"}
    row = {
        "recordType": "comment", "profileUrl": "https://www.linkedin.com/in/canonical-b", "profileHandle": "b-user",
        "commentText": "Hello", "activityId": "42", "postUrl": "https://www.linkedin.com/posts/x",
        "postAuthorName": "Lead", "postAuthorUrl": "https://www.linkedin.com/in/lead", "postTextPreview": "Post",
    }
    record = normalize_batch_record(row, targets)
    assert record["target_profile"]["url"] == "https://www.linkedin.com/in/b-user"
    assert record["lead"]["name"] == "Lead"
    # 9 AM in Kolkata is 03:30 UTC; a later time rolls to the next day.
    assert next_daily_run(datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc), "Asia/Kolkata", 9) == datetime(2026, 12, 29, 3, 30, tzinfo=timezone.utc)
    assert next_daily_run(datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc), "Asia/Kolkata", 9) == datetime(2026, 12, 30, 3, 30, tzinfo=timezone.utc)
    assert post_key(HARVEST_SAMPLE["post"]["linkedinUrl"]) == post_key(HARVEST_SAMPLE["linkedinUrl"])


if __name__ == "__main__":
    test_daily_campaign_helpers()
    test_khadinakbar_payload_and_normalization()
    test_profile_url_validation()
    test_harvest_payload_and_normalization()
    test_all_comments_payload()
    print("linkedin normalize tests passed")
