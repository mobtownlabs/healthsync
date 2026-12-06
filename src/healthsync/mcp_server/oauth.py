"""Single-user OAuth 2.1 authorization server for the MCP endpoint.

Claude (claude.ai, the apps, Claude Code) connects to a remote MCP server by registering
itself (dynamic client registration), sending the user to /authorize, and exchanging the
returned code for tokens. Here /authorize sends the browser to a passphrase page; only the
owner's passphrase completes the flow. Registration is limited to known redirect URIs, and
every code and token is stored as a SHA-256 hash.
"""

from __future__ import annotations

import time
from typing import Any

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
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import delete, select

from healthsync.config import get_settings
from healthsync.db.models import OAuthClient, OAuthGrant, session_scope
from healthsync.security import new_token, token_hash

SCOPE = "health"
PENDING_TTL = 600
CODE_TTL = 300
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600


def redirect_allowed(uri: str, allowed: list[str]) -> bool:
    """Exact match, or a loopback prefix (Claude Code picks a random local port)."""
    for entry in allowed:
        if entry in ("http://localhost", "http://127.0.0.1"):
            if uri.startswith(entry + ":") or uri.startswith(entry + "/"):
                return True
        elif uri == entry:
            return True
    return False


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


def _drop(secret: str) -> None:
    with session_scope() as s:
        s.execute(delete(OAuthGrant).where(OAuthGrant.token_hash == token_hash(secret)))


def purge_expired() -> int:
    with session_scope() as s:
        return s.execute(delete(OAuthGrant).where(OAuthGrant.expires_at < time.time())).rowcount or 0


def _subject(grant) -> str | None:
    uid = (grant.data or {}).get("user_id")
    return str(uid) if uid is not None else None


class OwnerOAuthProvider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with session_scope() as s:
            row = s.get(OAuthClient, client_id)
            return OAuthClientInformationFull.model_validate(row.info) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        allowed = get_settings().allowed_redirects
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris or not all(redirect_allowed(u, allowed) for u in uris):
            raise RegistrationError(
                error="invalid_redirect_uri", error_description="Redirect URI is not on this server's allowlist."
            )
        with session_scope() as s:
            s.merge(OAuthClient(client_id=client_info.client_id, info=client_info.model_dump(mode="json")))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not redirect_allowed(str(params.redirect_uri), get_settings().allowed_redirects):
            raise AuthorizeError(error="invalid_request", error_description="Redirect URI not allowed.")
        request_id = new_token(24)
        _put("pending", request_id, client.client_id, params.model_dump(mode="json"), PENDING_TTL)
        return f"{get_settings().public_url.rstrip('/')}/mcp-login?request={request_id}"

    # Called by the sign-in page once a user has signed in.
    def complete_authorization(self, request_id: str, user_id: int) -> str:
        pending = _get("pending", request_id)
        if pending is None:
            raise AuthorizeError(error="access_denied", error_description="Login request expired. Start again.")
        _drop(request_id)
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

    def _issue(self, client_id: str, scopes: list[str], resource: str | None, user_id: int | None) -> OAuthToken:
        if user_id is None:
            raise TokenError(error="invalid_grant", error_description="This grant has no user; sign in again.")
        access, refresh = new_token(), new_token()
        meta: dict[str, Any] = {"scopes": scopes, "resource": resource, "user_id": int(user_id)}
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
        _drop(refresh_token.token)  # rotate
        uid = int(refresh_token.subject) if refresh_token.subject and str(refresh_token.subject).isdigit() else None
        return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource, uid)

    async def load_access_token(self, token: str) -> AccessToken | None:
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

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        _drop(token.token)
        with session_scope() as s:
            # Revoking either token ends that user's session with this client.
            for g in s.scalars(select(OAuthGrant).where(OAuthGrant.client_id == token.client_id, OAuthGrant.kind.in_(["access", "refresh"]))):
                if str((g.data or {}).get("user_id")) == str(token.subject):
                    s.delete(g)
