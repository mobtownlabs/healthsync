"""Garmin Connect Personal API collector.

Auth: a personal API key (Garmin Connect web > Settings > Personal API Key) is exchanged
for a short-lived bearer token. The token response is JWT text, valid for up to 24 hours,
and there is no refresh token, so a new one is requested with the key when it expires.

Endpoints come from the Personal API Swagger page
(developer.garmin.com/gc-developer-program/personal/swagger-docs/). Range endpoints take the
dates in the path and are pulled in windows of at most 28 days. Endpoints that take query
parameters are listed in QUERY_ENDPOINTS; their parameter names were not visible in the
docs, so the first live run logs any 4xx and the names can be fixed in one place.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterator

import httpx

from healthsync.store.tokens import TokenStore

log = logging.getLogger(__name__)

BASE = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
KEY_NAME = "garmin_api_key"
TOKEN_NAME = "garmin_token"
WINDOW_DAYS = 28
# Garmin answers bursts with 429. A short gap between calls and patient retries keep backfills going.
REQUEST_GAP_S = 1.0
RETRY_WAITS_S = (30, 60, 120, 240)
ACTIVITY_PAGE = 100


@dataclass(frozen=True)
class RangeEndpoint:
    kind: str
    path: str  # with {start} and {end} placeholders


@dataclass(frozen=True)
class QueryEndpoint:
    kind: str
    path: str
    start_param: str
    end_param: str


RANGE_ENDPOINTS = [
    RangeEndpoint("hrv_daily", "/hrv-service/hrv/daily/{start}/{end}"),
    RangeEndpoint("vo2max_daily", "/metrics-service/metrics/maxmet/daily/{start}/{end}"),
    RangeEndpoint("steps_daily", "/usersummary-service/stats/steps/daily/{start}/{end}"),
    RangeEndpoint("stress_daily", "/usersummary-service/stats/stress/daily/{start}/{end}"),
    RangeEndpoint("hydration_daily", "/usersummary-service/stats/hydration/daily/{start}/{end}"),
    # Every weigh-in with body composition (BMI, fat, water, bone, muscle). The range endpoint
    # returns one summary per day with those fields empty.
    RangeEndpoint("weight_range", "/weight-service/weight/all/{start}/{end}"),
]

# Workouts. The wellness activity summary endpoint returned nothing on a live account over two
# years, while this list returned the activities, so it replaces it. Paged with start and limit.
ACTIVITY_LIST = QueryEndpoint("activities", "/activitylist-service/activities/search/activities", "startDate", "endDate")

QUERY_ENDPOINTS = [
    QueryEndpoint("daily_summary", "/usersummary-service/v2/dailysummaries", "startDate", "endDate"),
    QueryEndpoint("sleep_daily", "/sleep-service/sleep/dailySleepSummariesByDate", "startDate", "endDate"),
    QueryEndpoint("body_battery", "/wellness-service/wellness/bodyBattery/reports/daily", "startDate", "endDate"),
]


def _jwtExpiry(token: str) -> float:
    """Read `exp` from a JWT without verifying it; fall back to 23 hours."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return float(json.loads(base64.urlsafe_b64decode(payload))["exp"]) - 300
    except Exception:
        return time.time() + 23 * 3600


def access_token(store: TokenStore, client: httpx.Client | None = None) -> str:
    cached = store.load(TOKEN_NAME)
    if cached and time.time() < cached.get("expires_at", 0):
        return cached["token"]
    key = (store.load(KEY_NAME) or {}).get("key")
    if not key:
        raise RuntimeError("No Garmin API key stored. Run `healthsync garmin-key` first.")
    http = client or httpx.Client(timeout=30)
    resp = http.post(BASE + TOKEN_PATH, headers={"Authorization": f"ApiKey {key}"})
    resp.raise_for_status()
    text = resp.text.strip().strip('"')
    if text.startswith("{"):
        body = resp.json()
        text = body.get("access_token") or body.get("token") or ""
    if not text:
        raise RuntimeError("Garmin token response was empty.")
    store.save(TOKEN_NAME, {"token": text, "expires_at": _jwtExpiry(text)})
    return text


def windows(start: date, end: date, size: int = WINDOW_DAYS) -> Iterator[tuple[date, date]]:
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=size - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


def _get(client: httpx.Client, path: str, params: dict | None = None) -> Any:
    for wait in (*RETRY_WAITS_S, None):
        time.sleep(REQUEST_GAP_S)
        resp = client.get(BASE + path, params=params)
        if resp.status_code == 429 and wait is not None:
            retry_after = resp.headers.get("Retry-After", "")
            time.sleep(max(wait, int(retry_after)) if retry_after.isdigit() else wait)
            continue
        if resp.status_code == 204:
            return []
        resp.raise_for_status()
        return resp.json() if resp.content else []
    resp.raise_for_status()
    return []


