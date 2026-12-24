"""FreeStyle Libre glucose through LibreLinkUp, Abbott's app for caregivers.

Abbott's Libre app does not write glucose to Apple Health in the US, so healthsync reads it
from Abbott's cloud the way LibreLinkUp does. The person shares their readings with a
LibreLinkUp account (Connected Apps in the Libre app), accepts the invite, and signs in to
that account here once. The password goes to Abbott and is never stored; only the sign-in
ticket is kept, in the user's token store as "libre", and saved again when Abbott renews it.

LibreLinkUp keeps only the last 12 hours, so the 5-minute timer (healthsync sync-libre) must
keep running, and history from before the person connected is not available here.

Unofficial: Abbott has not published this API and has changed it before (in October 2025 it
began requiring the version and account-id headers). Community clients such as pylibrelinkup
track it. Failures show in sync_state, and nothing else depends on it.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

TOKEN_NAME = "libre"
SOURCE = "libre"
DEVICE = "FreeStyle Libre"
VERSION = "4.16.0"
GAP = timedelta(minutes=4)  # at most one reading per this gap, like Stelo's 5-minute series
BASE = "https://api.libreview.io"
HEADERS = {
    "product": "llu.ios",
    "version": VERSION,
    "accept": "application/json",
    "cache-control": "no-cache",
}
_REGION = re.compile(r"^[a-z0-9]{2,4}$")
_TS_FORMAT = "%m/%d/%Y %I:%M:%S %p"

WRONG_PASSWORD = "LibreLinkUp did not accept that email and password."
ACCEPT_TERMS = "Open the LibreLinkUp app and accept its latest terms, then try again."
FOLLOWS_NOBODY = ("This LibreLinkUp account does not follow anyone yet. Accept the invite in the LibreLinkUp app, "
                  "then try again.")
FOLLOWS_MANY = "This LibreLinkUp account follows more than one person. Use a LibreLinkUp account that follows only you."
LOGIN_BUSY = "LibreLinkUp is limiting sign-ins right now. Wait a few minutes and try again."
UNREACHABLE = "Could not reach LibreLinkUp. Try again in a few minutes."
UNEXPECTED = "LibreLinkUp sent an answer healthsync does not understand. Try again later."
SIGN_IN_AGAIN = "LibreLinkUp no longer accepts this sign-in. Sign in to LibreLinkUp again."
FOLLOWS_OTHER = "This LibreLinkUp account now follows someone else. Sign in to LibreLinkUp again."
BUSY = "LibreLinkUp is limiting requests. The next sync tries again."


class LoginError(Exception):
    """Sign-in failed. The message is safe to show the user and never contains the password."""


class LibreRefused(Exception):
    """The saved sign-in no longer works, or the account follows someone else. The person signs in again."""


class LibreBusy(Exception):
    """Abbott answered 429. The next run tries again."""


def _base(region: str | None) -> str:
    return f"https://api-{region}.libreview.io" if region else BASE


def _client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(transport=transport, timeout=30, headers=HEADERS)


def _auth(saved: dict) -> dict:
    return {"authorization": f"Bearer {saved['token']}", "account-id": saved["account_id"]}


def _get(client: httpx.Client, saved: dict, path: str) -> dict:
    try:
        r = client.get(_base(saved.get("region")) + path, headers=_auth(saved))
    except httpx.HTTPError:
        raise LibreBusy(UNREACHABLE) from None
    if r.status_code in (401, 403):
        raise LibreRefused(SIGN_IN_AGAIN)
    if r.status_code == 429:
        raise LibreBusy(BUSY)
    if r.status_code >= 400:  # an outage or a passing fault; the sign-in itself is fine
        raise LibreBusy(UNREACHABLE)
    try:
        body = r.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise LibreBusy(UNEXPECTED)
    if body.get("status") not in (0, None):
        raise LibreRefused(SIGN_IN_AGAIN)
    return body


def _login(client: httpx.Client, base: str, email: str, password: str) -> dict:
    try:
        r = client.post(base + "/llu/auth/login", json={"email": email, "password": password})
    except httpx.HTTPError:
        raise LoginError(UNREACHABLE) from None
    if r.status_code == 429:
        raise LoginError(LOGIN_BUSY)
    if r.status_code == 401:
        raise LoginError(WRONG_PASSWORD)
    if r.status_code >= 400:
        raise LoginError(UNREACHABLE)
    try:
        body = r.json()
    except ValueError:
        raise LoginError(UNEXPECTED) from None
    if not isinstance(body, dict):
        raise LoginError(UNEXPECTED)
    return body


def start_login(email: str, password: str, store, transport: httpx.BaseTransport | None = None) -> None:
    """Sign in to LibreLinkUp, check the account follows exactly one person, and save the ticket.
    The password is sent to Abbott and dropped. Raises LoginError."""
    email = email.strip()
    region = None
    with _client(transport) as client:
        try:
            body = _login(client, BASE, email, password)
            data = body.get("data") or {}
            if body.get("status") == 0 and data.get("redirect"):
                region = str(data.get("region") or "").lower()
                if not _REGION.match(region):
                    raise LoginError(UNEXPECTED)
                body = _login(client, _base(region), email, password)
                data = body.get("data") or {}
        finally:
            del password
        status = body.get("status")
        if status == 2:
            raise LoginError(WRONG_PASSWORD)
        if status == 4 or data.get("step"):
            raise LoginError(ACCEPT_TERMS)
        ticket = data.get("authTicket") or {}
        user_id = (data.get("user") or {}).get("id")
        if status != 0 or not ticket.get("token") or not user_id:
            raise LoginError(UNEXPECTED)
        saved = {
            "token": ticket["token"],
            "expires": ticket.get("expires"),
            "account_id": hashlib.sha256(str(user_id).encode()).hexdigest(),
            "patient_id": None,
            "region": region,
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        try:
            people = _get(client, saved, "/llu/connections").get("data") or []
        except LibreBusy as exc:
            raise LoginError(LOGIN_BUSY if str(exc) == BUSY else UNREACHABLE) from None
        except LibreRefused:
            raise LoginError(UNEXPECTED) from None
    if not people:
        raise LoginError(FOLLOWS_NOBODY)
    if len(people) > 1:
        raise LoginError(FOLLOWS_MANY)
    saved["patient_id"] = people[0].get("patientId")
    if not saved["patient_id"]:
        raise LoginError(UNEXPECTED)
    store.save(TOKEN_NAME, saved)


def readings_from(points: list[dict], tz: str) -> list[dict]:
    """Abbott's points (UTC FactoryTimestamp, mg/dL) as glucose_readings rows in local wall-clock time."""
    zone = ZoneInfo(tz)
    rows = []
    for p in points:
        try:
            utc = datetime.strptime(p["FactoryTimestamp"], _TS_FORMAT).replace(tzinfo=timezone.utc)
            mg = float(p["ValueInMgPerDl"])
        except (KeyError, TypeError, ValueError):
            continue
        flag = "high" if p.get("isHigh") else "low" if p.get("isLow") else None
        rows.append({"ts": utc.astimezone(zone).replace(tzinfo=None), "mg_dl": mg, "device": DEVICE,
                     "source": SOURCE, "flag": flag})
    return rows


