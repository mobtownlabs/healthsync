"""The 5-minute Libre sync and its status light."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from healthsync import jobs, queries
from healthsync.collectors import libre
from healthsync.db import models
from healthsync.db.models import SyncState, session_scope
from healthsync.tenancy import as_user, user_token_store


def _add_users():
    with session_scope() as s:
        s.add(models.User(id=2, email="b@example.com", password_hash="!", name="", role="member"))
        s.add(models.User(id=3, email="c@example.com", password_hash="!", name="", role="member"))
        s.add(models.User(id=4, email="d@example.com", password_hash="!", name="", role="member",
                          disabled_at=datetime.now(timezone.utc)))
    for uid in (2, 3, 4):
        with as_user(uid):
            user_token_store().save(libre.TOKEN_NAME, {"token": f"t{uid}"})


def _state(uid):
    with as_user(uid), session_scope() as s:
        st = s.scalar(select(SyncState).where(SyncState.source == "libre"))
        return None if st is None else {"source": "libre", "last_error": st.last_error,
                                        "last_success": st.last_success.isoformat() if st.last_success else None}


@pytest.fixture
def calls(db, monkeypatch):
    seen = []

    def fake_sync(session, store, transport=None):
        seen.append(store.load(libre.TOKEN_NAME)["token"])
        return {"readings": 1}

    monkeypatch.setattr(libre, "sync", fake_sync)
    return seen


def test_sync_libre_only_users_with_ticket(calls):
    _add_users()
    jobs.sync_libre()
    assert sorted(calls) == ["t2", "t3"]  # user 1 has no ticket, user 4 is dormant


def test_sync_libre_skips_dormant(calls):
    _add_users()
    jobs.sync_libre()
    assert "t4" not in calls and _state(4) is None


def test_sync_libre_continues_after_failure(db, monkeypatch):
    _add_users()
    seen = []

    def fake_sync(session, store, transport=None):
        token = store.load(libre.TOKEN_NAME)["token"]
        seen.append(token)
        if token == "t2":
            raise RuntimeError("boom")
        return {"readings": 0}

    monkeypatch.setattr(libre, "sync", fake_sync)
    jobs.sync_libre()
    assert seen == ["t2", "t3"]
    assert _state(2)["last_error"] and _state(3)["last_error"] is None and _state(3)["last_success"]


def test_busy_is_amber(db, monkeypatch):
    user_token_store().save(libre.TOKEN_NAME, {"token": "t1"})
    monkeypatch.setattr(libre, "sync", lambda *a, **k: (_ for _ in ()).throw(libre.LibreBusy(libre.BUSY)))
    jobs.sync_source("libre")
    light = queries.connection_health(_state(1), True)
    assert light == {"level": "stale", "label": "Busy, the next sync continues"}


def test_refused_is_red(db, monkeypatch):
    user_token_store().save(libre.TOKEN_NAME, {"token": "t1"})
    monkeypatch.setattr(libre, "sync", lambda *a, **k: (_ for _ in ()).throw(libre.LibreRefused(libre.SIGN_IN_AGAIN)))
    jobs.sync_source("libre")
    assert _state(1)["last_error"] == libre.SIGN_IN_AGAIN
    assert queries.connection_health(_state(1), True)["level"] == "error"


def test_libre_stale_after_an_hour():
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)

    def light(minutes):
        status = {"source": "libre", "last_error": None, "last_success": (now - timedelta(minutes=minutes)).isoformat()}
        return queries.connection_health(status, True, now)

    assert light(61) == {"level": "stale", "label": "Not syncing"}
    assert light(59)["level"] == "ok"


def test_sync_all_leaves_libre_out(calls):
    user_token_store().save(libre.TOKEN_NAME, {"token": "t1"})
    jobs.sync_user()
    assert calls == []


def test_unconnected_libre_does_not_dim_the_summary(db, monkeypatch):
    from healthsync import connections

    store = user_token_store()
    store.save("oura", {"access_token": "a"})
    store.save(connections.GARMIN_KEY_NAME, {"key": "k"})
    store.save("garmin_connect", {"tokens": "t"})
    monkeypatch.setattr(connections, "strava_available", lambda: False)
    monkeypatch.setattr(queries, "connection_health",
                        lambda status, connected, now=None: {"level": "ok" if connected else "off", "label": ""})
    with session_scope() as s:
        o = connections.overview(s)
    assert o["connected"]["libre"] is False and o["summary"] == "ok"


def test_token_store_failure_does_not_stop_the_next_user(calls, monkeypatch):
    """Review I1: the token read can fail (SSM throttled); the next user still syncs."""
    from healthsync import tenancy

    _add_users()
    real = jobs.user_token_store

    def flaky():
        if tenancy.require_user_id() == 2:
            raise RuntimeError("throttled")
        return real()

    monkeypatch.setattr(jobs, "user_token_store", flaky)
    jobs.sync_libre()
    assert calls == ["t3"]


def test_refused_ticket_is_not_polled_again(db, monkeypatch):
    """Review I3: after Abbott refuses the ticket, the timer stops calling Abbott until a new sign-in."""
    user_token_store().save(libre.TOKEN_NAME, {"token": "t1", "patient_id": "p", "account_id": "a"})
    seen = []

    def refuse(session, store, transport=None):  # what libre.sync does on a refusal (test_marks_refused_ticket)
        seen.append(1)
        store.save(libre.TOKEN_NAME, {**store.load(libre.TOKEN_NAME), "refused": True})
        raise libre.LibreRefused(libre.SIGN_IN_AGAIN)

    monkeypatch.setattr(libre, "sync", refuse)
    jobs.sync_libre()
    jobs.sync_libre()
    assert seen == [1]
    from healthsync import connections
    assert connections.connected_sources({})["libre"] is True  # the card still shows red with the sign-in form


def test_fix_hint_for_libre(db):
    assert queries.FIX_HINTS["libre"] == "Sign in to LibreLinkUp again on the Connections page."


def test_libre_sign_in_is_throttled(db, monkeypatch):
    """Review I4: wrong LibreLinkUp passwords are limited per account and per address."""
    from healthsync import connections
    from healthsync.security import throttle

    throttle.reset()
    tries = []

    def wrong(email, password, store, transport=None):
        tries.append(1)
        raise libre.LoginError(libre.WRONG_PASSWORD)

    monkeypatch.setattr(libre, "start_login", wrong)
    for _ in range(5):
        with pytest.raises(libre.LoginError, match="did not accept"):
            connections.libre_start("a@example.com", "x", ip="203.0.113.9")
    with pytest.raises(libre.LoginError, match="Too many"):
        connections.libre_start("a@example.com", "x", ip="203.0.113.9")
    assert len(tries) == 5
    throttle.reset()
