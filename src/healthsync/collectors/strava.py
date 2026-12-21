"""Strava API v3 collector.

OAuth2 only. Strava access tokens last six hours and the refresh token can rotate, so the new
pair is saved before it is used. Only the fields in `KEPT_FIELDS` are stored, so routes, places,
gear and the athlete's profile never reach the database.
"""

import secrets
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, select

from healthsync.config import get_settings
from healthsync.store.tokens import TokenStore

AUTHORIZE_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
DEAUTHORIZE_URL = "https://www.strava.com/oauth/deauthorize"
ACTIVITIES_URL = "https://www.strava.com/api/v3/athlete/activities"
SCOPE = "read,activity:read_all"
USER_AGENT = "healthsync/0.1"
TOKEN_NAME = "strava"
PER_PAGE = 200
FIRST_SYNC_DAYS = 90
LATER_SYNC_DAYS = 14

KEPT_FIELDS = (
    "id", "name", "sport_type", "type", "start_date", "start_date_local", "elapsed_time", "moving_time",
    "distance", "total_elevation_gain", "average_heartrate", "max_heartrate", "kilojoules", "external_id", "manual", "private",
)

BUSY_MESSAGE = "Strava is busy, the next sync will continue."
REVOKED_MESSAGE = "Strava access was removed. Connect Strava again on the Connections page."

# Tests replace this with an httpx.MockTransport.
_TRANSPORT: httpx.BaseTransport | None = None


class StravaRevoked(RuntimeError):
    """Strava refused the refresh token: the person removed access, so we forget everything."""


class StravaBusy(RuntimeError):
    """Strava's rate limit answered 429. Rows already saved stay; the next sync continues."""


def _client() -> httpx.Client:
    return httpx.Client(transport=_TRANSPORT, headers={"User-Agent": USER_AGENT}, timeout=60)


