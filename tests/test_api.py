"""The /api/v1 JSON API and the app's OAuth sign-in. All data here is made up."""

import base64
import hashlib
import io
import json
import re
import secrets
import urllib.parse
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from healthsync import accounts, tenancy, timefmt
from healthsync.config import get_settings
from healthsync.db.models import (
    GlucoseReading,
    HealthEvent,
    LabResult,
    MedicationDose,
    OAuthGrant,
    SyncState,
    Upload,
    session_scope,
)
from healthsync.mcp_server.oauth import APP_CLIENT_ID, SCOPE, OwnerOAuthProvider, api_resource
from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.test_uploads import CLARITY, LABS

APP_REDIRECT = "healthsync://auth/callback"
OTHER_EMAIL = "sam@example.com"
OTHER_PASSWORD = "sam's long test password"


def _token(user_id: int, client_id: str = APP_CLIENT_ID, resource: str | None = None) -> dict:
    tok = OwnerOAuthProvider()._issue(client_id, [SCOPE], resource if resource is not None else api_resource(), user_id)
    return {"access": tok.access_token, "refresh": tok.refresh_token}


def _h(access: str) -> dict:
    return {"Authorization": f"Bearer {access}"}


@pytest.fixture
def two_users(db):
    """User 1 (admin, from the db fixture) and user 2, each with their own made-up data."""
    other = accounts.create(OTHER_EMAIL, OTHER_PASSWORD, name="Sam Example")
    now = datetime.now().replace(second=0, microsecond=0)
    for uid, base, drug in ((1, 100, "examplemed"), (other.id, 200, "othermed")):
        with tenancy.as_user(uid), session_scope() as s:
            for i in range(24):
                s.add(GlucoseReading(ts=now - timedelta(minutes=5 * i), mg_dl=base + i % 3, device="test", source="test"))
            s.add(MedicationDose(drug=drug, ts=now - timedelta(days=1), dose_mg=5, note="", source="test"))
            s.add(LabResult(collected=(now - timedelta(days=30)).date(), test="Panel", analyte=f"Analyte {uid}", value="1"))
    tenancy._profile_cache.clear()
    return other.id


@pytest.fixture
def mcp(db, monkeypatch):
    from healthsync.mcp_server.app import build_server
    from healthsync.security import throttle

    throttle.failures.clear()
    app = build_server().streamable_http_app(host="0.0.0.0")
    with TestClient(app, base_url="https://health.test") as c:
        yield c


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _authorize(mcp, redirect=APP_REDIRECT, client_id=APP_CLIENT_ID, resource=None, extra=None):
    verifier, challenge = _pkce()
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
              "code_challenge_method": "S256", "state": "st8", "scope": SCOPE}
    if resource:
        params["resource"] = resource
    params.update(extra or {})
    return mcp.get("/authorize", params=params, follow_redirects=False), verifier


# ---------------------------------------------------------------- sign-in


def test_app_sign_in_end_to_end(web, mcp):
    accounts.hide_passkey_offer(1)  # the offer on /mcp-login is covered in test_mcp_passkeys.py
    r, verifier = _authorize(mcp)
    assert r.status_code == 302, r.text
    login = urllib.parse.urlparse(r.headers["location"])
    assert login.path == "/mcp-login"
    page = mcp.get(f"/mcp-login?{login.query}")
    assert "Sign in to the healthsync app" in page.text and "Connect Claude" not in page.text
    r = mcp.post(f"/mcp-login?{login.query}", data={"email": TEST_EMAIL, "password": TEST_PASSWORD}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(APP_REDIRECT + "?")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)
    assert q["state"] == ["st8"]
    # PKCE is required: a wrong verifier gets nothing.
    bad = mcp.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": APP_REDIRECT,
                                   "client_id": APP_CLIENT_ID, "code_verifier": "x" * 50})
    assert bad.status_code == 400
    tok = mcp.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": APP_REDIRECT,
                                   "client_id": APP_CLIENT_ID, "code_verifier": verifier})
    assert tok.status_code == 200, tok.text
    access, refresh = tok.json()["access_token"], tok.json()["refresh_token"]

    me = web.get("/api/v1/me", headers=_h(access))
    assert me.status_code == 200 and me.json["email"] == TEST_EMAIL and me.json["is_admin"] is True
    # The app's token does not open the MCP endpoint.
    init = mcp.post("/mcp", headers={**_h(access), "Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
                          "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}})
    assert init.status_code == 401
    # Not counted as a Claude connection.
    assert web.get("/api/v1/connections", headers=_h(access)).json["claude"]["connected"] is False

    # Refresh tokens rotate: the new pair works, the old refresh token does not.
    new = mcp.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": APP_CLIENT_ID})
    assert new.status_code == 200, new.text
    again = mcp.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": APP_CLIENT_ID})
    assert again.status_code == 400
    access2, refresh2 = new.json()["access_token"], new.json()["refresh_token"]
    assert web.get("/api/v1/me", headers=_h(access2)).status_code == 200

    # Signing out ends this session: both tokens stop working.
    out = web.post("/api/v1/auth/revoke", headers=_h(access2))
    assert out.status_code == 200
    assert web.get("/api/v1/me", headers=_h(access2)).status_code == 401
    assert mcp.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh2,
                                    "client_id": APP_CLIENT_ID}).status_code == 400


def test_app_redirects_and_resources(mcp, monkeypatch):
    # Expo Go is refused unless the operator adds exp:// to the setting.
    r, _ = _authorize(mcp, redirect="exp://192.168.0.10:8081/--/auth/callback")
    assert r.status_code == 400
    r, _ = _authorize(mcp, redirect="http://localhost:8081/auth/callback")
    assert r.status_code == 302 and "/mcp-login" in r.headers["location"]
    r, _ = _authorize(mcp, redirect="https://health.test/auth/callback")
    assert r.status_code == 302 and "/mcp-login" in r.headers["location"]
    r, _ = _authorize(mcp, redirect="https://evil.test/cb")
    assert r.status_code == 400
    # The app asks only for the API, never for /mcp.
    r, _ = _authorize(mcp, resource="https://health.test/mcp")
    assert r.status_code == 302 and "invalid_target" in r.headers["location"]
    # Dynamic registration cannot take the app's id or its custom scheme.
    reg = mcp.post("/register", json={"redirect_uris": [APP_REDIRECT], "token_endpoint_auth_method": "none"})
    assert reg.status_code == 400
    # A Claude client cannot ask for the API.
    reg = mcp.post("/register", json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "token_endpoint_auth_method": "none"})
    claude_id = reg.json()["client_id"]
    r, _ = _authorize(mcp, redirect="https://claude.ai/api/mcp/auth_callback", client_id=claude_id, resource=api_resource())
    assert r.status_code == 302 and "invalid_target" in r.headers["location"]
    page = mcp.get(urllib.parse.urlparse(_authorize(mcp, redirect="https://claude.ai/api/mcp/auth_callback", client_id=claude_id,
                                                    resource="https://health.test/mcp")[0].headers["location"]).path + "?request=x")
    # An unknown or expired request cannot say which assistant is asking.
    assert "Connect your AI assistant" in page.text
    # With exp:// in the setting, Expo Go may sign in.
    from healthsync import config

    monkeypatch.setenv("HEALTHSYNC_APP_ALLOWED_REDIRECTS", APP_REDIRECT + ",exp://")
    config.get_settings.cache_clear()
    r, _ = _authorize(mcp, redirect="exp://192.168.0.10:8081/--/auth/callback")
    assert r.status_code == 302 and "/mcp-login" in r.headers["location"]


