"""Passkeys on /mcp-login, the sign-in page of the healthsync app and of Claude's connector.

Everything runs on the one route, picked by `?passkey=` on a POST, so Caddy needs no new path:

- `options` and `verify` sign in with a passkey. The challenge is bound to the sign-in request
  (`mcp:<request>`) and kept on the server under a random, single-use ticket that only the page
  that asked for it receives. A good answer completes the authorization, as a password does.
  Failures count per IP and per credential id (`security.throttle`), never globally, and an
  attempt that is already blocked records nothing.
- After a password sign-in, when `accounts.passkey_offer_due`, the page offers a passkey instead of
  redirecting. The signed-in user is kept server-side under a fresh random offer token
  (`pk_signed_in`), never under the request id, which is in the URL: anyone holding that URL could
  otherwise finish the sign-in as the person. The token goes to the offer page only, in its forms
  and in the passkey script's JSON body (`data-offer`). It is read from a body only, never from a
  URL or a header, because access logs keep both. Every use checks that the token belongs to this
  request. The page names the account the passkey is for, so someone pushed into another person's
  sign-in (a site posting that person's password to this page) sees it is not their own. `register-options` and
  `register-verify` add a passkey (challenge bound to `mcp:<request>:<offer>`) and then finish
  the sign-in; `continue` finishes it, and with `not_now=1` hides the offer for 30 days.

The browser side is `web/static/passkeys.js`, served by the website on the same origin. No inline
script and no user data in the page beyond the request id and the offer token, both escaped.
"""

from __future__ import annotations

import hmac
import html
import secrets
from urllib.parse import quote

from mcp.server.auth.provider import AuthorizeError

from healthsync import accounts, legal, passkeys
from healthsync.mcp_server.oauth import PENDING_TTL, OwnerOAuthProvider, peek, stash, take
from healthsync.passkeys import EXPIRED, TOO_MANY, PasskeyError
from healthsync.security import throttle

OFFER_KIND = "pk_signed_in"
NO_MATCH = "That email and password do not match."
HINT = "If you turned off password sign-in, use your passkey or the reset link."

_provider = OwnerOAuthProvider()


class TooMany(PasskeyError):
    """Too many failed passkey sign-ins from this IP or with this credential."""

    def __init__(self) -> None:
        super().__init__(TOO_MANY)


def url(request_id: str, passkey: str = "") -> str:
    """This page's address for a request, optionally with a passkey step. Not HTML-escaped."""
    base = f"/mcp-login?request={quote(request_id or '', safe='')}"
    return f"{base}&passkey={passkey}" if passkey else base


def page(body: str) -> str:
    """The sign-in page's frame around body, with the disclaimer and the legal links."""
    return f"""<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1">
<title>healthsync sign in</title><style>body{{font:16px system-ui;max-width:360px;margin:15vh auto;padding:0 16px}}
input,button{{font:inherit;width:100%;padding:10px;margin-top:8px;box-sizing:border-box}}.e{{color:#b00}}
.m{{font-size:13px;color:#666}}[hidden]{{display:none!important}}
.notice{{margin-top:24px;font-size:13px;background:#fbeaea;padding:8px 10px;border-radius:6px}}.foot{{margin-top:16px;font-size:13px;color:#666}}
@media (prefers-color-scheme:dark){{body{{color:#efefef;background:#191919}}a{{color:#7fb4f5}}
input,button{{background:#2a2a2a;color:#efefef;border:1px solid #4c4c4c}}.e{{color:#f06a6b}}.m,.foot{{color:#a8a8a8}}
.notice{{background:#3a2020}}}}</style></head>
<body>{body}
<p class=notice>{html.escape(legal.DISCLAIMER_SHORT)}
<a href="/disclaimer" target=_blank>Read the disclaimer</a>. By signing in you agree to the
<a href="/terms" target=_blank>Terms of Use</a> and <a href="/privacy" target=_blank>Privacy Policy</a>.</p>
<p class=foot>{legal.COPYRIGHT}</p></body></html>"""


def _sign_in_bind(request_id: str) -> str:
    return f"mcp:{request_id}"


def _offer_bind(request_id: str, offer: str) -> str:
    return f"mcp:{request_id}:{offer}"


def _complete(request_id: str, user_id: int) -> str:
    """Finish the authorization for user_id: the redirect back to the client, with its code.
    A dormant account never signs in."""
    user = accounts.get(user_id)
    if user is None or user.dormant:
        raise PasskeyError(EXPIRED)
    try:
        return _provider.complete_authorization(request_id, user_id)
    except AuthorizeError as exc:
        raise PasskeyError(EXPIRED) from exc


# ---------------------------------------------------------------- sign in with a passkey


