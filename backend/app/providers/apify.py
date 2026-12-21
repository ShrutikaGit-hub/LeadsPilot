import json
import logging
import math
import os
import re
import time
from urllib.parse import quote

import httpx

from ..config import (
    APIFY_API_TOKEN,
    APIFY_ACTOR_ID,
    APIFY_ACTOR_INPUT_JSON,
    APIFY_ACTOR_INPUT_FORMAT,
    APIFY_LANGUAGE,
    APIFY_COUNTRY_CODE,
    APIFY_INCLUDE_DETAILS,
    APIFY_SKIP_CLOSED,
    APIFY_WEBSITE_FILTER,
    APIFY_PHONE_FILTER,
    APIFY_DEEP_SCAN_THRESHOLD,
    APIFY_MAX_SEARCH_TERMS,
    APIFY_PER_SEARCH_OVERFETCH,
    APIFY_DATASET_PAGE_SIZE,
    APIFY_RUN_ATTEMPTS,
)

APIFY_API_BASE = "https://api.apify.com/v2"
TERMINAL_STATUSES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
PARTIAL_STATUSES = {"ABORTED", "TIMED-OUT"}

logger = logging.getLogger("leadpilot.apify")


def split_search_terms(query: str, city: str = "") -> list[str]:
    """
    "SEO agency Koramangala, SEO agency Whitefield in Bengaluru" ->
    ["SEO agency Koramangala", "SEO agency Whitefield"].
    The place is sent separately in `locations`, so a trailing "in <city>" is dropped.
    """
    terms, seen = [], set()
    for part in re.split(r"[,;\n|]+", query or ""):
        term = " ".join(part.split()).strip(" .-")
        if city:
            term = re.sub(rf"\s+in\s+{re.escape(city.strip())}$", "", term, flags=re.I).strip()
        if term and term.lower() not in seen:
            seen.add(term.lower())
            terms.append(term)
    return terms[:max(1, APIFY_MAX_SEARCH_TERMS)]


def _location_label(city: str, state: str = "", country: str = "") -> str:
    parts = []
    for value in (city, state, country):
        value = (value or "").strip()
        if value and value.lower() not in (p.lower() for p in parts):
            parts.append(value)
    return ", ".join(parts)


def _kdata_input(query: str, city: str, limit: int, state: str = "", country: str = "") -> dict:
    terms = split_search_terms(query, city) or [query.strip()]
    location = _location_label(city, state, country)
    # maxPlacesPerSearch applies to every term x location pair.
    if len(terms) == 1:
        per_search = limit
    else:
        per_search = math.ceil(limit / len(terms) * max(1.0, APIFY_PER_SEARCH_OVERFETCH))
    per_search = max(1, min(int(limit), per_search, 100000))

    actor_input = {
        "searchTerms": terms,
        "locations": [location] if location else [],
        "maxPlacesPerSearch": per_search,
        "includeContacts": True,
        "includeDetails": APIFY_INCLUDE_DETAILS,
        "deepScan": per_search > APIFY_DEEP_SCAN_THRESHOLD,
        "skipClosed": APIFY_SKIP_CLOSED,
        "website": APIFY_WEBSITE_FILTER,
        "phone": APIFY_PHONE_FILTER,
        "language": APIFY_LANGUAGE,
    }
    country_code = APIFY_COUNTRY_CODE or (country or "").strip()
    if country_code:
        # The actor also accepts country names ("India") and converts them to codes.
        actor_input["country"] = country_code.lower() if len(country_code) == 2 else country_code
    if isinstance(APIFY_ACTOR_INPUT_JSON, dict):
        actor_input.update(APIFY_ACTOR_INPUT_JSON)
    return actor_input


def _legacy_input(query: str, city: str, limit: int) -> dict:
    actor_input = {
        "searchStringsArray": [f"{query} in {city}"],
        "maxCrawledPlaces": limit,
        "city": city,
        "language": "en",
        "scrapeEmails": True,
        "skipWithoutEmail": False,
        "includeOpeningHours": False,
        "includeReviews": False,
    }
    overrides = APIFY_ACTOR_INPUT_JSON if isinstance(APIFY_ACTOR_INPUT_JSON, dict) else {}
    actor_input.update(overrides)
    if "maxCrawledPlaces" not in overrides:
        actor_input["maxCrawledPlaces"] = limit
    return actor_input


def build_actor_input(query: str, city: str, limit: int, state: str = "", country: str = "") -> dict:
    if APIFY_ACTOR_INPUT_FORMAT == "legacy":
        return _legacy_input(query, city, limit)
    return _kdata_input(query, city, limit, state, country)


def _auth_headers() -> dict:
    if not APIFY_API_TOKEN:
        raise RuntimeError("APIFY_API_TOKEN is missing from backend/.env")
    return {"Authorization": f"Bearer {APIFY_API_TOKEN}", "Accept": "application/json"}


def _http_client() -> httpx.Client:
    # Dataset downloads for email-extractor actors can exceed 60s on large runs.
    read_timeout = float(os.getenv("APIFY_HTTP_READ_TIMEOUT_SECONDS", "300"))
    connect_timeout = float(os.getenv("APIFY_HTTP_CONNECT_TIMEOUT_SECONDS", "30"))
    return httpx.Client(
        timeout=httpx.Timeout(read_timeout, connect=connect_timeout, write=60.0, pool=60.0),
    )


