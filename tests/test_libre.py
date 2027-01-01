"""LibreLinkUp collector, against a fake Abbott server with made-up data."""

import hashlib
import json
import logging
from datetime import datetime

import httpx
import pytest
from sqlalchemy import select

from healthsync.collectors import libre
from healthsync.db.models import GlucoseReading, session_scope
from healthsync.tenancy import user_token_store
from tests.conftest import set_profile

USER_ID = "made-up-user-0001"
PASSWORD = "secret-pw"


def _ts(month, day, year, hour, minute):
    """Abbott's FactoryTimestamp format, in UTC."""
    h12 = hour % 12 or 12
    return f"{month}/{day}/{year} {h12}:{minute:02d}:00 {'AM' if hour < 12 else 'PM'}"


def _point(hour, minute, mg=105, day=24, month=12, high=False, low=False):
    return {"FactoryTimestamp": _ts(month, day, 2026, hour, minute), "ValueInMgPerDl": mg, "isHigh": high, "isLow": low}


class FakeAbbott:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.login_body = {"status": 0, "data": {"user": {"id": USER_ID},
                                                  "authTicket": {"token": "tok-1", "expires": 1900000000}}}
        self.redirect_to = None
        self.connections = [{"patientId": "pat-1", "glucoseMeasurement": None}]
        self.graph = []
        self.ticket = None
        self.status_for = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.status_for:
            return httpx.Response(self.status_for[path], json={})
        if path == "/llu/auth/login":
            if self.redirect_to and request.url.host == "api.libreview.io":
                return httpx.Response(200, json={"status": 0, "data": {"redirect": True, "region": self.redirect_to}})
            return httpx.Response(200, json=self.login_body)
        extra = {"ticket": self.ticket} if self.ticket else {}
        if path == "/llu/connections":
            return httpx.Response(200, json={"status": 0, "data": self.connections, **extra})
        if path.endswith("/graph"):
            return httpx.Response(200, json={"status": 0, "data": {"graphData": self.graph}, **extra})
        return httpx.Response(404, json={})

    @property
    def transport(self):
        return httpx.MockTransport(self)


@pytest.fixture
def abbott(db):
    return FakeAbbott()


def _login(abbott):
    libre.start_login("person@example.com", PASSWORD, user_token_store(), transport=abbott.transport)


def _sync(abbott):
    with session_scope() as s:
        return libre.sync(s, user_token_store(), transport=abbott.transport)


def _rows():
    with session_scope() as s:
        return [(g.ts, g.mg_dl, g.source, g.device, g.flag)
                for g in s.scalars(select(GlucoseReading).order_by(GlucoseReading.ts))]


def test_login_saves_ticket_not_password(abbott, caplog):
    caplog.set_level(logging.DEBUG)
    _login(abbott)
    saved = user_token_store().load(libre.TOKEN_NAME)
    assert set(saved) == {"token", "expires", "account_id", "patient_id", "region", "saved_at"}
    assert saved["token"] == "tok-1" and saved["patient_id"] == "pat-1" and saved["region"] is None
    assert saved["account_id"] == hashlib.sha256(USER_ID.encode()).hexdigest()
    assert PASSWORD not in json.dumps(saved)
    assert all(PASSWORD not in r.getMessage() for r in caplog.records)


def test_login_follows_region_redirect(abbott):
    abbott.redirect_to = "eu"
    _login(abbott)
    assert abbott.requests[1].url.host == "api-eu.libreview.io"
    assert user_token_store().load(libre.TOKEN_NAME)["region"] == "eu"


def test_login_rejects_odd_region(abbott):
    abbott.redirect_to = "x.evil"
    with pytest.raises(libre.LoginError):
        _login(abbott)
    assert all(r.url.host.endswith("libreview.io") for r in abbott.requests)


def test_wrong_password(abbott):
    abbott.login_body = {"status": 2, "error": {"message": "notAuthenticated"}}
    with pytest.raises(libre.LoginError, match="did not accept"):
        _login(abbott)


def test_terms_to_accept(abbott):
    abbott.login_body = {"status": 4, "data": {"step": {"type": "tou"}}}
    with pytest.raises(libre.LoginError, match="LibreLinkUp app"):
        _login(abbott)


def test_follows_nobody(abbott):
    abbott.connections = []
    with pytest.raises(libre.LoginError, match="invite"):
        _login(abbott)
    assert not user_token_store().load(libre.TOKEN_NAME)


def test_follows_two_people(abbott):
    abbott.connections = [{"patientId": "pat-1"}, {"patientId": "pat-2"}]
    with pytest.raises(libre.LoginError, match="more than one"):
        _login(abbott)
    assert not user_token_store().load(libre.TOKEN_NAME)


def test_headers_sent(abbott):
    _login(abbott)
    _sync(abbott)
    after_login = [r for r in abbott.requests if r.url.path != "/llu/auth/login"]
    assert len(after_login) >= 3
    for r in after_login:
        assert r.headers["version"] == libre.VERSION == "4.16.0"
        assert r.headers["product"] == "llu.ios"
        assert r.headers["account-id"] == hashlib.sha256(USER_ID.encode()).hexdigest()
        assert r.headers["authorization"] == "Bearer tok-1"


def test_sync_stores_graph_and_current(abbott):
    set_profile(timezone="America/New_York")
    abbott.graph = [_point(8, 0, 100), _point(8, 15, 110), _point(8, 30, 120)]
    abbott.connections = [{"patientId": "pat-1", "glucoseMeasurement": _point(8, 41, 125)}]
    _login(abbott)
    assert _sync(abbott) == {"readings": 4}
    assert _rows() == [
        (datetime(2026, 12, 24, 3, 0), 100, "libre", "FreeStyle Libre", None),
        (datetime(2026, 12, 24, 3, 15), 110, "libre", "FreeStyle Libre", None),
        (datetime(2026, 12, 24, 3, 30), 120, "libre", "FreeStyle Libre", None),
        (datetime(2026, 12, 24, 3, 41), 125, "libre", "FreeStyle Libre", None),
    ]
    assert _sync(abbott) == {"readings": 0}  # the same window again adds nothing