def test_unauthenticated_and_foreign_tokens_get_401(web, two_users):
    from healthsync.web.api import ROUTES

    mcp_token = _token(1, client_id="claude-client", resource="https://health.test/mcp")["access"]
    app_for_mcp = _token(1, resource="https://health.test/mcp")["access"]  # app client, wrong audience
    expired = _token(1)["access"]
    with session_scope() as s:
        for g in s.query(OAuthGrant).filter(OAuthGrant.kind == "access"):
            if g.data.get("resource") == api_resource():
                g.expires_at = 0
    checked = 0
    for r in ROUTES:
        if r.auth == "none":
            continue
        path = "/api/v1" + re.sub(r"\{\w+\}", "x", r.path)
        call = getattr(web, r.method.lower())
        for headers in ({}, _h("not-a-token"), _h(mcp_token), _h(app_for_mcp), _h(expired), {"Authorization": "Basic abc"}):
            resp = call(path, headers=headers)
            assert resp.status_code == 401, (r.method, path, headers, resp.status_code)
            assert resp.json["error"]["code"] == "unauthorized" and resp.json["error"]["message"]
            assert "Bearer" in resp.headers.get("WWW-Authenticate", "")
        checked += 1
    assert checked >= 35


def test_session_cookie_is_ignored(web):
    from tests.test_web import login

    login(web)
    assert web.get("/").status_code == 200
    assert web.get("/api/v1/me").status_code == 401


def test_each_token_sees_only_its_own_data(web, two_users):
    mine, theirs = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    assert web.get("/api/v1/me", headers=mine).json["email"] == TEST_EMAIL
    assert web.get("/api/v1/me", headers=theirs).json["email"] == OTHER_EMAIL
    assert [d["drug"] for d in web.get("/api/v1/doses", headers=mine).json] == ["examplemed"]
    assert [d["drug"] for d in web.get("/api/v1/doses", headers=theirs).json] == ["othermed"]
    assert [r["analyte"] for r in web.get("/api/v1/labs", headers=mine).json] == ["Analyte 1"]
    assert [r["analyte"] for r in web.get("/api/v1/labs", headers=theirs).json] == [f"Analyte {two_users}"]
    assert web.get("/api/v1/glucose/summary", headers=mine).json["mean_mg_dl"] < 150
    assert web.get("/api/v1/glucose/summary", headers=theirs).json["mean_mg_dl"] > 150
    web.post("/api/v1/uploads", headers=theirs, data={"file": (io.BytesIO(LABS), "labs.csv")}, content_type="multipart/form-data")
    assert web.get("/api/v1/uploads", headers=mine).json["uploads"] == []
    assert len(web.get("/api/v1/uploads", headers=theirs).json["uploads"]) == 1
    assert web.get("/api/v1/dashboard", headers=mine).json["recent_doses"][0]["drug"] == "examplemed"
    readout = web.get("/api/v1/readout?days=30", headers=theirs).json
    assert readout["medications"] and "othermed" in json.dumps(readout["medications"]) and "examplemed" not in json.dumps(readout)
    # Writes land with the token's user.
    web.post("/api/v1/doses", headers=theirs, json={"drug": "newmed", "when": "2026-11-01T08:00"})
    with tenancy.as_user(1), session_scope() as s:
        assert {d.drug for d in s.query(MedicationDose)} == {"examplemed"}


def test_passkeys_session_link(web, two_users):
    mine = web.post("/api/v1/passkeys/session", headers=_h(_token(1)["access"]))
    assert mine.status_code == 200, mine.json
    assert mine.json["expires_in"] == 120
    assert re.fullmatch(r"https://health\.test/passkeys/open/[A-Za-z0-9_-]{32,}", mine.json["url"]), mine.json["url"]
    # Only the app's token makes one: no token, Claude's token or a website cookie gets 401.
    claude = _token(1, client_id="claude-client", resource="https://health.test/mcp")["access"]
    for headers in ({}, _h(claude)):
        r = web.post("/api/v1/passkeys/session", headers=headers)
        assert r.status_code == 401 and r.json["error"]["code"] == "unauthorized"
    from tests.test_web import login

    login(web)
    assert web.post("/api/v1/passkeys/session").status_code == 401
    # Per user: each token's link opens a session for that token's user, and each link is new.
    theirs = web.post("/api/v1/passkeys/session", headers=_h(_token(two_users)["access"])).json["url"]
    assert theirs != mine.json["url"]
    for url, uid in ((theirs, two_users), (mine.json["url"], 1)):
        client = web.application.test_client()
        assert client.get(urllib.parse.urlsplit(url).path).status_code == 302
        with client.session_transaction() as s:
            assert s["user_id"] == uid


def test_admin_endpoints_need_an_admin(web, two_users):
    theirs = _h(_token(two_users)["access"])
    for method, path in (("get", "/api/v1/admin/users"), ("get", "/api/v1/admin/invites"), ("post", "/api/v1/admin/invites"),
                         ("delete", "/api/v1/admin/invites/x"), ("post", "/api/v1/admin/users/1/reset-link")):
        r = getattr(web, method)(path, headers=theirs, json={})
        assert r.status_code == 403 and r.json["error"]["code"] == "forbidden"
    mine = _h(_token(1)["access"])
    users = web.get("/api/v1/admin/users", headers=mine).json
    assert {u["email"] for u in users} == {TEST_EMAIL, OTHER_EMAIL}
    made = web.post("/api/v1/admin/invites", headers=mine, json={"email": "new@example.com"})
    assert made.status_code == 201 and made.json["link"].startswith("https://health.test/invite/")
    invites = web.get("/api/v1/admin/invites", headers=mine).json
    assert [i["email"] for i in invites] == ["new@example.com"]
    assert web.delete(f"/api/v1/admin/invites/{invites[0]['id']}", headers=mine).status_code == 200
    assert web.get("/api/v1/admin/invites", headers=mine).json == []
    link = web.post(f"/api/v1/admin/users/{two_users}/reset-link", headers=mine).json["link"]
    assert link.startswith("https://health.test/reset/")
    # The owner can't manage their own account here.
    assert web.post("/api/v1/admin/users/1/reset-link", headers=mine).status_code == 403
    assert web.post("/api/v1/admin/users/nope/reset-link", headers=mine).status_code == 404


def test_roles_dormant_and_admin_delete(web, two_users):
    mine, theirs = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    assert web.get("/api/v1/me", headers=mine).json["role"] == "owner"
    assert web.get("/api/v1/me", headers=theirs).json["role"] == "member"
    r = web.put(f"/api/v1/admin/users/{two_users}/role", headers=mine, json={"role": "admin"})
    assert r.status_code == 200 and r.json["role"] == "admin" and r.json["is_admin"] is True
    assert web.get("/api/v1/admin/users", headers=theirs).status_code == 200  # admins may now open admin endpoints
    r = web.put("/api/v1/admin/users/1/role", headers=theirs, json={"role": "member"})
    assert r.status_code == 403 and r.json["error"]["code"] == "forbidden"  # owners only
    assert web.post("/api/v1/admin/users/1/dormant", headers=theirs).status_code == 403  # an admin cannot touch the owner
    assert web.put(f"/api/v1/admin/users/{two_users}/role", headers=mine, json={"role": "boss"}).status_code == 400
    web.put(f"/api/v1/admin/users/{two_users}/role", headers=mine, json={"role": "member"})

    r = web.post(f"/api/v1/admin/users/{two_users}/dormant", headers=mine)
    assert r.status_code == 200 and r.json["dormant"] is True
    assert web.get("/api/v1/me", headers=theirs).status_code == 401  # signed out
    assert web.get("/api/v1/me", headers=_h(_token(two_users)["access"])).status_code == 401  # and cannot use a new token
    assert web.post(f"/api/v1/admin/users/{two_users}/reactivate", headers=mine).json["dormant"] is False
    assert web.get("/api/v1/me", headers=_h(_token(two_users)["access"])).status_code == 200

    r = web.post(f"/api/v1/admin/users/{two_users}/delete", headers=mine, json={"email": "wrong@example.com"})
    assert r.status_code == 400
    assert web.post(f"/api/v1/admin/users/{two_users}/delete", headers=mine, json={"email": OTHER_EMAIL}).status_code == 200
    assert accounts.find(OTHER_EMAIL) is None
    actions = [e["action"] for e in web.get("/api/v1/admin/events", headers=mine).json]
    assert actions[0] == "deleted" and "dormant" in actions and "role" in actions