def _request_with_retries(client, method, url, *, headers=None, json=None, params=None, attempts=4):
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            response = client.request(method, url, headers=headers, json=json, params=params)
            response.raise_for_status()
            return response
        except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.NetworkError) as exc:
            last_exc = exc
            if attempt >= attempts:
                break
            time.sleep(min(20, 2 * attempt))
        except httpx.HTTPStatusError as exc:
            # Retry transient Apify/gateway errors.
            if exc.response is not None and exc.response.status_code in (408, 425, 429, 500, 502, 503, 504):
                last_exc = exc
                if attempt >= attempts:
                    break
                time.sleep(min(20, 2 * attempt))
                continue
            raise
    raise RuntimeError(
        f"Apify {method} {url} failed after {attempts} attempts "
        f"({type(last_exc).__name__}: {last_exc}). "
        "Often caused by a slow network or a large Apify dataset download."
    ) from last_exc


def _start_and_wait(client, headers, actor_id: str, actor_input: dict) -> dict:
    start_response = _request_with_retries(
        client, "POST", f"{APIFY_API_BASE}/acts/{actor_id}/runs",
        headers=headers, json=actor_input,
    )
    run_id = start_response.json().get("data", {}).get("id")
    if not run_id:
        raise RuntimeError(f"Apify did not return an Actor run ID: {start_response.text[:500]}")
    logger.info("Apify run started: actor=%s run_id=%s", APIFY_ACTOR_ID, run_id)

    poll_interval = max(3, int(os.getenv("APIFY_POLL_INTERVAL_SECONDS", "10")))
    max_wait = max(60, int(os.getenv("APIFY_MAX_WAIT_SECONDS", "1800")))
    deadline = time.monotonic() + max_wait
    last_status = ""
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"Apify Actor run {run_id} did not finish within {max_wait} "
                "seconds. Check the run in the Apify Console."
            )
        time.sleep(poll_interval)
        status_response = _request_with_retries(
            client, "GET", f"{APIFY_API_BASE}/actor-runs/{quote(run_id, safe='')}", headers=headers,
        )
        run_data = status_response.json().get("data", {})
        status = str(run_data.get("status", "")).upper()
        if status != last_status:
            logger.info("Apify run %s status=%s", run_id, status)
            last_status = status
        if status in TERMINAL_STATUSES:
            return run_data


def _fetch_dataset_items(client, headers, dataset_id: str) -> list[dict]:
    """Page through the whole dataset; a single request is not guaranteed to return everything."""
    page_size = max(100, APIFY_DATASET_PAGE_SIZE)
    url = f"{APIFY_API_BASE}/datasets/{quote(dataset_id, safe='')}/items"
    items, offset, total = [], 0, None
    while True:
        response = _request_with_retries(
            client, "GET", url, headers=headers,
            params={"format": "json", "clean": "true", "offset": offset, "limit": page_size},
        )
        batch = response.json()
        if not isinstance(batch, list):
            raise RuntimeError("Apify dataset response was not a JSON list.")
        items.extend(batch)
        header_total = response.headers.get("X-Apify-Pagination-Total")
        if header_total and header_total.isdigit():
            total = int(header_total)
        offset += page_size
        if not batch or (total is not None and offset >= total) or (total is None and len(batch) < page_size):
            break
    return items


def search_with_meta(query: str, city: str, limit: int, state: str = "", country: str = "") -> dict:
    """
    Start an asynchronous Apify Actor run, poll its status, then fetch every dataset record.
    Returns {"items", "run_id", "status", "dataset_id", "actor_input", "status_message"}.
    """
    if not APIFY_ACTOR_ID:
        raise RuntimeError("APIFY_ACTOR_ID is missing from backend/.env")

    actor_id = quote(APIFY_ACTOR_ID, safe="~")
    headers = _auth_headers()
    actor_input = build_actor_input(query, city, limit, state, country)
    logger.info("Apify actor=%s input_format=%s input=%s",
                APIFY_ACTOR_ID, APIFY_ACTOR_INPUT_FORMAT, json.dumps(actor_input, ensure_ascii=False))

    with _http_client() as client:
        last_error = ""
        for attempt in range(1, APIFY_RUN_ATTEMPTS + 1):
            run_data = _start_and_wait(client, headers, actor_id, actor_input)
            run_id = run_data.get("id", "")
            status = str(run_data.get("status", "")).upper()
            detail = run_data.get("statusMessage") or "No additional error details from Apify."
            dataset_id = run_data.get("defaultDatasetId")

            if status == "SUCCEEDED" or (status in PARTIAL_STATUSES and dataset_id):
                if not dataset_id:
                    raise RuntimeError(f"Apify run {run_id} succeeded but returned no dataset ID.")
                items = _fetch_dataset_items(client, headers, dataset_id)
                if status != "SUCCEEDED":
                    if not items:
                        raise RuntimeError(f"Apify run {run_id} finished with {status} and no results. {detail}")
                    logger.warning("Apify run %s finished with %s; using %d partial records.",
                                   run_id, status, len(items))
                logger.info("Apify run %s status=%s dataset=%s total_records=%d message=%s",
                            run_id, status, dataset_id, len(items), detail)
                return {
                    "items": items, "run_id": run_id, "status": status, "dataset_id": dataset_id,
                    "actor_input": actor_input, "status_message": detail,
                }

            last_error = f"Apify run {run_id} finished with {status}. {detail}"
            logger.warning("%s (attempt %d/%d)", last_error, attempt, APIFY_RUN_ATTEMPTS)
            if attempt < APIFY_RUN_ATTEMPTS:
                time.sleep(min(30, 10 * attempt))
        raise RuntimeError(last_error)


def search(query: str, city: str, limit: int, state: str = "", country: str = "") -> list[dict]:
    """Backward-compatible wrapper returning only the dataset records."""
    return search_with_meta(query, city, limit, state, country)["items"]
