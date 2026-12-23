"""Passkey pages on the website: sign-in with a passkey from /login, the offer to add one after
a password sign-in, and the Passkeys page (list, add, rename, remove, and the password sign-in
switch).

`register` is called by create_app with the app's own render, login_required,
passkeys_login_required and csrf helpers. The browser side is `static/passkeys.js`, which posts
JSON with the CSRF token in the `X-CSRF-Token` header and follows `{"redirect": url}` or shows
`{"error": message}`.

The app opens the Passkeys page through `/passkeys/open/<token>`, a link from
`POST /api/v1/passkeys/session` (`passkeys.app_link`). The token is used once and at once: the
browser gets a fresh session limited to the Passkeys page (`scope`, `until`) and a redirect to the
clean `/passkeys`, so the token is not left in history or a Referer. Caddy's access log replaces it
(deploy/Caddyfile).

Each challenge is bound to the browser's session through a random `pk_bind` kept in it, so a
challenge made in one browser cannot be answered from another. Failed passkey sign-ins count per IP
and per credential id (`security.throttle`), never globally.
"""

from __future__ import annotations

import secrets
import time
from urllib.parse import urlsplit

from flask import abort, flash, jsonify, redirect, request, session

from healthsync import accounts, mailer, passkeys
from healthsync.security import client_ip, throttle

TOO_MANY = passkeys.TOO_MANY
PAGE_EXPIRED = "This page expired. Reload it and try again."
LINK_EXPIRED = "This link has expired. Go back to the app and open Passkeys again."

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

PAGE = """<h1>Passkeys</h1>
{% if after_reset %}<p class=flash>You are signed in. Add a passkey on this device so you can sign in next time.</p>{% endif %}
{% if from_app %}<p>Signed in as {{ account }}, for this page only.</p>
<p><a href="healthsync://passkeys/done">Back to the app</a></p>{% endif %}
<p>A passkey lets you sign in with your face, fingerprint or device PIN instead of your password.
It stays on your device or in your password manager, and it cannot be guessed or phished.</p>
{% if not email_on %}<p class=muted>Email is not set up, so no notice is sent when passkeys change.</p>{% endif %}
<div class=cards>
<section class=card id=list><h2>Your passkeys</h2>
{% if rows %}<table><tr><th>Name</th><th>Added</th><th>Last used</th><th>Actions</th></tr>
{% for p in rows %}<tr><td>{{ p.name }}</td><td>{{ p.created_at|local(false) }}</td>
<td>{{ p.last_used_at|local(false) if p.last_used_at else 'Not yet' }}</td>
<td><details><summary>Rename</summary><form method=post><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=rename><input type=hidden name=passkey value="{{ p.id }}">
<div class=row><input name=name value="{{ p.name }}" required maxlength={{ name_max }} aria-label="New name for {{ p.name }}">
<button>Save</button></div></form></details>
<details><summary>Remove</summary><form method=post><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=remove><input type=hidden name=passkey value="{{ p.id }}">
<p class=muted>{% if rows|length == 1 and not password_signin %}This is your last passkey, so password sign-in turns back on.
{% else %}You can no longer sign in with it.{% endif %}</p>
<button>Remove this passkey</button></form></details></td></tr>{% endfor %}</table>
{% else %}<p>You have no passkeys yet.</p>{% endif %}</section>

<section class=card id=add><h2>Add a passkey</h2>
<p id="pk-error" class="problem" role="alert" hidden></p>
<span id="pk-support" hidden></span>
<div data-passkey="add" hidden>
<p><label>Name, so you can tell your passkeys apart<br><input id=pk-name maxlength={{ name_max }} placeholder="{{ default_name }}" autocomplete=off></label></p>
<p><button type=button data-passkey="register" data-options-url="{{ url_for('passkey_register_options') }}"
data-verify-url="{{ url_for('passkey_register_verify') }}" data-csrf="{{ csrf }}" data-name-input="pk-name" hidden>Add a passkey</button></p>
</div>
<noscript><p class=muted>Adding a passkey needs JavaScript.</p></noscript></section>

{% if rows %}<section class=card id=password-signin><h2>Allow sign-in with a password</h2>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=password_signin>
{% if password_signin %}<p>Password sign-in is on. You can sign in with a passkey or with your email and password.</p>
<p class=muted>Turning it off means only your passkeys and an emailed reset link can sign you in. It also signs you out of
your other browsers, the healthsync app and Claude, which then sign in again with a passkey.</p>
<p><button name=on value=0>Turn off password sign-in</button></p>
{% else %}<p>Password sign-in is off. Only your passkeys and an emailed reset link can sign you in.</p>
<p><button name=on value=1>Turn on password sign-in</button></p>{% endif %}
</form></section>{% endif %}
</div>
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
        cred_key = passkeys.credential_key(credential)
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

    @app.get("/passkeys/open/<token>")
    def passkeys_open(token: str):
        """The app's link. Spends the token, then starts a session for the Passkeys page only."""
        user = passkeys.open_app_link(token)
        if user is None:
            return render("<h1>Passkeys</h1><p>{{ message }}</p>", message=LINK_EXPIRED), 410
        session.clear()
        session.permanent = False  # a browser-session cookie, so closing the browser also ends it
        session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user), scope=passkeys.APP_SCOPE,
                       until=time.time() + passkeys.APP_SESSION_SECONDS, from_app=True)
        return redirect("/passkeys")

    @app.route("/passkeys/offer", methods=["GET", "POST"])
    @login_required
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

    @app.route("/passkeys", methods=["GET", "POST"])
    @passkeys_login_required
    def passkeys_page():
        uid = session["user_id"]
        if request.method == "POST":
            return _change(uid)
        user = accounts.get(uid)
        return render(PAGE, rows=passkeys.list_for(uid), password_signin=user.password_signin,
                      email_on=mailer.enabled(), from_app=bool(session.get("from_app")), account=user.email,
                      after_reset=request.args.get("after") == "reset", name_max=passkeys.NAME_MAX,
                      default_name=passkeys.default_name(request.headers.get("User-Agent", "")))

    def _change(uid: int):
        """One form action on the Passkeys page. A passkey id that is not the person's own is a 404."""
        action = request.form.get("action")
        try:
            if action in ("rename", "remove"):
                try:
                    pid = int(request.form.get("passkey", ""))
                except ValueError:
                    abort(404)
                if action == "rename":
                    passkeys.rename(uid, pid, request.form.get("name", ""))
                    flash("Passkey renamed.", "message")
                else:
                    if accounts.remove_passkey(uid, pid):
                        # remove_passkey signed every browser out; keep this one.
                        session["pwv"] = accounts.password_version(accounts.get(uid))
                        flash("That was your last passkey, so password sign-in is on again.", "message")
                    else:
                        flash("Passkey removed.", "message")
            elif action == "password_signin" and request.form.get("on") in ("0", "1"):
                on = request.form["on"] == "1"
                accounts.set_password_signin(uid, on)
                # The switch signs every browser out; keep this one.
                session["pwv"] = accounts.password_version(accounts.get(uid))
                flash("Password sign-in turned on." if on else
                      "Password sign-in turned off. Your other browsers are signed out.", "message")
            else:
                abort(400)
        except passkeys.PasskeyError as exc:
            if str(exc) == passkeys.NOT_FOUND:
                abort(404)
            flash(str(exc), "err")
        except accounts.AccountError as exc:
            flash(str(exc), "err")
        return redirect("/passkeys")
