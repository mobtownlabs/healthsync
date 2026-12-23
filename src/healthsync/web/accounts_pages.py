"""Account pages: sign-up (open, or from an invite), profile, password reset, admin, export and deletion.

`register` is called by create_app with the app's own render, login_required and csrf helpers,
so these pages look and behave like the rest of the site.
"""

from __future__ import annotations

import functools
import secrets
import tempfile
from datetime import datetime

from flask import abort, after_this_request, flash, redirect, request, send_file, session, url_for

from healthsync import accounts, legal, mailer
from healthsync.config import get_settings
from healthsync.security import client_ip

reset_throttle = accounts.reset_throttle

COMMON_ZONES = accounts.COMMON_ZONES

SIGNUP = """<h1>Create your healthsync account</h1>
{% if inviter %}<p>{{ inviter }} invited you.</p>{% else %}<p>Already have an account? <a href="{{ signin_url }}">Sign in</a>.</p>{% endif %}
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>Email<br><input type=email name=email value="{{ email }}" {% if locked %}readonly style="opacity:.7"{% endif %} required size=36 autocomplete=username></label>
{% if locked %}<br><small class=muted>This invite is for this address.</small>{% endif %}</p>
<p><label>Your name<br><input name=name value="{{ name }}" size=36 autocomplete=name></label></p>
<p><label>Password, at least 12 characters<br><input type=password name=password required minlength=12 size=36 autocomplete=new-password></label></p>
<p><label>Password again<br><input type=password name=password2 required minlength=12 size=36 autocomplete=new-password></label></p>
<p class=problem>{{ notice }} <a href="/disclaimer" target=_blank rel=noopener>Read the full disclaimer</a>.</p>
<p><label><input type=checkbox name=accept value=yes required> I agree to the
<a href="/terms" target=_blank rel=noopener>Terms of Use</a> and the <a href="/privacy" target=_blank rel=noopener>Privacy Policy</a>,
and I accept the <a href="/disclaimer" target=_blank rel=noopener>disclaimer</a>. {{ accept_label }}</label></p>
<p><button>{{ button }}</button></p></form>"""

SIGNUP_CLOSED = """<h1>Create your healthsync account</h1>
<p>Sign-up is not available on this server right now. Ask whoever runs it for an invite.</p>"""

SIGNUP_CODE = """<h1>Check your email</h1>
<p>We sent a 6-digit code to <strong>{{ email }}</strong>. It works for {{ minutes }} minutes.</p>
{% if shown %}<p class=flash>Email is off on this server, so here is the code: <strong>{{ shown }}</strong></p>{% endif %}
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>Code<br><input name=code required inputmode=numeric autocomplete=one-time-code pattern="[0-9 ]{6,7}" size=10 autofocus></label></p>
<p><button>Create account</button></p></form>
<p class=muted>No email? Check your spam folder, or <a href="{{ restart }}">start again</a>.</p>"""

SIGNUP_GONE = """<h1>Start again</h1><p>This sign-up has expired or was used. <a href="{{ restart }}">Start again</a>.</p>"""

DISCLAIMER_PAGE = """<h1>Disclaimer</h1>
{% for para in paragraphs %}<p>{{ para }}</p>{% endfor %}
<p class=muted>healthsync is open source. Anyone can run their own copy, and whoever runs a server is responsible
for operating it. {{ company }} makes no promise about any server, including one it runs.</p>"""

LEGAL_PAGE = """<h1>{{ title }}</h1>
<p class=muted>Effective {{ effective }}. Version {{ version }}.</p>
{% for heading, paragraphs in sections %}<h2>{{ heading }}</h2>
{% for para in paragraphs %}{% if para is string %}<p>{{ para|urlize }}</p>{% else %}<ul>{% for item in para %}<li>{{ item|urlize }}</li>{% endfor %}</ul>{% endif %}
{% endfor %}{% endfor %}
<p class=muted>See also the {% for label, href in others %}<a href="{{ href }}">{{ label }}</a>{{ ' and ' if loop.first else '.' }}{% endfor %}</p>"""

