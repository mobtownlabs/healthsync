import base64
import hashlib
import json
import secrets
import urllib.parse
from datetime import datetime, timedelta

import pytest
from starlette.testclient import TestClient

from healthsync import config
from healthsync.config import get_settings
from healthsync.security import hash_passphrase
from tests.conftest import TEST_PASSWORD as PASS

REDIRECT = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_OWNER_PASSPHRASE_HASH", hash_passphrase(PASS))
    config.get_settings.cache_clear()
    from healthsync.db.models import GlucoseReading, session_scope

    now = datetime.now().replace(second=0, microsecond=0)
    with session_scope() as s:
        for i in range(48):
            s.add(GlucoseReading(ts=now - timedelta(minutes=5 * i), mg_dl=100 + i % 10, device="test", source="test"))
    from healthsync.mcp_server.app import build_server
    from healthsync.security import throttle

    throttle.failures.clear()
    # These tests cover the password path; the passkey offer it can show has its own tests (test_mcp_passkeys.py).
    from healthsync import accounts

    accounts.hide_passkey_offer(1)
    app = build_server().streamable_http_app(host="0.0.0.0")
    with TestClient(app, base_url="https://health.test") as c:
        yield c


def _register(c):
    r = c.post(
        "/register",
        json={
            "redirect_uris": [REDIRECT],
            "client_name": "Claude",
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def _authorize(c, client_id, passphrase):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = c.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "scope": "health",
            "resource": "https://health.test/mcp",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, r.text
    login = urllib.parse.urlparse(r.headers["location"])
    assert login.path == "/mcp-login"
    r = c.post(f"/mcp-login?{login.query}", data={"email": "owner@example.com", "password": passphrase}, follow_redirects=False)
    return r, verifier


def test_unregistered_redirect_refused(client):
    r = client.post("/register", json={"redirect_uris": ["https://evil.test/cb"], "token_endpoint_auth_method": "none"})
    assert r.status_code == 400


def test_wrong_passphrase_gets_no_code(client):
    r, _ = _authorize(client, _register(client), "wrong")
    assert r.status_code == 200 and "do not match" in r.text
    assert "HIPAA" in r.text and "/disclaimer" in r.text and "/terms" in r.text and "/privacy" in r.text


def test_full_flow_and_tool_call(client, monkeypatch):
    client_id = _register(client)
    r, verifier = _authorize(client, client_id, PASS)
    assert r.status_code == 302
    back = urllib.parse.urlparse(r.headers["location"])
    q = urllib.parse.parse_qs(back.query)
    assert back.geturl().startswith(REDIRECT) and q["state"] == ["xyz"]
    tok = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": q["code"][0],
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": "https://health.test/mcp",
        },
    )
    assert tok.status_code == 200, tok.text
    access = tok.json()["access_token"]
    # The code is single use.
    again = client.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": REDIRECT, "client_id": client_id, "code_verifier": verifier})
    assert again.status_code == 400

    h = {"Authorization": f"Bearer {access}", "Accept": "application/json, text/event-stream"}
    init = client.post(
        "/mcp",
        headers=h,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
    )
    assert init.status_code == 200, init.text
    sid = init.headers.get("mcp-session-id")
    if sid:
        h["mcp-session-id"] = sid
    client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    call = client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "glucose_summary", "arguments": {}}})
    assert call.status_code == 200, call.text
    body = call.text
    if body.startswith("event:") or "data:" in body:
        body = [line[5:] for line in body.splitlines() if line.startswith("data:")][-1]
    result = json.loads(body)["result"]
    assert not result.get("isError"), result
    assert "mean_mg_dl" in json.dumps(result)

    ids = iter(range(10, 100))

    def tool(name, arguments):
        r = client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": next(ids), "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        assert r.status_code == 200, r.text
        text = r.text
        if text.startswith("event:") or "data:" in text:
            text = [line[5:] for line in text.splitlines() if line.startswith("data:")][-1]
        res = json.loads(text)["result"]
        assert not res.get("isError"), res
        return " ".join(c.get("text", "") for c in res["content"])

    assert json.loads(tool("log_dose", {"drug": " ExampleMed ", "when": "2026-12-01T08:00", "dose_mg": 5}))["logged"] is True
    second = json.loads(tool("log_dose", {"drug": "examplemed", "when": "2026-12-01T10:00"}))
    assert second["duplicate"] is True and "already logged" in second["message"]
    assert "recent_uploads" in tool("sync_status", {})
    tool("upload_history", {})

    assert "add_lab_results" in tool("lab_import_guide", {})
    rows = [{"collected": "2025-03-14", "test": "Lipid panel", "analyte": "LDL", "value": "128", "units": "mg/dL", "flag": "H"},
            {"collected": "nope", "analyte": "TSH", "value": "1.7"}]
    dry = json.loads(tool("add_lab_results", {"results": rows, "dry_run": True}))
    assert dry["added"] == 1 and dry["rejected"][0]["row"] == 1
    real = json.loads(tool("add_lab_results", {"results": rows}))
    assert real["added"] == 1 and real["renamed_to_standard"] == ["LDL cholesterol"]
    log = tool("upload_history", {})
    assert "labs_mcp" in log and "1 lab result added" in log
    bp = json.loads(tool("add_blood_pressure", {"readings": [{"when": "2026-11-20T07:30", "systolic": 124, "diastolic": 79, "pulse": 56}]}))
    assert bp["added"] == 1
    assert "124" in tool("blood_pressure", {"start": "2026-11-01", "end": "2026-11-30"})
    trends = json.loads(tool("meal_trends", {"period": "day"}))
    assert "logged" in trends["note"] and trends["rows"] == []

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    meal = json.loads(tool("log_meal", {"description": " Lentil soup ", "when": "2026-12-01T12:30"}))
    assert meal["logged"] and meal["meal"]["description"] == "Lentil soup" and meal["meal"]["source"] == "mcp"
    assert json.loads(tool("log_meal", {"description": "Lentil soup", "when": "2026-12-01T12:31"}))["duplicate"]
    assert "Describe" in json.loads(tool("log_meal", {"description": " "}))["error"]

    meal_id = meal["meal"]["id"]
    changed = json.loads(tool("change_meal", {"meal_id": meal_id, "carbs_g": 30}))
    assert changed["changed"] and changed["meal"]["carbs_g"] == 30 and changed["meal"]["description"] == "Lentil soup"
    changed = json.loads(tool("change_meal", {"meal_id": meal_id, "when": "2026-12-01T13:00"}))
    assert changed["meal"]["ts"] == "2026-12-01T13:00" and changed["meal"]["carbs_g"] == 30
    changed = json.loads(tool("change_meal", {"meal_id": meal_id, "clear_carbs": True}))
    assert changed["meal"]["carbs_g"] is None
    for bad, why in [({}, "Say what to change"), ({"carbs_g": 5, "clear_carbs": True}, "not both"),
                     ({"description": " "}, "Describe"), ({"when": "yesterday"}, "ISO")]:
        refused = json.loads(tool("change_meal", {"meal_id": meal_id, **bad}))
        assert refused["changed"] is False and why in refused["error"]
    for missing in (999999, 10**12, -1):
        assert json.loads(tool("change_meal", {"meal_id": missing, "description": "x"}))["error"].startswith("No such meal")
        assert json.loads(tool("delete_meal", {"meal_id": missing}))["error"].startswith("No such meal")
    extra = json.loads(tool("log_meal", {"description": "Pear", "when": "2026-12-01T16:00"}))["meal"]["id"]
    gone = json.loads(tool("delete_meal", {"meal_id": extra}))
    assert gone == {"deleted": True, "message": "Meal deleted."}
    assert json.loads(tool("delete_meal", {"meal_id": extra}))["deleted"] is False

    span = {"start": "2026-12-01", "end": "2026-12-01"}
    assert "Pear" not in tool("meal_responses", {**span, "without_glucose": True})
    assert "Lentil" not in tool("meal_responses", span)
    assert "Lentil soup" in tool("meal_responses", {**span, "without_glucose": True, "sort": "rise"})
    tools = client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}}).text
    listed = json.loads([line[5:] for line in tools.splitlines() if line.startswith("data:")][-1] if "data:" in tools else tools)
    log_meal, log_dose = (next(t for t in listed["result"]["tools"] if t["name"] == n) for n in ("log_meal", "log_dose"))
    assert log_meal["annotations"] == log_dose["annotations"]
    assert "photo" in log_meal["description"] and "never receives or stores" in log_meal["description"]
    assert "change_meal" in log_meal["description"] and "website or app" not in log_meal["description"]
    change_meal, delete_meal = (next(t for t in listed["result"]["tools"] if t["name"] == n) for n in ("change_meal", "delete_meal"))
    assert all(t["annotations"]["destructiveHint"] and not t["annotations"]["readOnlyHint"] for t in (change_meal, delete_meal))


