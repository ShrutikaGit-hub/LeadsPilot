import re
import math
import uuid
import asyncio
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from celery.exceptions import SoftTimeLimitExceeded

from .config import (
    CRAWL_TIMEOUT_SECONDS,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    FORM_FILL_CITY,
    FORM_FILL_CITY_FALLBACKS,
    FORM_FILL_STATE,
    FORM_FILL_COUNTRY,
    FORM_FILL_JOB_TITLE,
    FORM_FILL_SOURCE,
    FORM_FILL_SERVICES,
    FORM_FILL_SERVICE_TEXT,
    APIFY_ACTOR_ID,
    APIFY_FETCH_BUFFER_RATIO,
    DISCOVERY_CRAWL_CONCURRENCY,
)

logger = logging.getLogger("leadpilot.campaign")

EMAIL_RE = re.compile(r"(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)")
CAPTCHA_MARKERS = ("recaptcha", "hcaptcha", "turnstile", "captcha", "cf-chl-")


def pick(item, *keys):
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return ""


def _provider_emails(item):
    """Emails from `email` (string) and `emails` (list or string), best one first."""
    found = []
    for key in ("email", "emails"):
        value = item.get(key)
        values = value if isinstance(value, (list, tuple)) else [value]
        for v in values:
            text = str(v or "").strip()
            if text and EMAIL_RE.fullmatch(text) and text.lower() not in (e.lower() for e in found):
                found.append(text)
    return found


def _provider_address(item):
    address = pick(item, "full_address", "address", "formattedAddress")
    if address:
        return str(address).strip()
    parts = [str(item.get(k) or "").strip() for k in ("street", "neighborhood", "city", "state", "postalCode")]
    composed = ", ".join(p for p in parts if p)
    if composed:
        return composed
    location = item.get("location")
    return location.strip() if isinstance(location, str) else ""


def normalize_business(item):
    name = pick(item, "name", "title", "businessName", "companyName")
    website = pick(item, "site", "website", "websiteUrl", "url", "domain")
    if website and not str(website).startswith(("http://", "https://")):
        website = "https://" + str(website)
    emails = _provider_emails(item)
    try:
        rating = float(pick(item, "rating", "totalScore")) if pick(item, "rating", "totalScore") != "" else None
    except (TypeError, ValueError):
        rating = None
    return {
        "name": str(name or "Unknown business").strip(),
        "website": str(website or "").strip(),
        "phone": str(pick(item, "phone", "phoneInternational", "phoneNumber", "telephone") or "").strip(),
        "email": emails[0] if emails else "",
        "provider_emails": emails,
        "address": _provider_address(item),
        "category": str(pick(item, "type", "category", "categoryName") or "").strip(),
        "rating": rating,
        "maps_url": str(pick(item, "mapsUrl", "googleMapsUrl", "placeUrl") or "").strip(),
        "place_id": str(pick(item, "placeId", "place_id", "cid") or "").strip(),
        "source": str(pick(item, "source") or "provider"),
        "raw": item,
    }


def is_valid_business(business):
    """A usable lead needs a real name plus at least one way to identify or reach it."""
    if not business["name"] or business["name"] == "Unknown business":
        return False
    return any(business.get(k) for k in ("website", "phone", "email", "maps_url", "place_id", "address"))


def business_keys(business):
    """Identity keys; a record matching any key already seen is a duplicate."""
    keys = set()
    if business.get("place_id"):
        keys.add("place:" + business["place_id"])
    key = site_key(business.get("website"))
    if key:
        keys.add("site:" + key)
    keys.add("name:" + business["name"].lower() + "|" + business.get("address", "").lower())
    return keys


SUBMITTED_STATUSES = ("confirmed", "attempted")


def site_key(url):
    """Normalized domain used to recognise the same website across campaigns."""
    if not url:
        return ""
    if not str(url).startswith(("http://", "https://")):
        url = "https://" + str(url)
    return (urlparse(str(url)).hostname or "").lower().removeprefix("www.")


def find_previous_submission(leads, url, exclude_id=None):
    """Return an earlier lead whose contact form on this website was already filled."""
    key = site_key(url)
    if not key:
        return None
    query = {
        "form_submit_status": {"$in": list(SUBMITTED_STATUSES)},
        "$or": [
            {"site_key": key},
            # Leads saved before site_key existed.
            {"website": {"$regex": rf"^https?://(www\.)?{re.escape(key)}(:\d+)?(/|$)", "$options": "i"}},
        ],
    }
    if exclude_id:
        query["_id"] = {"$ne": exclude_id}
    return leads.find_one(query, sort=[("submission_completed_at", -1)])


NO_FORM_STATUSES = ("not_qualified", "site_unreachable")


def is_excluded_site(url):
    from .db import excluded_sites
    key = site_key(url)
    return bool(key) and excluded_sites.find_one({"_id": key}, {"_id": 1}) is not None


