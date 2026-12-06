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