# ---------------------------------------------------------------- endpoints


def test_profile_password_api_key_and_delete(web, two_users, monkeypatch):
    first, second = _token(two_users), _token(two_users)
    h = _h(first["access"])
    r = web.patch("/api/v1/me", headers=h, json={"sex": "other"})
    assert r.status_code == 400 and r.json["error"]["code"] == "invalid_request"
    r = web.patch("/api/v1/me", headers=h, json={"timezone": "Mars/Base"})
    assert r.status_code == 400 and "time zone" in r.json["error"]["message"]
    r = web.patch("/api/v1/me", headers=h, json={"name": "Sam E", "height_cm": 170, "medications": "othermed, examplemed"})
    assert r.status_code == 200 and r.json["name"] == "Sam E" and r.json["medication_list"] == ["othermed", "examplemed"]

    # No key is needed any more. App builds before 0.9 still ask, and get a sentence to show.
    r = web.put("/api/v1/me/api-key", headers=h, json={"api_key": "sk-ant-test"})
    assert r.status_code == 400 and r.json["error"]["code"] == "not_needed" and "No API key is needed" in r.json["error"]["message"]
    assert web.get("/api/v1/me", headers=h).json["has_api_key"] is True

    new = "a new long test password"
    r = web.post("/api/v1/me/password", headers=h, json={"current_password": "wrong", "new_password": new, "new_password_again": new})
    assert r.status_code == 400
    r = web.post("/api/v1/me/password", headers=h, json={"current_password": OTHER_PASSWORD, "new_password": new,
                                                         "new_password_again": new})
    assert r.status_code == 200
    assert web.get("/api/v1/me", headers=h).status_code == 200  # this session stays
    assert web.get("/api/v1/me", headers=_h(second["access"])).status_code == 401  # the other one ends

    exp = web.get("/api/v1/me/export", headers=h)
    assert exp.status_code == 200 and exp.mimetype == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(exp.data)).namelist()
    assert "profile.json" in names and "medication_doses.csv" in names

    assert web.post("/api/v1/me/delete", headers=h, json={"email": OTHER_EMAIL, "password": "wrong"}).status_code == 400
    assert web.post("/api/v1/me/delete", headers=h, json={"email": OTHER_EMAIL, "password": new}).status_code == 200
    assert accounts.find(OTHER_EMAIL) is None
    assert web.get("/api/v1/me", headers=h).status_code == 401


def test_recent_endpoint(web, two_users):
    h = _h(_token(1)["access"])
    r = web.get("/api/v1/recent?window=3d", headers=h)
    assert r.status_code == 200 and r.json["window"] == "3d"
    assert [c["key"] for c in r.json["cards"]] == ["glucose", "sleep", "activity", "meals"]
    assert {c["headline"] for c in r.json["cards"]} == {1}
    assert web.get("/api/v1/recent", headers=h).json["window"] == "today"
    assert web.get("/api/v1/recent?window=month", headers=h).status_code == 400
    with session_scope() as s:
        s.add(SyncState(source="oura", last_success=datetime(2020, 1, 1)))
    assert web.get("/api/v1/recent", headers=h).json["warning"] is None  # Oura is not connected
    tenancy.user_token_store(1).save("oura", {"access_token": "made-up"})
    warning = web.get("/api/v1/recent", headers=h).json["warning"]
    assert warning["source"] == "oura" and warning["text"].startswith("Oura has not synced since Jan 1")


def test_recent_is_per_user(web, two_users, monkeypatch):
    frozen = datetime(2026, 6, 15, 13, 40, tzinfo=timefmt.tz())
    monkeypatch.setattr(timefmt, "now_local", lambda: frozen)
    with tenancy.as_user(1), session_scope() as s:
        for i in range(12):
            s.add(GlucoseReading(ts=datetime(2026, 6, 15, 8) + timedelta(minutes=5 * i), mg_dl=100, device="t", source="test"))
    mine, theirs = (web.get("/api/v1/recent", headers=_h(_token(u)["access"])).json["cards"][0] for u in (1, two_users))
    assert mine["cells"][0]["value"] == 100.0 and len(mine["series"]) == 12
    assert theirs["cells"][0]["value"] is None and theirs["series"] == []


def test_timeline_endpoint(web, two_users):
    h = _h(_token(1)["access"])
    r = web.get("/api/v1/timeline?start=2026-12-21T08:00&end=2026-12-21T14:00", headers=h)
    assert r.status_code == 200 and r.json["resolution"] == "raw" and r.json["start"] == "2026-12-21T08:00"
    for query in ("start=2026-11-01T00:00&end=2026-12-21T00:00", "start=2026-12-21T14:00&end=2026-12-21T08:00", "start=2026-12-21T08:00"):
        assert web.get(f"/api/v1/timeline?{query}", headers=h).status_code == 400, query
    assert web.get("/api/v1/timeline?start=2026-12-21T08:00&end=2026-12-21T14:00").status_code == 401


def test_timeline_is_per_user(web, two_users):
    with tenancy.as_user(1), session_scope() as s:
        for i in range(12):
            s.add(GlucoseReading(ts=datetime(2026, 6, 15, 8) + timedelta(minutes=5 * i), mg_dl=100, device="t", source="test"))
    ask = "/api/v1/timeline?start=2026-06-15T07:00&end=2026-06-15T12:00"
    mine, theirs = (web.get(ask, headers=_h(_token(u)["access"])).json for u in (1, two_users))
    assert len(mine["glucose"]) == 12 and theirs["glucose"] == []


def test_home_charts_and_health_data(web, two_users):
    h = _h(_token(1)["access"])
    d = web.get("/api/v1/dashboard", headers=h)
    assert d.status_code == 200 and d.json["glucose"]["last_7_days"]["readings"] == 24 and d.json["next_sync"]
    assert [t["key"] for t in web.get("/api/v1/charts", headers=h).json] == ["glucose", "meals", "body", "labs"]
    for tab in ("glucose", "meals", "body", "labs"):
        r = web.get(f"/api/v1/charts/{tab}", headers=h)
        assert r.status_code == 200 and r.json["tab"] == tab and isinstance(r.json["specs"], list)
    assert web.get("/api/v1/charts/nope", headers=h).status_code == 404
    assert web.get("/api/v1/readout?days=3", headers=h).status_code == 400
    assert web.get("/api/v1/readout?days=30", headers=h).json["period"]["days"] == 30
    assert web.get("/api/v1/glucose/summary?start=2026-02-01&end=2026-01-01", headers=h).status_code == 400
    assert web.get("/api/v1/glucose/summary?bogus=1", headers=h).status_code == 400
    for path in ("/glucose/trend?period=day", "/glucose/by-hour", "/meals?sort=rise", "/meals/trends?period=month", "/sleep",
                 "/activity", "/workouts", "/body", "/blood-pressure", "/daily-summary", "/labs?analyte=Analyte",
                 "/connections", "/uploads?limit=5", "/timezones"):
        r = web.get("/api/v1" + path, headers=h)
        assert r.status_code == 200, (path, r.json)
    guide = web.get("/api/v1/labs/guide", headers=h)
    assert guide.status_code == 200 and guide.mimetype == "text/markdown" and b"analyte" in guide.data


