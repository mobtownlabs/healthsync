"""Account pages: sign-up from an invite, profile, password reset, admin, export and deletion.

`register` is called by create_app with the app's own render, login_required and csrf helpers,
so these pages look and behave like the rest of the site.
"""

from __future__ import annotations

import functools
import secrets
import tempfile
from datetime import datetime, timezone
from zoneinfo import available_timezones

from flask import abort, after_this_request, flash, redirect, request, send_file, session, url_for

from healthsync import accounts, legal, mailer
from healthsync.config import get_settings
from healthsync.security import LoginThrottle, client_ip

# Reset emails per address and per visitor, so the forgot page cannot be used to flood an inbox.
reset_throttle = LoginThrottle(per_email=3, per_ip=10, window=3600)

COMMON_ZONES = [
    "America/New_York", "America/Chicago", "America/Denver", "America/Phoenix", "America/Los_Angeles",
    "America/Anchorage", "Pacific/Honolulu", "Europe/London", "Europe/Paris", "Asia/Tokyo", "Australia/Sydney", "UTC",
]

API_KEY_HELP = """<p class=muted>healthsync uses Claude to group your meals into foods and estimate their nutrition. That runs on
your own Anthropic API key, so the cost (usually a few cents a month) is billed to you. Create a key at
<a href="https://console.anthropic.com/settings/keys" target=_blank rel="noopener noreferrer">console.anthropic.com</a>,
under Settings, then API keys. It is stored encrypted and never shown again.</p>"""

SIGNUP = """<h1>Create your healthsync account</h1>
{% if inviter %}<p>{{ inviter }} invited you.</p>{% endif %}
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>Email<br><input type=email name=email value="{{ email }}" {% if locked %}readonly style="opacity:.7"{% endif %} required size=36 autocomplete=username></label>
{% if locked %}<br><small class=muted>This invite is for this address.</small>{% endif %}</p>
<p><label>Your name<br><input name=name value="{{ name }}" size=36 autocomplete=name></label></p>
<p><label>Password, at least 12 characters<br><input type=password name=password required minlength=12 size=36 autocomplete=new-password></label></p>
<p><label>Password again<br><input type=password name=password2 required minlength=12 size=36 autocomplete=new-password></label></p>
<p><label>Anthropic API key<br><input type=password name=api_key required size=36 autocomplete=off placeholder="sk-ant-..."></label></p>
""" + API_KEY_HELP + """
<p class=problem>{{ notice }} <a href="/disclaimer" target=_blank rel=noopener>Read the full disclaimer</a>.</p>
<p><label><input type=checkbox name=accept value=yes required> I agree to the
<a href="/terms" target=_blank rel=noopener>Terms of Use</a> and the <a href="/privacy" target=_blank rel=noopener>Privacy Policy</a>,
and I accept the <a href="/disclaimer" target=_blank rel=noopener>disclaimer</a>. {{ accept_label }}</label></p>
<p><button>Create account</button></p></form>"""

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

RESET = """<h1>Choose a new password</h1><p>For {{ email }}.</p>
<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>New password, at least 12 characters<br><input type=password name=password required minlength=12 size=36 autocomplete=new-password></label></p>
<p><label>New password again<br><input type=password name=password2 required minlength=12 size=36 autocomplete=new-password></label></p>
<p><button>Save password</button></p></form>
<p class=muted>Saving signs you out everywhere else, including Claude, which will ask you to sign in again.</p>"""