def exclude_site(url, reason, detail="", lead_id=None):
    from .db import excluded_sites
    key = site_key(url)
    if not key:
        return
    excluded_sites.update_one(
        {"_id": key},
        {"$set": {"reason": reason, "detail": detail[:300], "lead_id": lead_id,
                  "excluded_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


def already_submitted_fields(previous):
    when = previous.get("submission_completed_at") or previous.get("created_at")
    when_text = when.strftime("%d %b %Y %H:%M") if hasattr(when, "strftime") else "earlier"
    return {
        "emails": previous.get("emails") or [],
        "phones": previous.get("phones") or [],
        "contact_page": previous.get("contact_page", ""),
        "has_contact_form": True,
        "form_detected_url": previous.get("form_detected_url", ""),
        "crawl_status": "skipped",
        "crawl_error": "",
        "form_qualification_status": "already_submitted",
        "form_qualification_detail": "Website was not searched again.",
        "form_submit_status": "already_submitted",
        "form_submit_message": (
            f"This website's contact form was already filled on {when_text} "
            f"(status: {previous.get('form_submit_status')}); it was not searched or submitted again."
        ),
        "previous_submission_lead_id": previous.get("_id"),
        "submission_state": "done",
        "form_fields_filled": previous.get("form_fields_filled") or [],
        "form_fields_missing": previous.get("form_fields_missing") or [],
    }


def _field_kind(field):
    bits = " ".join([
        str(field.get("name", "")), str(field.get("id", "")),
        str(field.get("placeholder", "")), str(field.get("aria-label", "")),
        str(field.get("autocomplete", ""))
    ]).lower()
    if field.name == "textarea" or any(x in bits for x in ("message", "comment", "enquiry", "inquiry")):
        return "message"
    if field.name == "select":
        return "select"
    if "email" in bits or field.get("type") == "email":
        return "email"
    if any(x in bits for x in ("phone", "mobile", "tel")) or field.get("type") == "tel":
        return "phone"
    if any(x in bits for x in ("first", "fname", "given")):
        return "first_name"
    if any(x in bits for x in ("last", "lname", "family", "surname")):
        return "last_name"
    if any(x in bits for x in ("name", "your-name", "full_name")):
        return "name"
    if any(x in bits for x in ("company", "organization", "organisation", "business")):
        return "company"
    if any(x in bits for x in ("subject", "topic")):
        return "subject"
    if any(x in bits for x in ("website", "url")):
        return "website"
    return ""


def _form_details(soup):
    for form in soup.find_all("form"):
        fields = []
        blocked = False
        for el in form.find_all(["input", "textarea", "select"]):
            typ = str(el.get("type", "text")).lower()
            if typ in ("submit", "button", "reset", "image", "file") or el.has_attr("disabled"):
                continue
            if typ in ("checkbox", "radio") and not el.has_attr("checked"):
                continue
            name = el.get("name")
            if not name:
                continue
            if typ == "hidden":
                fields.append((name, str(el.get("value", ""))))
                continue
            kind = _field_kind(el)
            if any(marker in str(el).lower() for marker in CAPTCHA_MARKERS):
                blocked = True
            fields.append((name, {"kind": kind, "required": el.has_attr("required"), "element": el}))
        if any(marker in str(form).lower() for marker in CAPTCHA_MARKERS):
            blocked = True
        if blocked:
            continue
        useful = [v for _, v in fields if isinstance(v, dict) and v.get("kind")]
        if useful:
            return form, fields
    return None, []


def crawl_website(url):
    """
    Lightweight HTTP-only crawl. It deliberately does not launch Chromium.
    Dynamic form inspection/submission is handled by the dedicated Celery
    browser queue, so discovery workers remain lightweight.
    """
    result = {
        "emails": [], "phones": [], "contact_page": "", "has_contact_form": False,
        "form_detected_url": "", "form_method": "", "form_submit_status": "not_requested",
        "form_submit_message": "", "crawl_status": "skipped", "crawl_error": "",
        "website_title": "", "website_summary": "", "website_text": "",
    }
    if not url:
        return result
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return result
        headers = {"User-Agent": "LeadPilot/1.0 (+public business website research)"}
        with httpx.Client(timeout=CRAWL_TIMEOUT_SECONDS, follow_redirects=True, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            html = resp.text[:2_000_000]
            soup = BeautifulSoup(html, "html.parser")
            for node in soup(["script", "style", "noscript", "svg"]):
                node.decompose()
            text = soup.get_text(" ", strip=True)
            title = soup.title.get_text(" ", strip=True) if soup.title else ""
            meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
            summary = str(meta.get("content", "")).strip() if meta else ""
            emails = set(EMAIL_RE.findall(html + " " + text))
            phones = set(PHONE_RE.findall(text))
            contact = ""
            form, _ = _form_details(soup)
            form_url = str(resp.url) if form else ""
            for a in soup.find_all("a", href=True):
                label = (a.get_text(" ", strip=True) + " " + a["href"]).lower()
                if any(term in label for term in ("contact", "get-in-touch", "get in touch", "enquiry", "inquiry")):
                    candidate = urljoin(str(resp.url), a["href"])
                    if urlparse(candidate).netloc == urlparse(str(resp.url)).netloc:
                        contact = candidate
                        break
            if contact and contact != str(resp.url):
                try:
                    cr = client.get(contact)
                    if cr.status_code < 400:
                        cs = BeautifulSoup(cr.text[:1_000_000], "html.parser")
                        ctext = cs.get_text(" ", strip=True)
                        emails.update(EMAIL_RE.findall(cr.text + " " + ctext))
                        phones.update(PHONE_RE.findall(ctext))
                        if not form:
                            form, _ = _form_details(cs)
                            if form:
                                form_url = str(cr.url)
                except Exception:
                    pass
            result.update({
                "emails": sorted(emails)[:20],
                "phones": sorted(phones)[:20],
                "contact_page": contact,
                "has_contact_form": bool(form),
                "form_detected_url": form_url,
                "form_method": str(form.get("method", "get")).lower() if form else "",
                "crawl_status": "completed",
                "website_title": title[:300],
                "website_summary": summary[:1000],
                "website_text": text[:5000],
            })
    except Exception as exc:
        result["crawl_status"] = "failed"
        result["crawl_error"] = str(exc)[:300]
    return result


def _prepare_playwright_loop():
    """Configure a subprocess-capable loop before Playwright starts on Windows."""
    if sys.platform == "win32":
        policy_type = getattr(asyncio, "WindowsProactorEventLoopPolicy", None)
        if policy_type is not None and not isinstance(asyncio.get_event_loop_policy(), policy_type):
            asyncio.set_event_loop_policy(policy_type())




def _playwright_form_candidates(page):
    """
    Return visible form-like containers. Some builders render controls in div
    wrappers rather than a semantic <form>, so include those as candidates.
    Labels are resolved from native labels, aria attributes, placeholders,
    names/ids, and nearby visible text.
    """
    return page.evaluate(r"""
    () => {
      const visible = e => {
        if (!e || !e.getBoundingClientRect) return false;
        const s = getComputedStyle(e), r = e.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' &&
               Number(s.opacity || 1) !== 0 && r.width > 0 && r.height > 0;
      };
      const controls = root => Array.from(root.querySelectorAll(
        'input:not([type="hidden"]), textarea, select'
      )).filter(visible).filter(e => !e.disabled && !['submit','button','reset','file'].includes((e.type||'').toLowerCase()));
      const labelText = e => {
        const native = Array.from(e.labels || []).map(x => x.innerText || '').join(' ');
        const labelled = (e.getAttribute('aria-label') || '') + ' ' +
          (e.getAttribute('aria-labelledby') ? (document.getElementById(e.getAttribute('aria-labelledby'))?.innerText || '') : '');
        const parent = e.closest('label')?.innerText || '';
        const near = e.parentElement?.innerText || '';
        return [native, labelled, parent, e.getAttribute('placeholder'), e.getAttribute('name'),
          e.id, e.getAttribute('autocomplete'), near.slice(0,180)].join(' ').toLowerCase();
      };
      const isEmail = e => {
        const t = (e.type || '').toLowerCase(), bits = labelText(e);
        return t === 'email' || /(^|[^a-z])e[\s_-]?mail([^a-z]|$)|email address/.test(bits);
      };
      const isPhone = e => {
        const t = (e.type || '').toLowerCase();
        if (t === 'tel') return true;
        const own = [e.name, e.id, e.getAttribute('placeholder'), e.getAttribute('aria-label'),
          Array.from(e.labels || []).map(x => x.innerText || '').join(' ')].join(' ').toLowerCase();
        return /phone|mobile|whatsapp|contact (no|number)|\d+ ?digit/.test(own);
      };
      const hasSubmit = root => Array.from(root.querySelectorAll(
        'button, input[type="submit"], input[type="button"], input[type="image"], [role="button"], a'
      )).some(e => visible(e) && !e.disabled && !e.hasAttribute('aria-haspopup') &&
        (/submit|send|contact|request|connect|enquir|inquir|get in touch|get started|book|let'?s talk|go\b/i.test(
          [e.innerText, e.value, e.getAttribute('aria-label'), e.getAttribute('title')].join(' ')
        ) || (e.tagName === 'BUTTON' && (e.type || '').toLowerCase() === 'submit') ||
          e.matches('input[type="submit"],input[type="image"]')));
      const results = [];
      const seen = new Set();
      const add = (root, kind) => {
        if (!root || seen.has(root)) return;
        const cs = controls(root);
        const emails = cs.filter(isEmail);
        const phones = cs.filter(e => !isEmail(e) && isPhone(e));
        // Login / signup / search forms are not contact forms.
        if (root.querySelector('input[type="password"]')) return;
        // Many contact forms (common in India) ask for a phone number instead of an email.
        if (!(emails.length || (phones.length && cs.length >= 2)) || !hasSubmit(root)) return;
        seen.add(root);
        // Only a visible widget is a human challenge; reCAPTCHA v3 / invisible
        // badges and hidden fields run passively.
        const captcha = Array.from(root.querySelectorAll(
          'iframe[src*="captcha" i], iframe[title*="captcha" i], [class*="captcha" i], [id*="captcha" i], [data-sitekey]'
        )).some(e => {
          if (e.closest('.grecaptcha-badge') || /size=invisible/i.test(e.getAttribute('src') || '') ||
              e.getAttribute('data-size') === 'invisible' || ['SCRIPT','TEXTAREA','INPUT'].includes(e.tagName)) return false;
          const r = e.getBoundingClientRect();
          return visible(e) && r.width >= 30 && r.height >= 30;
        });
        const hasMessage = cs.some(e => e.tagName === 'TEXTAREA' || /message|comment|enquir|inquir/.test(labelText(e)));
        const newsletter = /newsletter|subscribe/i.test(root.innerText || '') && cs.length <= 2 && !hasMessage;
        results.push({
          root, kind, tag: root.tagName.toLowerCase(),
          fieldCount: cs.length, emailCount: emails.length, phoneCount: phones.length, captcha, hasMessage,
          weak: newsletter || (cs.length < 4 && !hasMessage),
          score: (hasMessage ? 10 : 0) + Math.min(cs.length, 8) + (emails.length ? 2 : 0) - (newsletter ? 20 : 0),
          fields: cs.map((e, i) => ({
            index: i, tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(),
            name: e.name || '', id: e.id || '', placeholder: e.getAttribute('placeholder') || '',
            aria: e.getAttribute('aria-label') || '',
            labels: Array.from(e.labels || []).map(x => x.innerText || '').join(' '),
            autocomplete: e.getAttribute('autocomplete') || '',
            required: !!e.required, disabled: !!e.disabled,
            text: labelText(e).slice(0,260)
          }))
        });
      };
      document.querySelectorAll('[data-leadpilot-qualified]').forEach(e => e.removeAttribute('data-leadpilot-qualified'));
      document.querySelectorAll('form').forEach(f => { if (visible(f)) add(f, 'form'); });
      // Page builders sometimes omit <form>; climb from each email/phone field to
      // a compact common section that also contains a submit control.
      if (!results.some(r => !r.weak)) {
        const anchors = Array.from(document.querySelectorAll('input,textarea'))
          .filter(visible).filter(e => !e.closest('form')).filter(e => isEmail(e) || isPhone(e));
        for (const anchor of anchors) {
          let node = anchor;
          for (let depth = 0; depth < 7 && node && node !== document.body; depth++, node = node.parentElement) {
            if (!node || !visible(node)) continue;
            const cs = controls(node);
            if (cs.length > 0 && cs.length <= 30 && hasSubmit(node)) {
              const before = results.length;
              add(node, 'container');
              if (results.length > before) break;
            }
          }
        }
      }
      results.sort((a, b) => b.score - a.score);
      results.forEach((r, i) => r.root.setAttribute('data-leadpilot-qualified', String(i)));
      return results.map(({root, ...rest}) => rest);
    }
    """)


CAPTCHA_SELECTOR = (
    'iframe[src*="captcha" i], iframe[title*="captcha" i], '
    '[class*="captcha" i], [id*="captcha" i], [data-sitekey], '
    'iframe[src*="challenges.cloudflare.com" i], input[name*="captcha" i]'
)
COMMON_CONTACT_PATHS = (
    "/contact", "/contact-us", "/contactus", "/contact.html", "/contact-us.html",
    "/contact.php", "/get-in-touch", "/enquiry", "/reach-us",
)
# Third-party widgets that often contain an email box + send button but are not contact forms.
NON_FORM_FRAME_MARKERS = (
    "chat", "intercom", "tawk", "crisp", "livechat", "zendesk", "drift", "tidio",
    "messenger", "whatsapp", "youtube", "vimeo", "google.com/maps", "facebook.com",
    "recaptcha", "hcaptcha", "challenges.cloudflare.com",
)
MAX_CONTACT_PAGE_ATTEMPTS = 6
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class SiteUnreachable(Exception):
    pass


def _captcha_present(page, frame=None):
    """True only for a visible CAPTCHA/anti-bot challenge a human would have to solve."""
    targets = [page.main_frame] if frame is None or frame == page.main_frame else [page.main_frame, frame]
    script = """sel => Array.from(document.querySelectorAll(sel)).some(e => {
      if (e.closest('.grecaptcha-badge') || /size=invisible/i.test(e.getAttribute('src') || '') ||
          e.getAttribute('data-size') === 'invisible' || ['SCRIPT','TEXTAREA','INPUT'].includes(e.tagName)) return false;
      const s = getComputedStyle(e), r = e.getBoundingClientRect();
      return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity || 1) > 0.05 &&
             r.width >= 30 && r.height >= 30;
    })"""
    for target in targets:
        try:
            if target.evaluate(script, CAPTCHA_SELECTOR):
                return True
        except Exception:
            continue
    return False


def _open_page(page, url):
    """Navigate and give JS-rendered / lazy-loaded forms a chance to appear."""
    response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_load_state("networkidle", timeout=6000)
    except Exception:
        pass
    try:
        # Preloaders/splash screens keep the real page hidden after network idle,
        # so wait until rendered text stops changing.
        page.evaluate("""async () => {
          const sleep = ms => new Promise(r => setTimeout(r, ms));
          const start = Date.now();
          let last = -1, stable = 0;
          while (Date.now() - start < 10000) {
            const hasControls = !!document.querySelector('input:not([type="hidden"]), textarea, select');
            const len = document.body ? document.body.innerText.length : 0;
            stable = len === last ? stable + 1 : 0;
            last = len;
            if (hasControls && stable >= 2) return;
            if (!hasControls && stable >= 6 && len > 200) return;
            await sleep(500);
          }
        }""")
    except Exception:
        pass
    try:
        page.evaluate("""async () => {
          const height = () => document.body ? document.body.scrollHeight : 0;
          for (let y = 0; y < Math.min(height(), 15000); y += 700) {
            window.scrollTo(0, y);
            await new Promise(r => setTimeout(r, 120));
          }
          window.scrollTo(0, 0);
        }""")
        page.wait_for_timeout(1000)
    except Exception:
        pass
    return response


def _scan_frames(page):
    """Return (frame, candidates) for the best form on the page, including iframes."""
    best_frame, best = None, []
    for frame in page.frames:
        if frame != page.main_frame and any(m in (frame.url or "").lower() for m in NON_FORM_FRAME_MARKERS):
            continue
        try:
            candidates = _playwright_form_candidates(frame)
        except Exception:
            continue
        if candidates and (not best or candidates[0]["score"] > best[0]["score"]):
            best_frame, best = frame, candidates
    return best_frame, best


def _same_site(a, b):
    strip = lambda h: (h or "").lower().removeprefix("www.")
    return strip(urlparse(a).hostname) == strip(urlparse(b).hostname)


def _contact_page_urls(page, base_url):
    """Rank rendered same-site links that look like contact pages, then common paths."""
    try:
        links = page.evaluate("""() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
          href: a.href,
          text: (a.innerText || a.getAttribute('aria-label') || a.title || '').trim().slice(0, 80)
        }))""")
    except Exception:
        links = []
    scored = []
    for link in links:
        href = str(link.get("href") or "").split("#")[0]
        if not href.startswith(("http://", "https://")) or not _same_site(href, base_url):
            continue
        path = urlparse(href).path.lower()
        text = " ".join(str(link.get("text") or "").split())
        # Long link text is a card/description, where words like "enquiries" are incidental.
        label = ((text if len(text) <= 40 else "") + " " + path).lower()
        if "contact" in path:
            score = 4
        elif "contact" in label:
            score = 3
        elif re.search(r"get[\s_-]*in[\s_-]*touch|enquir|inquir|reach[\s_-]*us|talk[\s_-]*to[\s_-]*us|write[\s_-]*to[\s_-]*us|connect", label):
            score = 2
        elif re.search(r"get[\s_-]*started|quote|consult|book[\s_-]*(a|now|call|meeting)|let'?s[\s_-]*talk", label):
            score = 1
        else:
            continue
        scored.append((score, href))
    scored.sort(key=lambda x: -x[0])
    origin = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"
    common = [origin + path for path in COMMON_CONTACT_PATHS]
    # Weak "get started"/"consult" links often point to service landing pages, so
    # the usual /contact paths are tried before them.
    urls = [h for s, h in scored if s >= 2] + common[:2] + [h for s, h in scored if s < 2] + common[2:]
    seen, ordered = {page.url.split("#")[0].rstrip("/")}, []
    for u in urls:
        key = u.rstrip("/")
        if key not in seen:
            seen.add(key)
            ordered.append(u)
    return ordered


POPUP_TRIGGER_RE = (
    r"enquir|inquir|get (a )?quote|request (a )?quote|free quote|contact us|get in touch|"
    r"book (a |your )?(call|consult|demo|meeting|appointment)|free consult|talk to|let'?s talk|"
    r"get started|send (us )?a message|write to us|request (a )?(call|callback|demo)"
)


def _scan_with_popups(page, max_clicks=3):
    """Scan the page; if it has no real contact form, open 'Enquire now' /
    'Get a quote' style popups (modal triggers that don't navigate) and rescan."""
    frame, candidates = _scan_frames(page)
    if candidates and not candidates[0]["weak"]:
        return frame, candidates
    try:
        count = page.evaluate(r"""(pattern) => {
          const re = new RegExp(pattern, 'i');
          document.querySelectorAll('[data-leadpilot-popup]').forEach(e => e.removeAttribute('data-leadpilot-popup'));
          const shown = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
            return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
          let n = 0;
          for (const e of document.querySelectorAll('a, button, [role="button"]')) {
            if (n >= 6 || !shown(e) || e.closest('form')) continue;
            const text = (e.innerText || e.getAttribute('aria-label') || '').trim();
            if (!text || text.length > 40 || !re.test(text)) continue;
            const href = (e.getAttribute('href') || '').trim();
            const opensPopup = e.tagName !== 'A' || href === '' || href === '#' || href.startsWith('javascript') ||
              e.hasAttribute('data-toggle') || e.hasAttribute('data-bs-toggle') || e.hasAttribute('aria-controls') ||
              /dialog|true/.test(e.getAttribute('aria-haspopup') || '') || /popup|modal|elementor-action/i.test(href);
            if (!opensPopup) continue;
            e.setAttribute('data-leadpilot-popup', String(n++));
          }
          return n;
        }""", POPUP_TRIGGER_RE)
    except Exception:
        return frame, candidates
    start_url = page.url.split("#")[0]
    for i in range(min(count, max_clicks)):
        try:
            page.locator(f'[data-leadpilot-popup="{i}"]').first.click(timeout=4000)
            page.wait_for_timeout(1500)
        except Exception:
            continue
        if page.url.split("#")[0] != start_url:
            # The trigger navigated after all; go back and try the next one.
            try:
                _open_page(page, start_url)
            except Exception:
                break
            continue
        popup_frame, popup_candidates = _scan_frames(page)
        if popup_candidates and (not candidates or popup_candidates[0]["score"] > candidates[0]["score"]):
            frame, candidates = popup_frame, popup_candidates
            if not candidates[0]["weak"]:
                return frame, candidates
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception:
            pass
    return frame, candidates


def _locate_form(page, start_url):
    """
    Open start_url and find the best contact form. If the page has no form
    (or just a newsletter box), follow rendered contact links and common
    contact paths. Returns (frame, candidates, form_page_url, pages_checked).
    """
    try:
        response = _open_page(page, start_url)
    except Exception as exc:
        msg = str(exc)
        if re.search(r"ERR_NAME_NOT_RESOLVED|ERR_CONNECTION|ERR_ADDRESS|ERR_CERT|ERR_SSL|ERR_TIMED_OUT|Timeout", msg):
            raise SiteUnreachable(msg.split("\n")[0][:200]) from exc
        raise
    if response is not None and response.status >= 500:
        raise SiteUnreachable(f"Website returned HTTP {response.status}.")

    checked = [page.url]
    frame, candidates = _scan_with_popups(page)
    if candidates and not candidates[0]["weak"]:
        return frame, candidates, page.url, checked
    best_url, best_score = (page.url, candidates[0]["score"]) if candidates else ("", None)
    best = (frame, candidates)

    for url in _contact_page_urls(page, page.url)[:MAX_CONTACT_PAGE_ATTEMPTS]:
        try:
            response = _open_page(page, url)
        except Exception:
            continue
        if (response is not None and response.status >= 400) or page.url in checked:
            continue
        checked.append(page.url)
        frame, candidates = _scan_with_popups(page)
        if candidates and not candidates[0]["weak"]:
            return frame, candidates, page.url, checked
        if candidates and (best_score is None or candidates[0]["score"] > best_score):
            best_url, best_score, best = page.url, candidates[0]["score"], (frame, candidates)

    if best_url:
        if page.url != best_url:
            _open_page(page, best_url)
            best = _scan_with_popups(page)
        return best[0], best[1], page.url, checked
    return None, [], "", checked


def qualify_contact_form(url):
    """
    Inspect the contact page using rendered DOM. Supports semantic forms,
    page-builder containers and embedded iframes, and follows contact links
    when the given page has no form. CAPTCHA remains a manual-review outcome.
    """
    if not url:
        return {
            "form_qualification_status": "not_qualified",
            "form_qualification_detail": "No contact page or detected form URL was found.",
            "captcha_detected": False, "qualified_form_count": 0,
        }

    context = None
    try:
        _prepare_playwright_loop()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.set_default_timeout(15000)
            frame, candidates, form_url, checked = _locate_form(page, url)

            if not candidates:
                return {
                    "form_qualification_status": "not_qualified",
                    "form_qualification_detail": (
                        "No visible contact form with an email/phone field and "
                        f"send/submit control was found after rendering {len(checked)} page(s)."
                    ),
                    "captcha_detected": False, "qualified_form_count": 0,
                    "form_pages_checked": checked,
                }

            # CAPTCHA on the form page is conservatively sent for human review.
            if _captcha_present(page, frame) or candidates[0]["captcha"]:
                return {
                    "form_qualification_status": "captcha_manual_review",
                    "form_qualification_detail": "CAPTCHA or anti-bot challenge detected. Human verification is required.",
                    "captcha_detected": True, "qualified_form_count": 0,
                    "form_page_url": form_url, "form_pages_checked": checked,
                }

            in_iframe = frame is not None and frame != page.main_frame
            return {
                "form_qualification_status": "qualified",
                "form_qualification_detail": (
                    f"{len(candidates)} visible form-like area(s) contain an email/phone field "
                    "and a send/submit control"
                    + (" (inside an embedded iframe)" if in_iframe else "") + "."
                ),
                "captcha_detected": False,
                "qualified_form_count": len(candidates),
                "form_page_url": form_url,
                "form_pages_checked": checked,
                "qualified_forms": [
                    {"kind": c["kind"], "field_count": c["fieldCount"],
                     "email_count": c["emailCount"], "has_message": c["hasMessage"]}
                    for c in candidates
                ],
            }
    except SiteUnreachable as exc:
        return {
            "form_qualification_status": "site_unreachable",
            "form_qualification_detail": f"Website could not be reached: {exc}",
            "captcha_detected": False, "qualified_form_count": 0,
        }
    except Exception as exc:
        return {
            "form_qualification_status": "inspection_error",
            "form_qualification_detail": f"{type(exc).__name__}: {str(exc)[:220]}",
            "captcha_detected": False, "qualified_form_count": 0,
        }
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:
                pass


DROPDOWN_PLACEHOLDER_RE = re.compile(
    r"^\s*(select|choose|please|--|pick|none\b|\.\.\.)", re.I
)
QUESTION_PLACEHOLDER_RE = re.compile(
    r"how did you|hear about|find us|know about us|what are you looking|looking for|"
    r"service needed|job title|your title|your country|your city|your state",
    re.I,
)
PLACE_ALIASES = {
    "pune": ["pune", "poona", "pimpri", "chinchwad"],
    "bangalore": ["bangalore", "bengaluru"],
    "bengaluru": ["bengaluru", "bangalore"],
    "mumbai": ["mumbai", "bombay"],
    "gurgaon": ["gurgaon", "gurugram"],
    "india": ["india", "bharat"],
    "maharashtra": ["maharashtra", "mh"],
    "social media": ["social media", "social", "linkedin", "facebook", "instagram"],
}


def _is_placeholder_choice(text, hint=""):
    """True when a dropdown/radio still shows the question instead of a real answer."""
    value = (text or "").strip()
    if not value:
        return True
    if DROPDOWN_PLACEHOLDER_RE.match(value):
        return True
    if re.fullmatch(r"country|city|state|province|job title|title|location", value, re.I):
        return True
    hint = (hint or "").strip()
    if hint and value.lower() == hint.lower():
        return True
    return bool(QUESTION_PLACEHOLDER_RE.search(value) and len(value) < 90)


def _dropdown_kind(context: str) -> str:
    """Topic of a choice field (dropdown / radio group / checkbox group)."""
    bits = (context or "").lower()
    if re.search(r"\bcountry\b", bits):
        return "country"
    if re.search(r"\bstate\b|province", bits):
        return "state"
    if re.search(r"\bcity\b|location|branch|\btown\b", bits):
        return "city"
    if re.search(r"hear about|find us|know about us|how did you|\bsource\b|referr|\bhear\b|heard", bits):
        return "source"
    if re.search(r"designation|job[\s_-]?title|\brole\b|position|\btitle\b", bits):
        return "designation"
    if re.search(r"service|offering|product|package|interested|solution|looking for|\blooking\b|requirement|\bgoal\b|\bneed\b", bits):
        return "service"
    if re.search(r"subject|topic|reason|enquiry type|inquiry type|purpose|department", bits):
        return "subject"
    if re.search(r"budget", bits):
        return "budget"
    return ""


def _fill_preferences(subject="", city="", state="", country=""):
    """Ordered option preferences per field topic; the last resort is the first real option."""
    city_pref = city or FORM_FILL_CITY
    state_pref = state or FORM_FILL_STATE
    country_pref = country or FORM_FILL_COUNTRY
    service_pref = FORM_FILL_SERVICE_TEXT or "Connection"
    source_pref = FORM_FILL_SOURCE or "Social Media"
    services = [service_pref] + [x for x in FORM_FILL_SERVICES if x.lower() != service_pref.lower()]
    return {
        "city": [city_pref, "Other", "Others"] + FORM_FILL_CITY_FALLBACKS,
        "state": [state_pref, "Other"],
        "country": [country_pref, "India", "IND"],
        "service": services + ["Other", "Others"],
        "subject": [subject, "General", "Business", "Partnership", "Enquiry", "Inquiry", "Other"],
        "source": [source_pref, "Social Media", "Social", "LinkedIn", "Facebook", "Instagram",
                   "Google", "Search Engine", "Internet", "Online", "Website", "Other"],
        "designation": [FORM_FILL_JOB_TITLE, "Marketing Agency", "Marketing", "Agency", "Other"],
        "budget": [],
        "": services,
    }


def _option_matches_prefs(text, prefs=()):
    lowered = (text or "").strip().lower()
    if not lowered or _is_placeholder_choice(lowered):
        return False
    if isinstance(prefs, str):
        prefs = [prefs]
    for pref in prefs or ():
        pref = (pref or "").strip().lower()
        if not pref:
            continue
        variants = PLACE_ALIASES.get(pref, [pref])
        for variant in variants:
            if re.search(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])", lowered):
                return True
    return False


def _pick_option_index(texts, preferences=()):
    """Pick the first option matching a preference (word match, with city aliases),
    otherwise the first non-placeholder option."""
    lowered = [(t or "").strip().lower() for t in texts]
    usable = [i for i, t in enumerate(lowered) if t and not _is_placeholder_choice(t)]
    if isinstance(preferences, str):
        preferences = [preferences]
    for pref in preferences:
        pref = (pref or "").strip().lower()
        if not pref:
            continue
        variants = PLACE_ALIASES.get(pref, [pref])
        for variant in variants:
            pattern = re.compile(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])")
            for i in usable:
                if pattern.search(lowered[i]):
                    return i
    return usable[0] if usable else None


def _fill_custom_dropdowns(page, frame, chosen, preferred=None):
    """
    Page builders (Wix, Webflow, React UIs) render dropdowns as buttons with a
    listbox popup. Fill empty Service/City/Subject-style controls and any other
    empty required custom dropdown. Returns (filled_labels, failed_labels).
    preferred maps field topic -> ordered list of preferred option texts.
    """
    preferred = preferred or _fill_preferences()
    filled, missing = [], []
    triggers = chosen.locator(
        'button[role="combobox"]:visible, '
        '[role="combobox"]:visible, '
        '[aria-haspopup="listbox"]:visible, '
        '[data-hook="dropdown-base"]:visible, '
        '.nice-select:visible, .select2-selection:visible, '
        '[class*="select__control"]:visible'
    )
    option_selector = (
        '[role="listbox"] [role="option"]:visible, [data-hook="dropdown-content-option"]:visible, '
        '[role="option"]:visible, [class*="__option"]:visible'
    )
    for i in range(triggers.count()):
        trigger = triggers.nth(i)
        try:
            if not trigger.is_visible():
                continue
        except Exception:
            continue
        info = trigger.evaluate("""e => {
          const isInput = e.tagName === 'INPUT';
          const text = (isInput ? (e.value || '') : (e.innerText || '')).trim();
          const aria = (e.getAttribute('aria-label') || e.getAttribute('placeholder') || '').trim();
          const box = e.closest('[data-hook*="form-field"], [class*="field" i], [class*="Field"], [class*="group" i], label')
                      || e.parentElement;
          const hook = (box && box.getAttribute('data-hook')) || '';
          const boxLabel = box ? ((box.querySelector('label, legend') || {}).innerText || '') : '';
          const labelled = e.getAttribute('aria-labelledby')
            ? (document.getElementById(e.getAttribute('aria-labelledby'))?.innerText || '') : '';
          return {
            isInput, text, aria,
            context: [hook, aria, boxLabel, labelled, e.name || '', e.id || '', isInput ? '' : text].join(' '),
            selectedChip: !!(box && box.querySelector('[class*="singleValue"], [class*="multiValue"]')),
            required: e.getAttribute('aria-required') === 'true' ||
                      !!(box && box.querySelector('[aria-required="true"], [required]')) ||
                      /\\*/.test(boxLabel),
            isSubmit: /^(submit|send)$/i.test(text) || /submit|send/i.test(aria),
          };
        }""")
        try:
            is_native_select = trigger.evaluate("e => e.tagName === 'SELECT' || !!e.closest('select')")
        except Exception:
            is_native_select = False
        if info["isSubmit"] or is_native_select:
            continue
        empty = not info["selectedChip"] and _is_placeholder_choice(
            info["text"], info["aria"] or info.get("context", "")
        )
        if not empty:
            continue
        kind = _dropdown_kind(info["context"])
        prefs = [p for p in preferred.get(kind, []) if p]
        label = info["aria"] or kind or "dropdown"
        try:
            trigger.scroll_into_view_if_needed(timeout=3000)
            trigger.click(timeout=5000)
            frame.wait_for_timeout(600)
            options = frame.locator(option_selector)
            # Searchable comboboxes (react-select etc.) only list matches after typing.
            if info["isInput"] and prefs:
                for pref in prefs:
                    trigger.fill("")
                    trigger.press_sequentially(pref, delay=40)
                    frame.wait_for_timeout(700)
                    if options.count():
                        break
                if not options.count():
                    trigger.fill("")
                    frame.wait_for_timeout(500)
            texts = options.evaluate_all("els => els.map(e => (e.innerText || '').trim())")
            pick = _pick_option_index(texts, prefs)
            if pick is None:
                # Unknown / unmatched dropdown: select the first visible option.
                usable = [i for i, t in enumerate(texts) if (t or "").strip() and not _is_placeholder_choice(t or "")]
                pick = usable[0] if usable else None
            if pick is None:
                page.keyboard.press("Escape")
                if info["required"]:
                    missing.append(label)
                continue
            options.nth(pick).click(timeout=5000)
            frame.wait_for_timeout(350)
            filled.append(f"{label}={texts[pick][:30]}")
        except Exception:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            if info["required"]:
                missing.append(label)
    return filled, missing


SUBMIT_TEXT_RE = re.compile(
    r"send|submit|contact|request|connect|enquir|inquir|get in touch|get started|book|let'?s talk|\bgo\b", re.I
)


def _find_submit_control(chosen):
    clickable = ':visible:not([aria-haspopup]):not([disabled])'
    for selector, text_filter in (
        (f'button[type="submit"]{clickable}, input[type="submit"]{clickable}, input[type="image"]{clickable}', None),
        (f'button:not([type]){clickable}', SUBMIT_TEXT_RE),
        (f'button{clickable}, [role="button"]{clickable}, a{clickable}', SUBMIT_TEXT_RE),
        (f'input[type="button"]{clickable}', None),
    ):
        loc = chosen.locator(selector)
        if text_filter is not None:
            loc = loc.filter(has_text=text_filter)
        if loc.count():
            return loc
    return None


CONSENT_RE = re.compile(
    r"agree|consent|privacy|terms|accept|authori[sz]e|i confirm|i understand|"
    r"allow .* contact|contacted regarding|respond to my request|be contacted",
    re.I,
)
MARKETING_OPT_IN_RE = re.compile(r"newsletter|subscribe|promotion|offers|marketing (emails|communication)|updates", re.I)


def _sender_values(sender, subject, message, city="", state="", country=""):
    city = city or FORM_FILL_CITY
    state = state or FORM_FILL_STATE
    country = country or FORM_FILL_COUNTRY
    name = (sender.get("name") or "").strip()
    parts = name.split()
    company = (sender.get("company") or "").strip()
    website = (sender.get("website") or "").strip()
    if website and not website.startswith(("http://", "https://")):
        website = "https://" + website
    return {
        "name": name,
        "first_name": sender.get("first_name") or (parts[0] if parts else ""),
        "last_name": sender.get("last_name") or (" ".join(parts[1:]) if len(parts) > 1 else company or name),
        "email": (sender.get("email") or "").strip(),
        "phone": (sender.get("phone") or "").strip(),
        "company": company,
        "website": website,
        "designation": (sender.get("designation") or "").strip() or FORM_FILL_JOB_TITLE,
        "subject": subject or "Business enquiry",
        "message": message or "",
        "city": city,
        "state": state,
        "country": country,
        "address": ", ".join(x for x in (city, state, country) if x),
        "service": FORM_FILL_SERVICE_TEXT,
        "source": FORM_FILL_SOURCE,
    }


def _classify_text(bits, typ, tag):
    if typ == "email" or re.search(r"e-?mail", bits): return "email"
    if typ == "tel" or re.search(r"phone|mobile|whatsapp|telephone|contact (no|number)|\d+ digit", bits): return "phone"
    if typ == "url" or re.search(r"website|web site|\burl\b|domain", bits): return "website"
    if re.search(r"company|organi[sz]ation|business name|brand|\bfirm\b|agency name", bits): return "company"
    if re.search(r"\bcountry\b", bits): return "country"
    if re.search(r"\bstate\b|province", bits): return "state"
    if re.search(r"\bcity\b|\btown\b|location", bits): return "city"
    if re.search(r"address", bits): return "address"
    if re.search(r"\bzip\b|pin ?code|postal|post code", bits): return "zip"
    if tag == "textarea": return "message"
    if re.search(r"hear about|find us|know about us|how did you|\bsource\b|referr|\bhear\b|heard", bits): return "source"
    if re.search(r"designation|job[\s_-]?title|\brole\b|position|\btitle\b", bits) and not re.search(r"page title|title tag", bits):
        return "designation"
    if re.search(r"service|looking for|\blooking\b|interested in|requirement|what are you looking", bits): return "service"
    if re.search(r"subject|topic|reason|purpose", bits): return "subject"
    if re.search(r"budget", bits): return "budget"
    if re.search(r"message|comment|enquiry|inquiry|project|description|details", bits): return "message"
    if re.search(r"first[\s_-]?name|fname|given[\s_-]?name", bits): return "first_name"
    if re.search(r"last[\s_-]?name|lname|surname|family[\s_-]?name", bits): return "last_name"
    if re.search(r"\bname\b|your[\s_-]?name|full[\s_-]?name", bits): return "name"
    return ""


def _classify_field(meta):
    # Visible label first, then the field's own attributes, then surrounding text.
    label = (meta.get("label") or "").lower()
    return ((_classify_text(label, meta["type"], meta["tag"]) if label else "")
            or _classify_text(meta["own"], meta["type"], meta["tag"])
            or _classify_text(meta["text"], meta["type"], meta["tag"]))


def _fit_value(kind, value, meta):
    maxlength = meta.get("maxlength") or 0
    if kind == "phone":
        digits = re.sub(r"\D", "", value)
        # Local number without the country code, for digit-only / length-limited inputs.
        local = digits[-10:] if len(digits) > 10 else digits
        wants_ten = re.search(r"10 ?digit", meta["own"] + " " + meta["text"]) or "{10}" in (meta.get("pattern") or "")
        if wants_ten or meta["type"] == "number":
            return local
        if 0 < maxlength < len(value):
            return local[-maxlength:]
        return value
    if 0 < maxlength < len(value):
        return value[:maxlength]
    return value


def _field_wants_number(meta, kind=""):
    """True when the input looks numeric (budget, amount, qty, type=number, etc.)."""
    typ = (meta.get("type") or "").lower()
    if typ in ("number", "range", "tel"):
        return True
    if kind in ("budget", "zip", "phone"):
        return True
    bits = " ".join([
        kind or "",
        meta.get("own") or "",
        meta.get("label") or "",
        meta.get("text") or "",
        meta.get("pattern") or "",
    ]).lower()
    return bool(re.search(
        r"budget|amount|price|cost|fee|salary|revenue|"
        r"\bqty\b|quantity|\bage\b|pin|zip|postal|digit|"
        r"number|employees|headcount|years?",
        bits,
    ))


def _dummy_value_for_field(meta, kind=""):
    """
    Fallback for unknown / empty fields:
    numeric-looking → 123, otherwise → xyz.
    """
    typ = (meta.get("type") or "").lower()
    if typ in ("password", "file", "hidden", "checkbox", "radio", "submit", "button", "reset", "image"):
        return ""
    maxlength = int(meta.get("maxlength") or 0)
    if _field_wants_number(meta, kind):
        if kind == "phone" or "phone" in (meta.get("own") or "") or "mobile" in (meta.get("own") or ""):
            value = "9876543210"
        else:
            value = "123"
        if 0 < maxlength < len(value):
            return value[:maxlength]
        return value
    value = "xyz"
    if 0 < maxlength < len(value):
        return value[:maxlength]
    return value


def _type_value(field, value):
    field.fill(value, timeout=8000)
    try:
        if field.input_value(timeout=2000).strip() != value.strip():
            # Masked / React-controlled inputs sometimes ignore fill(); type instead.
            field.fill("")
            field.press_sequentially(value, delay=15)
    except Exception:
        pass


def _fill_form_fields(chosen, values, preferences):
    """Fill text inputs, native selects, radio groups and checkboxes in the chosen form.
    Returns (filled_labels, missing_descriptions)."""
    controls = chosen.locator('input:not([type="hidden"]), textarea, select')
    meta = controls.evaluate_all("""els => els.map((e, i) => {
      const s = getComputedStyle(e), r = e.getBoundingClientRect();
      const labels = Array.from(e.labels || []).map(x => x.innerText || '').join(' ');
      const group = e.closest('fieldset, [role="radiogroup"], [role="group"], [class*="group" i], [class*="field" i], [class*="checkbox" i]');
      let groupLabel = group ? ((group.querySelector('legend, label, [class*="label" i]') || {}).innerText || '') : '';
      // For checkbox lists, the question heading is often a sibling above the options.
      if ((e.type || '').toLowerCase() === 'checkbox') {
        const block = e.closest('[class*="form-field" i], [class*="wpforms" i], [class*="elementor" i], [class*="checkbox" i], fieldset, form') || e.parentElement?.parentElement;
        if (block) {
          let prev = block.previousElementSibling;
          for (let n = 0; n < 4 && prev; n++, prev = prev.previousElementSibling) {
            const t = (prev.innerText || '').trim();
            if (t && t.length < 160 && /service|interest|select|choose|option|hear about|looking for|agree|consent/i.test(t)) {
              groupLabel = t;
              break;
            }
          }
          if (!groupLabel) {
            const heading = block.querySelector('h1,h2,h3,h4,h5,legend,p,label,[class*="label" i]');
            const ht = heading ? (heading.innerText || '').trim() : '';
            if (ht && ht.length < 160 && /service|interest|select|choose|option|hear about|looking for|agree|consent/i.test(ht)) groupLabel = ht;
          }
        }
      }
      const choice = ['checkbox', 'radio'].includes((e.type || '').toLowerCase());
      const nearbyChoiceText = choice ? [
        e.nextElementSibling ? e.nextElementSibling.innerText : '',
        e.previousElementSibling ? e.previousElementSibling.innerText : '',
        e.parentElement ? e.parentElement.innerText : '',
      ].join(' ') : '';
      let nearbyPrompt = '';
      let prev = e.previousElementSibling;
      for (let n = 0; n < 3 && prev; n++, prev = prev.previousElementSibling) {
        if (['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(prev.tagName)) continue;
        const t = (prev.innerText || '').trim();
        if (t && t.length < 140) { nearbyPrompt = t; break; }
      }
      const ownLabel = labels || e.closest('label')?.innerText || e.getAttribute('aria-label') ||
        (choice ? nearbyChoiceText : (e.getAttribute('placeholder') || nearbyPrompt)) || '';
      const ancestorVisible = (() => {
        let node = e;
        for (let n = 0; n < 5 && node; n++, node = node.parentElement) {
          const rs = getComputedStyle(node), rr = node.getBoundingClientRect();
          if (rs.display !== 'none' && rs.visibility !== 'hidden' && rr.width > 0 && rr.height > 0) return true;
        }
        return false;
      })();
      return {
        i, tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(),
        visible: (s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0) ||
                 // Styled checkboxes/radios are often visually hidden behind a custom label.
                 (choice && (ancestorVisible || !!e.closest('label, [class*="check" i], [class*="radio" i], [class*="consent" i], [class*="agree" i]'))),
        name: e.name || '', id: e.id || '',
        required: !!e.required || e.getAttribute('aria-required') === 'true' ||
                  /\\*\\s*$/.test((labels || e.getAttribute('placeholder') || '').trim()),
        disabled: !!e.disabled || !!e.readOnly,
        value: (e.value || '').trim(), checked: !!e.checked,
        maxlength: e.maxLength > 0 ? e.maxLength : 0, pattern: e.getAttribute('pattern') || '',
        label: (ownLabel || '').trim().slice(0, 120),
        group: (groupLabel || '').trim().slice(0, 160),
        own: [e.name, e.id, e.getAttribute('placeholder'), e.getAttribute('aria-label'),
              e.getAttribute('autocomplete'), labels].join(' ').toLowerCase(),
        text: [e.closest('label')?.innerText, groupLabel, nearbyPrompt, e.parentElement?.innerText?.slice(0, 180)].join(' ').toLowerCase(),
      };
    }).filter(m => m.visible)""")

    filled, missing = [], []
    radio_groups, checkbox_groups = {}, {}

    for m in meta:
        if m["disabled"] or m["type"] in ("submit", "button", "reset", "file", "image"):
            continue
        if m["type"] == "radio":
            radio_groups.setdefault(m["name"] or m["id"], []).append(m)
            continue
        if m["type"] == "checkbox":
            checkbox_groups.setdefault(m["name"] or m["id"], []).append(m)
            continue

        field = controls.nth(m["i"])
        label = (m["label"] or m["name"] or m["id"] or "field").strip()[:40]
        kind = _classify_field(m)

        if m["tag"] == "select":
            topic = kind if kind and kind in preferences else _dropdown_kind(m["own"] + " " + m["text"])
            rows = field.locator("option").evaluate_all(
                "els => els.filter(o => !o.disabled).map(o => ({value: o.value, text: (o.textContent || '').trim(), selected: o.selected}))"
            )
            option_hint = " ".join(r["text"] for r in rows[:4])
            if not kind:
                kind = _classify_text(option_hint.lower(), m["type"], m["tag"])
            if not topic:
                topic = kind if kind and kind in preferences else _dropdown_kind(
                    m["own"] + " " + m["text"] + " " + option_hint
                )
            current = next((r for r in rows if r["selected"]), None)
            current_text = (current or {}).get("text") or ""
            prefs_for_topic = preferences.get(topic, []) if topic else []
            has_choice = bool(current and current.get("value") and not _is_placeholder_choice(current_text, label))
            if has_choice and (not topic or _option_matches_prefs(current_text, prefs_for_topic)):
                continue
            usable = [r for r in rows if r["value"] and not _is_placeholder_choice(r["text"] or "", label)]
            if not usable:
                if m["required"]:
                    missing.append(f"{label} (no selectable option)")
                continue
            # Prefer known topics; unknown dropdowns still get the first real option.
            prefs = preferences.get(topic, []) if topic else []
            pick = _pick_option_index([r["text"] for r in usable], prefs)
            if pick is None:
                pick = 0
            field.select_option(usable[pick]["value"])
            filled.append(f"{label}={usable[pick]['text'][:30]}")
            continue

        if m["value"]:
            continue  # already pre-filled by the website
        if m["type"] == "password":
            continue
        value = values.get(kind, "") if kind else ""
        # Unknown / empty fields (budget, service text, random inputs) get dummy data.
        if not value:
            value = _dummy_value_for_field(m, kind)
        if not value:
            if m["required"]:
                missing.append(f"{label} (no value for '{kind or 'unknown'}' field)")
            continue
        if kind == "message" and values.get("fit_message") and values.get("message"):
            value = values["fit_message"](m.get("maxlength") or 0)
        value = _fit_value(kind or "unknown", value, m)
        try:
            _type_value(field, value)
            filled.append(label if kind == "message" else f"{label}={value[:30]}")
        except Exception as exc:
            missing.append(f"{label} could not be filled ({type(exc).__name__})")

    for name, group in radio_groups.items():
        if any(r["checked"] for r in group):
            continue
        context = " ".join([group[0]["group"], name, group[0]["text"]])
        topic = _dropdown_kind(context)
        required = any(r["required"] for r in group)
        if not required and not topic:
            continue
        pick = _pick_option_index([r["label"] for r in group], preferences.get(topic, []))
        if pick is None:
            pick = 0
        try:
            controls.nth(group[pick]["i"]).check(force=True, timeout=5000)
            filled.append(f"{name}={group[pick]['label'][:30]}")
        except Exception:
            if required:
                missing.append(f"{name} (radio option)")

    for name, group in _regroup_checkbox_groups(checkbox_groups):
        if len(group) > 1:
            # Multi-choice group, e.g. "Which Services Are You Interested In?"
            if any(c["checked"] for c in group):
                continue
            context = " ".join([group[0].get("group", ""), name, group[0].get("text", ""), group[0].get("label", "")])
            topic = _dropdown_kind(context)
            required = any(c["required"] for c in group)
            looks_like_services = topic == "service" or bool(
                re.search(r"service|interested|offering|marketing|seo|ppc", context, re.I)
            )
            # Always try service-style groups; for other multi groups still pick at least one option.
            prefs = preferences.get(topic or ("service" if looks_like_services else ""), []) or preferences.get("service", [])
            labels = [c.get("label") or "" for c in group]
            picks = _pick_matching_checkbox_indexes(labels, prefs)
            if not picks:
                picks = [0]
            for pick in picks:
                try:
                    controls.nth(group[pick]["i"]).check(force=True, timeout=5000)
                    filled.append(f"{name}={labels[pick][:40] or 'option'}")
                except Exception:
                    if required:
                        missing.append(f"{name} (checkbox option)")
            continue
        c = group[0]
        if c["checked"]:
            continue
        label_text = " ".join([
            c.get("label") or "", c.get("own") or "", c.get("text") or "", c.get("group") or "",
        ])
        consent = bool(CONSENT_RE.search(label_text))
        opt_in = bool(MARKETING_OPT_IN_RE.search(label_text))
        # Lone service-like checkboxes (e.g. "SEO") can still be selected when they match prefs.
        topic = _dropdown_kind(label_text)
        prefs = preferences.get("service", [])
        service_match = topic == "service" or _checkbox_matches_prefs(c.get("label", ""), prefs)
        if c["required"] or (consent and not opt_in) or service_match:
            try:
                if not _tick_checkbox(controls.nth(c["i"])):
                    raise RuntimeError("checkbox stayed unchecked")
                filled.append(f"checkbox: {(c['label'] or label_text)[:40] or name}")
            except Exception:
                if c["required"] or consent:
                    missing.append(f"{(c['label'] or name)[:40]} (checkbox)")

    return filled, missing


def _tick_checkbox(locator):
    """Check a native or custom checkbox, including styled boxes that ignore .check()."""
    try:
        kind = locator.evaluate("e => (e.getAttribute('role') || e.type || '').toLowerCase()")
    except Exception:
        return False
    try:
        if kind == "checkbox" and locator.evaluate("e => e.tagName === 'INPUT'"):
            locator.check(force=True, timeout=4000)
        else:
            locator.click(force=True, timeout=4000)
    except Exception:
        try:
            locator.click(force=True, timeout=4000)
        except Exception:
            pass
    if _checkbox_is_on(locator):
        return True
    try:
        locator.evaluate("""e => {
          const label = e.closest('label') || (e.id ? document.querySelector('label[for="' + e.id + '"]') : null);
          const visibleBox = e.parentElement && e.parentElement.querySelector('[class*="check" i], [class*="box" i], span, i');
          (label || visibleBox || e.parentElement || e).click();
        }""")
    except Exception:
        pass
    return _checkbox_is_on(locator)


def _checkbox_is_on(locator):
    try:
        return bool(locator.evaluate("""e => {
          if ((e.getAttribute('role') || '') === 'checkbox') {
            return e.getAttribute('aria-checked') === 'true' || e.classList.contains('checked');
          }
          return !!e.checked;
        }"""))
    except Exception:
        return False


def _check_consent_boxes(frame, chosen):
    """Tick consent boxes in the form and in the area just below it."""
    filled, missing = [], []
    roots = [chosen]
    try:
        parent = chosen.locator("xpath=..")
        if parent.count():
            roots.append(parent)
        roots.append(frame.locator("body"))
    except Exception:
        pass

    seen = set()
    for root in roots:
        boxes = root.locator('input[type="checkbox"], [role="checkbox"]')
        try:
            count = boxes.count()
        except Exception:
            continue
        for i in range(count):
            box = boxes.nth(i)
            try:
                info = box.evaluate("""e => {
                  const labels = Array.from(e.labels || []).map(x => x.innerText || '').join(' ');
                  const text = [
                    labels,
                    e.closest('label') ? e.closest('label').innerText : '',
                    e.getAttribute('aria-label') || '',
                    e.nextElementSibling ? e.nextElementSibling.innerText : '',
                    e.parentElement ? e.parentElement.innerText : '',
                    e.parentElement && e.parentElement.parentElement ? e.parentElement.parentElement.innerText : '',
                  ].join(' ').replace(/\\s+/g, ' ').trim();
                  const key = [e.tagName, e.id, e.name, e.getAttribute('role') || '', text.slice(0, 80)].join('|');
                  const checked = (e.getAttribute('role') || '') === 'checkbox'
                    ? e.getAttribute('aria-checked') === 'true'
                    : !!e.checked;
                  return { text, key, checked, disabled: !!e.disabled };
                }""")
            except Exception:
                continue
            if info["key"] in seen or info["disabled"]:
                continue
            seen.add(info["key"])
            text = info["text"] or ""
            if not CONSENT_RE.search(text) or MARKETING_OPT_IN_RE.search(text):
                continue
            if info["checked"]:
                filled.append(f"checkbox: {text[:40]}")
                continue
            if _tick_checkbox(box):
                filled.append(f"checkbox: {text[:40]}")
            else:
                missing.append(f"{text[:40] or 'consent'} (checkbox)")
    return filled, missing


def _regroup_checkbox_groups(checkbox_groups):
    """
    Merge checkboxes that share the same visible group/heading label even when
    each option has a different input name (common in WordPress/Elementor forms).
    """
    multi = []
    by_heading = {}
    leftovers = []
    for name, group in checkbox_groups.items():
        if len(group) > 1:
            multi.append((name, group))
            continue
        heading = (group[0].get("group") or "").strip().lower()
        if len(heading) > 3:
            by_heading.setdefault(heading, []).extend(group)
        else:
            leftovers.append((name, group))
    for heading, group in by_heading.items():
        if len(group) > 1:
            multi.append((heading[:60], group))
        else:
            leftovers.append((heading[:40] or group[0].get("name") or "checkbox", group))
    return multi + leftovers


def _checkbox_matches_prefs(label, preferences=()):
    text = (label or "").strip().lower()
    if not text:
        return False
    for pref in preferences or ():
        pref = (pref or "").strip().lower()
        if not pref:
            continue
        if pref in text or text in pref:
            return True
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(pref)}(?![a-z0-9])")
        if pattern.search(text):
            return True
    return False


def _pick_matching_checkbox_indexes(labels, preferences=()):
    """Return indexes of all checkbox labels that match preferences (e.g. SEO + PPC)."""
    picks = []
    for i, label in enumerate(labels):
        if _checkbox_matches_prefs(label, preferences):
            picks.append(i)
    return picks


def _invalid_fields(chosen):
    """Fields the browser itself still considers invalid (HTML5 constraint validation)."""
    try:
        return chosen.evaluate("""root => Array.from(root.querySelectorAll('input, textarea, select'))
          .filter(e => {
            const s = getComputedStyle(e), r = e.getBoundingClientRect();
            const shown = s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            const choice = ['checkbox', 'radio'].includes(e.type);
            const nearby = e.closest('label, [class*="check" i], [class*="consent" i], [class*="agree" i]');
            return (shown || (choice && !!nearby)) && !e.disabled && e.willValidate && !e.checkValidity();
          })
          .map(e => {
            const label = (Array.from(e.labels || []).map(x => x.innerText).join(' ') ||
                           e.getAttribute('aria-label') || e.placeholder || e.name || e.id || e.type || 'field').trim();
            return label.slice(0, 40) + ': ' + (e.validationMessage || 'invalid');
          })""")
    except Exception:
        return []


def _visible_errors(chosen):
    """Validation messages the website rendered after a submit attempt."""
    try:
        return chosen.evaluate("""root => {
          const shown = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
            return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
          const nodes = Array.from(root.querySelectorAll(
            '[aria-invalid="true"], [role="alert"], [class*="error" i], [class*="invalid" i], [class*="not-valid" i]'
          )).filter(shown);
          const texts = nodes.map(e => (e.innerText || e.getAttribute('aria-label') || e.name || '').trim())
            .filter(t => t && t.length < 160);
          return Array.from(new Set(texts)).slice(0, 5);
        }""")
    except Exception:
        return []


def _form_result(status, message, filled=None, missing=None, page_message=""):
    return {
        "form_submit_status": status,
        "form_submit_message": message,
        "submit_page_message": (page_message or message or "")[:1500],
        "form_fields_filled": list(filled or []),
        "form_fields_missing": list(missing or []),
    }


def _extract_submit_feedback(before_text, after_text, errors=None, patterns=()):
    """Exact website success/error text observed after clicking Submit."""
    if errors:
        return " | ".join(str(e) for e in errors if e)[:1500]
    before = (before_text or "").lower()
    after = after_text or ""
    after_lower = after.lower()
    for pattern in patterns:
        match = re.search(pattern, after_lower)
        if match and not re.search(pattern, before):
            start = max(0, match.start() - 40)
            end = min(len(after), match.end() + 160)
            snippet = re.sub(r"\s+", " ", after[start:end]).strip()
            if snippet:
                return snippet[:1500]
    # Fallback: short new content that appeared after submit.
    if after_lower and after_lower != before:
        # Prefer shorter alert-like lines from the end of the page text.
        lines = [ln.strip() for ln in after.splitlines() if ln.strip()]
        new_lines = [ln for ln in lines if ln.lower() not in before and 8 <= len(ln) <= 240]
        if new_lines:
            return " | ".join(new_lines[-3:])[:1500]
    return ""


def submit_contact_form(url, sender, message, subject="Business enquiry", qualification=None,
                        dry_run=False, city="", state="", country="", fit_message=None):
    """
    Fill the best qualified visible form-like area. CAPTCHA is never bypassed.
    Explicit confirmation is required for a 'confirmed' result. dry_run fills
    the form but never clicks submit. Location preferences use the campaign
    country/state/city, with FORM_FILL_* as fallbacks.
    """
    if not url:
        return _form_result("no_form", "No contact form URL was found.")

    filled, missing = [], []
    try:
        _prepare_playwright_loop()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.set_default_timeout(15000)
            post_responses = []
            page.on("response", lambda response: post_responses.append({
                "status": response.status, "method": response.request.method,
            }) if response.request.method in ("POST", "PUT") else None)
            try:
                try:
                    frame, candidates, form_url, _ = _locate_form(page, url)
                except SiteUnreachable as exc:
                    return _form_result("failed", f"Website could not be reached: {exc}")
                if not candidates:
                    return _form_result(
                        "no_form",
                        "No visible contact form with an email/phone field and send/submit control was found.",
                    )

                if _captcha_present(page, frame) or candidates[0]["captcha"]:
                    return _form_result(
                        "skipped",
                        "CAPTCHA/anti-bot challenge detected. Human verification is required; no bypass was attempted.",
                    )

                # Marker "0" is the highest-ranked candidate from the shared detector.
                chosen = frame.locator('[data-leadpilot-qualified="0"]').first
                if not chosen.count():
                    return _form_result(
                        "needs_review",
                        "The qualified form could not be selected again after page rendering.",
                    )

                values = _sender_values(sender, subject, message, city, state, country)
                if fit_message:
                    values["fit_message"] = fit_message
                preferences = _fill_preferences(subject, city, state, country)
                filled, missing = _fill_form_fields(chosen, values, preferences)
                dd_filled, dd_missing = _fill_custom_dropdowns(page, frame, chosen, preferred=preferences)
                filled += dd_filled
                missing += dd_missing
                consent_filled, consent_missing = _check_consent_boxes(frame, chosen)
                filled += [x for x in consent_filled if x not in filled]
                missing += [x for x in consent_missing if x not in missing]

                # Let the browser's own validation point out anything still wrong.
                invalid = _invalid_fields(chosen)
                if invalid:
                    missing += [x for x in invalid if x not in missing]
                if missing:
                    return _form_result(
                        "needs_review",
                        "Filled " + (", ".join(filled) or "no fields")
                        + ". Could not complete: " + "; ".join(missing),
                        filled,
                        missing,
                    )

                if _captcha_present(page, frame):
                    return _form_result(
                        "skipped",
                        "CAPTCHA/anti-bot challenge appeared during filling. Human verification is required.",
                        filled,
                        missing,
                    )

                submit = _find_submit_control(chosen)
                if submit is None:
                    return _form_result(
                        "needs_review",
                        "Could not identify a visible submit control in the qualified form.",
                        filled,
                        missing,
                    )

                if dry_run:
                    label = submit.last.evaluate("e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim()")
                    return _form_result(
                        "dry_run",
                        f"Form on {form_url} filled ({', '.join(filled)}); submit control '{label}' found but not clicked.",
                        filled,
                        missing,
                    )

                def visible_text():
                    texts = [page.locator("body").inner_text(timeout=5000)]
                    if frame != page.main_frame:
                        try:
                            texts.append(frame.locator("body").inner_text(timeout=5000))
                        except Exception:
                            pass
                    return " ".join(texts).lower()

                success_patterns = (
                    r"thank you", r"thanks for", r"thank-you", r"message sent", r"successfully sent",
                    r"successfully submitted", r"submission successful", r"we have received", r"we've received",
                    r"we'll be in touch", r"we will get back", r"we'll get back", r"we will be in touch",
                    r"we will contact you", r"your enquiry has been", r"your inquiry has been",
                    r"form submitted", r"request received", r"your message has been sent",
                    r"submitted successfully", r"message has been received", r"got your message",
                )
                before = visible_text()
                before_raw = ""
                try:
                    before_raw = page.locator("body").inner_text(timeout=5000)
                except Exception:
                    before_raw = before
                before_url = page.url
                post_responses.clear()
                submit.last.click(timeout=10000)

                # Poll for a confirmation instead of a single fixed wait (AJAX forms can be slow).
                confirmed_by = ""
                after_body = before
                after_raw = before_raw
                for _ in range(12):
                    page.wait_for_timeout(1000)
                    try:
                        after_body = visible_text()
                        after_raw = page.locator("body").inner_text(timeout=5000)
                    except Exception:
                        continue
                    if page.url != before_url and re.search(r"thank|success|submitted|confirm", page.url, re.I):
                        confirmed_by = f"redirected to {page.url}"
                        break
                    # Only count confirmation text that was not already on the page before submitting.
                    if any(re.search(p, after_body) and not re.search(p, before) for p in success_patterns):
                        confirmed_by = "displayed a success/thank-you message"
                        break
                page_message = _extract_submit_feedback(
                    before_raw, after_raw, patterns=success_patterns,
                )
                if confirmed_by:
                    if not page_message and page.url != before_url:
                        page_message = f"Redirected to {page.url}"
                    return _form_result(
                        "confirmed",
                        f"The website {confirmed_by} after submission.",
                        filled,
                        missing,
                        page_message=page_message or confirmed_by,
                    )
                if _captcha_present(page, frame):
                    return _form_result(
                        "skipped",
                        "A CAPTCHA challenge appeared after clicking submit. Human verification is required; no bypass was attempted.",
                        filled,
                        missing,
                        page_message=page_message or "CAPTCHA appeared after submit",
                    )
                errors = _visible_errors(chosen) if chosen.count() else []
                if errors and not any(x["status"] < 400 for x in post_responses):
                    err_text = " | ".join(errors)
                    return _form_result(
                        "needs_review",
                        "The website rejected the submission: " + err_text,
                        filled,
                        missing,
                        page_message=err_text,
                    )
                successful_posts = [x for x in post_responses if x["status"] < 400]
                failed_posts = [x for x in post_responses if x["status"] >= 400]
                if failed_posts and not successful_posts:
                    fail_msg = f"Form submission request returned HTTP {failed_posts[-1]['status']}."
                    return _form_result(
                        "failed",
                        fail_msg,
                        filled,
                        missing,
                        page_message=page_message or fail_msg,
                    )
                if successful_posts:
                    detail = (
                        f"Submit was clicked and the website returned HTTP {successful_posts[-1]['status']}; "
                        "verify receipt in the destination system."
                    )
                    return _form_result(
                        "attempted",
                        detail,
                        filled,
                        missing,
                        page_message=page_message or detail,
                    )
                detail = "Submit was clicked, but no explicit success confirmation was observed."
                return _form_result(
                    "attempted",
                    detail,
                    filled,
                    missing,
                    page_message=page_message or detail,
                )
            finally:
                context.close()
                browser.close()
    except Exception as exc:
        return _form_result(
            "failed",
            f"Playwright submission error ({type(exc).__name__}): {str(exc)[:240]}",
            filled,
            missing,
        )


def generate_personalized_message(
    website_url,
    business_name,
    city,
    sender,
    fallback_template="",
    subject="Business enquiry",
    ai_prompt="",
):
    """
    Use Gemini URL Context to inspect the supplied public website URL and
    draft a factual, concise outreach message. Uses the campaign AI prompt
    when provided; otherwise the default GoVISIBLE Agency Partner prompt.
    """
    from .default_ai_prompt import DEFAULT_AI_PROMPT

    fallback = (fallback_template or
                "Hello {{business_name}} team,\\n\\nI came across your website and would like to discuss a potential collaboration. Please let me know the appropriate person to contact.\\n\\nRegards")
    fallback = fallback.replace("{{business_name}}", business_name).replace("{{city}}", city)
    if not GEMINI_API_KEY:
        return fallback, "fallback_no_api_key", "GEMINI_API_KEY is not configured."

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=GEMINI_API_KEY)
        url_tool = types.Tool(url_context=types.UrlContext())
        sender_name = sender.get("name", "Sender")
        sender_company = sender.get("company", "")
        sender_website = sender.get("website", "")
        sender_email = sender.get("email", "")
        campaign_brief = (ai_prompt or DEFAULT_AI_PROMPT).strip()
        prompt = f"""
Website URL to review with URL context: {website_url}
Business name: {business_name}
City / location: {city}
Message subject (for context only, do not include in output): {subject}
Sender name: {sender_name}
Sender company: {sender_company}
Sender website: {sender_website}
Sender email: {sender_email}

Follow these campaign instructions exactly:
{campaign_brief}
"""
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[url_tool],
                temperature=0.35,
            ),
        )
        message = (response.text or "").strip()
        if not message:
            return fallback, "fallback_empty_response", "Gemini returned an empty message."
        return message[:3000], "generated", ""
    except Exception as exc:
        return fallback, "fallback_error", f"{type(exc).__name__}: {str(exc)[:220]}"