def test_doses_labs_and_blood_pressure(web, db):
    h = _h(_token(1)["access"])
    r = web.post("/api/v1/doses", headers=h, json={"drug": " ExampleMed ", "when": "2026-12-01T08:00", "dose_mg": 5})
    assert r.status_code == 200 and r.json["logged"] is True
    r = web.post("/api/v1/doses", headers=h, json={"drug": "examplemed", "when": "2026-12-01T10:00"})
    assert r.json["duplicate"] is True and "already logged" in r.json["message"]
    assert web.post("/api/v1/doses", headers=h, json={"drug": "", "when": "2026-12-01T10:00"}).status_code == 400
    assert web.post("/api/v1/doses", headers=h, data="not json").status_code == 400
    assert web.get("/api/v1/doses?drug=examplemed", headers=h).json[0]["source"] == "app"

    rows = [{"collected": "2025-03-14", "test": "Lipid panel", "analyte": "LDL", "value": "128", "units": "mg/dL"},
            {"collected": "not a date", "analyte": "LDL", "value": "1"}]
    dry = web.post("/api/v1/labs", headers=h, json={"results": rows, "dry_run": True}).json
    assert dry["added"] == 1 and len(dry["rejected"]) == 1
    assert web.get("/api/v1/labs", headers=h).json == []
    done = web.post("/api/v1/labs", headers=h, json={"results": rows}).json
    assert done["added"] == 1 and web.get("/api/v1/labs?analyte=LDL", headers=h).json[0]["value"] == "128"

    bp = web.post("/api/v1/blood-pressure", headers=h, json={"readings": [{"when": "2026-11-20T07:30", "systolic": 121,
                                                                           "diastolic": 79, "pulse": 60}]}).json
    assert bp["added"] == 1
    assert web.get("/api/v1/blood-pressure", headers=h).json[0]["systolic"] == 121
    kinds = [u["kind"] for u in web.get("/api/v1/uploads", headers=h).json["uploads"]]
    assert kinds == ["bp_app", "labs_app"]
    assert web.get("/api/v1/uploads", headers=h).json["log_kinds"]["labs_app"] == "Lab results from the app"


