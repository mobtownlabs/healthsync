"""Connections to Oura, Garmin and FreeStyle Libre: their status lights and the steps to connect each one. Apple
Health and Health Connect are listed with their lights once the healthsync app has sent data.

The web Connections page and /api/v1/connections both call these, so the two never drift apart.
Everything acts for the signed-in user (healthsync.tenancy) and their own token store.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from healthsync import assistants, jobs, queries, tenancy
from healthsync.config import get_settings
from healthsync.tenancy import user_token_store

GARMIN_KEY_NAME = "garmin_api_key"
OURA_STATE_KIND = "oura_state"
OURA_STATE_TTL = 900
STRAVA_STATE_KIND = "strava_state"

GARMIN_KEY_SAVED = ("Garmin key saved. It is stored encrypted and never shown again. Your last 90 days are "
                    "syncing now, which takes a few minutes.")
GARMIN_BP_SIGNED_IN = "Signed in to Garmin Connect. Blood pressure readings arrive with the next sync."
GARMIN_BP_NEEDS_CODE = "Garmin sent you a one-time code. Enter it to finish signing in."
GARMIN_BP_SIGNED_OUT = "Signed out of Garmin Connect. Blood pressure stops syncing until you sign in again."
# Sources most people never connect. Unconnected, they stay out of the overall light.
OPTIONAL = ("strava", "libre")
LIBRE_CONNECTED = "Libre connected. Readings from the last 12 hours are coming in now, then every 5 minutes."
LIBRE_DISCONNECTED = "Libre disconnected. Readings already in healthsync stay."
# The one copy of the Libre setup steps, shown by the website and the app (GET /api/v1/connections).
LIBRE_STEPS = [
    "Install LibreLinkUp from the App Store or Google Play. It is Abbott's app for caregivers, separate from the "
    "Libre app that reads your sensor.",
    "In LibreLinkUp, create a new account with an email you do not use for the Libre app or LibreView. If it says "
    "the email already has an account, use another email. Do not reset the password there, because that can change "
    "the password of your Libre app and LibreView too.",
    "In the Libre app, open the menu, then Connected Apps (Share in some countries), then LibreLinkUp, and tap Add "
    "Connection. Enter the LibreLinkUp account's email and tap Add.",
    "Open LibreLinkUp, accept the invitation, and accept Abbott's terms if it asks. Your glucose should show there.",
    "Come back here and sign in with that LibreLinkUp email and password.",
]
LIBRE_NOTES = [
    "The LibreLinkUp account must follow only you. healthsync refuses an account that follows anyone else, so it "
    "never reads someone else's glucose.",
    "Readings reach LibreLinkUp only while the Libre app is running on your phone, near the sensor and online. "
    "healthsync checks every 5 minutes.",
    "LibreLinkUp keeps only 12 hours, so readings start from when you connect.",
    "If you change the LibreLinkUp password, or LibreLinkUp asks you to accept new terms, sign in here again.",
    "Your password goes to Abbott once and is never stored.",
    "When you are done, check that you can still sign in at libreview.com with your main account. If you cannot, "
    "reset that password at libreview.com, then update it in any app or assistant that saved it.",
]
OURA_CONNECTED = ("Oura connected. Your last 90 days are syncing now, which takes a few minutes. After that, new "
                  "data comes in twice a day.")
STRAVA_CONNECTED = "Strava connected. The first sync pulls your last 90 days."
STRAVA_DISCONNECTED = "Strava disconnected. Its workouts were removed from healthsync."
STRAVA_REFUSED = "Strava did not connect. Try again, or check that this Strava app may connect more athletes."
STRAVA_NOT_AVAILABLE = "Strava is not available for this account."


def overview(session) -> dict:
    """Each source's status, whether it is connected, its traffic light, and an overall light."""
    from healthsync import timefmt
    from healthsync.collectors import garmin_bp

    store = user_token_store()
    status = {r["source"]: r for r in queries.sync_status(session)}
    key = store.load(GARMIN_KEY_NAME) or {}
    strava_ok = strava_available()
    connected = connected_sources(status, strava_ok)
    health = {src: queries.connection_health(status.get(src), connected[src]) for src in connected}
    # A Strava or Libre that was never connected is an option, not a fault, so it stays out of the overall light.
    lights = [h["level"] for src, h in health.items() if src not in OPTIONAL or connected[src]]
    summary = "ok" if all(level == "ok" for level in lights) else ("error" if "error" in lights else "stale")
    return {
        "status": status,
        "connected": connected,
        "strava_available": strava_ok,
        "health": health,
        "summary": summary,
        "garmin_key_saved": (key.get("saved_at") or "")[:10] or None,
        "garmin_bp_code_pending": garmin_bp.pending_login(store),
        "claude": queries.claude_connection(session, tenancy.require_user_id()),
        "assistant_guides": assistants.guides(),
        "libre_guide": {"steps": LIBRE_STEPS, "notes": LIBRE_NOTES},
        "next_sync": timefmt.next_sync(),
        "mcp_url": get_settings().public_url.rstrip("/") + "/mcp",
    }