RESET = """{% if password_signin %}<h1>Choose a new password</h1>
<p class=flash>Resetting the password for <strong>{{ email }}</strong>. If that is not your account, close this page.</p>
{% else %}<h1>Sign in with your reset link</h1>
<p class=flash>Resetting the password for <strong>{{ email }}</strong>. If that is not your account, close this page.</p>
<p>Password sign-in is off for this account.</p>
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><button name=action value=continue>Continue</button></p></form>
<h2>Or choose a password, which turns password sign-in back on</h2>{% endif %}
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>New password, at least 12 characters<br><input type=password name=password required minlength=12 size=36 autocomplete=new-password></label></p>
<p><label>New password again<br><input type=password name=password2 required minlength=12 size=36 autocomplete=new-password></label></p>
<p><button>Save password</button></p></form>
<p class=muted>This signs you out everywhere else, including Claude. Your passkeys are kept.</p>"""

FORGOT = """<h1>Forgot your password</h1>
{% if email_on %}<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p>Enter your email and we will send a link to choose a new password.</p>
<div class=row><input type=email name=email required autocomplete=username placeholder=Email><button>Send link</button></div></form>
{% else %}<p>Ask an admin of this healthsync server for a password reset link.</p>{% endif %}
<p><a href="{{ url_for('login') }}">Back to sign in</a></p>"""

PROFILE = """{% if welcome %}<p class=flash>Welcome to healthsync. Add a few details so your charts can show healthy ranges for you, then
connect your devices on <a href="{{ url_for('connections') }}">Connections</a> and add Claude.</p>{% endif %}
<h1>Profile</h1><p class=muted>Signed in as {{ user.email }}.</p>
<div class=cards>

<section class=card id=about><h2>About you</h2>
<p class=muted>Used to pick healthy ranges for your age, sex and height on the charts, and to show times in your time zone.
Claude sees these through the my_profile tool.</p>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=about>
<p><label>Name<br><input name=name value="{{ user.name }}" size=30></label></p>
<p><label>Sex, for sex-specific ranges<br><select name=sex>
{% for v, label in [('', 'Not set'), ('female', 'Female'), ('male', 'Male')] %}<option value="{{ v }}" {% if user.sex == v %}selected{% endif %}>{{ label }}</option>{% endfor %}
</select></label></p>
<p><label>Birth date<br><input type=date name=birth_date value="{{ user.birth_date }}"></label></p>
<p>Height<br><input type=number name=height_ft min=3 max=8 value="{{ ft }}" style="width:5em" aria-label="Feet"> ft
<input type=number name=height_in min=0 max=11.5 step=0.5 value="{{ inch }}" style="width:5em" aria-label="Inches"> in</p>
<p><label>Time zone<br><select name=timezone>
<optgroup label=Common>{% for z in common %}<option {% if user.timezone == z %}selected{% endif %}>{{ z }}</option>{% endfor %}</optgroup>
<optgroup label="All time zones">{% for z in zones %}<option {% if user.timezone == z and z not in common %}selected{% endif %}>{{ z }}</option>{% endfor %}</optgroup>
</select></label></p>
<p><button>Save</button></p></form></section>

<section class=card id=medications><h2>Medications</h2>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=medications>
<p><label>Medications you take, separated by commas<br><input name=medications value="{{ user.medications }}" size=50></label></p>
<p><label>Other names for them, as name=standard name pairs separated by commas<br>
<input name=drug_aliases value="{{ user.drug_aliases }}" size=50 placeholder="brand name=generic name"></label></p>
<p class=muted>Doses logged under another name are counted as the standard one, so a brand and its generic are not doubled.</p>
<p><button>Save</button></p></form></section>


<section class=card id=password><h2>Password</h2>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=password>
<p><input type=password name=current required placeholder="Current password" autocomplete=current-password size=30></p>
<p><input type=password name=password required minlength=12 placeholder="New password, 12 or more characters" autocomplete=new-password size=30></p>
<p><input type=password name=password2 required minlength=12 placeholder="New password again" autocomplete=new-password size=30></p>
<p><button>Change password</button></p></form>
<p class=muted>Changing it signs you out on your other browsers.</p></section>

<section class=card id=passkeys><h2>Passkeys</h2>
<p>Sign in with your face, fingerprint or device PIN instead of your password. You can also turn off password sign-in.</p>
<p><a href="/passkeys">Manage passkeys</a></p></section>

<section class=card id=data><h2>Your data</h2>
<p>Download everything healthsync stores for you: one spreadsheet file per kind of data, plus your profile, in a zip.</p>
<form method=get action="{{ url_for('export_data') }}"><button>Download my data</button></form></section>

<section class=card id=delete><h2>Delete account</h2>
<p>Deletes your account and everything stored for it: health data, uploads, connections to Oura and Garmin, your API key
and Claude's access. This cannot be undone. Nightly backups keep a copy for up to 120 days, then it is gone for good.</p>
<form method=post onsubmit="return confirm('Delete your account and all of your data?')"><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=delete>
<p><input type=email name=confirm_email required placeholder="Type your email to confirm" size=30 autocomplete=off></p>
<p><input type=password name=current required placeholder="Your password" autocomplete=current-password size=30></p>
<p><button>Delete my account</button></p></form></section>
</div>"""

