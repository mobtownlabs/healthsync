"""OAuth 2.1 authorization server for the MCP endpoint and the healthsync app.

Claude (claude.ai, the apps, Claude Code) connects to a remote MCP server by registering
itself (dynamic client registration), sending the user to /authorize, and exchanging the
returned code for tokens. Here /authorize sends the browser to the sign-in page (/mcp-login);
only a healthsync account's email and password completes the flow. Registration is limited to
known redirect URIs, and every code and token is stored as a SHA-256 hash.

The healthsync app (iOS, Android and web) is one more client: the built-in public client
`healthsync-app`, never registered dynamically. It signs in with PKCE (S256) and is sent back
only to the URIs in the `APP_ALLOWED_REDIRECTS` setting. Every token carries the resource it
was issued for, and the two never mix: the app's tokens are for `{PUBLIC_URL}/api/v1` and are
refused on /mcp, and Claude's tokens are for `{PUBLIC_URL}/mcp` and are refused on /api/v1.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import delete, select

from healthsync import assistants
from healthsync.config import get_settings
from healthsync.db.models import OAuthClient, OAuthGrant, session_scope
from healthsync.security import new_token, token_hash

SCOPE = "health"
PENDING_TTL = 600
CODE_TTL = 300
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600
APP_CLIENT_ID = "healthsync-app"


def redirect_allowed(uri: str, allowed: list[str]) -> bool:
    """Exact match, a loopback prefix (Claude Code and local app builds pick a random port), or
    an entry that is a bare scheme such as "exp://" (Expo Go, whose address changes per network)."""
    for entry in allowed:
        if entry in ("http://localhost", "http://127.0.0.1"):
            if uri.startswith(entry + ":") or uri.startswith(entry + "/"):
                return True
        elif entry.endswith("://"):
            if uri.startswith(entry) and len(uri) > len(entry):
                return True
        elif uri == entry:
            return True
    return False


log = logging.getLogger(__name__)


def connector_redirect_allowed(uri: str) -> bool:
    """An AI assistant's return address: a known assistant's (see `assistants`) or one in MCP_ALLOWED_REDIRECTS."""
    return assistants.redirect_known(uri) or redirect_allowed(uri, get_settings().allowed_redirects)


def _log_refused(uris: list[str]) -> None:
    # Only scheme and host, so an assistant's per-person id in the path never reaches the logs.
    for u in uris:
        if not connector_redirect_allowed(u):
            parts = urlsplit(u)
            log.warning("Refused an MCP client's return address on %s://%s", parts.scheme, parts.hostname)


def _base() -> str:
    return get_settings().public_url.rstrip("/")


def api_resource() -> str:
    """The resource (audience) of the app's tokens."""
    return _base() + "/api/v1"


def same_resource(a: str | None, b: str) -> bool:
    return bool(a) and str(a).rstrip("/").lower() == b.rstrip("/").lower()


def app_redirects() -> list[str]:
    """Where the app may be sent back to: the configured list, plus the web build on this origin."""
    return [*get_settings().app_redirects, _base() + "/auth/callback"]


class AppClient(OAuthClientInformationFull):
    """The built-in first-party client. Its redirect URIs are checked against app_redirects(),
    which allows patterns (loopback ports, exp://) that a registered client record cannot hold."""

    def validate_redirect_uri(self, redirect_uri):
        if redirect_uri is None or not redirect_allowed(str(redirect_uri), app_redirects()):
            raise InvalidRedirectUriError("Redirect URI is not allowed for the healthsync app.")
        return redirect_uri


def app_client() -> AppClient:
    exact = [u for u in app_redirects() if "://" in u and not u.endswith("://") and not u.startswith("http://localhost")
             and not u.startswith("http://127.0.0.1")]
    return AppClient(
        client_id=APP_CLIENT_ID,
        client_name="healthsync app",
        redirect_uris=[AnyUrl(u) for u in exact] or None,
        token_endpoint_auth_method="none",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        scope=SCOPE,
    )


def _put(kind: str, secret: str, client_id: str, data: dict, ttl: int) -> None:
    with session_scope() as s:
        s.merge(
            OAuthGrant(
                token_hash=token_hash(secret),
                kind=kind,
                client_id=client_id,
                data=data,
                expires_at=time.time() + ttl,
            )
        )


def _get(kind: str, secret: str) -> OAuthGrant | None:
    with session_scope() as s:
        g = s.get(OAuthGrant, token_hash(secret))
        if g is None or g.kind != kind:
            return None
        if g.expires_at < time.time():
            s.delete(g)
            return None
        s.expunge(g)
        return g


