import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from healthsync import accounts, jobs, queries, tenancy
from healthsync.collectors import strava
from healthsync.db.models import RawRecord, SyncState, session_scope

TODAY = date(2026, 12, 20)


@pytest.fixture(autouse=True)
def configured(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_ID", "cid-123")
    monkeypatch.setenv("HEALTHSYNC_STRAVA_CLIENT_SECRET", "secret-456")
    monkeypatch.setenv("HEALTHSYNC_STRAVA_REDIRECT_URI", "https://health.test/oauth/strava/callback")
    from healthsync import config

    config.get_settings.cache_clear()
    yield
    monkeypatch.setattr(strava, "_TRANSPORT", None)


def fresh_tokens(**extra):
    return {"access_token": "acc", "refresh_token": "ref", "expires_at": time.time() + 3600, **extra}


def activity(i, start="2026-12-18T07:00:00Z", **extra):
    return {"id": i, "name": f"Morning run {i}", "sport_type": "Run", "type": "Run", "start_date": start,
            "start_date_local": start.replace("Z", ""), "timezone": "(GMT+00:00) UTC", "elapsed_time": 1900,
            "moving_time": 1800, "distance": 5000.0, **extra}


def serve(monkeypatch, handler):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(strava, "_TRANSPORT", httpx.MockTransport(wrapped))
    return calls


def activity_calls(calls):
    return [c for c in calls if c.url.path.endswith("/athlete/activities")]


def strava_rows():
    with session_scope() as s:
        return sorted(r.record_id for r in s.scalars(select(RawRecord).where(RawRecord.source == "strava")))


def add_row(i, day, **payload):
    with session_scope() as s:
        s.add(RawRecord(source="strava", kind="activity", record_id=str(i), day=day, payload={"id": i, **payload}))


def test_authorize_url_asks_for_activities():
    url, state = strava.authorize_url()
    parsed = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(parsed.query)
    assert url.startswith("https://www.strava.com/oauth/authorize?")
    assert q["scope"] == ["read,activity:read_all"]
    assert q["approval_prompt"] == ["auto"]
    assert q["response_type"] == ["code"]
    assert q["client_id"] == ["cid-123"]
    assert q["redirect_uri"] == ["https://health.test/oauth/strava/callback"]
    assert q["state"] == [state]


def test_refresh_saves_before_use(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", {"access_token": "old", "refresh_token": "ref1", "expires_at": time.time() - 10})
    seen = {}

    def handler(request):
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "new", "refresh_token": "ref2", "expires_at": time.time() + 21600})
        seen["stored_at_call"] = store.load("strava")
        return httpx.Response(200, json=[])

    serve(monkeypatch, handler)
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)
    assert seen["stored_at_call"]["access_token"] == "new"
    assert seen["stored_at_call"]["refresh_token"] == "ref2"


def test_only_listed_fields_are_kept(monkeypatch):
    extras = {"map": {"summary_polyline": "xyz"}, "start_latlng": [1, 2], "end_latlng": [3, 4], "location_city": "Nowhere",
              "athlete": {"id": 9}, "device_name": "Watch", "gear_id": "g1", "average_heartrate": 140.5, "private": False}
    serve(monkeypatch, lambda r: httpx.Response(200, json=[activity(1, **extras)]))
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)
    with session_scope() as s:
        payload = s.scalars(select(RawRecord).where(RawRecord.source == "strava")).one().payload
    assert set(payload) == {"id", "name", "sport_type", "type", "start_date", "start_date_local", "elapsed_time",
                            "moving_time", "distance", "average_heartrate", "private"}
    assert strava.keep(extras) == {"average_heartrate": 140.5, "private": False}


def test_first_sync_pulls_90_days_then_14(monkeypatch):
    calls = serve(monkeypatch, lambda r: httpx.Response(200, json=[activity(1)]))
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)
    first, second = (int(c.url.params["after"]) for c in activity_calls(calls))

    def midnight(d):
        return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())

    assert first == midnight(TODAY - timedelta(days=90))
    assert second == midnight(TODAY - timedelta(days=14))


def test_pages_until_a_short_page(monkeypatch):
    def handler(request):
        page = int(request.url.params["page"])
        assert request.url.params["per_page"] == "200"
        ids = range(0, 200) if page == 1 else range(200, 203)
        return httpx.Response(200, json=[activity(i) for i in ids])

    calls = serve(monkeypatch, handler)
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    with session_scope() as s:
        result = strava.sync(s, store, today=TODAY)
    assert len(activity_calls(calls)) == 2
    assert len(strava_rows()) == 203
    assert result["activities"] == 203


def test_deleted_on_strava_is_removed(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    serve(monkeypatch, lambda r: httpx.Response(200, json=[activity(1)]))
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)  # first sync, so the next one uses 14 days
    add_row(2, TODAY - timedelta(days=3))  # inside the window, Strava no longer has it
    add_row(3, TODAY - timedelta(days=30))  # older than the window
    with session_scope() as s:
        result = strava.sync(s, store, today=TODAY)
    assert strava_rows() == ["1", "3"]
    assert result["removed"] == 1


def test_strava_rows_are_per_user(monkeypatch):
    other = accounts.create("sam@example.com", "another long passphrase", name="Sam Example")
    with tenancy.as_user(other.id):
        add_row(77, TODAY - timedelta(days=2))
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    serve(monkeypatch, lambda r: httpx.Response(200, json=[]))
    add_row(5, TODAY - timedelta(days=2))
    with session_scope() as s:
        result = strava.sync(s, store, today=TODAY)
    assert result["removed"] == 1
    assert strava_rows() == []
    with tenancy.as_user(other.id):
        assert strava_rows() == ["77"]
    add_row(6, TODAY)
    with session_scope() as s:
        assert strava.delete_all(s) == 1
    with tenancy.as_user(other.id):
        assert strava_rows() == ["77"]


