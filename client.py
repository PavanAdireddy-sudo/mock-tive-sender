import copy
import json
import math
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from jsonschema import Draft7Validator, FormatChecker

SAMPLES_PATH = Path(__file__).resolve().parent / "sample-tive-payloads.json"
TIVE_SCHEMA_PATH = Path(__file__).resolve().parent / "tive-incoming-schema.json"
TERMINAL_STATUSES = {"processed", "dead_letter"}
TIVE_VALIDATOR = Draft7Validator(
    json.loads(TIVE_SCHEMA_PATH.read_text()),
    format_checker=FormatChecker(),
)


class IntegrationApiError(RuntimeError):
    pass


def load_samples() -> list[dict[str, Any]]:
    document = json.loads(SAMPLES_PATH.read_text())
    return document["payloads"]


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def parse_payload(text: str) -> Any:
    return json.loads(
        text,
        parse_constant=_reject_nonstandard_constant,
        parse_float=_parse_finite_float,
        object_pairs_hook=_reject_duplicate_keys,
    )


def _parse_finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number is outside the supported finite range")
    return number


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key: {key}")
        result[key] = value
    return result


def generate_valid_reading() -> dict[str, Any]:
    payload = copy.deepcopy(load_samples()[0]["payload"])
    now = datetime.now(timezone.utc).replace(microsecond=0)
    payload["EntryTimeEpoch"] = int(now.timestamp() * 1000)
    payload["EntryTimeUtc"] = now.isoformat().replace("+00:00", "Z")

    temperature = round(random.SystemRandom().uniform(2.0, 8.0), 2)
    payload["Temperature"]["Celsius"] = temperature
    payload["Temperature"]["Fahrenheit"] = round(temperature * 9 / 5 + 32, 2)
    if payload.get("Humidity") is not None:
        payload["Humidity"]["Percentage"] = round(
            random.SystemRandom().uniform(35.0, 65.0),
            1,
        )
    TIVE_VALIDATOR.validate(payload)
    return payload


def validate_base_url(base_url: str) -> str:
    normalized = base_url.strip()
    parsed = urlsplit(normalized)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Integration API URL must be an HTTP(S) base URL without credentials")
    return normalized.rstrip("/")


def _decode_response(body: bytes) -> Any:
    text = body.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"message": text}


def send_payload(base_url: str, api_key: str, payload: Any) -> dict[str, Any]:
    if not api_key:
        raise ValueError("Enter the Integration API key before sending")
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
    request = Request(
        validate_base_url(base_url) + "/api/webhook/tive",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-API-Key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            return {
                "http_status": response.status,
                "body": _decode_response(response.read()),
            }
    except HTTPError as error:
        return {
            "http_status": error.code,
            "body": _decode_response(error.read()),
        }
    except URLError as error:
        raise IntegrationApiError(f"Could not reach the Integration API: {error.reason}") from error


def _list_recent_events(base_url: str, api_key: str) -> list[dict[str, Any]]:
    request = Request(
        validate_base_url(base_url) + "/api/events?source=tive&limit=500",
        headers={"X-API-Key": api_key},
    )
    try:
        with urlopen(request, timeout=20) as response:
            events = _decode_response(response.read())
    except HTTPError as error:
        detail = _decode_response(error.read())
        raise IntegrationApiError(
            f"Could not query event status (HTTP {error.code}): {detail}"
        ) from error
    except URLError as error:
        raise IntegrationApiError(f"Could not query event status: {error.reason}") from error
    if not isinstance(events, list):
        raise IntegrationApiError("The Integration API returned an unexpected events response")
    return events


def wait_for_events(
    base_url: str,
    api_key: str,
    event_ids: set[int],
    timeout_seconds: float = 20,
    poll_seconds: float = 0.5,
) -> dict[int, dict[str, Any]]:
    deadline = time.monotonic() + timeout_seconds
    latest: dict[int, dict[str, Any]] = {}
    while True:
        for event in _list_recent_events(base_url, api_key):
            if event["id"] in event_ids:
                latest[event["id"]] = event
        if event_ids.issubset(latest) and all(
            latest[event_id]["status"] in TERMINAL_STATUSES for event_id in event_ids
        ):
            return latest
        if time.monotonic() >= deadline:
            return latest
        time.sleep(poll_seconds)


def make_result_rows(
    submissions: list[dict[str, Any]],
    events: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for submission in submissions:
        acknowledgement = submission["acknowledgement"]
        event_id = acknowledgement.get("event_id")
        event = events.get(event_id) if isinstance(event_id, int) else None
        rows.append(
            {
                "sample": submission["name"],
                "http_status": submission["http_status"],
                "event_id": event_id,
                "intake": acknowledgement.get("status"),
                "processing": event.get("status", "not found") if event else "not found",
                "attempts": event.get("attempts") if event else None,
                "error": event.get("last_error") if event else None,
                "sensor_output": event.get("sensor_output") if event else None,
                "location_output": event.get("location_output") if event else None,
            }
        )
    return rows
