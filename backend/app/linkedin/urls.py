import re
from urllib.parse import urlparse, urlunparse

PROFILE_PATH_RE = re.compile(r"^/in/([^/]+)/?$", re.I)
LINKEDIN_HOST_RE = re.compile(r"(^|\.)linkedin\.com$", re.I)


def _clean_url(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    return text


def normalize_profile_url(value: str) -> str:
    """Return a canonical https://www.linkedin.com/in/<slug> URL or raise ValueError."""
    raw = _clean_url(value)
    if not raw:
        raise ValueError("LinkedIn profile URL is required.")
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if not LINKEDIN_HOST_RE.search(host):
        raise ValueError("Enter a LinkedIn profile URL such as https://www.linkedin.com/in/username/")
    match = PROFILE_PATH_RE.match(parsed.path or "")
    if not match:
        raise ValueError("Enter a LinkedIn profile URL in the form https://www.linkedin.com/in/username/")
    slug = match.group(1).strip()
    if not slug or slug.lower() in {"in", "pub"}:
        raise ValueError("Enter a valid LinkedIn profile URL.")
    return urlunparse(("https", "www.linkedin.com", f"/in/{slug}", "", "", ""))


def profile_slug(value: str) -> str:
    try:
        normalized = normalize_profile_url(value)
    except ValueError:
        return ""
    return urlparse(normalized).path.rstrip("/").split("/")[-1].lower()


def same_profile(left: str, right: str) -> bool:
    a, b = profile_slug(left), profile_slug(right)
    return bool(a and b and a == b)


def clean_linkedin_url(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    parsed = urlparse(_clean_url(text))
    host = (parsed.hostname or "").lower()
    if not LINKEDIN_HOST_RE.search(host):
        return text.split("?")[0].rstrip("/")
    path = (parsed.path or "").rstrip("/")
    return urlunparse(("https", "www.linkedin.com", path, "", "", ""))


def is_linkedin_url(value: str) -> bool:
    host = (urlparse(_clean_url(value)).hostname or "").lower()
    return bool(LINKEDIN_HOST_RE.search(host))