def test_spacing(abbott):
    abbott.graph = [_point(8, 0)]
    abbott.connections = [{"patientId": "pat-1", "glucoseMeasurement": _point(8, 2)}]
    _login(abbott)
    _sync(abbott)
    assert [r[0].minute for r in _rows()] == [0]
    abbott.graph = []
    abbott.connections = [{"patientId": "pat-1", "glucoseMeasurement": _point(8, 3)}]
    _sync(abbott)  # 3 minutes after a stored reading
    assert [r[0].minute for r in _rows()] == [0]


def test_flags(abbott):
    abbott.graph = [_point(8, 0, 40, low=True), _point(8, 15, 400, high=True)]
    _login(abbott)
    _sync(abbott)
    assert [r[4] for r in _rows()] == ["low", "high"]


def test_dst_fall_back_hour(abbott):
    set_profile(timezone="America/New_York")
    # 05:30 and 06:30 UTC on Nov 1 2026 are both 01:30 in New York.
    abbott.graph = [_point(5, 30, day=1, month=11), _point(6, 30, day=1, month=11)]
    _login(abbott)
    _sync(abbott)
    assert [r[0] for r in _rows()] == [datetime(2026, 11, 1, 1, 30)]


def test_renewed_ticket_saved(abbott, monkeypatch):
    _login(abbott)
    abbott.ticket = {"token": "tok-2", "expires": 1950000000}
    _sync(abbott)
    assert user_token_store().load(libre.TOKEN_NAME)["token"] == "tok-2"
    abbott.requests.clear()
    saves = []
    store = user_token_store()
    real = store.save
    monkeypatch.setattr(store, "save", lambda *a, **k: (saves.append(a), real(*a, **k)))
    with session_scope() as s:
        libre.sync(s, store, transport=abbott.transport)
    assert abbott.requests[0].headers["authorization"] == "Bearer tok-2"
    assert saves == []  # the same ticket again is not written


def test_expired_ticket_refused(abbott):
    _login(abbott)
    abbott.status_for["/llu/connections"] = 401
    with pytest.raises(libre.LibreRefused):
        _sync(abbott)


def test_second_connection_refused_on_sync(abbott):
    abbott.graph = [_point(8, 0)]
    _login(abbott)
    abbott.connections = [{"patientId": "pat-1"}, {"patientId": "pat-2"}]
    with pytest.raises(libre.LibreRefused, match="someone else"):
        _sync(abbott)
    assert _rows() == []


def test_busy(abbott):
    _login(abbott)
    abbott.status_for["/llu/connections"] = 429
    with pytest.raises(libre.LibreBusy):
        _sync(abbott)


def test_instructions_name_libre():
    from healthsync.mcp_server.app import instructions

    assert "FreeStyle Libre" in instructions()


def test_marks_refused_ticket(abbott):
    """Review I3: a refused ticket is marked so the timer leaves it alone."""
    _login(abbott)
    abbott.status_for["/llu/connections"] = 401
    with pytest.raises(libre.LibreRefused):
        _sync(abbott)
    assert user_token_store().load(libre.TOKEN_NAME)["refused"] is True


def test_race_with_another_sync_is_harmless(abbott, monkeypatch):
    """Review I2: the first sync and the timer can both insert the same reading."""
    abbott.graph = [_point(8, 0)]
    _login(abbott)
    _sync(abbott)
    monkeypatch.setattr(libre, "_spaced", lambda session, rows: rows)  # as if the other run had not committed yet
    from healthsync.db import dedupe

    monkeypatch.setattr(dedupe, "glucose_rivals", lambda index, r: (False, []))
    _sync(abbott)
    assert len(_rows()) == 1


@pytest.mark.parametrize("status", [500, 503])
def test_server_error_is_busy_not_refused(abbott, status):
    """Review M2: an Abbott outage is amber and retried, not a request to sign in again."""
    _login(abbott)
    abbott.status_for["/llu/connections"] = status
    with pytest.raises(libre.LibreBusy):
        _sync(abbott)


def test_odd_answer_is_busy(abbott, monkeypatch):
    """Review M6: a body that is not a JSON object is treated as a passing problem."""
    _login(abbott)
    real = abbott.__call__

    def odd(request):
        if request.url.path == "/llu/connections":
            return httpx.Response(200, text="<html>maintenance</html>")
        return real(request)

    with pytest.raises(libre.LibreBusy):
        with session_scope() as s:
            libre.sync(s, user_token_store(), transport=httpx.MockTransport(odd))


def test_network_error_is_busy(abbott):
    _login(abbott)

    def down(request):
        raise httpx.ConnectError("down")

    with pytest.raises(libre.LibreBusy):
        with session_scope() as s:
            libre.sync(s, user_token_store(), transport=httpx.MockTransport(down))


def test_the_guide_keeps_the_two_abbott_accounts_apart():
    """An existing LibreView account also signs in to LibreLinkUp, so resetting its password there can lock
    the person out of their main account. The guide and the docs both have to say so."""
    from pathlib import Path

    from healthsync import connections

    docs = (Path(__file__).parents[1] / "docs/getting-started.md").read_text()
    assert "Do not reset the password there" in connections.LIBRE_STEPS[1]
    assert "libreview.com" in connections.LIBRE_NOTES[-1]
    assert connections.LIBRE_STEPS[1] in docs and connections.LIBRE_NOTES[-1] in docs