def connected_sources(status: dict, strava_ok: bool | None = None) -> dict[str, bool]:
    """Whether each source is connected, from the saved credentials. `status` is sync_status by
    source; Apple Health and Health Connect count as connected once the app has sent something.
    Strava is listed only when it is available to this person or they still hold its token."""
    from healthsync.collectors import garmin_bp

    store = user_token_store()
    connected = {
        "oura": bool(store.load("oura")),
        "garmin": bool((store.load(GARMIN_KEY_NAME) or {}).get("key")),
        "garmin_bp": bool((store.load(garmin_bp.TOKEN_NAME) or {}).get("tokens")),
        "libre": bool((store.load("libre") or {}).get("token")),
    }
    strava_token = store.load("strava")
    # A person with a Strava token always sees it, so they can always disconnect and delete their data.
    if strava_token or (strava_available() if strava_ok is None else strava_ok):
        connected["strava"] = bool(strava_token)
    connected.update({p: True for p in queries.PHONE if p in status})
    return connected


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
    jobs.start_first_sync("garmin")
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


# ---------------------------------------------------------------- FreeStyle Libre


LIBRE_TOO_MANY = "Too many LibreLinkUp sign-ins that failed. Wait 15 minutes and try again."


def libre_start(email: str, password: str, ip: str = "") -> str:
    """Sign in to LibreLinkUp and start the first sync. Raises libre.LoginError. Failed tries are limited
    per account and per address (security.throttle), so the server cannot be used to guess LibreLinkUp
    passwords, which could get its address blocked by Abbott for everyone."""
    from healthsync.collectors import libre
    from healthsync.security import throttle

    who = f"libre-u{tenancy.require_user_id()}"
    if throttle.blocked(who, ip):
        raise libre.LoginError(LIBRE_TOO_MANY)
    try:
        libre.start_login(email, password, user_token_store())
    except libre.LoginError:
        throttle.fail(who, ip)
        raise
    clear_error("libre")
    jobs.start_first_sync("libre")
    return LIBRE_CONNECTED


def libre_disconnect() -> str:
    from healthsync.collectors import libre

    user_token_store().save(libre.TOKEN_NAME, {})
    return LIBRE_DISCONNECTED


# ---------------------------------------------------------------- Oura


class OuraStateError(ValueError):
    """The Oura state is unknown, expired, used, or belongs to another user or session."""


def oura_start_for_app(app_session: str | None) -> str:
    """The Oura sign-in URL for the app's in-app browser. The app has no cookie session, so the
    state is kept on the server with the user and app session that started it, for 15 minutes.

    The server never finishes an app-started sign-in by itself: the callback only hands the code
    back to the app (oura_app_return_url), and the app finishes with its own bearer token
    (oura_finish_for_app). Otherwise anyone sent the authorize link could approve it and have
    their Oura account stored on the starter's account."""
    from healthsync.collectors import oura
    from healthsync.mcp_server.oauth import stash

    url, state = oura.authorize_url()
    stash(OURA_STATE_KIND, state, {"user_id": tenancy.require_user_id(), "session": app_session}, OURA_STATE_TTL)
    return url


def is_app_oura_state(state: str) -> bool:
    """Whether this is an unexpired, unused state of an app-started Oura sign-in. Does not use it up."""
    from healthsync.mcp_server.oauth import peek

    return peek(OURA_STATE_KIND, state or "") is not None


def app_scheme() -> str:
    """The app's own URL scheme, taken from the first custom-scheme redirect in APP_ALLOWED_REDIRECTS."""
    for uri in get_settings().app_redirects:
        scheme = uri.split("://", 1)[0] if "://" in uri else ""
        if scheme and scheme not in ("http", "https", "exp"):
            return scheme
    return "healthsync"


def oura_app_return_url(code: str, state: str) -> str:
    """Where the Oura callback sends the browser for an app-started sign-in: back into the app."""
    import urllib.parse

    return f"{app_scheme()}://oura/callback?" + urllib.parse.urlencode({"code": code, "state": state})