FORGOT = """<h1>Forgot your password</h1>
{% if email_on %}<form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p>Enter your email and we will send a link to choose a new password.</p>
<div class=row><input type=email name=email required autocomplete=username placeholder=Email><button>Send link</button></div></form>
{% else %}<p>Ask the person who invited you to healthsync for a password reset link.</p>{% endif %}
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

<section class=card id=api-key><h2>Anthropic API key</h2>
<p>{% if has_key %}A key is saved.{% else %}No key saved, so meals are not grouped into foods or given nutrition estimates.{% endif %}</p>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=api_key>
<div class=row><input type=password name=api_key required autocomplete=off placeholder="{{ 'Paste a new key to replace it' if has_key else 'sk-ant-...' }}">
<button>{{ 'Replace key' if has_key else 'Save key' }}</button></div></form>
""" + API_KEY_HELP + """</section>

<section class=card id=password><h2>Password</h2>
<form method=post><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=action value=password>
<p><input type=password name=current required placeholder="Current password" autocomplete=current-password size=30></p>
<p><input type=password name=password required minlength=12 placeholder="New password, 12 or more characters" autocomplete=new-password size=30></p>
<p><input type=password name=password2 required minlength=12 placeholder="New password again" autocomplete=new-password size=30></p>
<p><button>Change password</button></p></form>
<p class=muted>Changing it signs you out on your other browsers.</p></section>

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
Links work once and expire after {{ invite_days }} days. Each person adds their own Anthropic API key when signing up.</p>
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
<td>{% if u.dormant %}<span class="light stale">Dormant</span><br><small>since {{ u.disabled_at|local(false) }}</small>{% else %}<span class="light ok">Active</span>{% endif %}</td>
<td>{% if can_manage(me, u) %}
<form method=post style="display:inline"><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=user value="{{ u.id }}">
<button class=link name=action value=reset>Reset link</button> ·
{% if u.dormant %}<button class=link name=action value=reactivate>Reactivate</button>{% else %}
<button class=link name=action value=dormant onclick="return confirm('Make {{ u.email }} dormant? They are signed out, cannot sign in, and their syncs and Claude access stop. Their data is kept.')">Make dormant</button>{% endif %}</form>
<details><summary>Delete</summary><form method=post><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=action value=delete><input type=hidden name=user value="{{ u.id }}">
<p class=muted>Deletes the account and all of its data. This cannot be undone.</p>
<input type=email name=confirm_email required placeholder="Type {{ u.email }}" autocomplete=off>
<button onclick="return confirm('Delete {{ u.email }} and all of their data?')">Delete account</button></form></details>
{% endif %}</td></tr>{% endfor %}</table>
<p class=muted>Owners change roles and manage anyone; admins invite people and manage members. Nobody, owners included,
can see another person's health data. Dormant accounts keep their data but cannot sign in, sync or use Claude.
People delete their own accounts on their Profile page.</p></section>

<section class=card><h2>Account log</h2>
{% if events %}<table><tr><th>When</th><th>Who</th><th>What</th><th>Account</th></tr>
{% for e in events %}<tr><td>{{ e.at|local(false) }}</td><td>{{ e.actor_email }}</td>
<td>{{ {'role': 'Role changed', 'dormant': 'Made dormant', 'reactivated': 'Reactivated', 'deleted': 'Deleted', 'reset link': 'Reset link made'}.get(e.action, e.action) }}{% if e.detail and e.action != 'deleted' %}, {{ e.detail }}{% endif %}</td>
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

    def sign_in(user) -> None:
        session.clear()
        session.permanent = True
        session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user))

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
        from healthsync import meal_tags, sql_sandbox
        from healthsync.db.models import get_engine
        from healthsync.tenancy import user_token_store

        inv = accounts.open_invite(token)
        if inv is None:
            return render("<h1>This invite has expired</h1><p>The link was already used or is too old. Ask for a new one.</p>"), 410
        inviter = accounts.get(inv.created_by) if inv.created_by else None
        form = {"email": inv.email, "name": ""}
        if request.method == "POST":
            check_csrf()
            form = {"email": inv.email or request.form.get("email", ""), "name": request.form.get("name", "")}
            password, api_key = request.form.get("password", ""), request.form.get("api_key", "").strip()
            problem = None
            if request.form.get("accept") != "yes":
                problem = "Please read the Terms of Use, the Privacy Policy and the disclaimer, then tick the box to accept them."
            elif password != request.form.get("password2", ""):
                problem = "The two passwords do not match."
            elif len(password) < accounts.MIN_PASSWORD:
                problem = f"Use a password of at least {accounts.MIN_PASSWORD} characters."
            elif accounts.find(form["email"]):
                problem = "An account with that email already exists. Sign in instead."
            else:
                problem = meal_tags.check_api_key(api_key)
            if problem is None:
                try:
                    user = accounts.redeem_invite(token, form["email"], password, name=form["name"],
                                                  timezone=(inviter.timezone if inviter else "UTC"),
                                                  terms_accepted_at=datetime.now(timezone.utc),
                                                  terms_version=legal.TERMS_VERSION)
                except accounts.AccountError as exc:
                    problem = str(exc)
            if problem:
                flash(problem, "err")
            else:
                user_token_store(user.id).save(meal_tags.API_KEY_NAME, {"key": api_key, "saved_at": datetime.now().isoformat()})
                with get_engine().begin() as conn:
                    sql_sandbox.ensure_user_views(conn, user.id)
                sign_in(user)
                return redirect(url_for("profile", welcome=1))
        return render(SIGNUP, inviter=(inviter.name or inviter.email) if inviter else "", locked=bool(inv.email),
                      notice=legal.DISCLAIMER_SHORT, accept_label=legal.ACCEPT_LABEL, **form)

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
        if request.method == "POST":
            check_csrf()
            password = request.form.get("password", "")
            if password != request.form.get("password2", ""):
                flash("The two passwords do not match.", "err")
            else:
                try:
                    accounts.redeem_reset(token, password)
                except accounts.AccountError as exc:
                    flash(str(exc), "err")
                else:
                    session.clear()
                    flash("Password saved. Sign in with it now.")
                    return redirect(url_for("login"))
        return render(RESET, email=user.email)

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if request.method == "POST" and mailer.enabled():
            check_csrf()
            email = accounts.normalize_email(request.form.get("email", ""))
            ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
            if not reset_throttle.blocked(email, ip):
                reset_throttle.fail(email, ip)
                user = accounts.find(email)
                if user is not None and user.password_hash != "!":
                    token = accounts.create_reset(user.id)
                    mailer.send(user.email, "Reset your healthsync password", mailer.reset_text(link("reset_password", token), accounts.RESET_HOURS))
            # The same answer whether or not the email has an account.
            flash("If that email has an account, a link to reset the password is on its way.")
            return redirect(url_for("login"))
        return render(FORGOT, email_on=mailer.enabled())

    # ------------------------------------------------------------ profile

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        from healthsync import meal_tags
        from healthsync.tenancy import user_token_store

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
                elif action == "api_key":
                    key = request.form.get("api_key", "").strip()
                    problem = meal_tags.check_api_key(key)
                    if problem:
                        raise accounts.AccountError(problem)
                    user_token_store(uid).save(meal_tags.API_KEY_NAME, {"key": key, "saved_at": datetime.now().isoformat()})
                    flash("API key saved.")
                elif action == "password":
                    if request.form.get("password", "") != request.form.get("password2", ""):
                        raise accounts.AccountError("The two new passwords do not match.")
                    accounts.change_password(uid, request.form.get("current", ""), request.form.get("password", ""))
                    session["pwv"] = accounts.password_version(accounts.get(uid))
                    flash("Password changed. Your other browsers are signed out.")
                elif action == "delete":
                    user = accounts.get(uid)
                    if accounts.normalize_email(request.form.get("confirm_email", "")) != user.email:
                        raise accounts.AccountError("Type your own email to confirm.")
                    if accounts.authenticate(user.email, request.form.get("current", "")) is None:
                        raise accounts.AccountError("Your password is not right.")
                    accounts.delete_account(uid)
                    session.clear()
                    flash("Your account and its data are deleted.")
                    return redirect(url_for("login"))
            except (accounts.AccountError, ValueError) as exc:
                flash(str(exc) if isinstance(exc, accounts.AccountError) else "Check the numbers you entered.", "err")
            return redirect(url_for("profile") + {"about": "#about", "medications": "#medications", "api_key": "#api-key",
                                                  "password": "#password", "delete": "#delete"}.get(action, ""))
        user = accounts.get(uid)
        inches = (user.height_cm or 0) / 2.54
        return render(
            PROFILE,
            user=user,
            ft=int(inches // 12) if inches else "",
            inch=f"{round((inches % 12) * 2) / 2:g}" if inches else "",
            common=COMMON_ZONES,
            zones=sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/"))),
            has_key=bool((user_token_store(uid).load(meal_tags.API_KEY_NAME) or {}).get("key")),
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
                    email = request.form.get("email", "")
                    token = accounts.create_invite(session["user_id"], email)
                    url = link("signup", token)
                    me = accounts.get(session["user_id"])
                    if email and mailer.send(accounts.normalize_email(email), "You're invited to healthsync",
                                             mailer.invite_text(url, me.name or me.email, accounts.INVITE_DAYS)):
                        flash(f"Invite sent to {accounts.normalize_email(email)}.")
                    else:
                        shown = {"link": url, "link_title": "Invite link",
                                 "link_note": "Send this to the person you are inviting." + (" It only works for " + accounts.normalize_email(email) + "." if email else "")}
                elif action == "revoke":
                    accounts.revoke_invite(request.form.get("invite", ""))
                    flash("Invite cancelled.")
                elif action == "reset":
                    target = accounts.get(int(request.form.get("user", "0")))
                    token = accounts.admin_reset_link(session["user_id"], target.id if target else 0)
                    url = link("reset_password", token)
                    if mailer.send(target.email, "Reset your healthsync password", mailer.reset_text(url, accounts.RESET_HOURS)):
                        flash(f"Reset link sent to {target.email}.")
                    else:
                        shown = {"link": url, "link_title": f"Password reset link for {target.email}",
                                 "link_note": f"Send this to them. It works for {accounts.RESET_HOURS} hours."}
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
                return redirect(url_for("admin") + ("#people" if action in ("role", "dormant", "reactivate", "delete", "reset") else ""))
        invites = [{"email": i.email, "expires": datetime.fromtimestamp(i.expires_at).astimezone().isoformat(), "token_hash": i.token_hash}
                   for i in accounts.pending_invites()]
        return render(ADMIN, users=accounts.all_users(), invites=invites, email_on=mailer.enabled(),
                      me=accounts.get(session["user_id"]), roles=accounts.ROLES, role_labels=accounts.ROLE_LABELS,
                      can_manage=accounts.can_manage, events=accounts.recent_events(),
                      invite_days=accounts.INVITE_DAYS, link=shown.get("link"), link_title=shown.get("link_title"),
                      link_note=shown.get("link_note"))