def _drop(secret: str) -> int:
    """Remove a grant. Returns how many rows went, so a caller can tell it was the one to remove it."""
    with session_scope() as s:
        return s.execute(delete(OAuthGrant).where(OAuthGrant.token_hash == token_hash(secret))).rowcount or 0


def purge_expired() -> int:
    with session_scope() as s:
        return s.execute(delete(OAuthGrant).where(OAuthGrant.expires_at < time.time())).rowcount or 0


def keep_pending(request_id: str, seconds: int) -> None:
    """Keep a sign-in request waiting at least this long from now, for a sign-up started from it
    (whose emailed code lives longer than PENDING_TTL)."""
    with session_scope() as s:
        g = s.get(OAuthGrant, token_hash(request_id)) if request_id else None
        if g is not None and g.kind == "pending" and g.expires_at >= time.time():
            g.expires_at = max(g.expires_at, time.time() + seconds)


def stash(kind: str, secret: str, data: dict, ttl: int) -> None:
    """Keep a short-lived server-side value under a hashed secret (e.g. an Oura sign-in state)."""
    _put(kind, secret, APP_CLIENT_ID, data, ttl)


def peek(kind: str, secret: str) -> dict | None:
    """Read a stashed value without using it up. None when it is missing, expired or of another kind."""
    if not secret:
        return None
    g = _get(kind, secret)
    return dict(g.data or {}) if g else None


def take(kind: str, secret: str) -> dict | None:
    """Read and remove a stashed value. None when it is missing, expired or of another kind, or when
    another request removed it first (so a value is used once even when two requests race)."""
    if not secret:
        return None
    g = _get(kind, secret)
    if g is None or not _drop(secret):
        return None
    return dict(g.data or {})


def access_token_info(token: str) -> AccessToken | None:
    """The stored access token, or None when it is unknown or expired. Sync, for Flask."""
    g = _get("access", token)
    if g is None:
        return None
    return AccessToken(
        token=token,
        client_id=g.client_id,
        scopes=g.data["scopes"],
        expires_at=int(g.expires_at),
        resource=g.data.get("resource"),
        subject=_subject(g),
    )


def session_of(token: str) -> str | None:
    """The sign-in session (family) an access token belongs to. Refreshing keeps the family."""
    g = _get("access", token)
    return (g.data or {}).get("family") if g else None


def end_sessions(user_id: int, client_id: str | None = None, family: str | None = None, keep_family: str | None = None) -> int:
    """Delete a user's access and refresh tokens: one session (family), one client's, or all,
    optionally keeping one session. Returns how many were removed."""
    n = 0
    with session_scope() as s:
        stmt = select(OAuthGrant).where(OAuthGrant.kind.in_(["access", "refresh"]))
        if client_id is not None:
            stmt = stmt.where(OAuthGrant.client_id == client_id)
        for g in s.scalars(stmt):
            data = g.data or {}
            if str(data.get("user_id")) != str(user_id):
                continue
            if family is not None and data.get("family") != family:
                continue
            if keep_family is not None and data.get("family") == keep_family:
                continue
            s.delete(g)
            n += 1
    return n


def _subject(grant) -> str | None:
    uid = (grant.data or {}).get("user_id")
    return str(uid) if uid is not None else None