def oura_finish_for_app(code: str, state: str, app_session: str | None) -> str:
    """Finish an app-started Oura sign-in for the signed-in user. The state must be unexpired,
    unused, and started by this same user and app session. It is used up before the exchange."""
    from healthsync.mcp_server.oauth import peek, take

    data = peek(OURA_STATE_KIND, state or "")
    if (
        data is None
        or str(data.get("user_id")) != str(tenancy.require_user_id())
        or data.get("session") != app_session
        or not take(OURA_STATE_KIND, state)
    ):
        raise OuraStateError("This Oura sign-in has expired or was not started here. Start connecting Oura again.")
    if not (code or "").strip():
        raise OuraStateError("Oura sent no code. Start connecting Oura again.")
    return oura_finish(code.strip())


def oura_finish(code: str) -> str:
    from healthsync.collectors import oura

    oura.exchange_code(code, user_token_store())
    clear_error("oura")
    jobs.start_first_sync("oura")
    return OURA_CONNECTED


# ---------------------------------------------------------------- Strava


class StravaStateError(ValueError):
    """The Strava state is unknown, expired, used, or belongs to another user or session, or Strava refused."""


def strava_available() -> bool:
    """Whether the current user sees Strava: the app is configured, and either Strava is open to
    everyone or this user is an owner or admin."""
    from healthsync import accounts

    settings = get_settings()
    if not settings.strava_client_id:
        return False
    if settings.strava_open:
        return True
    user = accounts.get(tenancy.require_user_id())
    return user is not None and user.role in ("owner", "admin")


def _require_strava() -> None:
    from healthsync.accounts import PermissionDenied

    if not strava_available():
        raise PermissionDenied(STRAVA_NOT_AVAILABLE)


def strava_start_for_app(app_session: str | None) -> str:
    """The Strava sign-in URL for the app's in-app browser, with its state kept on the server
    exactly as for Oura (see oura_start_for_app)."""
    from healthsync.collectors import strava
    from healthsync.mcp_server.oauth import stash

    _require_strava()
    url, state = strava.authorize_url()
    stash(STRAVA_STATE_KIND, state, {"user_id": tenancy.require_user_id(), "session": app_session}, OURA_STATE_TTL)
    return url


def is_app_strava_state(state: str) -> bool:
    """Whether this is an unexpired, unused state of an app-started Strava sign-in. Does not use it up."""
    from healthsync.mcp_server.oauth import peek

    return peek(STRAVA_STATE_KIND, state or "") is not None


def strava_app_return_url(code: str, state: str) -> str:
    """Where the Strava callback sends the browser for an app-started sign-in: back into the app."""
    import urllib.parse

    return f"{app_scheme()}://strava/callback?" + urllib.parse.urlencode({"code": code, "state": state})


def strava_finish_for_app(code: str, state: str, app_session: str | None) -> str:
    """Finish an app-started Strava sign-in for the signed-in user. The state must be unexpired,
    unused, and started by this same user and app session. It is used up before the exchange."""
    from healthsync.mcp_server.oauth import peek, take

    _require_strava()
    data = peek(STRAVA_STATE_KIND, state or "")
    if (
        data is None
        or str(data.get("user_id")) != str(tenancy.require_user_id())
        or data.get("session") != app_session
        or not take(STRAVA_STATE_KIND, state)
    ):
        raise StravaStateError("This Strava sign-in has expired or was not started here. Start connecting Strava again.")
    if not (code or "").strip():
        raise StravaStateError("Strava sent no code. Start connecting Strava again.")
    return strava_finish(code.strip())


def strava_finish(code: str) -> str:
    import httpx

    from healthsync.collectors import strava

    _require_strava()
    try:
        strava.exchange_code(code, user_token_store())
    except httpx.HTTPError:
        raise StravaStateError(STRAVA_REFUSED) from None
    clear_error("strava")
    return STRAVA_CONNECTED


def strava_disconnect() -> str:
    """Tell Strava to drop access (any failure is ignored), then delete this user's Strava rows,
    the token and the last sync error."""
    from healthsync.collectors import strava
    from healthsync.db.models import session_scope

    store = user_token_store()
    # Anyone with a Strava token can always delete their Strava data, even if Strava is no longer offered to them.
    if not store.load(strava.TOKEN_NAME):
        _require_strava()
    try:
        strava.deauthorize(store)
    except Exception:  # noqa: BLE001 - the person's data goes either way, including StravaRevoked
        pass
    with session_scope() as s:
        strava.delete_all(s)
    store.save(strava.TOKEN_NAME, {})
    clear_error("strava")
    return STRAVA_DISCONNECTED