ADMIN = """<h1>Admin</h1>
{% if link %}<section class=card><h2>{{ link_title }}</h2>
<p>{{ link_note }}</p>
<div class=row><input id=new-link value="{{ link }}" readonly aria-label="Link">
<button type=button onclick="navigator.clipboard.writeText(document.getElementById('new-link').value);this.textContent='Copied'">Copy</button></div>
<p class=muted>This is the only time the link is shown. It works once.</p></section>{% endif %}
<div class=cards>
<section class=card><h2>Invite someone</h2>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=invite>
<div class=row><input type=email name=email placeholder="Their email (optional, locks the invite to it)" autocomplete=off>
<button>Create invite link</button></div></form>
<p class=muted>{% if email_on %}With an email, the link is sent to them.{% else %}Email is not set up, so copy the link and send it yourself.{% endif %}
Links work once and expire after {{ invite_days }} days. Anyone can also create an account at /signup without one.</p>
{% if invites %}<table><tr><th>Invite for</th><th>Expires</th><th></th></tr>
{% for i in invites %}<tr><td>{{ i.email or 'anyone with the link' }}</td><td>{{ i.expires|local(false) }}</td>
<td><form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=revoke>
<input type=hidden name=invite value="{{ i.token_hash }}"><button class=link>Cancel</button></form></td></tr>{% endfor %}</table>{% endif %}
</section>

<section class=card id=people><h2>People</h2>
<table><tr><th>Email</th><th>Name</th><th>Joined</th><th>Role</th><th>Status</th><th>Actions</th></tr>
{% for u in users %}<tr><td>{{ u.email }}{% if u.id == me.id %} <small>(you)</small>{% endif %}</td><td>{{ u.name }}</td>
<td>{{ u.created_at|local(false) if u.created_at else '' }}</td>
<td>{% if me.is_owner and u.id != me.id %}<form method=post class=row><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=role><input type=hidden name=user value="{{ u.id }}">
<select name=role aria-label="Role for {{ u.email }}" onchange="this.form.submit()">
{% for r in roles %}<option value="{{ r }}" {% if u.role == r %}selected{% endif %}>{{ role_labels[r] }}</option>{% endfor %}
</select><noscript><button>Save</button></noscript></form>{% else %}{{ role_labels[u.role] }}{% endif %}</td>
<td>{% if u.dormant %}<span class="light stale">Dormant</span><br><small>since {{ u.disabled_at|local(false) }}</small>{% else %}<span class="light ok">Active</span>{% endif %}
{% if passkey_counts[u.id] %}<br><small>{{ passkey_counts[u.id] }} passkey{{ '' if passkey_counts[u.id] == 1 else 's' }}</small>{% endif %}
{% if not u.password_signin %}<br><small>Password sign-in off</small>{% endif %}</td>
<td>{% if can_manage(me, u) %}
<form method=post style="display:inline"><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=user value="{{ u.id }}">
<button class=link name=action value=reset>Reset link</button> ·
{% if passkey_counts[u.id] %}<button class=link name=action value=remove_passkeys onclick="return confirm(this.dataset.confirm)" data-confirm="Remove all passkeys for {{ u.email }}? Their other browsers are signed out and password sign-in is turned on. They get an email.">Remove passkeys</button> ·{% endif %}
{% if not u.password_signin %}<button class=link name=action value=password_signin_on>Turn on password sign-in</button> ·{% endif %}
{% if u.dormant %}<button class=link name=action value=reactivate>Reactivate</button>{% else %}
<button class=link name=action value=dormant onclick="return confirm(this.dataset.confirm)" data-confirm="Make {{ u.email }} dormant? They are signed out, cannot sign in, and their syncs and Claude access stop. Their data is kept.">Make dormant</button>{% endif %}</form>
<details><summary>Delete</summary><form method=post><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=delete><input type=hidden name=user value="{{ u.id }}">
<p class=muted>Deletes the account and all of its data. This cannot be undone.</p>
<input type=email name=confirm_email required placeholder="Type {{ u.email }}" autocomplete=off>
<button onclick="return confirm(this.dataset.confirm)" data-confirm="Delete {{ u.email }} and all of their data?">Delete account</button></form></details>
{% endif %}</td></tr>{% endfor %}</table>
<p class=muted>Owners change roles and manage anyone; admins invite people and manage members. Nobody, owners included,
can see another person's health data. Dormant accounts keep their data but cannot sign in, sync or use Claude.
People delete their own accounts on their Profile page.</p></section>

<section class=card><h2>Account log</h2>
{% if events %}<table><tr><th>When</th><th>Who</th><th>What</th><th>Account</th></tr>
{% for e in events %}<tr><td>{{ e.at|local(false) }}</td><td>{{ e.actor_email }}</td>
<td>{{ {'role': 'Role changed', 'dormant': 'Made dormant', 'reactivated': 'Reactivated', 'deleted': 'Deleted', 'reset link': 'Reset link made', 'passkeys removed': 'Passkeys removed', 'password sign-in on': 'Password sign-in turned on'}.get(e.action, e.action) }}{% if e.detail and e.action != 'deleted' %}, {{ e.detail }}{% endif %}</td>
<td>{{ e.target_email or e.detail }}</td></tr>{% endfor %}</table>{% else %}<p class=muted>Nothing yet.</p>{% endif %}</section>
</div>"""