def _spaced(session, rows: list[dict]) -> list[dict]:
    """Drop readings within GAP of a kept one or a stored Libre reading."""
    from sqlalchemy import select

    from healthsync.db.models import GlucoseReading

    if not rows:
        return []
    rows = sorted(rows, key=lambda r: r["ts"])
    lo, hi = rows[0]["ts"] - GAP, rows[-1]["ts"] + GAP
    taken = list(session.scalars(select(GlucoseReading.ts).where(
        GlucoseReading.source == SOURCE, GlucoseReading.ts.between(lo, hi))))
    kept = []
    for r in rows:
        if any(abs(r["ts"] - t) < GAP for t in taken):
            continue
        kept.append(r)
        taken.append(r["ts"])
    return kept


def refused(saved: dict | None) -> bool:
    """A ticket Abbott refused, kept so the card shows red with the sign-in form, but never used."""
    return bool((saved or {}).get("refused"))


def _renew(store, saved: dict, body: dict) -> None:
    ticket = body.get("ticket") or {}
    if ticket.get("token") and ticket["token"] != saved["token"]:
        saved.update(token=ticket["token"], expires=ticket.get("expires"))
        store.save(TOKEN_NAME, saved)


def sync(session, store, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Store the last 12 hours and the current reading. Raises LibreRefused or LibreBusy."""
    from healthsync.db.glucose import store_readings
    from healthsync.tenancy import current_profile

    saved = dict(store.load(TOKEN_NAME) or {})
    if not saved.get("token"):
        raise LibreRefused(SIGN_IN_AGAIN)
    try:
        with _client(transport) as client:
            body = _get(client, saved, "/llu/connections")
            _renew(store, saved, body)
            people = body.get("data") or []
            if len(people) != 1 or people[0].get("patientId") != saved.get("patient_id"):
                raise LibreRefused(FOLLOWS_OTHER)
            graph = _get(client, saved, f"/llu/connections/{saved['patient_id']}/graph")
            _renew(store, saved, graph)
    except LibreRefused:
        # Stop asking Abbott (sync_libre skips a refused ticket) until the person signs in again, so a
        # dead ticket is not retried 288 times a day and someone else's readings are not fetched.
        store.save(TOKEN_NAME, {**saved, "refused": True})
        raise
    points = list((graph.get("data") or {}).get("graphData") or [])
    if people[0].get("glucoseMeasurement"):
        points.append(people[0]["glucoseMeasurement"])
    rows = _spaced(session, readings_from(points, current_profile().timezone))
    added, _ = store_readings(session, rows)
    return {"readings": added}