def test_busy_keeps_rows_and_says_so(monkeypatch):
    def handler(request):
        if int(request.url.params["page"]) == 1:
            return httpx.Response(200, json=[activity(i) for i in range(200)])
        return httpx.Response(429, headers={"Retry-After": "900"})

    serve(monkeypatch, handler)
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    with session_scope() as s:
        with pytest.raises(strava.StravaBusy):
            strava.sync(s, store, today=TODAY)
    assert len(strava_rows()) == 200
    jobs.sync_source("strava")
    with session_scope() as s:
        error = s.scalars(select(SyncState).where(SyncState.source == "strava")).one().last_error
    status = {"source": "strava", "last_success": datetime.now(timezone.utc).isoformat(), "last_error": error}
    assert error == "busy: Strava is busy, the next sync will continue."
    assert queries.connection_health(status, True) == {"level": "stale", "label": "Busy, the next sync continues"}


def test_edge_activity_east_of_utc_survives(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", fresh_tokens())
    serve(monkeypatch, lambda r: httpx.Response(200, json=[activity(1)]))
    with session_scope() as s:
        strava.sync(s, store, today=TODAY)  # first sync
    first_day = TODAY - timedelta(days=14)
    # local date is the first day, but the UTC start (previous evening) is before `after`
    add_row(9, first_day, start_date=f"{(first_day - timedelta(days=1)).isoformat()}T22:30:00Z",
            start_date_local=f"{first_day.isoformat()}T08:30:00")
    with session_scope() as s:
        result = strava.sync(s, store, today=TODAY)
    assert "9" in strava_rows()
    assert result["removed"] == 0


REFRESH_REFUSED = {"message": "Bad Request", "errors": [{"resource": "RefreshToken", "field": "refresh_token", "code": "invalid"}]}


def test_revoked_access_deletes_rows(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", {"access_token": "old", "refresh_token": "ref", "expires_at": time.time() - 10})
    add_row(1, TODAY)
    serve(monkeypatch, lambda r: httpx.Response(400, json=REFRESH_REFUSED))
    result = jobs.sync_source("strava")
    assert store.load("strava") is None
    assert strava_rows() == []
    with session_scope() as s:
        error = s.scalars(select(SyncState).where(SyncState.source == "strava")).one().last_error
    assert error == "Strava access was removed. Connect Strava again on the Connections page."
    assert result == {"error": error}


def test_revoked_access_makes_the_next_connect_a_first_sync(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", {"access_token": "old", "refresh_token": "ref", "expires_at": time.time() - 10})
    add_row(1, TODAY)
    with session_scope() as s:
        s.add(SyncState(source="strava", last_success=datetime.now(timezone.utc)))
    serve(monkeypatch, lambda r: httpx.Response(400, json=REFRESH_REFUSED))
    jobs.sync_source("strava")
    with session_scope() as s:
        # the job then records the revoked error on a fresh row, which has no last_success
        assert s.scalars(select(SyncState).where(SyncState.source == "strava")).one().last_success is None
        assert strava._is_first_sync(s) is True


def test_bad_client_secret_keeps_data(monkeypatch):
    store = tenancy.user_token_store()
    store.save("strava", {"access_token": "old", "refresh_token": "ref", "expires_at": time.time() - 10})
    add_row(1, TODAY)
    body = {"message": "Authorization Error", "errors": [{"resource": "Application", "field": "client_secret", "code": "invalid"}]}
    serve(monkeypatch, lambda r: httpx.Response(401, json=body))
    result = jobs.sync_source("strava")
    assert store.load("strava") is not None
    assert strava_rows() == ["1"]
    with session_scope() as s:
        error = s.scalars(select(SyncState).where(SyncState.source == "strava")).one().last_error
    assert error and "401" in error and "removed" not in error
    assert "error" in result


def test_redirect_uri_defaults_to_the_public_url(monkeypatch):
    from healthsync import config

    monkeypatch.setenv("HEALTHSYNC_STRAVA_REDIRECT_URI", "")
    monkeypatch.setenv("HEALTHSYNC_PUBLIC_URL", "https://example.test/")
    config.get_settings.cache_clear()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(strava.authorize_url()[0]).query)
    assert q["redirect_uri"] == ["https://example.test/oauth/strava/callback"]
    monkeypatch.setenv("HEALTHSYNC_STRAVA_REDIRECT_URI", "https://other.test/cb")
    config.get_settings.cache_clear()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(strava.authorize_url()[0]).query)
    assert q["redirect_uri"] == ["https://other.test/cb"]


def test_unconnected_strava_does_not_dim_the_summary(monkeypatch):
    from healthsync import connections

    store = tenancy.user_token_store()
    store.save("oura", {"access_token": "a"})
    store.save(connections.GARMIN_KEY_NAME, {"key": "k"})
    store.save("garmin_connect", {"tokens": "t"})
    monkeypatch.setattr(connections, "strava_available", lambda: True)
    monkeypatch.setattr(queries, "connection_health", lambda status, connected, now=None: {"level": "ok" if connected else "off", "label": ""})
    with session_scope() as s:
        o = connections.overview(s)
    assert o["connected"]["strava"] is False
    assert o["summary"] == "ok"
