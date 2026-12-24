import io

import pytest

from healthsync import config
from tests.conftest import TEST_EMAIL, TEST_PASSWORD

PASS = TEST_PASSWORD
LOGIN = {"email": TEST_EMAIL, "password": TEST_PASSWORD}


def _csrf(client):
    with client.session_transaction() as s:
        return s["csrf"]


def login(client, password=TEST_PASSWORD, email=TEST_EMAIL):
    """Sign in the way a browser does: read the CSRF token from the form itself, then post it."""
    import re

    page = client.get("/login").text
    token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    assert token, "the login form has no CSRF token"
    return client.post("/login", data={"email": email, "password": password, "csrf": token})


def test_requires_login(web):
    assert web.get("/").status_code == 302
    assert web.get("/healthz").data == b"ok"


def test_login_and_log_dose(web):
    assert web.post("/login", data=LOGIN).status_code == 400  # no CSRF token
    assert login(web, password="nope").status_code == 200
    r = login(web)
    assert r.status_code == 302
    web.get("/dose")
    r = web.post("/dose", data={"csrf": _csrf(web), "drug": "ExampleMed", "dose_mg": "10", "when": "2026-12-01T08:00"})
    assert r.status_code == 302
    assert b"examplemed" in web.get("/dose").data


def test_post_without_csrf_rejected(web):
    login(web)
    assert web.post("/dose", data={"drug": "x", "when": "2026-12-01T08:00"}).status_code == 400