def register(app, render, login_required, csrf) -> None:
    settings = get_settings()

    def link(endpoint: str, token: str) -> str:
        return settings.public_url.rstrip("/") + url_for(endpoint, token=token)

    def check_csrf() -> None:
        expected = session.get("csrf")
        if not expected or not secrets.compare_digest(request.form.get("csrf", ""), expected):
            abort(400, "Form expired. Reload the page and try again.")

    def sign_in(user, proved: bool = True) -> None:
        session.clear()
        session.permanent = True
        session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user))
        # A new account's password or an emailed reset link is fresh proof, so a passkey can be added
        # right after. A reset link an admin was shown is not.
        if proved:
            from healthsync.web.passkeys_pages import mark_proved

            mark_proved()

    def admin_required(view):
        @functools.wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            user = accounts.get(session["user_id"])
            if not user or not user.is_admin:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    # ------------------------------------------------------------ sign-up from an invite

    @app.route("/invite/<token>", methods=["GET", "POST"])
    def signup(token: str):
        info = accounts.invite_info(token)
        if info is None:
            return render("<h1>This invite has expired</h1><p>The link was already used or is too old. Ask for a new one.</p>"), 410
        form = {"email": info["email"], "name": ""}
        if request.method == "POST":
            check_csrf()
            form = {"email": info["email"] or request.form.get("email", ""), "name": request.form.get("name", "")}
            try:
                user = accounts.sign_up(token, form["email"], form["name"], request.form.get("password", ""),
                                        request.form.get("password2", ""), request.form.get("accept") == "yes")
            except accounts.AccountError as exc:
                flash(str(exc), "err")
            else:
                sign_in(user)
                return redirect(url_for("profile", welcome=1))
        return render(SIGNUP, inviter=info["inviter"] or "an admin", locked=info["email_locked"], button="Create account",
                      notice=legal.DISCLAIMER_SHORT, accept_label=legal.ACCEPT_LABEL, **form)

    # ------------------------------------------------------------ open sign-up

    def signup_open() -> bool:
        return mailer.enabled() or settings.signup_code_on_page

    def sign_in_request(request_id: str) -> tuple[str, bool]:
        """A sign-in request from the app or Claude that is still waiting (or empty), and whether it is
        the healthsync app's. Only the app's is finished by signing up: a Claude client must be
        allowed on its own sign-in page, which says what it may read."""
        from healthsync.mcp_server.oauth import APP_CLIENT_ID, OwnerOAuthProvider

        client = OwnerOAuthProvider().pending_client(request_id) if request_id else None
        return (request_id, client == APP_CLIENT_ID) if client else ("", False)

    @app.route("/signup", methods=["GET", "POST"])
    def open_signup():
        request_id, _ = sign_in_request(request.args.get("request", ""))
        signin_url = f"/mcp-login?request={request_id}" if request_id else url_for("login")
        if not signup_open():
            return render(SIGNUP_CLOSED), (403 if request.method == "POST" else 200)
        form = {"email": "", "name": ""}
        status = 200
        if request.method == "POST":
            check_csrf()
            form = {"email": request.form.get("email", ""), "name": request.form.get("name", "")}
            ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
            try:
                pending, code = accounts.start_signup(form["email"], form["name"], request.form.get("password", ""),
                                                      request.form.get("password2", ""), request.form.get("accept") == "yes",
                                                      ip, request_id)
            except accounts.TooMany as exc:
                flash(str(exc), "err")
                status = 429
            except accounts.AccountError as exc:
                flash(str(exc), "err")
            else:
                if code and not mailer.enabled():
                    session["signup_shown"] = {pending: code}  # only when the server shows codes on the page
                return redirect(url_for("signup_code", pending=pending))
        return render(SIGNUP, inviter="", locked=False, button="Continue", signin_url=signin_url,
                      notice=legal.DISCLAIMER_SHORT, accept_label=legal.ACCEPT_LABEL, **form), status

    @app.route("/signup/<pending>", methods=["GET", "POST"])
    def signup_code(pending: str):
        info = accounts.signup_pending(pending)
        restart = url_for("open_signup", request=(info or {}).get("request") or None)
        if info is None:
            return render(SIGNUP_GONE, restart=restart), 410
        shown = (session.get("signup_shown") or {}).get(pending, "") if not mailer.enabled() else ""
        if request.method == "POST":
            check_csrf()
            try:
                user, request_id = accounts.confirm_signup(pending, request.form.get("code", ""))
            except accounts.AccountError as exc:
                flash(str(exc), "err")
                if accounts.signup_pending(pending) is None:
                    return render(SIGNUP_GONE, restart=restart), 410
                return render(SIGNUP_CODE, email=info["email"], minutes=accounts.SIGNUP_MINUTES, shown=shown,
                              restart=restart), 400
            session.pop("signup_shown", None)
            waiting, is_app = sign_in_request(request_id)
            if waiting and is_app:
                from healthsync.mcp_server.oauth import AuthorizeError, OwnerOAuthProvider

                try:
                    return redirect(OwnerOAuthProvider().complete_authorization(request_id, user.id))
                except AuthorizeError:
                    pass  # the app gave up waiting; the account exists, so sign in to the website instead
            elif waiting:
                return redirect(f"/mcp-login?request={waiting}")  # Claude asks for Allow there
            sign_in(user)
            return redirect(url_for("profile", welcome=1))
        return render(SIGNUP_CODE, email=info["email"], minutes=accounts.SIGNUP_MINUTES, shown=shown, restart=restart)

    @app.get("/disclaimer")
    def disclaimer():
        return render(DISCLAIMER_PAGE, paragraphs=legal.DISCLAIMER, company=legal.COMPANY)

    def legal_page(title: str, sections, others):
        return render(LEGAL_PAGE, title=title, sections=sections, others=others,
                      effective=legal.EFFECTIVE_DATE, version=legal.TERMS_VERSION)

    @app.get("/terms")
    def terms():
        return legal_page("Terms of Use", legal.TERMS, [("Privacy Policy", "/privacy"), ("Disclaimer", "/disclaimer")])

    @app.get("/privacy")
    def privacy():
        return legal_page("Privacy Policy", legal.PRIVACY, [("Terms of Use", "/terms"), ("Disclaimer", "/disclaimer")])

    # ------------------------------------------------------------ password reset

    @app.route("/reset/<token>", methods=["GET", "POST"])
    def reset_password(token: str):
        user = accounts.reset_user(token)
        if user is None:
            return render("<h1>This reset link has expired</h1><p>It was already used or is too old. Ask for a new one.</p>"), 410
        shown_to_admin = accounts.reset_shown_to_admin(token)
        if request.method == "POST":
            check_csrf()
            try:
                if request.form.get("action") == "continue":
                    used = accounts.redeem_reset_without_password(token)
                else:
                    used = accounts.redeem_reset_checked(token, request.form.get("password", ""),
                                                         request.form.get("password2", ""))
            except accounts.AccountError as exc:
                flash(str(exc), "err")
            else:
                # Read the account again: the reset changed what the session must carry.
                sign_in(accounts.get(used.id), proved=not shown_to_admin)
                return redirect("/passkeys?after=reset")
        # A link an admin was shown must set a new password, so it offers no Continue.
        return render(RESET, email=user.email, password_signin=user.password_signin or shown_to_admin)

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if request.method == "POST" and mailer.enabled():
            check_csrf()
            ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
            accounts.request_reset(request.form.get("email", ""), ip, lambda token: link("reset_password", token))
            # The same answer whether or not the email has an account.
            flash("If that email has an account, a link to reset the password is on its way.")
            return redirect(url_for("login"))
        return render(FORGOT, email_on=mailer.enabled())

    # ------------------------------------------------------------ profile

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        uid = session["user_id"]
        if request.method == "POST":
            action = request.form.get("action")
            try:
                if action == "about":
                    ft, inch = request.form.get("height_ft", ""), request.form.get("height_in", "")
                    height = (float(ft or 0) * 12 + float(inch or 0)) * 2.54 if (ft or inch) else 0.0
                    accounts.update_profile(uid, name=request.form.get("name", ""), sex=request.form.get("sex", ""),
                                            birth_date=request.form.get("birth_date", ""), height_cm=round(height, 1),
                                            timezone=request.form.get("timezone", "UTC"))
                    flash("Saved.")
                elif action == "medications":
                    accounts.update_profile(uid, medications=request.form.get("medications", ""),
                                            drug_aliases=request.form.get("drug_aliases", ""))
                    flash("Saved.")
                elif action == "password":
                    accounts.change_password(uid, request.form.get("current", ""), request.form.get("password", ""),
                                             confirm=request.form.get("password2", ""))
                    session["pwv"] = accounts.password_version(accounts.get(uid))
                    flash("Password changed. Your other browsers are signed out.")
                elif action == "delete":
                    accounts.delete_confirmed(uid, request.form.get("confirm_email", ""), request.form.get("current", ""))
                    session.clear()
                    flash("Your account and its data are deleted.")
                    return redirect(url_for("login"))
            except (accounts.AccountError, ValueError) as exc:
                flash(str(exc) if isinstance(exc, accounts.AccountError) else "Check the numbers you entered.", "err")
            return redirect(url_for("profile") + {"about": "#about", "medications": "#medications",
                                                  "password": "#password", "delete": "#delete"}.get(action, ""))
        user = accounts.get(uid)
        inches = (user.height_cm or 0) / 2.54
        return render(
            PROFILE,
            user=user,
            ft=int(inches // 12) if inches else "",
            inch=f"{round((inches % 12) * 2) / 2:g}" if inches else "",
            common=COMMON_ZONES,
            zones=accounts.time_zones(),
            welcome=request.args.get("welcome") == "1",
        )

    @app.get("/profile/export")
    @login_required
    def export_data():
        tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
        tmp.close()
        accounts.export_zip(session["user_id"], tmp.name)

        @after_this_request
        def cleanup(resp):
            import os

            try:
                os.unlink(tmp.name)
            except OSError:
                pass
            return resp

        return send_file(tmp.name, mimetype="application/zip", as_attachment=True,
                         download_name=f"healthsync-export-{datetime.now():%Y-%m-%d}.zip")

    # ------------------------------------------------------------ admin

    @app.route("/admin", methods=["GET", "POST"])
    @admin_required
    def admin():
        shown: dict = {}
        if request.method == "POST":
            action = request.form.get("action")
            try:
                if action == "invite":
                    sent = accounts.issue_invite(session["user_id"], request.form.get("email", ""), lambda t: link("signup", t))
                    if sent["sent_to"]:
                        flash(f"Invite sent to {sent['sent_to']}.")
                    else:
                        shown = {"link": sent["link"], "link_title": "Invite link",
                                 "link_note": "Send this to the person you are inviting." + (" It only works for " + sent["only_for"] + "." if sent["only_for"] else "")}
                elif action == "revoke":
                    accounts.revoke_invite(request.form.get("invite", ""))
                    flash("Invite cancelled.")
                elif action == "reset":
                    sent = accounts.issue_reset_link(session["user_id"], int(request.form.get("user", "0") or 0),
                                                     lambda t: link("reset_password", t))
                    if sent["sent_to"]:
                        flash(f"Reset link sent to {sent['sent_to']}.")
                    else:
                        shown = {"link": sent["link"], "link_title": f"Password reset link for {sent['email']}",
                                 "link_note": f"Send this to them. It works for {sent['life']}."}
                elif action == "remove_passkeys":
                    n = accounts.admin_remove_passkeys(session["user_id"], int(request.form.get("user", "0") or 0))
                    flash(f"Removed {n} passkey{'s' if n != 1 else ''}. Password sign-in is on and their browsers were signed out.")
                elif action == "password_signin_on":
                    accounts.admin_password_signin_on(session["user_id"], int(request.form.get("user", "0") or 0))
                    flash("Password sign-in turned on. Their browsers were signed out.")
                elif action == "role":
                    accounts.set_role(session["user_id"], int(request.form.get("user", "0")), request.form.get("role", ""))
                    flash("Role changed.")
                elif action in ("dormant", "reactivate"):
                    accounts.set_dormant(session["user_id"], int(request.form.get("user", "0")), action == "dormant")
                    flash("Account made dormant. Its data is kept." if action == "dormant" else "Account reactivated.")
                elif action == "delete":
                    accounts.admin_delete(session["user_id"], int(request.form.get("user", "0")), request.form.get("confirm_email", ""))
                    flash("Account and its data deleted.")
            except (accounts.AccountError, ValueError) as exc:
                flash(str(exc) if isinstance(exc, accounts.AccountError) else "Something in that form was not right.", "err")
            if not shown:
                return redirect(url_for("admin") + ("#people" if action in ("role", "dormant", "reactivate", "delete", "reset", "remove_passkeys", "password_signin_on") else ""))
        invites = [{"email": i.email, "expires": datetime.fromtimestamp(i.expires_at).astimezone().isoformat(), "token_hash": i.token_hash}
                   for i in accounts.pending_invites()]
        users = accounts.all_users()
        return render(ADMIN, users=users, passkey_counts={u.id: accounts.passkey_count_for(u.id) for u in users}, invites=invites, email_on=mailer.enabled(),
                      me=accounts.get(session["user_id"]), roles=accounts.ROLES, role_labels=accounts.ROLE_LABELS,
                      can_manage=accounts.can_manage, events=accounts.recent_events(),
                      invite_days=accounts.INVITE_DAYS, link=shown.get("link"), link_title=shown.get("link_title"),
                      link_note=shown.get("link_note"))
