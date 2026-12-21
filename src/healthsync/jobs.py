"""Scheduled work: pull every source and record the outcome in sync_state.

`healthsync sync-all` is what the systemd timer runs every few hours. Database backups are
deploy/backup.sh, which runs pg_dump inside the Postgres container.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from healthsync.db.models import SyncState, session_scope
from healthsync.tenancy import as_user, user_token_store

log = logging.getLogger(__name__)


def _record(source: str, error: str | None) -> None:
    from sqlalchemy import select

    with session_scope() as s:
        state = s.scalar(select(SyncState).where(SyncState.source == source))
        if state is None:
            state = SyncState(source=source)
            s.add(state)
        if error:
            state.last_error = error[:2000]
        else:
            state.last_success = datetime.now(timezone.utc)
            state.last_error = None


def sync_source(source: str, days: int = 3) -> dict:
    """Pull the last `days` days for one source. Overlap is harmless: rows upsert."""
    end = date.today()
    start = end - timedelta(days=days - 1)
    store = user_token_store()
    try:
        with session_scope() as s:
            if source == "oura":
                from healthsync.collectors import oura

                result = oura.sync(s, store, start, end)
            elif source == "garmin":
                from healthsync.collectors import garmin

                result = garmin.sync(s, store, start, end)
            elif source == "garmin_bp":
                from healthsync.collectors import garmin_bp

                result = garmin_bp.sync(s, store, start, end)
            elif source == "strava":
                from healthsync.collectors import strava

                result = strava.sync(s, store)  # picks its own window, so `days` does not apply
            else:
                raise ValueError(f"Unknown source {source}")
        errors = {k: v for k, v in result.items() if isinstance(v, str)}
        _record(source, f"partial: {errors}" if errors else None)
        return result
    except Exception as exc:  # recorded, then the next source still runs
        from healthsync.collectors.strava import StravaBusy, StravaRevoked

        if isinstance(exc, StravaBusy):
            _record(source, f"busy: {exc}")
            return {"error": str(exc)}
        if isinstance(exc, StravaRevoked):
            _record(source, str(exc))
            return {"error": str(exc)}
        log.exception("sync %s failed", source)
        _record(source, f"{type(exc).__name__}: {exc}")
        return {"error": str(exc)}


def sync_user(days: int = 3) -> dict:
    """Pull every connected source for the current user."""
    results = {}
    store = user_token_store()
    if store.load("oura"):
        results["oura"] = sync_source("oura", days)
    if store.load("garmin_api_key"):
        results["garmin"] = sync_source("garmin", days)
    if store.load("strava"):
        results["strava"] = sync_source("strava", days)
    if (store.load("garmin_connect") or {}).get("tokens"):
        results["garmin_bp"] = sync_source("garmin_bp", days)
    return results


def sync_all(days: int = 3) -> dict:
    """Every user, one after another. One user's failure never stops the next."""
    from healthsync import accounts

    results = {}
    for user in accounts.all_users():
        if user.dormant:
            continue  # dormant accounts do not sync
        with as_user(user.id):
            try:
                results[user.email] = sync_user(days)
            except Exception as exc:  # recorded per source inside; this catches anything else
                log.exception("sync for user %s failed", user.id)
                results[user.email] = {"error": str(exc)}
    from healthsync.mcp_server.oauth import purge_expired

    purge_expired()
    return results
