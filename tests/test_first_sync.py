"""A new Oura or Garmin connection pulls its history right away, not 3 days at the next timer."""
from datetime import date, datetime, timezone

from healthsync import connections, jobs, tenancy
from healthsync.db.models import SyncState, session_scope


def _spy_sync(monkeypatch):
    calls = []

    def fake(source):
        def sync(session, store, start, end, kinds=None):
            calls.append((source, start, end))
            return {"daily": 1}
        return sync

    from healthsync.collectors import garmin, oura

    monkeypatch.setattr(oura, "sync", fake("oura"))
    monkeypatch.setattr(garmin, "sync", fake("garmin"))
    return calls


def test_a_source_never_synced_pulls_90_days(db, monkeypatch):
    calls = _spy_sync(monkeypatch)
    with tenancy.as_user(1):
        jobs.sync_source("oura")
    (source, start, end) = calls[0]
    assert source == "oura" and end == date.today() and (end - start).days == jobs.FIRST_SYNC_DAYS - 1


def test_after_a_success_only_the_last_days(db, monkeypatch):
    calls = _spy_sync(monkeypatch)
    with tenancy.as_user(1):
        with session_scope() as s:
            s.add(SyncState(source="garmin", last_success=datetime.now(timezone.utc)))
        jobs.sync_source("garmin")
    (_, start, end) = calls[0]
    assert (end - start).days == 2


def test_a_failed_first_sync_tries_the_history_again(db, monkeypatch):
    calls = _spy_sync(monkeypatch)
    with tenancy.as_user(1):
        with session_scope() as s:
            s.add(SyncState(source="oura", last_error="boom"))
        jobs.sync_source("oura")
    assert (calls[0][2] - calls[0][1]).days == jobs.FIRST_SYNC_DAYS - 1


def test_connecting_oura_starts_the_first_sync_for_that_user(db, monkeypatch):
    from healthsync.collectors import oura

    started = []
    monkeypatch.setattr(jobs, "start_first_sync", lambda source: started.append((source, tenancy.require_user_id())))
    monkeypatch.setattr(oura, "exchange_code", lambda code, store: None)
    with tenancy.as_user(1):
        msg = connections.oura_finish("c")
    assert started == [("oura", 1)]
    assert "90 days" in msg and "backfill" not in msg


def test_saving_a_garmin_key_starts_the_first_sync(db, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_first_sync", lambda source: started.append(source))
    with tenancy.as_user(1):
        msg = connections.save_garmin_key("k")
    assert started == ["garmin"] and "90 days" in msg


def test_first_sync_runs_in_the_background_as_the_user(db, monkeypatch):
    calls = _spy_sync(monkeypatch)
    ran = []
    monkeypatch.setattr(jobs, "_background", lambda fn: ran.append(fn))
    with tenancy.as_user(1):
        jobs.start_first_sync("oura")
    assert calls == [] and len(ran) == 1
    ran[0]()  # what the thread runs, outside any user
    assert calls and calls[0][0] == "oura"
    with tenancy.as_user(1), session_scope() as s:
        assert s.query(SyncState).filter_by(source="oura").one().last_success is not None