def test_lab_upload(web):
    login(web)
    web.get("/upload")
    csv = b"collected,test,analyte,value,units\n2026-07-09,Lipid panel,LDL,100,mg/dL\n"
    r = web.post(
        "/upload",
        data={"csrf": _csrf(web), "kind": "labs_csv", "file": (io.BytesIO(csv), "labs.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Read 1 lab result:" in r.data


def test_instructions_name_no_one(monkeypatch):
    """The MCP instructions are shared by every user, so they carry no personal details.
    Each user's details come from the my_profile tool."""
    from healthsync.config import Settings
    from healthsync.mcp_server.app import instructions

    text = instructions(Settings(owner_name="Pat Example", medications="ExampleMed"))
    assert "Pat Example" not in text and "ExampleMed" not in text and "my_profile" in text


def test_schedule_and_local_times(monkeypatch):
    from datetime import datetime, timezone

    from healthsync import timefmt

    monkeypatch.setenv("HEALTHSYNC_TIMEZONE", "America/New_York")
    monkeypatch.setenv("HEALTHSYNC_SYNC_TIMES", "20:00, 08:00, bogus")
    config.get_settings.cache_clear()
    assert [t.hour for t in timefmt.sync_times()] == [8, 20]
    assert timefmt.schedule_text() == "8:00 am, 8:00 pm (America/New_York)"
    nxt = timefmt.next_sync()
    assert nxt > timefmt.now_local() and nxt.hour in (8, 20)
    # A UTC timestamp shows in local time; a wall-clock reading is not shifted.
    assert timefmt.fmt(datetime(2026, 12, 6, 13, 0, tzinfo=timezone.utc), with_ago=False) == "Dec 6, 8:00 am"
    assert timefmt.fmt_wall(datetime(2026, 12, 6, 13, 0), with_ago=False) == "Dec 6, 1:00 pm"


def test_pages_explain_sources(web):
    from datetime import datetime, timezone

    from healthsync.db.models import SyncState, session_scope

    login(web)
    with session_scope() as s:
        s.add(SyncState(source="garmin_bp", last_success=datetime.now(timezone.utc), last_error="Token is not active"))
    home = web.get("/").data
    assert b"Garmin blood pressure" in home and b"Sign in again" in home and b"Next sync" in home
    from healthsync.tenancy import user_token_store

    user_token_store().save("garmin_connect", {"tokens": "{}"})
    conn = web.get("/connections").data
    assert b"Garmin blood pressure" in conn and b"/mcp" in conn and b"docker run" not in conn
    assert b"light error" in conn and b"Needs fixing" in conn and b"Garmin password" in conn
    up = web.get("/upload").data
    assert b"Clarity CSV export" in up and b"Blood pressure" in up and b"Recent uploads" in up
    assert b"<label>Medication" in web.get("/dose").data


def test_connection_lights():
    from datetime import datetime, timedelta, timezone

    from healthsync.queries import connection_health

    now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    recent = {"last_success": (now - timedelta(hours=3)).isoformat(), "last_error": None}
    old = {"last_success": (now - timedelta(days=2)).isoformat(), "last_error": None}
    assert connection_health(recent, True, now)["level"] == "ok"
    assert connection_health(old, True, now)["level"] == "stale"
    assert connection_health({**recent, "last_error": "401"}, True, now)["level"] == "error"
    assert connection_health(None, True, now)["level"] == "stale"
    assert connection_health(recent, False, now)["level"] == "off"


class FakeGarmin:
    """Stands in for garminconnect.Garmin: asks for a code unless the password is "nocode"."""

    def __init__(self, email=None, password=None, return_on_mfa=False):
        self.password = password
        self.client = type("C", (), {"dumps": lambda self: '{"di_token": "t"}'})()

    def login(self):
        if self.password == "wrong":
            raise type("GarminConnectAuthenticationError", (Exception,), {})("401 for user")
        return (None, None) if self.password == "nocode" else ("needs_mfa", {"cookies": ["c"]})

    def resume_login(self, state, code):
        if code != "123456":
            raise type("GarminConnectAuthenticationError", (Exception,), {})("bad code")
        return ("ok", None)


def test_garmin_sign_in_with_code(web, monkeypatch):
    from healthsync.collectors import garmin_bp
    from healthsync.tenancy import user_token_store

    real_start, real_finish = garmin_bp.start_login, garmin_bp.finish_login
    monkeypatch.setattr(garmin_bp, "start_login", lambda e, p, st: real_start(e, p, st, factory=FakeGarmin))
    monkeypatch.setattr(garmin_bp, "finish_login", lambda c, st: real_finish(c, st, factory=FakeGarmin))
    login(web)
    web.get("/connections")
    csrf = _csrf(web)
    r = web.post("/connections/garmin-bp", data={"csrf": csrf, "email": "a@example.com", "password": "wrong"}, follow_redirects=True)
    assert b"did not accept" in r.data and b"401 for user" not in r.data
    r = web.post("/connections/garmin-bp", data={"csrf": csrf, "email": "a@example.com", "password": "pw"}, follow_redirects=True)
    assert b"One-time code" in r.data
    store = user_token_store()
    assert "pw" not in str(store.load(garmin_bp.PENDING_NAME))  # the password is never kept
    r = web.post("/connections/garmin-bp", data={"csrf": csrf, "code": "123456"}, follow_redirects=True)
    assert b"Signed in to Garmin Connect" in r.data
    assert store.load(garmin_bp.TOKEN_NAME) == {"tokens": '{"di_token": "t"}'}
    assert store.load(garmin_bp.PENDING_NAME) == {}  # the paused sign-in is used once
    # A code with no paused sign-in is refused.
    r = web.post("/connections/garmin-bp", data={"csrf": csrf, "code": "123456"}, follow_redirects=True)
    assert b"expired" in r.data


def test_ago_handles_future_times():
    from datetime import timedelta

    from healthsync import timefmt

    assert timefmt.ago(timefmt.now_local() + timedelta(hours=7)) == "in 7 hours"
    assert timefmt.ago(timefmt.now_local() - timedelta(minutes=10)) == "10 minutes ago"


def test_copyright_on_every_page(web):
    assert "Green Mountain Systems AI Inc." in web.get("/login").text
    login(web)
    for path in ("/", "/connections", "/profile", "/charts/glucose"):
        assert "Green Mountain Systems AI Inc." in web.get(path).text, path
    missing = web.get("/no-such-page")
    assert missing.status_code == 404 and "Green Mountain Systems AI Inc." in missing.text
    assert web.post("/dose", data={}).status_code == 400  # expired form, still the site's page


def _strava_state(web):
    from urllib.parse import parse_qs, urlparse

    r = web.get("/oauth/strava/start")
    assert r.status_code == 302
    return parse_qs(urlparse(r.headers["Location"]).query)["state"][0]


def test_strava_web_flow_stores_tokens(web, monkeypatch):
    from healthsync.collectors import strava

    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()
    try:
        login(web)
        got = []
        monkeypatch.setattr(strava, "exchange_code", lambda code, store: got.append(code) or store.save(strava.TOKEN_NAME, {"access_token": "a"}))
        r = web.get("/oauth/strava/start")
        assert r.headers["Location"].startswith("https://www.strava.com/oauth/authorize?")
        state = _strava_state(web)
        r = web.get(f"/oauth/strava/callback?state={state}&code=abc")
        assert r.status_code == 302 and "/connections" in r.headers["Location"]
        assert got == ["abc"]
        page = web.get("/connections").text
        assert "Strava connected. The first sync pulls your last 90 days." in page
        assert "Powered by Strava" in page
        web.post("/connections/strava/disconnect", data={"csrf": _csrf(web)})
        assert "Strava disconnected." in web.get("/connections").text
    finally:
        config.get_settings.cache_clear()


def test_strava_callback_refused(web, monkeypatch):
    from healthsync import tenancy
    from healthsync.collectors import strava

    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()
    try:
        login(web)
        monkeypatch.setattr(strava, "exchange_code", lambda *a: pytest.fail("must not exchange"))
        state = _strava_state(web)
        r = web.get(f"/oauth/strava/callback?state={state}&error=access_denied")
        assert r.status_code == 302 and "/connections" in r.headers["Location"]
        page = web.get("/connections").text
        assert ("Strava did not connect. Try again, or check that this Strava app may connect more athletes." in page)
        assert not tenancy.user_token_store(1).load("strava")
    finally:
        config.get_settings.cache_clear()


def test_strava_card_only_when_available(web, monkeypatch):
    login(web)
    assert "Connect with Strava" not in web.get("/connections").text
    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()
    try:
        assert "Connect with Strava" in web.get("/connections").text
    finally:
        config.get_settings.cache_clear()


def test_strava_card_for_a_connected_member_offers_only_disconnect(web, monkeypatch):
    from healthsync import accounts, tenancy
    from tests.conftest import TEST_PASSWORD

    member = accounts.create("sam@example.com", TEST_PASSWORD + " x", name="Sam")
    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "12345")
    config.get_settings.cache_clear()
    try:
        tenancy.user_token_store(member.id).save("strava", {"access_token": "t", "refresh_token": "r", "expires_at": 9e9})
        login(web, password=TEST_PASSWORD + " x", email="sam@example.com")
        page = web.get("/connections").text
        assert "Disconnect Strava" in page and "Powered by Strava" in page
        assert "Connect with Strava" not in page and "Reconnect Strava" not in page
    finally:
        config.get_settings.cache_clear()


def test_connections_page_guides_every_assistant(web):
    login(web)
    page = web.get("/connections").data.decode()
    assert "AI assistants" in page and "Not connected" in page
    for name in ("Claude", "ChatGPT", "Gemini", "Grok", "Meta Muse"):
        assert f"<summary>{name}</summary>" in page
    assert "Claude Duet" in page and "Apps and Connectors" in page


def test_libre_card_connect_and_disconnect(web, monkeypatch):
    from healthsync import connections
    from healthsync.collectors import libre
    from tests.test_api import _fake_libre_start

    monkeypatch.setattr(libre, "start_login", _fake_libre_start)
    login(web)
    r = web.get("/connections")
    assert b"FreeStyle Libre" in r.data and b"How to set it up" in r.data
    assert b"<li>Install LibreLinkUp" in r.data and b"tap Add Connection" in r.data and b"follow only you" in r.data
    csrf = _csrf(web)
    assert web.post("/connections/libre", data={"action": "connect", "email": "a@example.com", "password": "pw"}).status_code == 400
    r = web.post("/connections/libre", data={"csrf": csrf, "action": "connect", "email": "a@example.com", "password": "wrong"},
                 follow_redirects=True)
    assert libre.WRONG_PASSWORD.encode() in r.data
    r = web.post("/connections/libre", data={"csrf": csrf, "action": "connect", "email": "a@example.com", "password": "pw"},
                 follow_redirects=True)
    assert connections.LIBRE_CONNECTED.encode() in r.data
    r = web.post("/connections/libre", data={"csrf": csrf, "action": "disconnect"}, follow_redirects=True)
    assert connections.LIBRE_DISCONNECTED.encode() in r.data
