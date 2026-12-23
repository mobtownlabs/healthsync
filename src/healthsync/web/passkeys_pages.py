"""Passkey pages on the website: sign-in with a passkey from /login, and the offer to add one after
a password sign-in.

`register` is called by create_app with the app's own render, login_required,
passkeys_login_required and csrf helpers. The browser side is `static/passkeys.js`, which posts
JSON with the CSRF token in the `X-CSRF-Token` header and follows `{"redirect": url}` or shows
`{"error": message}`.

Each challenge is bound to the browser's session through a random `pk_bind` kept in it, so a
challenge made in one browser cannot be answered from another. Failed passkey sign-ins count per IP
and per credential id (`security.throttle`), never globally.
"""

from __future__ import annotations

import secrets
from urllib.parse import urlsplit

from flask import abort, flash, jsonify, redirect, request, session

from healthsync import accounts, passkeys
from healthsync.security import client_ip, throttle

TOO_MANY = "Too many attempts. Try again in 15 minutes."
PAGE_EXPIRED = "This page expired. Reload it and try again."

OFFER = """<h1>Add a passkey for next time</h1>
<p>A passkey lets you sign in with your face, fingerprint or device PIN instead of your password.
It stays on your device or in your password manager, and it cannot be guessed or phished.</p>
<p><button type=button data-passkey="register" data-options-url="{{ url_for('passkey_register_options') }}"
data-verify-url="{{ url_for('passkey_register_verify') }}" data-csrf="{{ csrf }}" data-next="{{ next }}" hidden>Add a passkey</button></p>
<p id="pk-error" class="problem" role="alert" hidden></p>
<span id="pk-support" hidden></span>
<div data-passkey="not-now" hidden><form method=post action="{{ url_for('passkey_offer', next=next) }}"><input type=hidden name=csrf value="{{ csrf }}">
<button name=action value=not_now>Not now</button></form>
<p class=muted>Not now hides this for 30 days. You can add a passkey later from your profile.</p></div>
<p><a href="{{ next }}">Continue</a></p>
<script src="/static/passkeys.js"></script>"""


def safe_next(nxt: str | None) -> str:
    """A redirect target on this site only: a path, never another host. Browsers drop tabs and
    newlines from a URL and read a backslash as a slash, so a path like "/", tab, "/evil.example"
    would leave the site. Anything with a control character or a backslash, or that parses with a
    scheme or a host, gives "/"."""
    if not isinstance(nxt, str) or not nxt.startswith("/") or nxt.startswith("//"):
        return "/"
    if "\\" in nxt or any(ord(c) < 0x20 or ord(c) == 0x7F for c in nxt):
        return "/"
    try:
        parts = urlsplit(nxt)
    except ValueError:
        return "/"
    if parts.scheme or parts.netloc or not parts.path.startswith("/") or parts.path.startswith("//"):
        return "/"
    return nxt


def _bind() -> str:
    """This browser session's random value that every challenge is bound to, made on first use."""
    if not session.get("pk_bind"):
        session["pk_bind"] = secrets.token_urlsafe(24)
    return session["pk_bind"]


def _csrf_header_ok() -> bool:
    expected = session.get("csrf")
    return bool(expected) and secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), expected)


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _credential_key(credential) -> str:
    """The credential id to count failures under, or "" when the body has none worth keeping."""
    cid = credential.get("id") if isinstance(credential, dict) else None
    limit = (passkeys.CREDENTIAL_ID_MAX * 4 + 2) // 3  # base64url length of the largest allowed id
    return cid if isinstance(cid, str) and 0 < len(cid) <= limit else ""


def register(app, render, login_required, passkeys_login_required, csrf) -> None:
    @app.post("/login/passkey/options")
    def passkey_signin_options():
        if not _csrf_header_ok():
            return _error(PAGE_EXPIRED)
        return jsonify(passkeys.authentication_options(_bind()))

    @app.post("/login/passkey/verify")
    def passkey_signin_verify():
        if not _csrf_header_ok():
            return _error(PAGE_EXPIRED)
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        credential = body.get("credential")
        ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
        cred_key = _credential_key(credential)
        # A blocked attempt records nothing, so unknown ids sent after a block cannot grow the table.
        if throttle.blocked(ip=ip, credential=cred_key):
            return _error(TOO_MANY, 429)
        try:
            if not isinstance(credential, dict):
                raise passkeys.PasskeyError(passkeys.DID_NOT_WORK)
            user = passkeys.authenticate(session.get("pk_bind", ""), body.get("ticket"), credential)
        except passkeys.PasskeyError as exc:
            throttle.fail(ip=ip, credential=cred_key)
            return _error(str(exc))
        session.clear()
        session.permanent = True
        session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user))
        return jsonify({"redirect": safe_next(request.args.get("next"))})

    @app.route("/passkeys/offer", methods=["GET", "POST"])
    @passkeys_login_required
    def passkey_offer():
        nxt = safe_next(request.args.get("next"))
        if request.method == "POST":
            if request.form.get("action") == "not_now":
                accounts.hide_passkey_offer(session["user_id"])
            return redirect(nxt)
        if not accounts.passkey_offer_due(accounts.get(session["user_id"])):
            return redirect(nxt)
        return render(OFFER, next=nxt)

    @app.post("/passkeys/register/options")
    @passkeys_login_required
    def passkey_register_options():
        return jsonify(passkeys.registration_options(session["user_id"], _bind()))

    @app.post("/passkeys/register/verify")
    @passkeys_login_required
    def passkey_register_verify():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400)
        credential, name = body.get("credential"), body.get("name")
        try:
            if not isinstance(credential, dict):
                raise passkeys.PasskeyError(passkeys.NOT_ADDED)
            passkeys.register(session["user_id"], _bind(), body.get("ticket"), credential,
                              name=name if isinstance(name, str) else "",
                              user_agent=request.headers.get("User-Agent", ""))
        except passkeys.PasskeyError as exc:
            return _error(str(exc))
        flash("Passkey added.", "message")
        nxt = body.get("next")
        return jsonify({"redirect": safe_next(nxt) if isinstance(nxt, str) and nxt else "/passkeys?added=1"})
