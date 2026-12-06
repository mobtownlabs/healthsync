"""Connections to Oura and Garmin: their status lights and the steps to connect each one.

The web Connections page and /api/v1/connections both call these, so the two never drift apart.
Everything acts for the signed-in user (healthsync.tenancy) and their own token store.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from healthsync import queries, tenancy
from healthsync.config import get_settings
from healthsync.tenancy import user_token_store

GARMIN_KEY_NAME = "garmin_api_key"
OURA_STATE_KIND = "oura_state"
OURA_STATE_TTL = 900

GARMIN_KEY_SAVED = "Garmin key saved. It is stored encrypted and never shown again."
GARMIN_BP_SIGNED_IN = "Signed in to Garmin Connect. Blood pressure readings arrive with the next sync."
GARMIN_BP_NEEDS_CODE = "Garmin sent you a one-time code. Enter it to finish signing in."
GARMIN_BP_SIGNED_OUT = "Signed out of Garmin Connect. Blood pressure stops syncing until you sign in again."
OURA_CONNECTED = "Oura connected. The first sync runs on the next timer, or run a backfill."


def overview(session) -> dict:
    """Each source's status, whether it is connected, its traffic light, and an overall light."""
    from healthsync import timefmt
    from healthsync.collectors import garmin_bp

    store = user_token_store()
    status = {r["source"]: r for r in queries.sync_status(session)}
    key = store.load(GARMIN_KEY_NAME) or {}
    connected = {
        "oura": bool(store.load("oura")),
        "garmin": bool(key.get("key")),
        "garmin_bp": bool((store.load(garmin_bp.TOKEN_NAME) or {}).get("tokens")),
    }
    health = {src: queries.connection_health(status.get(src), connected[src]) for src in connected}
    summary = "ok" if all(h["level"] == "ok" for h in health.values()) else (
        "error" if any(h["level"] == "error" for h in health.values()) else "stale")
    return {
        "status": status,
        "connected": connected,
        "health": health,
        "summary": summary,
        "garmin_key_saved": (key.get("saved_at") or "")[:10] or None,
        "garmin_bp_code_pending": garmin_bp.pending_login(store),
        "claude": queries.claude_connection(session, tenancy.require_user_id()),
        "next_sync": timefmt.next_sync(),
        "mcp_url": get_settings().public_url.rstrip("/") + "/mcp",
    }


def clear_error(source: str) -> None:
    """Forget a source's last error once the user has fixed its credentials."""
    from healthsync.db.models import SyncState, session_scope

    with session_scope() as s:
        state = s.scalar(select(SyncState).where(SyncState.source == source))
        if state is not None:
            state.last_error = None


def save_garmin_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        raise ValueError("Paste your Garmin personal API key.")
    store = user_token_store()
    store.save(GARMIN_KEY_NAME, {"key": key, "saved_at": datetime.now().isoformat()})
    store.save("garmin_token", {})
    clear_error("garmin")
    return GARMIN_KEY_SAVED


# ---------------------------------------------------------------- Garmin blood pressure sign-in


def garmin_bp_start(email: str, password: str) -> tuple[str, str]:
    """Sign in to Garmin Connect. Returns ("ok" or "needs_code", message). Raises garmin_bp.LoginError."""
    from healthsync.collectors import garmin_bp

    result = garmin_bp.start_login(email, password, user_token_store())
    if result == "needs_code":
        return result, GARMIN_BP_NEEDS_CODE
    clear_error("garmin_bp")
    return "ok", GARMIN_BP_SIGNED_IN


def garmin_bp_finish(code: str) -> str:
    from healthsync.collectors import garmin_bp

    garmin_bp.finish_login(code, user_token_store())
    clear_error("garmin_bp")
    return GARMIN_BP_SIGNED_IN


def garmin_bp_cancel() -> None:
    from healthsync.collectors import garmin_bp

    garmin_bp.cancel_login(user_token_store())


def garmin_bp_disconnect() -> str:
    from healthsync.collectors import garmin_bp

    user_token_store().save(garmin_bp.TOKEN_NAME, {})
    return GARMIN_BP_SIGNED_OUT


# ---------------------------------------------------------------- Oura


def oura_start_for_app() -> str:
    """The Oura sign-in URL for the app's in-app browser. The app has no cookie session, so the
    state is kept on the server with the user it belongs to, used once, for 15 minutes."""
    from healthsync.collectors import oura
    from healthsync.mcp_server.oauth import stash

    url, state = oura.authorize_url()
    stash(OURA_STATE_KIND, state, {"user_id": tenancy.require_user_id()}, OURA_STATE_TTL)
    return url


def oura_user_for_state(state: str) -> int | None:
    """The user who started an app Oura sign-in with this state (used once), or None."""
    from healthsync.mcp_server.oauth import take

    data = take(OURA_STATE_KIND, state or "")
    uid = (data or {}).get("user_id")
    return int(uid) if uid is not None else None


def oura_finish(code: str) -> str:
    from healthsync.collectors import oura

    oura.exchange_code(code, user_token_store())
    return OURA_CONNECTED
