import io

import pytest

from healthsync import config
from healthsync.security import hash_passphrase

PASS = "a long test passphrase"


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


def test_requires_login(web):
    assert web.get("/").status_code == 302
    assert web.get("/healthz").data == b"ok"


def test_login_and_log_dose(web):
    assert web.post("/login", data={"passphrase": "nope"}).status_code == 200
    r = web.post("/login", data={"passphrase": PASS})
    assert r.status_code == 302
    web.get("/dose")
    r = web.post("/dose", data={"csrf": _csrf(web), "drug": "ExampleMed", "dose_mg": "10", "when": "2026-12-01T08:00"})
    assert r.status_code == 302
    assert b"examplemed" in web.get("/dose").data


def test_post_without_csrf_rejected(web):
    web.post("/login", data={"passphrase": PASS})
    assert web.post("/dose", data={"drug": "x", "when": "2026-12-01T08:00"}).status_code == 400


def test_lab_upload(web):
    web.post("/login", data={"passphrase": PASS})
    web.get("/upload")
    csv = b"collected,test,analyte,value,units\n2026-07-09,Lipid panel,LDL,100,mg/dL\n"
    r = web.post(
        "/upload",
        data={"csrf": _csrf(web), "kind": "labs_csv", "file": (io.BytesIO(csv), "labs.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Read 1 lab results" in r.data


def test_personal_details_come_from_settings(monkeypatch):
    from healthsync.config import Settings
    from healthsync.mcp_server.app import instructions

    s = Settings(owner_name="Pat Example", medications="ExampleMed, OtherMed", timezone="Europe/Paris")
    text = instructions(s)
    assert "Pat Example's" in text and "ExampleMed, OtherMed" in text and "Europe/Paris" in text
    assert "The owner's" in instructions(Settings(owner_name="", medications=""))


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

    web.post("/login", data={"passphrase": PASS})
    with session_scope() as s:
        s.add(SyncState(source="garmin_bp", last_success=datetime.now(timezone.utc), last_error="Token is not active"))
    home = web.get("/").data
    assert b"Garmin blood pressure" in home and b"Sign in again" in home and b"Next sync" in home
    conn = web.get("/connections").data
    assert b"Garmin blood pressure" in conn and b"garmin-login" in conn and b"/mcp" in conn
    up = web.get("/upload").data
    assert b"Clarity CSV export" in up and b"Blood pressure" in up and b"Recent uploads" in up
    assert b"<label>Medication" in web.get("/dose").data
