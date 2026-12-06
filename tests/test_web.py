import io

import pytest

from healthsync import config
from healthsync.security import hash_passphrase
from tests.conftest import TEST_EMAIL, TEST_PASSWORD

PASS = TEST_PASSWORD
LOGIN = {"email": TEST_EMAIL, "password": TEST_PASSWORD}


@pytest.fixture
def web(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_OWNER_PASSPHRASE_HASH", hash_passphrase(PASS))
    monkeypatch.setenv("HEALTHSYNC_SECRET_KEY", "test")
    config.get_settings.cache_clear()
    from healthsync.security import throttle
    from healthsync.web.app import create_app

    throttle.failures.clear()
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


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
    assert b"Read 1 lab results" in r.data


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
    conn = web.get("/connections").data
    assert b"Garmin blood pressure" in conn and b"garmin-login" in conn and b"/mcp" in conn
    up = web.get("/upload").data
    assert b"Clarity CSV export" in up and b"Blood pressure" in up and b"Recent uploads" in up
    assert b"<label>Medication" in web.get("/dose").data