def process_campaign(
    campaign_id, query, city, provider, limit, campaigns, leads,
    auto_submit=False, sender=None, message_template="", subject="Business enquiry",
    submit_dispatcher=None, ai_prompt="",
):
    campaigns.update_one(
        {"_id": campaign_id},
        {"$set": {"status": "running", "started_at": datetime.now(timezone.utc), "error": ""}},
    )
    inserted = 0
    try:
        if provider != "apify":
            raise RuntimeError("Only the Apify provider is supported.")
        from .providers.apify import search_with_meta

        campaign = campaigns.find_one({"_id": campaign_id}, {"state": 1, "country": 1}) or {}
        # Extra places replace sites skipped as already submitted, excluded or duplicate.
        fetch_limit = limit + max(15, math.ceil(limit * max(0.0, APIFY_FETCH_BUFFER_RATIO)))
        try:
            run = search_with_meta(
                query, city, fetch_limit,
                state=campaign.get("state") or "", country=campaign.get("country") or "",
            )
        except Exception as exc:
            msg = str(exc)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                raise RuntimeError(
                    "Discovery timed out talking to Apify/MongoDB "
                    f"({type(exc).__name__}: {msg[:240]}). "
                    "Try a smaller lead limit (5–10), check internet/VPN, "
                    "and confirm Apify actor run in the Apify Console."
                ) from exc
            raise
        raw_items = run["items"]

        candidates, seen_keys = [], set()
        invalid_records = duplicate_records = 0
        for raw in raw_items:
            if not isinstance(raw, dict):
                invalid_records += 1
                continue
            business = normalize_business(raw)
            if not is_valid_business(business):
                invalid_records += 1
                continue
            keys = business_keys(business)
            if keys & seen_keys:
                duplicate_records += 1
                continue
            seen_keys.update(keys)
            candidates.append(business)

        logger.info(
            "Campaign %s: actor=%s run_id=%s status=%s total_records=%d valid=%d invalid=%d duplicates=%d limit=%d",
            campaign_id, APIFY_ACTOR_ID, run["run_id"], run["status"], len(raw_items),
            len(candidates), invalid_records, duplicate_records, limit,
        )
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "apify_actor_id": APIFY_ACTOR_ID,
            "apify_run_id": run["run_id"],
            "apify_run_status": run["status"],
            "apify_dataset_id": run["dataset_id"],
            "found": len(raw_items),
            "discovered": len(candidates),
            "invalid_records": invalid_records,
            "duplicate_records": duplicate_records,
        }})

        queued_submissions = 0
        skipped_already_submitted = 0
        skipped_excluded = 0
        index = 0
        with ThreadPoolExecutor(max_workers=DISCOVERY_CRAWL_CONCURRENCY) as pool:
            while index < len(candidates) and inserted < limit:
                batch = []
                while (index < len(candidates) and len(batch) < DISCOVERY_CRAWL_CONCURRENCY
                       and len(batch) < limit - inserted):
                    business = candidates[index]
                    index += 1
                    # Already filled earlier — do not add a lead; look for another site.
                    if business["website"] and find_previous_submission(leads, business["website"]):
                        skipped_already_submitted += 1
                        campaigns.update_one(
                            {"_id": campaign_id},
                            {"$inc": {"already_submitted": 1, "processed": 1}},
                        )
                        continue
                    # Previously found to have no contact form (or unreachable) — never search again.
                    if business["website"] and is_excluded_site(business["website"]):
                        skipped_excluded += 1
                        campaigns.update_one(
                            {"_id": campaign_id},
                            {"$inc": {"excluded_no_form": 1, "processed": 1}},
                        )
                        continue
                    batch.append(business)

                crawls = list(pool.map(_crawl_for_discovery, [b["website"] for b in batch]))
                for business, crawl in zip(batch, crawls):
                    emails = sorted(set(business["provider_emails"] + crawl["emails"]))
                    phones = sorted(set(([business["phone"]] if business["phone"] else []) + crawl["phones"]))
                    doc = {
                        "_id": str(uuid.uuid4()), "campaign_id": campaign_id, **business, **crawl,
                        "site_key": site_key(business["website"]),
                        "emails": emails, "phones": phones, "created_at": datetime.now(timezone.utc),
                        "submission_state": "queued" if auto_submit and business["website"] else "not_requested",
                    }
                    duplicate_filter = (
                        {"campaign_id": campaign_id, "site_key": site_key(business["website"])}
                        if site_key(business["website"]) else
                        {"campaign_id": campaign_id, "website": business["website"]}
                        if business["website"] else {"campaign_id": campaign_id, "name": business["name"]}
                    )
                    existing = leads.find_one(duplicate_filter)
                    if existing:
                        doc_id = existing["_id"]
                        # Do not submit the same lead twice within a campaign.
                        if existing.get("submission_state") in ("queued", "processing", "done"):
                            should_dispatch = False
                        else:
                            should_dispatch = auto_submit and bool(business["website"])
                            if should_dispatch:
                                leads.update_one({"_id": doc_id}, {"$set": {"submission_state": "queued"}})
                        saved_inc = 0
                    else:
                        leads.insert_one(doc)
                        doc_id = doc["_id"]
                        inserted += 1
                        saved_inc = 1
                        should_dispatch = auto_submit and bool(business["website"])

                    if should_dispatch and submit_dispatcher:
                        submit_dispatcher(
                            doc_id, campaign_id, sender or {}, message_template, subject, city,
                            crawl.get("form_detected_url") or crawl.get("contact_page") or business["website"],
                            ai_prompt,
                        )
                        queued_submissions += 1

                    campaigns.update_one({"_id": campaign_id}, {"$inc": {"processed": 1, "saved": saved_inc}})

        logger.info(
            "Campaign %s: leads_saved=%d submissions_queued=%d skipped_already_submitted=%d "
            "skipped_excluded=%d unused_candidates=%d",
            campaign_id, inserted, queued_submissions, skipped_already_submitted,
            skipped_excluded, len(candidates) - index,
        )
        if inserted < limit:
            logger.warning(
                "Campaign %s saved %d of %d requested leads; Apify returned %d records (%d valid, unique).",
                campaign_id, inserted, limit, len(raw_items), len(candidates),
            )

        total = campaigns.find_one({"_id": campaign_id}) or {}
        submission_total = int(total.get("submission_total", 0))
        final_status = "processing_submissions" if submission_total else "completed"
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": final_status,
            "discovery_complete": True,
            "completed_at": datetime.now(timezone.utc) if not submission_total else None,
            "found": len(raw_items),
            "saved": inserted,
            "already_submitted": skipped_already_submitted,
        }})
        if submission_total == 0:
            campaigns.update_one({"_id": campaign_id}, {"$set": {"status": "completed"}})
    except SoftTimeLimitExceeded:
        # Keep the leads already saved and let queued submissions finish.
        logger.warning("Campaign %s discovery hit the task time limit after saving %d leads.", campaign_id, inserted)
        total = campaigns.find_one({"_id": campaign_id}) or {}
        submission_total = int(total.get("submission_total", 0))
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "processing_submissions" if submission_total else "completed",
            "discovery_complete": True,
            "completed_at": None if submission_total else datetime.now(timezone.utc),
            "saved": inserted,
            "error": f"Discovery stopped at the time limit after saving {inserted} leads.",
        }})
    except Exception as exc:
        logger.exception("Campaign %s discovery failed", campaign_id)
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "failed", "error": str(exc)[:1000],
            "completed_at": datetime.now(timezone.utc), "discovery_complete": True,
        }})