def test_readonly_sql_guard(db):
    from healthsync.mcp_server.app import run_readonly_sql

    assert "error" in run_readonly_sql("DELETE FROM glucose_readings")
    assert "error" in run_readonly_sql("select 1; drop table x")
    assert "error" in run_readonly_sql("select * from oauth_grants")
    assert run_readonly_sql("select 1 as one")["rows"] == [{"one": 1}]


def test_a_request_completes_once_even_when_two_race(client):
    """Two completions of one sign-in request at the same moment: only the one whose delete removed
    the pending request gets a code."""
    import asyncio

    from mcp.server.auth.provider import AuthorizeError

    from healthsync.mcp_server import oauth

    client_id = _register(client)
    provider = oauth.OwnerOAuthProvider()
    info = asyncio.run(provider.get_client(client_id))
    from mcp.server.auth.provider import AuthorizationParams

    params = AuthorizationParams(state="s", scopes=["health"], code_challenge="x" * 43, redirect_uri=REDIRECT,
                                 redirect_uri_provided_explicitly=True, resource="https://health.test/mcp")
    login = asyncio.run(provider.authorize(info, params))
    request_id = urllib.parse.parse_qs(urllib.parse.urlparse(login).query)["request"][0]
    seen = oauth._get("pending", request_id)
    assert provider.complete_authorization(request_id, 1).startswith(REDIRECT)
    # The second caller read the pending row before the first one deleted it.
    real_get = oauth._get
    oauth._get = lambda kind, secret: seen if kind == "pending" else real_get(kind, secret)
    try:
        with pytest.raises(AuthorizeError):
            provider.complete_authorization(request_id, 1)
    finally:
        oauth._get = real_get