class OwnerOAuthProvider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        if client_id == APP_CLIENT_ID:
            return app_client()
        with session_scope() as s:
            row = s.get(OAuthClient, client_id)
            return OAuthClientInformationFull.model_validate(row.info) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if client_info.client_id == APP_CLIENT_ID:
            raise RegistrationError(error="invalid_client_metadata", error_description="That client id is reserved.")
        if not uris or not all(connector_redirect_allowed(u) for u in uris):
            _log_refused(uris)
            raise RegistrationError(
                error="invalid_redirect_uri", error_description="Redirect URI is not on this server's allowlist."
            )
        with session_scope() as s:
            s.merge(OAuthClient(client_id=client_info.client_id, info=client_info.model_dump(mode="json")))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        is_app = client.client_id == APP_CLIENT_ID
        uri = str(params.redirect_uri)
        if not (redirect_allowed(uri, app_redirects()) if is_app else connector_redirect_allowed(uri)):
            raise AuthorizeError(error="invalid_request", error_description="Redirect URI not allowed.")
        # Each client gets tokens for its own resource only (see the module docstring).
        if is_app:
            if params.resource and not same_resource(params.resource, api_resource()):
                raise AuthorizeError(error="invalid_target", error_description="The healthsync app may only ask for the healthsync API.")
            params.resource = api_resource()
        elif params.resource and same_resource(params.resource, api_resource()):
            raise AuthorizeError(error="invalid_target", error_description="Only the healthsync app may ask for the healthsync API.")
        request_id = new_token(24)
        _put("pending", request_id, client.client_id, params.model_dump(mode="json"), PENDING_TTL)
        return f"{get_settings().public_url.rstrip('/')}/mcp-login?request={request_id}"

    def pending_client(self, request_id: str) -> str | None:
        """The client id of a sign-in in progress, so the sign-in page can say who is asking."""
        g = _get("pending", request_id) if request_id else None
        return g.client_id if g else None

    def pending_assistant(self, request_id: str) -> str:
        """What to call the assistant asking in a sign-in in progress, from its return address."""
        g = _get("pending", request_id) if request_id else None
        return assistants.name_for(str((g.data or {}).get("redirect_uri") or "")) if g else assistants.UNKNOWN

    # Called by the sign-in page once a user has signed in.
    def complete_authorization(self, request_id: str, user_id: int) -> str:
        pending = _get("pending", request_id)
        if pending is None:
            raise AuthorizeError(error="access_denied", error_description="Login request expired. Start again.")
        # Only the caller whose delete removed the request mints a code, so two racing completions get one.
        if not _drop(request_id):
            raise AuthorizeError(error="access_denied", error_description="Login request expired. Start again.")
        params = AuthorizationParams.model_validate(pending.data)
        code = new_token(32)
        _put(
            "code",
            code,
            pending.client_id,
            {
                "scopes": params.scopes or [SCOPE],
                "code_challenge": params.code_challenge,
                "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "resource": params.resource,
                "user_id": int(user_id),
            },
            CODE_TTL,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        g = _get("code", authorization_code)
        if g is None or g.client_id != client.client_id:
            return None
        return AuthorizationCode(
            code=authorization_code,
            client_id=g.client_id,
            expires_at=g.expires_at,
            scopes=g.data["scopes"],
            code_challenge=g.data["code_challenge"],
            redirect_uri=AnyUrl(g.data["redirect_uri"]),
            redirect_uri_provided_explicitly=g.data["redirect_uri_provided_explicitly"],
            resource=g.data.get("resource"),
            subject=_subject(g),
        )

    def _issue(self, client_id: str, scopes: list[str], resource: str | None, user_id: int | None, family: str | None = None) -> OAuthToken:
        if user_id is None:
            raise TokenError(error="invalid_grant", error_description="This grant has no user; sign in again.")
        access, refresh = new_token(), new_token()
        # family names one sign-in session. It survives refreshes, so signing out ends just that one.
        meta: dict[str, Any] = {"scopes": scopes, "resource": resource, "user_id": int(user_id), "family": family or new_token(12)}
        _put("access", access, client_id, meta, ACCESS_TTL)
        _put("refresh", refresh, client_id, meta, REFRESH_TTL)
        return OAuthToken(
            access_token=access, token_type="Bearer", expires_in=ACCESS_TTL, refresh_token=refresh, scope=" ".join(scopes)
        )

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        if _get("code", authorization_code.code) is None:
            raise TokenError(error="invalid_grant", error_description="Code already used or expired.")
        _drop(authorization_code.code)
        uid = int(authorization_code.subject) if authorization_code.subject and str(authorization_code.subject).isdigit() else None
        return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource, uid)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        g = _get("refresh", refresh_token)
        if g is None or g.client_id != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=g.client_id,
            scopes=g.data["scopes"],
            expires_at=int(g.expires_at),
            resource=g.data.get("resource"),
            subject=_subject(g),
        )

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        old = _get("refresh", refresh_token.token)
        if old is None:
            raise TokenError(error="invalid_grant", error_description="Refresh token already used or expired.")
        _drop(refresh_token.token)  # rotate
        uid = int(refresh_token.subject) if refresh_token.subject and str(refresh_token.subject).isdigit() else None
        return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource, uid,
                           (old.data or {}).get("family"))

    async def load_access_token(self, token: str) -> AccessToken | None:
        return access_token_info(token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        g = _get("refresh" if isinstance(token, RefreshToken) else "access", token.token)
        family = (g.data or {}).get("family") if g else None
        _drop(token.token)
        if token.subject is None or not str(token.subject).isdigit():
            return
        # Revoking either token ends that sign-in session. Older grants with no session id end
        # every session of that user with this client, as before.
        end_sessions(int(token.subject), client_id=token.client_id, family=family)