def _items(body: Any) -> list[dict]:
    if isinstance(body, list):
        return [b for b in body if isinstance(b, dict)]
    if isinstance(body, dict):
        for key in ("data", "items", "dailySummaries", "dailyWeightSummaries", "entries", "dateWeightList", "hrvSummaries"):
            if isinstance(body.get(key), list):
                return body[key]
        return [body]
    return []


# Dotted paths reach nested dates. Sleep entries carry a non-string top-level calendarDate and
# the real date (the morning of waking) under sleepNeed; weight summaries nest it under latestWeight.
DAY_KEYS = (
    "calendarDate",
    "date",
    "summaryDate",
    "startDate",
    "calendarDateString",
    "sleepNeed.calendarDate",
    "latestWeight.calendarDate",
    "generic.calendarDate",
    "cycling.calendarDate",
    "startTimeLocal",
)


def _lookup(doc: dict, path: str):
    value: Any = doc
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _day(doc: dict) -> date | None:
    for key in DAY_KEYS:
        value = _lookup(doc, key)
        if isinstance(value, str) and len(value) >= 10:
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                continue
    return None


def _record(kind: str, doc: dict, fallback_day: date) -> dict:
    day = _day(doc) or fallback_day
    ident = doc.get("activityId") or doc.get("samplePk") or doc.get("id") or day.isoformat()
    return {"source": "garmin", "kind": kind, "record_id": f"{kind}:{ident}", "day": day, "payload": doc}


def _weigh_in_records(docs: list[dict], fallback_day: date) -> list[dict]:
    """One raw record per weigh-in, keyed by samplePk or timestamp, so same-day weigh-ins are all
    kept. Accepts weigh-ins (weight/all) or daily summaries (weight/range)."""
    from healthsync.db.dedupe import split_weight_summary

    out = []
    for doc in docs:
        pairs = split_weight_summary(doc) if "summaryDate" in doc else split_weight_summary({"allWeightMetrics": [doc]})
        for record_id, day, payload in pairs:
            parsed = None
            if isinstance(day, str):
                try:
                    parsed = date.fromisoformat(day[:10])
                except ValueError:
                    parsed = None
            out.append(
                {"source": "garmin", "kind": "weight_range", "record_id": record_id, "day": parsed or fallback_day, "payload": payload}
            )
    return out


def _activity_pages(client: httpx.Client, start: date, end: date) -> Iterator[dict]:
    offset = 0
    while True:
        params = {"startDate": start.isoformat(), "endDate": end.isoformat(), "start": offset, "limit": ACTIVITY_PAGE}
        page = _items(_get(client, ACTIVITY_LIST.path, params))
        yield from page
        if len(page) < ACTIVITY_PAGE:
            return
        offset += ACTIVITY_PAGE


def sync(session, store: TokenStore, start: date, end: date, kinds: list[str] | None = None) -> dict:
    """Pull every endpoint for [start, end] and upsert raw documents. Returns counts or errors."""
    from healthsync.db.upsert import upsert_raw

    results: dict[str, int | str] = {}
    with httpx.Client(timeout=60) as client:
        client.headers["Authorization"] = f"Bearer {access_token(store, client)}"
        for ep in [*RANGE_ENDPOINTS, *QUERY_ENDPOINTS, ACTIVITY_LIST]:
            if kinds and ep.kind not in kinds:
                continue
            rows: list[dict] = []
            try:
                for w_start, w_end in windows(start, end):
                    if isinstance(ep, RangeEndpoint):
                        docs = _items(_get(client, ep.path.format(start=w_start, end=w_end)))
                    elif ep is ACTIVITY_LIST:
                        docs = list(_activity_pages(client, w_start, w_end))
                    else:
                        params = {ep.start_param: w_start.isoformat(), ep.end_param: w_end.isoformat()}
                        docs = _items(_get(client, ep.path, params))
                    if ep.kind == "weight_range":
                        rows.extend(_weigh_in_records(docs, w_start))
                    else:
                        rows.extend(_record(ep.kind, doc, w_start) for doc in docs)
                results[ep.kind] = upsert_raw(session, rows)
            except httpx.HTTPStatusError as exc:
                log.warning("garmin %s failed: %s", ep.kind, exc)
                results[ep.kind] = f"error {exc.response.status_code}"
    return results