@pytest.mark.parametrize("uri", [
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://grok.com/connectors-oauth-exchange-code/",
    "https://agent.meta.ai/api/hatch/oauth/callback",
])
def test_other_assistants_may_register(client, uri):
    r = client.post("/register", json={"redirect_uris": [uri], "token_endpoint_auth_method": "none"})
    assert r.status_code == 201, r.text


def test_gemini_registers_all_its_addresses_at_once(client):
    gid = "user_bound_custom-mcp-557a97d817c3bb7ec9d8d287"
    uris = [f"https://{h}.googleusercontent.com/{p}/{gid}" for h in ("oauth-redirect", "oauth-redirect-sandbox",
                                                                     "oauth-redirect-test") for p in ("r", "a")]
    r = client.post("/register", json={"redirect_uris": uris, "token_endpoint_auth_method": "client_secret_basic"})
    assert r.status_code == 201, r.text


def test_refused_address_is_logged_without_its_path(client, caplog):
    with caplog.at_level("WARNING"):
        client.post("/register", json={"redirect_uris": ["https://new-assistant.test/cb/secret-id"],
                                       "token_endpoint_auth_method": "none"})
    assert "new-assistant.test" in caplog.text and "secret-id" not in caplog.text


def test_sign_in_page_names_the_assistant(client):
    r = client.post("/register", json={"redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
                                       "token_endpoint_auth_method": "none"})
    cid = r.json()["client_id"]
    r = client.get("/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
        "code_challenge": "x" * 43, "code_challenge_method": "S256", "state": "s", "resource": "https://health.test/mcp"},
        follow_redirects=False)
    assert r.status_code == 302, r.text
    page = client.get(r.headers["location"].replace("https://health.test", ""))
    assert "Connect ChatGPT to your health data" in page.text
