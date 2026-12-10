import os
import time
from urllib.parse import quote

import httpx

from ..config import APIFY_API_TOKEN, APIFY_ACTOR_ID, APIFY_ACTOR_INPUT_JSON

APIFY_API_BASE = "https://api.apify.com/v2"


def _actor_input(query: str, city: str, limit: int) -> dict:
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
    if isinstance(APIFY_ACTOR_INPUT_JSON, dict):
        actor_input.update(APIFY_ACTOR_INPUT_JSON)
    if "maxCrawledPlaces" not in APIFY_ACTOR_INPUT_JSON:
        actor_input["maxCrawledPlaces"] = limit
    return actor_input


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


def search(query: str, city: str, limit: int) -> list[dict]:
    """
    Start an asynchronous Apify Actor run, poll its status, then fetch results.
    Called by LeadPilot's existing process_campaign() background task.
    """
    if not APIFY_ACTOR_ID:
        raise RuntimeError("APIFY_ACTOR_ID is missing from backend/.env")

    actor_id = quote(APIFY_ACTOR_ID, safe="~")
    headers = _auth_headers()
    actor_input = _actor_input(query, city, limit)

    with _http_client() as client:
        # Start the Actor without waiting for its dataset.
        start_response = _request_with_retries(
            client,
            "POST",
            f"{APIFY_API_BASE}/acts/{actor_id}/runs",
            headers=headers,
            json=actor_input,
        )
        start_data = start_response.json().get("data", {})
        run_id = start_data.get("id")
        if not run_id:
            raise RuntimeError(
                f"Apify did not return an Actor run ID: {start_response.text[:500]}"
            )

        poll_interval = max(3, int(os.getenv("APIFY_POLL_INTERVAL_SECONDS", "10")))
        max_wait = max(60, int(os.getenv("APIFY_MAX_WAIT_SECONDS", "1800")))
        deadline = time.monotonic() + max_wait
        terminal = {"SUCCEEDED", "FAILED", "ABORTED", "TIMING-OUT", "TIMED-OUT", "ABORTING"}
        status = ""
        run_data = {}

        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Apify Actor run {run_id} did not finish within {max_wait} "
                    "seconds. Check the run in the Apify Console."
                )

            time.sleep(poll_interval)
            status_response = _request_with_retries(
                client,
                "GET",
                f"{APIFY_API_BASE}/actor-runs/{quote(run_id, safe='')}",
                headers=headers,
            )
            run_data = status_response.json().get("data", {})
            status = str(run_data.get("status", "")).upper()
            if status in terminal:
                break

        if status != "SUCCEEDED":
            detail = run_data.get("statusMessage") or "No additional error details from Apify."
            raise RuntimeError(f"Apify run {run_id} finished with {status}. {detail}")

        dataset_id = run_data.get("defaultDatasetId")
        if not dataset_id:
            raise RuntimeError(f"Apify run {run_id} succeeded but returned no dataset ID.")

        dataset_response = _request_with_retries(
            client,
            "GET",
            f"{APIFY_API_BASE}/datasets/{quote(dataset_id, safe='')}/items",
            headers=headers,
            params={"format": "json", "clean": "true", "limit": max(1, int(limit))},
        )
        items = dataset_response.json()
        if not isinstance(items, list):
            raise RuntimeError("Apify dataset response was not a JSON list.")
        return items[:limit]