def _crawl_for_discovery(website):
    if not website:
        return {
            "emails": [], "phones": [], "contact_page": "", "has_contact_form": False,
            "form_detected_url": "", "form_method": "", "form_submit_status": "no_website",
            "form_submit_message": "", "crawl_status": "no_website", "crawl_error": "",
            "website_title": "", "website_summary": "", "website_text": "",
        }
    try:
        return crawl_website(website)
    except Exception as exc:
        result = _crawl_for_discovery("")
        result.update({"form_submit_status": "not_requested", "crawl_status": "failed",
                       "crawl_error": f"{type(exc).__name__}: {str(exc)[:280]}"})
        return result


def process_direct_website(
    campaign_id, website_url, city, campaigns, leads, auto_submit,
    sender, message_template, subject, submit_dispatcher=None, ai_prompt="",
):
    campaigns.update_one({"_id": campaign_id}, {"$set": {
        "status": "running", "started_at": datetime.now(timezone.utc),
    }})
    try:
        host = urlparse(website_url).hostname or ""
        business_name = host.removeprefix("www.").split(".")[0].replace("-", " ").title()
        lead_id = str(uuid.uuid4())
        base = {
            "_id": lead_id, "campaign_id": campaign_id, "name": business_name,
            "website": website_url, "site_key": site_key(website_url),
            "phone": "", "email": "", "address": city,
            "category": "Direct website test", "source": "manual_url",
            "created_at": datetime.now(timezone.utc),
        }
        if is_excluded_site(website_url):
            campaigns.update_one({"_id": campaign_id}, {"$set": {
                "discovery_complete": True, "found": 1, "saved": 0,
                "status": "completed", "completed_at": datetime.now(timezone.utc),
                "error": "This website was checked earlier and has no usable contact form; it was not searched again.",
            }})
            return
        previous = find_previous_submission(leads, website_url)
        if previous:
            # Direct-URL campaigns have no replacement site; finish with no new lead.
            campaigns.update_one({"_id": campaign_id}, {"$set": {
                "discovery_complete": True, "found": 1, "saved": 0, "already_submitted": 1,
                "status": "completed", "completed_at": datetime.now(timezone.utc),
                "error": (
                    "This website's contact form was already filled earlier; "
                    "no new lead was created."
                ),
            }})
            return

        crawl = crawl_website(website_url)
        doc = {
            **base, **crawl,
            "submission_state": "queued" if auto_submit else "not_requested",
        }
        leads.insert_one(doc)
        submission_total = 0
        if auto_submit and submit_dispatcher:
            submit_dispatcher(
                lead_id, campaign_id, sender or {}, message_template, subject, city,
                crawl.get("form_detected_url") or crawl.get("contact_page") or website_url,
                ai_prompt,
            )
            submission_total = 1
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "discovery_complete": True,
            "found": 1,
            "saved": 1,
            "status": "processing_submissions" if submission_total else "completed",
            "completed_at": None if submission_total else datetime.now(timezone.utc),
        }})
    except Exception as exc:
        campaigns.update_one({"_id": campaign_id}, {"$set": {
            "status": "failed", "error": str(exc)[:1000],
            "completed_at": datetime.now(timezone.utc), "discovery_complete": True,
        }})
