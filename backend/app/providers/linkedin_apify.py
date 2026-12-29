"""Async-run Apify client for LinkedIn actors.

Reuses the existing LeadPilot Apify HTTP helpers, token handling, retries,
dataset paging, and timeouts. Actor IDs and input payloads stay outside this
client so providers can be switched without changing campaign logic.
"""
import logging
import time
from typing import Callable, Optional
from urllib.parse import quote

from ..config import APIFY_API_TOKEN, APIFY_MAX_WAIT_SECONDS, APIFY_POLL_INTERVAL_SECONDS, APIFY_RUN_ATTEMPTS
from .apify import (
    APIFY_API_BASE,
    PARTIAL_STATUSES,
    TERMINAL_STATUSES,
    _auth_headers,
    _fetch_dataset_items,
    _http_client,
    _request_with_retries,
)

logger = logging.getLogger("leadpilot.linkedin.apify")

CancelCheck = Optional[Callable[[], bool]]


class ActorCancelled(RuntimeError):
    pass


def actor_configured(actor_id: str) -> bool:
    return bool(APIFY_API_TOKEN and (actor_id or "").strip())


def _quoted_actor(actor_id: str) -> str:
    value = (actor_id or "").strip()
    if not value:
        raise RuntimeError("LinkedIn Apify actor ID is missing. Set LINKEDIN_APIFY_ACTOR_ID in backend/.env.")
    return quote(value.replace("/", "~"), safe="~")


def start_actor_run(actor_id: str, actor_input: dict) -> dict:
    headers = _auth_headers()
    with _http_client() as client:
        response = _request_with_retries(
            client,
            "POST",
            f"{APIFY_API_BASE}/acts/{_quoted_actor(actor_id)}/runs",
            headers=headers,
            json=actor_input,
        )
    data = response.json().get("data") or {}
    run_id = data.get("id")
    if not run_id:
        raise RuntimeError(f"Apify did not return an Actor run ID: {response.text[:500]}")
    logger.info("LinkedIn Apify run started: actor=%s run_id=%s", actor_id, run_id)
    return data


def get_run(run_id: str) -> dict:
    headers = _auth_headers()
    with _http_client() as client:
        response = _request_with_retries(
            client,
            "GET",
            f"{APIFY_API_BASE}/actor-runs/{quote(run_id, safe='')}",
            headers=headers,
        )
    return response.json().get("data") or {}


def abort_run(run_id: str) -> dict:
    if not run_id:
        return {}
    headers = _auth_headers()
    try:
        with _http_client() as client:
            response = _request_with_retries(
                client,
                "POST",
                f"{APIFY_API_BASE}/actor-runs/{quote(run_id, safe='')}/abort",
                headers=headers,
            )
        logger.info("Requested abort for Apify run %s", run_id)
        return response.json().get("data") or {}
    except Exception as exc:
        logger.warning("Could not abort Apify run %s: %s", run_id, exc)
        return {}


def wait_for_run(run_id: str, should_cancel: CancelCheck = None) -> dict:
    poll_interval = max(3, APIFY_POLL_INTERVAL_SECONDS)
    max_wait = max(60, APIFY_MAX_WAIT_SECONDS)
    deadline = time.monotonic() + max_wait
    last_status = ""
    while True:
        if should_cancel and should_cancel():
            abort_run(run_id)
            raise ActorCancelled(f"LinkedIn campaign was cancelled while Apify run {run_id} was in progress.")
        if time.monotonic() >= deadline:
            abort_run(run_id)
            raise TimeoutError(
                f"Apify Actor run {run_id} did not finish within {max_wait} seconds. "
                "Check the run in the Apify Console."
            )
        run_data = get_run(run_id)
        status = str(run_data.get("status", "")).upper()
        if status != last_status:
            logger.info("LinkedIn Apify run %s status=%s", run_id, status)
            last_status = status
        if status in TERMINAL_STATUSES:
            return run_data
        time.sleep(poll_interval)


def fetch_dataset(dataset_id: str) -> list[dict]:
    headers = _auth_headers()
    with _http_client() as client:
        return _fetch_dataset_items(client, headers, dataset_id)


def fetch_run_output(run_data: dict) -> dict:
    """Return the actor's OUTPUT summary record, or {} when it has none."""
    store_id = run_data.get("defaultKeyValueStoreId")
    if not store_id:
        return {}
    try:
        with _http_client() as client:
            response = client.get(
                f"{APIFY_API_BASE}/key-value-stores/{quote(store_id, safe='')}/records/OUTPUT",
                headers=_auth_headers(),
            )
        output = response.json() if response.status_code == 200 else {}
    except Exception as exc:
        logger.warning("Could not read OUTPUT for Apify run %s: %s", run_data.get("id"), exc)
        return {}
    return output if isinstance(output, dict) else {}


def collect_run_items(run_data: dict) -> dict:
    run_id = run_data.get("id", "")
    status = str(run_data.get("status", "")).upper()
    detail = run_data.get("statusMessage") or "No additional error details from Apify."
    dataset_id = run_data.get("defaultDatasetId")
    if status == "SUCCEEDED" or (status in PARTIAL_STATUSES and dataset_id):
        if not dataset_id:
            raise RuntimeError(f"Apify run {run_id} succeeded but returned no dataset ID.")
        items = fetch_dataset(dataset_id)
        if status != "SUCCEEDED":
            if not items:
                raise RuntimeError(f"Apify run {run_id} finished with {status} and no results. {detail}")
            logger.warning("Apify run %s finished with %s; using %d partial records.", run_id, status, len(items))
        return {
            "items": items,
            "run_id": run_id,
            "status": status,
            "dataset_id": dataset_id,
            "status_message": detail,
        }
    raise RuntimeError(f"Apify run {run_id} finished with {status}. {detail}")


def run_actor(
    actor_id: str,
    actor_input: dict,
    should_cancel: CancelCheck = None,
    existing_run_id: str = "",
) -> dict:
    """Start (or resume) an actor run, wait, and return dataset items."""
    last_error = ""
    attempts = max(1, APIFY_RUN_ATTEMPTS)
    run_id = (existing_run_id or "").strip()
    for attempt in range(1, attempts + 1):
        if should_cancel and should_cancel():
            if run_id:
                abort_run(run_id)
            raise ActorCancelled("LinkedIn campaign was cancelled.")
        if run_id:
            current = get_run(run_id)
            status = str(current.get("status", "")).upper()
            if status in TERMINAL_STATUSES:
                run_data = current
            elif status:
                run_data = wait_for_run(run_id, should_cancel=should_cancel)
            else:
                started = start_actor_run(actor_id, actor_input)
                run_id = started.get("id", "")
                run_data = wait_for_run(run_id, should_cancel=should_cancel)
        else:
            started = start_actor_run(actor_id, actor_input)
            run_id = started.get("id", "")
            run_data = wait_for_run(run_id, should_cancel=should_cancel)
        try:
            result = collect_run_items(run_data)
            result["actor_input"] = actor_input
            return result
        except ActorCancelled:
            raise
        except Exception as exc:
            last_error = str(exc)
            logger.warning("%s (attempt %d/%d)", last_error, attempt, attempts)
            run_id = ""
            if attempt < attempts:
                time.sleep(min(30, 10 * attempt))
    raise RuntimeError(last_error or "LinkedIn Apify actor failed.")