def test_meals_log_change_and_delete(web, two_users, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    h, other = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    when = (datetime.now() - timedelta(minutes=50)).strftime("%Y-%m-%dT%H:%M")
    r = web.post("/api/v1/meals", headers=h, json={"description": " Lentil  soup ", "when": when, "carbs_g": 30})
    assert r.status_code == 200 and r.json["logged"] is True and "when meal help is available" in r.json["message"]
    meal = r.json["meal"]
    assert (meal["description"], meal["ts"], meal["carbs_g"], meal["source"]) == ("Lentil soup", when, 30, "app")
    again = web.post("/api/v1/meals", headers=h, json={"description": "Lentil soup", "when": when}).json
    assert again["duplicate"] is True and again["meal"]["id"] == meal["id"]
    for bad in ({"description": ""}, {"description": "x" * 501}, {"description": "Soup", "carbs_g": -1}, {"when": when},
                {"description": "Soup", "when": "2999-01-01T12:00"}, {"description": "Soup", "photo": "x"}):
        r = web.post("/api/v1/meals", headers=h, json=bad)
        assert r.status_code == 400 and r.json["error"]["message"], bad
    assert web.post("/api/v1/meals", json={"description": "Soup"}).status_code == 401

    listed = web.get("/api/v1/meals", headers=h).json
    assert [(m["id"], m["logged_here"]) for m in listed] == [(meal["id"], True)] and listed[0]["rise_mg_dl"] is not None
    far = web.post("/api/v1/meals", headers=h, json={"description": "Apple", "when": f"{datetime.now() - timedelta(days=3):%Y-%m-%dT12:00}"})
    assert len(web.get("/api/v1/meals", headers=h).json) == 1
    both = web.get("/api/v1/meals?sort=rise&without_glucose=true", headers=h).json
    assert [m["description"] for m in both] == ["Lentil soup", "Apple"] and both[1]["rise_mg_dl"] is None

    url = f"/api/v1/meals/{meal['id']}"
    for method in (web.patch, web.delete):  # another user's meal, and no meal at all
        assert method(url, headers=other, json={"description": "Mine"}).status_code == 404
        assert method("/api/v1/meals/999999", headers=h, json={}).status_code == 404
        assert method("/api/v1/meals/nope", headers=h, json={}).status_code == 404
    assert web.get("/api/v1/meals?without_glucose=true", headers=other).json == []
    r = web.patch(url, headers=h, json={"carbs_g": None})
    assert r.status_code == 200 and r.json["carbs_g"] is None and r.json["description"] == "Lentil soup"
    assert web.patch(url, headers=h, json={"description": "  "}).status_code == 400
    assert web.delete(url, headers=h).json == {"message": "Meal deleted."}
    assert web.delete(url, headers=h).status_code == 404
    with tenancy.as_user(1), session_scope() as s:
        s.add(HealthEvent(ts=datetime.now(), kind="meal", detail="Imported", source="clarity_pdf"))
        s.flush()
        imported = s.query(HealthEvent.id).filter_by(source="clarity_pdf").scalar()
    for method in (web.patch, web.delete):
        r = method(f"/api/v1/meals/{imported}", headers=h, json={"description": "Mine"})
        assert r.status_code == 400 and "Clarity" in r.json["error"]["message"]
    assert far.status_code == 200


def _new_york(web, h):
    assert web.patch("/api/v1/me", headers=h, json={"timezone": "America/New_York"}).status_code == 200


def test_dose_on_phone_clock(web, db):
    """8:00 in Tokyo is 18:00 the day before in New York, the same moment."""
    h = _h(_token(1)["access"])
    _new_york(web, h)
    r = web.post("/api/v1/doses", headers=h, json={"drug": "Testdrug", "when": "2026-12-10T08:00", "timezone": "Asia/Tokyo"})
    assert r.status_code == 200 and r.json["ts"] == "2026-12-09T18:00"
    assert web.get("/api/v1/doses?drug=testdrug", headers=h).json[0]["ts"] == "2026-12-09T18:00"
    r = web.post("/api/v1/doses", headers=h, json={"drug": "Otherdrug", "when": "2026-12-10T08:00+09:00", "timezone": "Europe/Paris"})
    assert r.json["ts"] == "2026-12-09T18:00"


def test_dose_without_zone_unchanged(web, db):
    h = _h(_token(1)["access"])
    _new_york(web, h)
    r = web.post("/api/v1/doses", headers=h, json={"drug": "Testdrug", "when": "2026-12-10T08:00"})
    assert r.status_code == 200 and r.json["ts"] == "2026-12-10T08:00"


def test_dose_offset_without_zone_keeps_wall_clock(web, db):
    h = _h(_token(1)["access"])
    _new_york(web, h)
    r = web.post("/api/v1/doses", headers=h, json={"drug": "Testdrug", "when": "2026-12-10T08:00+09:00"})
    assert r.status_code == 200 and r.json["ts"] == "2026-12-10T08:00"


def test_dose_unknown_zone(web, db):
    h = _h(_token(1)["access"])
    r = web.post("/api/v1/doses", headers=h, json={"drug": "Testdrug", "when": "2026-12-10T08:00", "timezone": "Mars/Base"})
    assert r.status_code == 400 and r.json["error"]["message"]


def test_meals_from_a_phone_in_another_time_zone(web, monkeypatch):
    """A meal at 8:00 in Tokyo is saved at the same moment on the profile's clock (UTC here), so it
    lines up with glucose. Edits work the same way, and without a zone the time is the profile's."""
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    h = _h(_token(1)["access"])
    day = datetime.now() - timedelta(days=2)
    r = web.post("/api/v1/meals", headers=h, json={"description": "Rice", "when": f"{day:%Y-%m-%d}T08:00", "timezone": "Asia/Tokyo"})
    assert r.status_code == 200, r.text
    assert r.json["meal"]["ts"] == f"{day - timedelta(days=1):%Y-%m-%d}T23:00"
    url = f"/api/v1/meals/{r.json['meal']['id']}"
    assert web.patch(url, headers=h, json={"when": f"{day:%Y-%m-%d}T09:30", "timezone": "Asia/Tokyo"}).json["ts"] == f"{day:%Y-%m-%d}T00:30"
    assert web.patch(url, headers=h, json={"when": f"{day:%Y-%m-%d}T09:30"}).json["ts"] == f"{day:%Y-%m-%d}T09:30"
    for bad in ("Mars/Olympus", "", "x" * 100):
        r = web.post("/api/v1/meals", headers=h, json={"description": "Rice", "timezone": bad})
        assert r.status_code == 400 and r.json["error"]["message"], bad


def test_uploads_use_the_web_import(web, db):
    h = _h(_token(1)["access"])
    r = web.post("/api/v1/uploads", headers=h, data={"file": (io.BytesIO(CLARITY), "export.csv")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["ok"] is True and "1 new reading," in r.json["message"]
    assert r.json["upload"]["kind"] == "clarity_csv" and r.json["upload"]["status"] == "ok"
    r = web.post("/api/v1/uploads", headers=h, data={"file": (io.BytesIO(LABS), "labs.csv"), "kind": "clarity_csv"},
                 content_type="multipart/form-data")
    assert r.json["ok"] is False and "looks like a Lab results CSV" in r.json["message"]
    assert web.post("/api/v1/uploads", headers=h, data={}, content_type="multipart/form-data").status_code == 400
    web.application.config["MAX_CONTENT_LENGTH"] = 100
    r = web.post("/api/v1/uploads", headers=h, data={"file": (io.BytesIO(b"x" * 500), "big.csv")}, content_type="multipart/form-data")
    assert r.status_code == 413 and r.json["error"]["code"] == "too_large"
    with session_scope() as s:
        assert [(u.kind, u.status) for u in s.query(Upload).order_by(Upload.id)] == [
            ("clarity_csv", "ok"), ("clarity_csv", "failed"), ("unknown", "failed")]


def test_connections(web, db, monkeypatch):
    from healthsync.collectors import garmin_bp
    from tests.test_web import FakeGarmin

    h = _h(_token(1)["access"])
    c = web.get("/api/v1/connections", headers=h).json
    assert c["connected"] == {"oura": False, "garmin": False, "garmin_bp": False, "libre": False} and c["mcp_url"] == "https://health.test/mcp"
    assert web.put("/api/v1/connections/garmin/key", headers=h, json={"key": " "}).status_code == 400
    assert web.put("/api/v1/connections/garmin/key", headers=h, json={"key": "made-up-key"}).status_code == 200
    assert web.get("/api/v1/connections", headers=h).json["connected"]["garmin"] is True

    real_start, real_finish = garmin_bp.start_login, garmin_bp.finish_login
    monkeypatch.setattr(garmin_bp, "start_login", lambda e, p, st: real_start(e, p, st, factory=FakeGarmin))
    monkeypatch.setattr(garmin_bp, "finish_login", lambda c, st: real_finish(c, st, factory=FakeGarmin))
    r = web.post("/api/v1/connections/garmin-bp/start", headers=h, json={"email": "a@example.com", "password": "wrong"})
    assert r.status_code == 400 and r.json["error"]["code"] == "garmin_login_failed"
    r = web.post("/api/v1/connections/garmin-bp/start", headers=h, json={"email": "a@example.com", "password": "pw"})
    assert r.json["status"] == "needs_code"
    assert web.get("/api/v1/connections", headers=h).json["garmin_bp_code_pending"] is True
    assert web.post("/api/v1/connections/garmin-bp/code", headers=h, json={"code": "123456"}).status_code == 200
    assert web.get("/api/v1/connections", headers=h).json["connected"]["garmin_bp"] is True
    assert web.delete("/api/v1/connections/garmin-bp", headers=h).status_code == 200
    assert web.post("/api/v1/connections/garmin-bp/cancel", headers=h).status_code == 200



def test_oura_from_the_app_is_finished_by_the_starter(web, two_users, monkeypatch):
    from healthsync.collectors import oura

    exchanged = []
    monkeypatch.setattr(oura, "_token_request", lambda data: exchanged.append(data) or
                        {"access_token": "a", "refresh_token": "r", "expires_at": 9e9})
    a_tok = _token(1)
    a, b = _h(a_tok["access"]), _h(_token(two_users)["access"])
    url = web.post("/api/v1/connections/oura/start", headers=a).json["url"]
    state = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]

    # Whoever's browser approves, the callback stores nothing and hands the code to the app.
    browser = web.application.test_client()
    assert browser.get("/oauth/oura/callback?state=guess&code=c").status_code == 400
    back = browser.get(f"/oauth/oura/callback?state={state}&code=the-code")
    assert back.status_code == 302
    assert back.headers["Location"] == f"healthsync://oura/callback?code=the-code&state={state}"
    assert b"Return to the app" in back.data
    assert exchanged == []
    for uid in (1, two_users):
        assert not tenancy.user_token_store(uid).load("oura")

    # Another user cannot finish it with their own token, nor can another session of the same user.
    r = web.post("/api/v1/connections/oura/finish", headers=b, json={"code": "the-code", "state": state})
    assert r.status_code == 400 and r.json["error"]["code"] == "invalid_state"
    r = web.post("/api/v1/connections/oura/finish", headers=_h(_token(1)["access"]), json={"code": "the-code", "state": state})
    assert r.status_code == 400
    assert exchanged == [] and not tenancy.user_token_store(two_users).load("oura")

    # The starter finishes it, once.
    r = web.post("/api/v1/connections/oura/finish", headers=a, json={"code": "the-code", "state": state})
    assert r.status_code == 200 and len(exchanged) == 1
    assert web.get("/api/v1/connections", headers=a).json["connected"]["oura"] is True
    assert web.get("/api/v1/connections", headers=b).json["connected"]["oura"] is False
    r = web.post("/api/v1/connections/oura/finish", headers=a, json={"code": "the-code", "state": state})
    assert r.status_code == 400 and len(exchanged) == 1
    assert browser.get(f"/oauth/oura/callback?state={state}&code=c").status_code == 400  # used up


@pytest.fixture
def strava_on(monkeypatch):
    """Strava configured for owners and admins (the default until strava_open is set)."""
    from healthsync import config

    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_SECRET", "made-up-secret")
    config.get_settings.cache_clear()
    yield
    monkeypatch.undo()
    config.get_settings.cache_clear()


def test_strava_from_the_app_is_finished_by_the_starter(web, two_users, strava_on, monkeypatch):
    from healthsync.collectors import strava

    exchanged = []
    monkeypatch.setattr(strava, "exchange_code", lambda code, store: exchanged.append(code) or store.save(strava.TOKEN_NAME, {"access_token": "a"}))
    # b is a member, so open Strava to everyone for this test
    monkeypatch.setenv("HEALTHSYNC_STRAVA_OPEN", "true")
    from healthsync import config

    config.get_settings.cache_clear()
    a, b = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    url = web.post("/api/v1/connections/strava/start", headers=a).json["url"]
    state = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]

    browser = web.application.test_client()
    assert browser.get("/oauth/strava/callback?state=guess&code=c").status_code == 400
    back = browser.get(f"/oauth/strava/callback?state={state}&code=the-code")
    assert back.status_code == 302
    assert back.headers["Location"] == f"healthsync://strava/callback?code=the-code&state={state}"
    assert exchanged == []

    r = web.post("/api/v1/connections/strava/finish", headers=b, json={"code": "the-code", "state": state})
    assert r.status_code == 400 and r.json["error"]["code"] == "invalid_state"
    r = web.post("/api/v1/connections/strava/finish", headers=_h(_token(1)["access"]), json={"code": "the-code", "state": state})
    assert r.status_code == 400 and exchanged == []

    r = web.post("/api/v1/connections/strava/finish", headers=a, json={"code": "the-code", "state": state})
    assert r.status_code == 200 and exchanged == ["the-code"]
    assert r.json["message"] == "Strava connected. The first sync pulls your last 90 days."
    assert web.get("/api/v1/connections", headers=a).json["connected"]["strava"] is True
    assert web.get("/api/v1/connections", headers=b).json["connected"]["strava"] is False
    r = web.post("/api/v1/connections/strava/finish", headers=a, json={"code": "the-code", "state": state})
    assert r.status_code == 400 and len(exchanged) == 1
    assert browser.get(f"/oauth/strava/callback?state={state}&code=c").status_code == 400


def test_strava_hidden_until_configured_and_open(web, two_users, monkeypatch):
    from healthsync import config

    a, b = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    c = web.get("/api/v1/connections", headers=a).json
    assert c["strava_available"] is False and "strava" not in c["connected"]
    assert web.post("/api/v1/connections/strava/start", headers=a).status_code == 403
    assert web.delete("/api/v1/connections/strava", headers=a).status_code == 403

    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()
    ca, cb = (web.get("/api/v1/connections", headers=h).json for h in (a, b))
    assert ca["strava_available"] is True and ca["connected"]["strava"] is False
    assert cb["strava_available"] is False and "strava" not in cb["connected"]
    assert web.post("/api/v1/connections/strava/start", headers=a).status_code == 200
    r = web.post("/api/v1/connections/strava/start", headers=b)
    assert r.status_code == 403 and r.json["error"]["code"] == "forbidden"
    r = web.post("/api/v1/connections/strava/finish", headers=b, json={"code": "c", "state": "s"})
    assert r.status_code == 403

    monkeypatch.setenv("HEALTHSYNC_STRAVA_OPEN", "true")
    config.get_settings.cache_clear()
    assert web.get("/api/v1/connections", headers=b).json["strava_available"] is True
    assert web.post("/api/v1/connections/strava/start", headers=b).status_code == 200
    config.get_settings.cache_clear()


def test_disconnect_deletes_only_mine(web, two_users, strava_on, monkeypatch):
    import httpx

    from healthsync.collectors import strava
    from healthsync.db.models import RawRecord

    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(500)

    monkeypatch.setattr(strava, "_TRANSPORT", httpx.MockTransport(handler))
    for uid in (1, two_users):
        tenancy.user_token_store(uid).save("strava", {"access_token": f"tok{uid}", "refresh_token": "r", "expires_at": 9e9})
        with tenancy.as_user(uid), session_scope() as s:
            s.add(RawRecord(source="strava", kind="activity", record_id=f"x{uid}", day=datetime.now().date(), payload={"id": uid}))
    a = _h(_token(1)["access"])

    r = web.delete("/api/v1/connections/strava", headers=a)
    assert r.status_code == 200
    assert r.json["message"] == "Strava disconnected. Its workouts were removed from healthsync."
    assert calls == [strava.DEAUTHORIZE_URL]  # tried, and its failure changed nothing
    assert not tenancy.user_token_store(1).load("strava")
    assert tenancy.user_token_store(two_users).load("strava")
    with tenancy.unscoped(), session_scope() as s:
        left = [(r.user_id, r.record_id) for r in s.query(RawRecord).filter_by(source="strava")]
    assert left == [(two_users, f"x{two_users}")]


def test_disconnect_resets_sync_state_so_reconnect_is_a_first_sync(web, two_users, strava_on, monkeypatch):
    import httpx

    from healthsync.collectors import strava
    from healthsync.db.models import SyncState

    monkeypatch.setattr(strava, "_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    when = datetime.now()
    for uid in (1, two_users):
        tenancy.user_token_store(uid).save("strava", {"access_token": "t", "refresh_token": "r", "expires_at": 9e9})
        with tenancy.as_user(uid), session_scope() as s:
            s.add(SyncState(source="strava", last_success=when))
    assert web.delete("/api/v1/connections/strava", headers=_h(_token(1)["access"])).status_code == 200
    with tenancy.as_user(1), session_scope() as s:
        assert strava._is_first_sync(s) is True
        assert s.query(SyncState).filter_by(source="strava").count() == 0
        from healthsync import queries
        assert not [r for r in queries.sync_status(s) if r["source"] == "strava"]
    with tenancy.as_user(two_users), session_scope() as s:
        assert strava._is_first_sync(s) is False


def test_member_can_always_delete_their_strava_data(web, two_users, monkeypatch):
    from healthsync import config
    from healthsync.db.models import RawRecord

    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()  # configured, not open: a member is not offered Strava
    b = _h(_token(two_users)["access"])
    assert web.post("/api/v1/connections/strava/start", headers=b).status_code == 403
    tenancy.user_token_store(two_users).save("strava", {"access_token": "t", "refresh_token": "r", "expires_at": 9e9})
    with tenancy.as_user(two_users), session_scope() as s:
        s.add(RawRecord(source="strava", kind="activity", record_id="m1", day=datetime.now().date(), payload={"id": 1}))
    assert web.delete("/api/v1/connections/strava", headers=b).status_code == 200
    assert not tenancy.user_token_store(two_users).load("strava")
    with tenancy.unscoped(), session_scope() as s:
        assert s.query(RawRecord).filter_by(source="strava").count() == 0
    # With no token and not available, there is nothing to delete and the answer stays 403.
    assert web.delete("/api/v1/connections/strava", headers=b).status_code == 403
    config.get_settings.cache_clear()


def test_public_sign_up_reset_and_legal(web, monkeypatch):
    assert web.get("/api/v1/invites/nope").status_code == 410
    token = accounts.create_invite(1, "pat@example.com")
    info = web.get(f"/api/v1/invites/{token}").json
    assert info["email"] == "pat@example.com" and info["email_locked"] is True and info["inviter"] == "Test Owner"
    body = {"name": "Pat", "password": "pat's long password", "password_again": "pat's long password",
            "accept_terms": False}
    assert web.post(f"/api/v1/invites/{token}/accept", json=body).status_code == 400
    r = web.post(f"/api/v1/invites/{token}/accept", json={**body, "accept_terms": True})
    assert r.status_code == 201 and r.json["email"] == "pat@example.com"
    assert web.post(f"/api/v1/invites/{token}/accept", json={**body, "accept_terms": True}).status_code == 410

    assert web.post("/api/v1/password/forgot", json={"email": "pat@example.com"}).status_code == 202
    reset = accounts.create_reset(accounts.find("pat@example.com").id)
    assert web.get(f"/api/v1/password/reset/{reset}").json == {"email": "pat@example.com"}
    r = web.post(f"/api/v1/password/reset/{reset}", json={"password": "a different password", "password_again": "nope"})
    assert r.status_code == 400
    r = web.post(f"/api/v1/password/reset/{reset}", json={"password": "a different password", "password_again": "a different password"})
    assert r.status_code == 200 and accounts.authenticate("pat@example.com", "a different password")
    assert web.get(f"/api/v1/password/reset/{reset}").status_code == 410

    legal = web.get("/api/v1/legal").json
    assert legal["terms"] and legal["privacy"] and legal["disclaimer_short"]
    cfg = web.get("/api/v1/auth/config").json
    assert cfg["client_id"] == APP_CLIENT_ID and cfg["resource"] == "https://health.test/api/v1" and APP_REDIRECT in cfg["redirect_uris"]


def test_unknown_paths_are_json(web, db):
    for path in ("/api/v1/nope", "/api/v1", "/api/v1/"):
        r = web.get(path)
        assert r.status_code == 404 and r.json["error"]["code"] == "not_found"


def test_cors_only_for_local_development(web, db):
    pre = web.options("/api/v1/me", headers={"Origin": "http://localhost:8081", "Access-Control-Request-Method": "GET"})
    assert pre.status_code == 200 and pre.headers["Access-Control-Allow-Origin"] == "http://localhost:8081"
    assert "Authorization" in pre.headers["Access-Control-Allow-Headers"]
    other = web.options("/api/v1/me", headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "GET"})
    assert "Access-Control-Allow-Origin" not in other.headers
    assert "Access-Control-Allow-Origin" not in web.get("/", headers={"Origin": "http://localhost:8081"}).headers


def test_openapi_committed_matches_code(web):
    from healthsync.web.api import openapi_text

    committed = Path(__file__).resolve().parent.parent / "apps" / "api" / "openapi.json"
    assert committed.read_text() == openapi_text(), "Run `healthsync openapi` and commit apps/api/openapi.json."
    served = web.get("/api/v1/openapi.json")
    assert served.status_code == 200 and served.json["openapi"] == "3.1.0"
    assert "/api/v1/me" in served.json["paths"] and served.json["paths"]["/api/v1/me"]["get"]["security"]


def test_schedules_crud_status_and_dashboard(web, two_users):
    h = _h(_token(1)["access"])
    assert web.get("/api/v1/dashboard", headers=h).json["next_dose"] is None
    assert web.get("/api/v1/doses/status", headers=h).json["schedules"] == []
    body = {"drug": "ExampleMed", "pattern": "weekly", "weekday": 6, "time_of_day": "08:00", "dose_mg": 2.5,
            "remind_before": [720, 60]}
    r = web.post("/api/v1/schedules", headers=h, json=body)
    assert r.status_code == 201, r.json
    sid = r.json["id"]
    assert r.json["drug"] == "examplemed" and r.json["show_name"] is False and r.json["overdue_after_hours"] == 4
    assert r.json["description"] == "Every Sunday at 8:00 am"
    dup = web.post("/api/v1/schedules", headers=h, json=body)
    assert dup.status_code == 400 and "already has a schedule" in dup.json["error"]["message"]
    assert web.post("/api/v1/schedules", headers=h, json={**body, "drug": "x", "pattern": "hourly"}).status_code == 400
    assert web.post("/api/v1/schedules", headers=h, json={**body, "drug": "x", "time_of_day": "8am"}).status_code == 400
    no_day = web.post("/api/v1/schedules", headers=h, json={"drug": "x", "pattern": "weekly", "time_of_day": "08:00"})
    assert no_day.status_code == 400 and "weekday" in no_day.json["error"]["message"]

    status = web.get("/api/v1/doses/status", headers=h).json
    row = status["schedules"][0]
    assert row["drug"] == "examplemed" and row["last_dose"] and row["state"] in ("ok", "due", "overdue")
    assert row["since_text"].startswith("Last dose 1 day") and row["reminders"]
    assert all("examplemed" not in r["body"] for r in row["reminders"])
    nd = web.get("/api/v1/dashboard", headers=h).json["next_dose"]
    assert nd["id"] == sid and nd["next_due"] == row["next_due"]

    p = web.patch(f"/api/v1/schedules/{sid}", headers=h, json={"pattern": "every_n_days", "every_n_days": 3,
                                                               "show_name": True, "overdue_after_hours": None})
    assert p.status_code == 200 and p.json["weekday"] is None and p.json["overdue_after_hours"] is None
    named = web.get("/api/v1/doses/status", headers=h).json["schedules"][0]["reminders"]
    assert any("examplemed" in r["body"] for r in named) and all(r["kind"] != "overdue" for r in named)
    assert web.patch("/api/v1/schedules/999", headers=h, json={"active": False}).status_code == 404
    assert web.patch(f"/api/v1/schedules/{sid}", headers=h, json={"bogus": 1}).status_code == 400
    assert web.patch(f"/api/v1/schedules/{sid}", headers=h, json={"active": False}).json["active"] is False
    assert web.get("/api/v1/doses/status", headers=h).json["schedules"] == []
    assert web.get("/api/v1/schedules", headers=h).json[0]["id"] == sid

    # Another person sees, changes and deletes none of it.
    other = _h(_token(two_users)["access"])
    assert web.get("/api/v1/schedules", headers=other).json == []
    assert web.patch(f"/api/v1/schedules/{sid}", headers=other, json={"active": True}).status_code == 404
    assert web.delete(f"/api/v1/schedules/{sid}", headers=other).status_code == 404
    mine = web.post("/api/v1/schedules", headers=other, json=body)
    assert mine.status_code == 201  # the same drug name is fine for another person

    assert web.delete(f"/api/v1/schedules/{sid}", headers=h).status_code == 200
    assert web.get("/api/v1/schedules", headers=h).json == []
    assert web.delete(f"/api/v1/schedules/{sid}", headers=h).status_code == 404
    assert web.get("/api/v1/doses?drug=examplemed", headers=h).json  # doses are kept


def test_schedule_suggestions(web, db):
    h = _h(_token(1)["access"])
    start = datetime.now().replace(hour=21, minute=0, second=0, microsecond=0) - timedelta(days=30)
    with session_scope() as s:
        for i in range(4):
            s.add(MedicationDose(drug="examplemed", ts=start + timedelta(days=7 * i), dose_mg=1.0, source="test"))
    out = web.get("/api/v1/schedules/suggestions", headers=h).json
    assert out[0]["drug"] == "examplemed" and out[0]["pattern"] == "weekly" and out[0]["time_of_day"] == "21:00"
    assert out[0]["weekday"] == start.weekday() and out[0]["scheduled"] is False


def test_dose_timezone_description_names_the_dose():
    from healthsync.web.api import DoseIn

    text = DoseIn.model_json_schema()["properties"]["timezone"]["description"]
    assert "the dose is saved" in text and "meal" not in text


def test_setup_endpoints_and_me(web, two_users):
    a, b = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    r = web.get("/api/v1/setup", headers=a)
    assert r.status_code == 200 and [i["key"] for i in r.json["items"]] == ["profile", "source", "phone", "claude"]
    assert r.json["done"] is False and web.get("/api/v1/me", headers=a).json["setup_done"] is False
    r = web.post("/api/v1/setup", headers=a, json={"done": True})
    assert r.status_code == 200 and r.json["done"] is True and r.json["card_hidden"] is False
    assert web.get("/api/v1/me", headers=a).json["setup_done"] is True
    r = web.post("/api/v1/setup", headers=a, json={"card_hidden": True})
    assert r.json["card_hidden"] is True and r.json["done"] is True
    # Another person's state is their own.
    assert web.get("/api/v1/setup", headers=b).json["done"] is False
    assert web.get("/api/v1/me", headers=b).json["setup_done"] is False
    assert web.post("/api/v1/setup", headers=a, json={"nope": 1}).status_code == 400
    assert web.get("/api/v1/setup").status_code == 401


def test_admin_passkey_help(web, two_users, monkeypatch):
    from healthsync import mailer
    from healthsync.db.models import Passkey, User

    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append(to) or True)
    mine, theirs = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    with tenancy.unscoped(), session_scope() as s:
        s.add(Passkey(user_id=two_users, credential_id="cred-abc-secret", public_key=b"pubkey-secret", name="Key"))
        s.add(Passkey(user_id=1, credential_id="cred-own", public_key=b"own", name="Mine"))
        s.get(User, two_users).password_signin = False
    users = {u["id"]: u for u in web.get("/api/v1/admin/users", headers=mine).json}
    assert users[two_users]["passkeys"] == 1 and users[two_users]["password_signin"] is False
    assert users[1]["passkeys"] == 1 and users[1]["password_signin"] is True
    assert "secret" not in json.dumps(users) and "pubkey" not in json.dumps(users)
    # A member gets 403 on both, and nothing changes.
    for path in (f"/api/v1/admin/users/{two_users}/passkeys/remove", f"/api/v1/admin/users/{two_users}/password-signin",
                 "/api/v1/admin/users/1/passkeys/remove", "/api/v1/admin/users/1/password-signin"):
        assert web.post(path, headers=theirs).status_code == 403
    assert sent == []
    r = web.post(f"/api/v1/admin/users/{two_users}/password-signin", headers=mine)
    assert r.status_code == 200 and accounts.get(two_users).password_signin is True
    r = web.post(f"/api/v1/admin/users/{two_users}/passkeys/remove", headers=mine)
    assert r.status_code == 200 and "secret" not in json.dumps(r.json) and "1 passkey" in r.json["message"]
    users = {u["id"]: u for u in web.get("/api/v1/admin/users", headers=mine).json}
    assert users[two_users]["passkeys"] == 0 and users[1]["passkeys"] == 1
    assert web.post("/api/v1/admin/users/1/passkeys/remove", headers=mine).status_code == 403  # not on themselves
    assert web.post("/api/v1/admin/users/nope/passkeys/remove", headers=mine).status_code == 404
    events = web.get("/api/v1/admin/events", headers=mine).json
    assert {"passkeys removed", "password sign-in on"} <= {e["action"] for e in events}
    assert sent == [OTHER_EMAIL, OTHER_EMAIL]


