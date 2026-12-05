"""Oura API v2 collector.

Auth is OAuth2 only (personal access tokens were retired in December 2025). Run
`healthsync oura-auth` once on a laptop to log in; after that `healthsync oura-sync`
refreshes tokens itself. Oura has no endpoint for GLP-1 doses, meals or glucose.
"""

import secrets
import time
import urllib.parse
from datetime import date, timedelta
from typing import Iterator

import httpx

from healthsync.config import get_settings
from healthsync.store.tokens import TokenStore

AUTHORIZE_URL = "https://cloud.ouraring.com/oauth/authorize"
TOKEN_URL = "https://api.ouraring.com/oauth/token"
API = "https://api.ouraring.com/v2/usercollection"
# Scopes offered on Oura's developer portal (Dec 2026), less ring_configuration, which is unused.
# heart_health covers VO2 max and cardiovascular age; stress covers daily stress and resilience.
SCOPES = "email personal daily heartrate workout tag session spo2 heart_health stress"
# Oura rejects requests without a User-Agent (HTTP 403), so set one explicitly.
USER_AGENT = "healthsync/0.1"
TOKEN_NAME = "oura"

# Date-ranged document collections pulled on every sync.
DAILY_KINDS = [
    "daily_sleep",
    "daily_readiness",
    "daily_activity",
    "daily_stress",
    "daily_resilience",
    "daily_spo2",
    "daily_cardiovascular_age",
    "vO2_max",
    "sleep",
    "workout",
    "session",
    "enhanced_tag",
]


def authorize_url(state: str | None = None) -> tuple[str, str]:
    settings = get_settings()
    state = state or secrets.token_urlsafe(16)
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": settings.oura_client_id,
            "redirect_uri": settings.oura_redirect_uri,
            "scope": SCOPES,
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}", state


def _token_request(data: dict) -> dict:
    settings = get_settings()
    data = {**data, "client_id": settings.oura_client_id, "client_secret": settings.oura_client_secret}
    resp = httpx.post(TOKEN_URL, data=data, headers={"User-Agent": USER_AGENT}, timeout=30)
    resp.raise_for_status()
    tokens = resp.json()
    tokens["expires_at"] = time.time() + int(tokens.get("expires_in", 0)) - 60
    return tokens


def exchange_code(code: str, store: TokenStore) -> dict:
    settings = get_settings()
    tokens = _token_request(
        {"grant_type": "authorization_code", "code": code, "redirect_uri": settings.oura_redirect_uri}
    )
    store.save(TOKEN_NAME, tokens)
    return tokens


def access_token(store: TokenStore) -> str:
    tokens = store.load(TOKEN_NAME)
    if not tokens:
        raise RuntimeError("No Oura tokens stored. Run `healthsync oura-auth` first.")
    if time.time() < tokens.get("expires_at", 0):
        return tokens["access_token"]
    fresh = _token_request({"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    store.save(TOKEN_NAME, fresh)  # save before use: the old refresh token is now dead
    return fresh["access_token"]


def iter_documents(client: httpx.Client, kind: str, start: date, end: date) -> Iterator[dict]:
    params: dict = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    while True:
        resp = client.get(f"{API}/{kind}", params=params)
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", "30")))
            continue
        resp.raise_for_status()
        body = resp.json()
        yield from body.get("data", [])
        token = body.get("next_token")
        if not token:
            return
        params = {**params, "next_token": token}


def _record_day(doc: dict) -> date | None:
    text = doc.get("day") or doc.get("start_day") or (doc.get("timestamp") or "")[:10]
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def sync(session, store: TokenStore, start: date, end: date, kinds: list[str] | None = None) -> dict:
    """Pull every kind for [start, end] in 30-day windows and upsert the raw documents."""
    from healthsync.db.upsert import upsert_raw

    counts: dict[str, int] = {}
    headers = {"Authorization": f"Bearer {access_token(store)}", "User-Agent": USER_AGENT}
    with httpx.Client(headers=headers, timeout=60) as client:
        for kind in kinds or DAILY_KINDS:
            rows = []
            window_start = start
            while window_start <= end:
                window_end = min(window_start + timedelta(days=29), end)
                for doc in iter_documents(client, kind, window_start, window_end):
                    rows.append(
                        {
                            "source": "oura",
                            "kind": kind,
                            "record_id": str(doc.get("id") or f"{kind}:{doc.get('day')}"),
                            "day": _record_day(doc),
                            "payload": doc,
                        }
                    )
                window_start = window_end + timedelta(days=1)
            counts[kind] = upsert_raw(session, rows)
    return counts