def options(request_id: str) -> dict:
    """Options for navigator.credentials.get(), bound to this sign-in request."""
    if not request_id or _provider.pending_client(request_id) is None:
        raise PasskeyError(EXPIRED)
    return passkeys.authentication_options(_sign_in_bind(request_id))


def verify(request_id: str, body, ip: str) -> str:
    """Check a passkey answer and complete the authorization. Returns the redirect to the client.
    Raises TooMany when this IP or credential is blocked, PasskeyError otherwise."""
    body = body if isinstance(body, dict) else {}
    credential = body.get("credential")
    cred_key = passkeys.credential_key(credential)
    # A blocked attempt records nothing, so unknown ids sent after a block cannot grow the table.
    if throttle.blocked(ip=ip, credential=cred_key):
        raise TooMany()
    try:
        if not request_id or _provider.pending_client(request_id) is None:
            raise PasskeyError(EXPIRED)
        if not isinstance(credential, dict):
            raise PasskeyError(passkeys.DID_NOT_WORK)
        user = passkeys.authenticate(_sign_in_bind(request_id), body.get("ticket"), credential)
    except PasskeyError:
        throttle.fail(ip=ip, credential=cred_key)
        raise
    return _complete(request_id, user.id)


# ---------------------------------------------------------------- the offer after a password sign-in


def start_offer(request_id: str, user_id: int) -> str:
    """Keep the person signed in to this request while the offer shows. Returns the offer token."""
    offer = secrets.token_urlsafe(32)
    stash(OFFER_KIND, offer, {"user_id": int(user_id), "request_id": request_id}, PENDING_TTL)
    return offer


def _offer_user(request_id: str, offer, use: bool = False) -> int:
    """The user an offer token signed in, checked against this request. With use, the token is
    spent. Raises the expired message for a missing, spent, foreign or out of date token."""
    if not isinstance(offer, str) or not offer or not request_id:
        raise PasskeyError(EXPIRED)
    data = peek(OFFER_KIND, offer)
    if not data or not hmac.compare_digest(str(data.get("request_id", "")).encode(), request_id.encode()):
        raise PasskeyError(EXPIRED)
    if use and take(OFFER_KIND, offer) is None:
        raise PasskeyError(EXPIRED)
    user_id = data.get("user_id")
    user = accounts.get(user_id) if isinstance(user_id, int) else None
    if user is None or user.dormant:
        raise PasskeyError(EXPIRED)
    return user.id


def offer_html(request_id: str, offer: str, email: str) -> str:
    """The offer page for the account with this email: add a passkey, or go on without one."""
    o = html.escape(offer)
    cont = html.escape(url(request_id, "continue"))
    return page(f"""<h2>Add a passkey for next time</h2>
<p>A passkey lets you sign in with your face, fingerprint or device PIN instead of your password.
It stays on your device or in your password manager, and it cannot be guessed or phished.</p>
<p>This adds a passkey to <strong>{html.escape(email)}</strong>. If that is not your account, do not add one.</p>
<p><button type=button data-passkey="register" data-options-url="{html.escape(url(request_id, 'register-options'))}"
data-verify-url="{html.escape(url(request_id, 'register-verify'))}" data-offer="{o}" hidden>Add a passkey</button></p>
<p id="pk-error" class=e role=alert hidden></p>
<span id="pk-support" hidden></span>
<div data-passkey="not-now" hidden><form method=post action="{cont}"><input type=hidden name=offer value="{o}">
<input type=hidden name=not_now value=1><button>Not now</button></form>
<p class=m>Not now hides this for 30 days. You can add a passkey later from your profile.</p></div>
<form method=post action="{cont}"><input type=hidden name=offer value="{o}"><button>Continue</button></form>
<script src="/static/passkeys.js"></script>""")


def register_options(request_id: str, offer) -> dict:
    """Options for navigator.credentials.create() for the person the offer signed in."""
    user_id = _offer_user(request_id, offer)
    return passkeys.registration_options(user_id, _offer_bind(request_id, offer))


def register_verify(request_id: str, offer, body, user_agent: str) -> None:
    """Store the passkey from the answer to register_options."""
    user_id = _offer_user(request_id, offer)
    body = body if isinstance(body, dict) else {}
    credential, name = body.get("credential"), body.get("name")
    if not isinstance(credential, dict):
        raise PasskeyError(passkeys.NOT_ADDED)
    passkeys.register(user_id, _offer_bind(request_id, offer), body.get("ticket"), credential,
                      name=name if isinstance(name, str) else "", user_agent=user_agent)


def finish(request_id: str, offer, not_now: bool) -> str:
    """Spend the offer token and complete the authorization. "Not now" also hides the offer."""
    user_id = _offer_user(request_id, offer, use=True)
    if not_now:
        accounts.hide_passkey_offer(user_id)
    return _complete(request_id, user_id)