def authorize_url(state: str | None = None) -> tuple[str, str]:
    settings = get_settings()
    state = state or secrets.token_urlsafe(16)
    query = urllib.parse.urlencode(
        {
            "client_id": settings.strava_client_id,
            "redirect_uri": settings.strava_redirect_uri or settings.public_url.rstrip("/") + "/oauth/strava/callback",
            "response_type": "code",
            "approval_prompt": "auto",
            "scope": SCOPE,
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}", state


def _token_request(data: dict) -> httpx.Response:
    settings = get_settings()
    data = {**data, "client_id": settings.strava_client_id, "client_secret": settings.strava_client_secret}
    with _client() as client:
        return client.post(TOKEN_URL, data=data)


def exchange_code(code: str, store: TokenStore) -> dict:
    resp = _token_request({"grant_type": "authorization_code", "code": code})
    resp.raise_for_status()
    tokens = _usable(resp.json())
    store.save(TOKEN_NAME, tokens)
    return tokens


def _usable(tokens: dict) -> dict:
    """Keep the tokens and when to refresh them: Strava gives expires_at, we leave 60 seconds' margin."""
    out = {k: tokens[k] for k in ("access_token", "refresh_token") if k in tokens}
    out["expires_at"] = float(tokens.get("expires_at") or time.time() + int(tokens.get("expires_in", 0))) - 60
    return out


def _refresh_token_refused(resp: httpx.Response) -> bool:
    """True only when Strava says the refresh token itself is bad (access removed). Wrong client
    credentials and the like are ordinary errors that must not delete anyone's data."""
    if resp.status_code != 400:
        return False
    try:
        errors = resp.json().get("errors") or []
    except (ValueError, AttributeError):
        return False
    return any(isinstance(e, dict) and (e.get("field") == "refresh_token" or e.get("resource") == "RefreshToken") for e in errors)


def access_token(store: TokenStore) -> str:
    tokens = store.load(TOKEN_NAME)
    if not tokens:
        raise RuntimeError("No Strava tokens stored. Connect Strava on the Connections page.")
    if time.time() < tokens.get("expires_at", 0):
        return tokens["access_token"]
    resp = _token_request({"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    if _refresh_token_refused(resp):
        raise StravaRevoked(REVOKED_MESSAGE)
    resp.raise_for_status()
    fresh = _usable(resp.json())
    store.save(TOKEN_NAME, fresh)  # save before use: the refresh token may have rotated
    return fresh["access_token"]


def deauthorize(store: TokenStore) -> None:
    """Tell Strava to drop this app's access. Best effort: the caller ignores any failure."""
    token = access_token(store)
    with _client() as client:
        client.post(DEAUTHORIZE_URL, data={"access_token": token})


def keep(activity: dict) -> dict:
    """The whitelist: only these fields, and only when Strava sent them."""
    return {k: activity[k] for k in KEPT_FIELDS if k in activity}


def _local_day(activity: dict) -> date | None:
    text = activity.get("start_date_local") or activity.get("start_date") or ""
    try:
        return date.fromisoformat(text[:10]) if text else None
    except ValueError:
        return None


def _mine():
    from healthsync.db.models import RawRecord
    from healthsync.tenancy import require_user_id

    return (RawRecord.user_id == require_user_id(), RawRecord.source == "strava", RawRecord.kind == "activity")


def delete_all(session) -> int:
    """Every Strava row of the current user, and nobody else's. Also forgets their sync state
    (the row goes, so no light or readout claims Strava never synced), so connecting again counts as a first sync (90 days)."""
    from healthsync.db.models import RawRecord, SyncState

    count = session.execute(delete(RawRecord).where(*_mine())).rowcount or 0
    session.execute(delete(SyncState).where(SyncState.source == "strava"))
    return count


def _is_first_sync(session) -> bool:
    from healthsync.db.models import RawRecord, SyncState

    has_rows = session.scalar(select(RawRecord.id).where(*_mine()).limit(1)) is not None
    synced = session.scalar(select(SyncState.id).where(SyncState.source == "strava", SyncState.last_success.is_not(None)))
    return not has_rows and synced is None


def _utc_start(text: str | None) -> int | None:
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()) if text else None
    except ValueError:
        return None


def sync(session, store: TokenStore, today: date | None = None) -> dict:
    """Pull activities (90 days the first time, then 14), drop rows Strava no longer returns in that window."""
    from healthsync.db.upsert import upsert_raw

    today = today or date.today()
    first_day = today - timedelta(days=FIRST_SYNC_DAYS if _is_first_sync(session) else LATER_SYNC_DAYS)
    after = int(datetime(first_day.year, first_day.month, first_day.day, tzinfo=timezone.utc).timestamp())
    try:
        token = access_token(store)
    except StravaRevoked:
        delete_all(session)
        session.commit()
        store.delete(TOKEN_NAME)
        raise
    seen: set[str] = set()
    page = 1
    with _client() as client:
        while True:
            resp = client.get(
                ACTIVITIES_URL,
                params={"after": after, "page": page, "per_page": PER_PAGE},
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 429:
                raise StravaBusy(BUSY_MESSAGE)
            resp.raise_for_status()
            batch = resp.json()
            rows = [
                {"source": "strava", "kind": "activity", "record_id": str(a["id"]), "day": _local_day(a), "payload": keep(a)}
                for a in batch
            ]
            upsert_raw(session, rows)
            session.commit()  # a later 429 must not take this page back
            seen.update(r["record_id"] for r in rows)
            if len(batch) < PER_PAGE:
                break
            page += 1
    from healthsync.db.models import RawRecord

    # `after` is midnight UTC but `day` is the local start date, so only rows whose UTC start is
    # certainly inside the fetched range may go (a row without a start must be a day past the edge).
    removed = 0
    candidates = session.scalars(
        select(RawRecord).where(*_mine(), RawRecord.day >= first_day - timedelta(days=1), RawRecord.record_id.not_in(seen))
    ).all()
    for row in candidates:
        started = _utc_start((row.payload or {}).get("start_date"))
        if started is not None:
            inside = started >= after
        else:
            inside = row.day is not None and row.day > first_day
        if inside:
            session.delete(row)
            removed += 1
    return {"activities": len(seen), "removed": removed}