# ---------------------------------------------------------------- saved meals


def _bowl(kcal=150.0):
    return [{"food": "Greek yogurt", "amount": "1 cup", "kcal": kcal, "carbs_g": 9, "protein_g": 15, "fat_g": 4, "fiber_g": 0},
            {"food": "Chia seeds", "amount": "1 tbsp", "kcal": 60, "carbs_g": 5, "protein_g": 2, "fat_g": 4, "fiber_g": 4}]


def test_saved_meals_list_hide_and_log_again(web, two_users, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    h, other = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    when = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT08:00")
    first = web.post("/api/v1/meals", headers=h, json={"description": "Yogurt bowl", "when": when, "foods": _bowl()}).json["meal"]
    with tenancy.as_user(1), session_scope() as s:
        s.get(HealthEvent, first["id"]).food_tags = ["yogurt bowl"]

    got = web.get("/api/v1/meals/saved", headers=h)
    assert got.status_code == 200
    (entry,) = got.json["meals"]
    assert (entry["meal_id"], entry["description"], entry["count"], entry["group"]) == (first["id"], "Yogurt bowl", 1, "breakfast")
    assert entry["foods"][0]["food"] == "Greek yogurt" and got.json["group_now"] in ("breakfast", "lunch", "snack", "dinner")
    assert web.get("/api/v1/meals/saved", headers=other).json["meals"] == []
    assert web.get("/api/v1/meals/saved").status_code == 401

    again = web.post("/api/v1/meals", headers=h, json={"description": "Yogurt bowl", "foods": _bowl(), "from_meal": first["id"]}).json
    assert again["logged"]
    with tenancy.as_user(1), session_scope() as s:
        assert s.get(HealthEvent, again["meal"]["id"]).food_tags == ["yogurt bowl"]
    assert web.get("/api/v1/meals/saved", headers=h).json["meals"][0]["count"] == 2

    key = entry["key"]
    hidden = web.post("/api/v1/meals/saved/hide", headers=h, json={"key": key}).json
    assert hidden["meals"] == [] and [m["key"] for m in hidden["hidden"]] == [key]
    shown = web.post("/api/v1/meals/saved/unhide", headers=h, json={"key": key}).json
    assert [m["key"] for m in shown["meals"]] == [key] and shown["hidden"] == []
    for bad in ("nothex", "a" * 63, "A" * 64):
        assert web.post("/api/v1/meals/saved/hide", headers=h, json={"key": bad}).status_code == 400


def test_from_meal_of_another_user_copies_nothing(web, two_users, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    h, other = _h(_token(1)["access"]), _h(_token(two_users)["access"])
    mine = web.post("/api/v1/meals", headers=h, json={"description": "Yogurt bowl", "foods": _bowl(),
                                                       "when": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT08:00")}).json["meal"]
    with tenancy.as_user(1), session_scope() as s:
        s.get(HealthEvent, mine["id"]).food_tags = ["private tag"]
    theirs = web.post("/api/v1/meals", headers=other, json={"description": "Yogurt bowl", "foods": _bowl(), "from_meal": mine["id"]}).json
    assert theirs["logged"]
    with tenancy.as_user(two_users), session_scope() as s:
        assert s.get(HealthEvent, theirs["meal"]["id"]).food_tags is None


def _fake_libre_start(email, password, store, transport=None):
    from healthsync.collectors import libre

    if password == "wrong":
        raise libre.LoginError(libre.WRONG_PASSWORD)
    store.save(libre.TOKEN_NAME, {"token": "made-up", "expires": None, "account_id": "a", "patient_id": "p",
                                  "region": None, "saved_at": "2026-12-24T00:00:00+00:00"})


def test_libre_connect_and_disconnect(web, two_users, monkeypatch):
    from healthsync import connections
    from healthsync.collectors import libre

    monkeypatch.setattr(libre, "start_login", _fake_libre_start)
    started = []
    monkeypatch.setattr(connections.jobs, "start_first_sync", started.append)
    h = _h(_token(1)["access"])
    r = web.post("/api/v1/connections/libre/start", headers=h, json={"email": "a@example.com", "password": "wrong"})
    assert r.status_code == 400 and r.json["error"] == {"code": "libre_login_failed", "message": libre.WRONG_PASSWORD}
    r = web.post("/api/v1/connections/libre/start", headers=h, json={"email": "a@example.com", "password": "pw"})
    assert r.status_code == 200 and r.json["message"] == connections.LIBRE_CONNECTED and started == ["libre"]
    c = web.get("/api/v1/connections", headers=h).json
    assert c["connected"]["libre"] is True
    assert c["libre_guide"]["steps"][0].startswith("Install LibreLinkUp") and len(c["libre_guide"]["steps"]) == 5
    assert any("only you" in n for n in c["libre_guide"]["notes"])
    # The other user's sign-in and disconnect never touch user 1's ticket.
    h2 = _h(_token(two_users)["access"])
    assert web.get("/api/v1/connections", headers=h2).json["connected"]["libre"] is False
    assert web.delete("/api/v1/connections/libre", headers=h2).status_code == 200
    assert web.get("/api/v1/connections", headers=h).json["connected"]["libre"] is True
    r = web.delete("/api/v1/connections/libre", headers=h)
    assert r.status_code == 200 and r.json["message"] == connections.LIBRE_DISCONNECTED
    assert web.get("/api/v1/connections", headers=h).json["connected"]["libre"] is False
