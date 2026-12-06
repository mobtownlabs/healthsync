"""Small Flask web UI: sign in, upload Clarity exports and lab CSVs, log doses, connect Oura,
store the Garmin key, and see sync status. Everything except /healthz needs a signed-in account;
each request runs as that user, so every query sees only their data (healthsync.tenancy).

Run locally with `healthsync web`. On AWS, gunicorn serves it behind Caddy.
"""

from __future__ import annotations

import functools
import secrets
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template_string,
    request,
    send_from_directory,
    session,
    url_for,
)

from healthsync import accounts, legal, queries, tenancy
from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.security import client_ip, throttle
from healthsync.tenancy import user_token_store
from healthsync.uploads import KINDS, detect_kind, file_facts


class UploadRejected(Exception):
    """The upload was refused before import (wrong or unknown type)."""

PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>healthsync</title>
<link rel=icon href="/favicon.ico" sizes="any"><link rel=icon href="{{ url_for('static', filename='favicon.svg') }}" type="image/svg+xml">
<link rel=apple-touch-icon href="/apple-touch-icon.png"><meta name=theme-color content="#009640">
<meta name=apple-mobile-web-app-title content="healthsync">
<style>
:root{color-scheme:light dark}
body{font:16px system-ui;max-width:720px;margin:24px auto;padding:0 16px;color:#222;background:#fff}
@media (prefers-color-scheme:dark){body{color:#efefef;background:#191919}a{color:#7fb4f5}td,th{border-color:#333!important}
.flash{background:#1f3324!important}.err{background:#3a2020!important}input,select,button{background:#2a2a2a;color:#efefef;border:1px solid #444}}
h1{font-size:22px}h2{font-size:18px;margin-top:28px}nav a{margin-right:14px}
input,select,button{font:inherit;padding:8px;margin:4px 0}table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left;font-size:14px}.flash{background:#eef6ee;padding:8px}
.err{background:#fbeaea}
.cards{display:grid;gap:14px;margin-top:16px}
.card{border:1px solid #ddd;border-radius:10px;padding:14px 16px}
.card-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.card h2{margin:0;font-size:17px}.card p{margin:8px 0}.muted{color:#666;font-size:14px}
.light{display:inline-flex;align-items:center;gap:7px;font-size:14px;font-weight:600;white-space:nowrap}
.light::before{content:"";width:11px;height:11px;border-radius:50%;background:#9a9a9a;box-shadow:0 0 0 3px #9a9a9a33}
.light.ok::before{background:#0aac23;box-shadow:0 0 0 3px #0aac2333}
.light.stale::before{background:#fbb315;box-shadow:0 0 0 3px #fbb31533}
.light.error::before{background:#dc3c3d;box-shadow:0 0 0 3px #dc3c3d33}
.problem{background:#fbeaea;border-radius:6px;padding:8px 10px;font-size:14px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.row input{flex:1;min-width:180px}
details{font-size:14px;margin-top:6px}summary{cursor:pointer;color:#666}
button.link{background:none;border:none;color:#2463b4;padding:0;cursor:pointer;text-decoration:underline}
@media (prefers-color-scheme:dark){.card{border-color:#383838}.muted,summary{color:#a8a8a8}.problem{background:#3a2020}button.link{background:none;border:none;color:#7fb4f5}}
</style></head><body>
{% if signed_in %}<nav><a href="{{ url_for('home') }}">Home</a><a href="{{ url_for('upload') }}">Upload</a>
<a href="{{ url_for('charts_page', tab='glucose') }}">Charts</a><a href="{{ url_for('readout') }}">Readout</a>
<a href="{{ url_for('dose') }}">Doses</a><a href="{{ url_for('connections') }}">Connections</a>
<a href="{{ url_for('profile') }}">Profile</a>{% if is_admin %}<a href="{{ url_for('admin') }}">Admin</a>{% endif %}
<form method=post action="{{ url_for('logout') }}" style="display:inline"><input type=hidden name=csrf value="{{ csrf }}"><button>Sign out</button></form></nav>{% endif %}
{% for cat, msg in get_flashed_messages(with_categories=true) %}<p class="flash {{ cat }}">{{ msg }}</p>{% endfor %}
{{ body|safe }}
<footer class=muted style="margin:40px 0 16px;font-size:13px">{{ copyright }}
No guarantee of data security or HIPAA compliance; use at your own risk.
<a href="/disclaimer">Disclaimer</a> · <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a></footer></body></html>"""

COPYRIGHT = legal.COPYRIGHT


MAX_UPLOAD_MB = 100

# Upload and import log, shared by the home and upload pages.
UPLOAD_TABLE = """{% if uploads %}<table><tr><th>When</th><th>Type</th><th>File</th><th>Result</th><th>Status</th></tr>
    {% for u in uploads %}<tr><td>{{ u.uploaded_at|local(false) }}</td><td>{{ kinds.get(u.kind, u.kind) }}</td>
    <td>{{ u.filename or ('via the Claude connector' if u.kind.endswith('_mcp') else '') }}</td>
    <td>{{ u.summary if u.status == 'ok' else u.error }}</td>
    <td{% if u.status != 'ok' %} class=err{% endif %}>{{ u.status }}</td></tr>{% endfor %}</table>
    {% else %}<p>No uploads yet.</p>{% endif %}"""


CONNECTIONS = """{% macro head(title, h, anchor) %}<div class=card-head id="{{ anchor }}"><h2>{{ title }}</h2>
<span class="light {{ h.level }}">{{ h.label }}</span></div>{% endmacro %}
{% macro synced(src) %}{% if status[src] and status[src].last_success %}<p class=muted>Last synced {{ status[src].last_success|local }}{% if status[src].data_through %}, data through {{ status[src].data_through|day }}{% endif %}.</p>{% endif %}
{% if status[src] and status[src].last_error %}<p class=problem><strong>Last sync failed.</strong> {{ status[src].fix|replace(' on the Connections page', '') }}
<br><small>{{ status[src].last_error[:200] }}</small></p>{% endif %}{% endmacro %}
<h1>Connections</h1>
<p><span class="light {{ summary }}">{{ {'ok': 'Everything is connected and syncing', 'stale': 'Something needs a look', 'error': 'A connection needs fixing'}[summary] }}</span></p>
<p class=muted>Oura and Garmin sync automatically twice a day. Next sync {{ next_sync|local }}.</p>
<div class=cards>

<section class=card>{{ head('Oura ring', health.oura, 'oura') }}
<p>Sleep, readiness, HRV, overnight heart rate, blood oxygen and workouts.</p>{{ synced('oura') }}
<form method=get action="{{ url_for('oura_start') }}"><button>{{ 'Reconnect Oura' if connected.oura else 'Connect Oura' }}</button></form>
{% if connected.oura and health.oura.level == 'ok' %}<p class=muted>No action needed. Reconnect only if Oura asks you to or a sync fails.</p>{% endif %}
</section>

<section class=card>{{ head('Garmin', health.garmin, 'garmin') }}
<p>Steps, intensity minutes, VO2 max, the Index scale, sleep and workouts.</p>{{ synced('garmin') }}
{% if key_saved %}<p class=muted>Key saved {{ key_saved|day }}. Garmin keys last up to a year.</p>{% endif %}
<form method=post action="{{ url_for('garmin_key') }}"><input type=hidden name=csrf value="{{ csrf }}">
<div class=row><input type=password name=garmin_key placeholder="{{ 'Paste a new key to replace it' if connected.garmin else 'Paste your Garmin personal API key' }}" autocomplete=off required>
<button>{{ 'Replace key' if connected.garmin else 'Save key' }}</button></div></form>
<details><summary>Where do I get a key?</summary><p>In Garmin Connect on the web, open Settings, then Personal API Key, and create one.</p></details>
</section>

<section class=card>{{ head('Garmin blood pressure', health.garmin_bp, 'garmin-bp') }}
<p>Index BPM cuff readings, which Garmin's official API does not share.</p>{{ synced('garmin_bp') }}
{% if needs_code %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p>Enter the code Garmin just sent you.</p>
<div class=row><input name=code inputmode=numeric autocomplete=one-time-code placeholder="One-time code" required autofocus>
<button>Finish signing in</button></div></form>
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<button class=link name=action value=cancel>Start over</button></form>
{% elif not connected.garmin_bp or health.garmin_bp.level == 'error' %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p>Sign in with your Garmin Connect account.</p>
<div class=row><input type=email name=email placeholder="Garmin email" autocomplete=off required>
<input type=password name=password placeholder="Garmin password" autocomplete=off required>
<button>Sign in</button></div>
<p class=muted>Your password goes to Garmin to sign in and is never saved. healthsync keeps only the session Garmin returns.</p></form>
{% else %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p class=muted>Signed in to Garmin Connect. <button class=link name=action value=disconnect>Sign out</button></p></form>
{% endif %}
<details><summary>About this connection</summary><p>Garmin's official API has no blood pressure endpoint, so this uses
the unofficial python-garminconnect library, which signs in the way the Garmin Connect app does. If Garmin changes its
sign-in, this card turns red and the home page says so.</p></details>
</section>

<section class=card>{{ head('Claude', {'level': 'ok' if claude.connected else 'off', 'label': 'Connected' if claude.connected else 'Not connected'}, 'claude') }}
<p>Lets Claude read your data and add lab results and blood pressure readings.</p>
{% if not claude.connected %}<p>In Claude, open Settings, then Connectors, choose Add custom connector, and paste this address. Sign in with your healthsync email and password when asked.</p>{% endif %}
<div class=row><input id=mcp-url value="{{ mcp_url }}" readonly aria-label="Connector address">
<button type=button onclick="navigator.clipboard.writeText(document.getElementById('mcp-url').value);this.textContent='Copied'">Copy</button></div>
<p class=muted>After healthsync gains new tools, remove and re-add the connector so Claude sees them.</p>
</section>
</div>"""


def create_app() -> Flask:
    settings = get_settings()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=settings.secret_key,
        SESSION_COOKIE_SECURE=settings.public_url.startswith("https://"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
    )

    from healthsync import timefmt

    def _as_dt(value):
        if isinstance(value, str) and value:
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return None
        return value

    app.jinja_env.filters["local"] = lambda v, ago=True: timefmt.fmt(_as_dt(v), with_ago=ago) if v else "never"
    app.jinja_env.filters["wall"] = lambda v, ago=True: timefmt.fmt_wall(_as_dt(v), with_ago=ago) if v else "never"
    app.jinja_env.filters["day"] = lambda v: timefmt.day_text(date.fromisoformat(v[:10]) if isinstance(v, str) and v else v)
    log_kinds = {**KINDS, "labs_mcp": "Lab results from Claude", "bp_mcp": "Blood pressure from Claude", "unknown": "Unknown"}

    def render(body: str, **ctx) -> str:
        ctx.setdefault("csrf", _csrf())  # every form on the page needs it, the login form included
        return render_template_string(
            PAGE, body=render_template_string(body, **ctx), signed_in=session.get("user_id"), csrf=_csrf(), copyright=COPYRIGHT,
            me=session.get("email", ""), is_admin=_is_admin()
        )

    def _is_admin() -> bool:
        # Read from the account, not the session, so a role change shows on the next page.
        user = accounts.get(session["user_id"]) if session.get("user_id") else None
        return bool(user and user.is_admin and not user.dormant)

    def _csrf() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    def login_required(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            user = accounts.get(session["user_id"]) if session.get("user_id") else None
            if user is None or user.dormant or session.get("pwv") != accounts.password_version(user):
                session.clear()
                return redirect(url_for("login", next=request.path))
            expected = session.get("csrf")
            if request.method == "POST" and (not expected or not secrets.compare_digest(request.form.get("csrf", ""), expected)):
                abort(400, "Form expired. Reload the page and try again.")
            return view(*args, **kwargs)

        return wrapped

    @app.before_request
    def bind_user():
        # Every request runs as the signed-in user; queries on personal data are scoped to them.
        from flask import g

        uid = session.get("user_id")
        g.user_token = tenancy._current.set(int(uid)) if uid else None

    @app.teardown_request
    def unbind_user(_exc=None):
        from flask import g

        token = g.pop("user_token", None)
        if token is not None:
            tenancy._current.reset(token)

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    from werkzeug.exceptions import HTTPException

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        # Errors use the site's own page (with its footer) rather than the bare default.
        from markupsafe import escape

        return render(f"<h1>{escape(exc.name)}</h1><p>{escape(exc.description or '')}</p>"), exc.code

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/vnd.microsoft.icon")

    @app.get("/apple-touch-icon.png")
    @app.get("/apple-touch-icon-precomposed.png")
    def touch_icon():
        return send_from_directory(app.static_folder, "apple-touch-icon.png", mimetype="image/png")

    @app.get("/labs/prompt.md")
    @login_required
    def lab_prompt():
        from healthsync import labs

        return app.response_class(
            labs.guide("csv"),
            mimetype="text/markdown",
            headers={"Content-Disposition": "attachment; filename=healthsync-lab-prompt.md"},
        )

    @app.get("/charts")
    @login_required
    def charts_home():
        return redirect(url_for("charts_page", tab="glucose"))

    @app.get("/charts/<tab>")
    @login_required
    def charts_page(tab: str):
        from healthsync import charts

        if tab not in charts.TABS:
            abort(404)
        with session_scope() as s:
            specs = charts.build(s, tab)
            span = charts.glucose_span(s)
            status = queries.sync_status(s)
        synced = max((r["last_success"] for r in status if r["last_success"]), default=None)
        empty = {
            "glucose": "No glucose readings yet. Upload a Clarity CSV export.",
            "meals": "No meals with glucose readings yet. Upload the Clarity CSV, then the PDF report.",
            "body": "No Oura or Garmin data yet. Connect them on the Connections page.",
            "labs": "No lab results yet. Upload a lab results CSV.",
        }[tab]
        return render(
            """<style>body{max-width:960px}</style>
            <link rel=stylesheet href="{{ url_for('static', filename='charts.css') }}">
            <div class=viz-root><h1>Charts</h1>
            <nav class=viz-tabs>{% for k, label in tabs.items() %}<a href="{{ url_for('charts_page', tab=k) }}"{% if k == tab %} class=on aria-current=page{% endif %}>{{ label }}</a>{% endfor %}</nav>
            <p class=viz-updated>{% if span %}Glucose {{ span[0] }} to {{ span[1] }}. {% endif %}{% if synced %}Oura and Garmin last synced {{ synced[:16]|replace('T', ' ') }} UTC.{% endif %}
            Charts redraw from the current data every time this page loads.</p>
            {% if tab == 'labs' %}<p class=viz-updated>To add results, say "Import my lab results into healthsync using the connector" in Claude
            with the healthsync connector added. Without the connector, <a href="{{ url_for('lab_prompt') }}">download the lab prompt</a>
            and upload the CSV Claude makes.</p>{% endif %}
            <div id=charts data-empty="{{ empty }}"></div></div>
            <script id=chart-data type="application/json">{{ specs|tojson }}</script>
            <script src="{{ url_for('static', filename='charts.js') }}"></script>""",
            tabs=charts.TABS,
            tab=tab,
            specs=specs,
            span=span,
            synced=synced,
            empty=empty,
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(request.form.get("csrf", ""), expected):
                abort(400, "Form expired. Reload the page and try again.")
            email, ip = request.form.get("email", ""), client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
            blocked = throttle.blocked(email, ip)
            user = None if blocked else accounts.authenticate(email, request.form.get("password", ""))
            if blocked:
                flash("Too many attempts. Try again in 15 minutes.", "err")
            elif user:
                session.clear()
                session.permanent = True
                session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user))
                nxt = request.args.get("next", "/")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
            else:
                throttle.fail(email, ip)
                flash("That email and password do not match, or the account is not active.", "err")
        return render(
            """<h1>healthsync</h1><form method=post><input type=hidden name=csrf value="{{ csrf }}">
            <p><input type=email name=email placeholder=Email autofocus autocomplete=username required size=32></p>
            <p><input type=password name=password placeholder=Password autocomplete=current-password required size=32></p>
            <button>Sign in</button></form>
            <p class=muted><a href="{{ url_for('forgot') }}">Forgot your password?</a></p>
            <p class=problem style="margin-top:28px">{{ notice }} <a href="/disclaimer">Read the disclaimer</a>.</p>""",
            notice=legal.DISCLAIMER_SHORT,
        )

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def home():
        with session_scope() as s:
            status = queries.sync_status(s)
            for r in status:
                r["health"] = queries.connection_health(r, True)
            fresh = queries.glucose_freshness(s)
            latest = fresh["latest_reading"]
            week = None
            if latest:
                end = latest.date()
                week = queries.glucose_stats(s, end - timedelta(days=6), end)
            recent = queries.doses(s, date.today() - timedelta(days=60), date.today())[-5:]
            uploads = queries.upload_history(s, 10)
        stale = latest is not None and (datetime.now() - latest).days >= 7
        return render(
            """<h1>healthsync</h1>
            <h2>Glucose</h2>
            {% if week and week.readings %}<p>Latest 7 days of readings ({{ week.start|day }} to {{ week.end|day }}): mean {{ week.mean_mg_dl }} mg/dL,
            GMI {{ week.gmi_pct }}%, {{ week.time_70_140_pct }}% in 70 to 140. <a href="{{ url_for('charts_page', tab='glucose') }}">Glucose charts</a></p>
            <p{% if stale %} class="flash err"{% endif %}>Newest reading {{ latest|wall }}.
            {% if stale %}Glucose comes from Clarity exports, so <a href="{{ url_for('upload') }}">upload a new Clarity CSV and PDF</a> to bring it up to date.{% endif %}</p>
            {% else %}<p>No glucose readings yet. <a href="{{ url_for('upload') }}">Upload a Clarity export</a>.</p>{% endif %}

            <h2>Automatic sync</h2>
            <p>Oura and Garmin sync at {{ schedule }}. Next sync {{ next_sync|local(false) }}.</p>
            {% if status %}<table><tr><th>Source</th><th>Last synced</th><th>Data through</th><th>Status</th></tr>
            {% for r in status %}<tr><td><b>{{ r.label }}</b><br><small>{{ r.brings }}</small></td><td>{{ r.last_success|local }}</td>
            <td>{{ r.data_through|day if r.data_through else 'none yet' }}</td>
            <td><span class="light {{ r.health.level }}">{{ r.health.label }}</span>{% if r.last_error %}<br><b>{{ r.fix }}</b><br><small>{{ r.last_error[:160] }}</small>{% endif %}</td></tr>{% endfor %}</table>
            {% else %}<p>Nothing has synced yet. Connect Oura and Garmin on the <a href="{{ url_for('connections') }}">Connections</a> page.</p>{% endif %}

            <h2>Recent uploads and imports</h2>
            {% if uploads %}<table><tr><th>When</th><th>Type</th><th>File</th><th>Result</th><th>Status</th></tr>
            {% for u in uploads %}<tr><td>{{ u.uploaded_at|local(false) }}</td><td>{{ kinds.get(u.kind, u.kind) }}</td>
            <td>{{ u.filename or ('via the Claude connector' if u.kind.endswith('_mcp') else '') }}</td>
            <td>{{ u.summary if u.status == 'ok' else u.error }}</td>
            <td{% if u.status != 'ok' %} class=err{% endif %}>{{ u.status }}</td></tr>{% endfor %}</table>
            {% else %}<p>No uploads yet.</p>{% endif %}

            <h2>Recent doses</h2>
            {% if recent %}<table><tr><th>When</th><th>Drug</th><th>Dose</th></tr>
            {% for d in recent|reverse %}<tr><td>{{ d.ts|wall(false) }}</td><td>{{ d.drug }}</td><td>{{ d.dose_mg ~ ' mg' if d.dose_mg else '' }}</td></tr>{% endfor %}</table>
            {% else %}<p>No doses in the last 60 days. <a href="{{ url_for('dose') }}">Log a dose</a>.</p>{% endif %}""",
            week=week,
            latest=latest,
            stale=stale,
            status=status,
            recent=recent,
            uploads=uploads,
            kinds=log_kinds,
            schedule=timefmt.schedule_text(),
            next_sync=timefmt.next_sync(),
        )

    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload():
        if request.method == "POST":
            f = request.files.get("file")
            if not f or not f.filename:
                flash("Choose a file first.", "err")
                return redirect(url_for("upload"))
            ok, msg = _handle_upload(f, request.form.get("kind") or "auto")
            flash(msg, "message" if ok else "err")
            return redirect(url_for("upload"))
        with session_scope() as s:
            uploads = queries.upload_history(s, 5)
            fresh = queries.glucose_freshness(s)
        return render(
            """<h1>Upload</h1>
            <form method=post enctype=multipart/form-data>
            <input type=hidden name=csrf value="{{ csrf }}">
            <input type=file name=file id=file accept=".csv,.pdf"><br>
            <select name=kind id=kind><option value=auto>Detect from the file</option>
            {% for k, label in upload_kinds.items() %}<option value={{ k }}>{{ label }}</option>{% endfor %}</select><br>
            <button>Import</button></form>
            <p><small>Files up to {{ max_mb }} MB. Uploading the same file again is safe: nothing is duplicated.</small></p>

            <h2>Glucose and meals (Stelo)</h2>
            <p>Newest reading stored: {{ fresh.latest_reading|wall if fresh.latest_reading else 'none yet' }}.</p>
            <ol><li><b>Clarity CSV export</b>: in Dexcom Clarity on the web, choose Export, pick the date range, and download the CSV.
            It has every glucose reading plus meal times and carbs.</li>
            <li><b>Clarity PDF report</b>: in Clarity, Reports, Daily, the same dates, Download. It adds the meal descriptions the CSV leaves out.
            Upload the CSV first, then the PDF.</li></ol>

            <h2>Lab results</h2>
            <p><b>Best:</b> in Claude with the healthsync connector added, say "Import my lab results into healthsync using the connector".
            Claude reads your portal, reports or spreadsheet and sends the results straight here.</p>
            <p><b>Without the connector:</b> <a href="{{ url_for('lab_prompt') }}">download the lab prompt</a>, give it to Claude with your results,
            and upload the CSV it makes here.</p>

            <h2>Blood pressure</h2>
            <p>Garmin Index BPM readings arrive on their own with the Garmin sync. For clinic readings, ask Claude with the connector to
            "add my clinic blood pressure readings to healthsync".</p>

            <h2>Recent uploads</h2>
            """+UPLOAD_TABLE+"""
            <script>document.getElementById('file').addEventListener('change', function () {
              var n = (this.files[0] || {}).name || '', k = document.getElementById('kind');
              if (/\\.pdf$/i.test(n)) k.value = 'clarity_pdf'; else if (k.value === 'clarity_pdf') k.value = 'auto';
            });</script>""",
            csrf=_csrf(),
            kinds=log_kinds,
            upload_kinds=KINDS,
            max_mb=MAX_UPLOAD_MB,
            uploads=uploads,
            fresh=fresh,
        )

    def _handle_upload(f, chosen: str) -> tuple[bool, str]:
        """Import one uploaded file and log the attempt, whatever the outcome."""
        name = Path(f.filename).name[:255]
        record = {"kind": chosen if chosen in KINDS else "unknown", "filename": name, "status": "failed", "summary": "", "error": ""}
        try:
            with tempfile.NamedTemporaryFile(suffix=Path(name).suffix.lower(), delete=True) as tmp:
                f.save(tmp.name)
                size, sha, head = file_facts(tmp.name)
                record.update(size_bytes=size, sha256=sha)
                detected = detect_kind(head)
                if chosen == "auto":
                    if not detected:
                        raise UploadRejected(
                            "Could not tell what kind of file this is. Choose the type from the list and try again."
                        )
                    kind = detected
                elif chosen not in KINDS:
                    raise UploadRejected("Unknown upload type.")
                else:
                    kind = chosen
                    if detected and detected != chosen:
                        raise UploadRejected(
                            f"This file looks like a {KINDS[detected]}, but {KINDS[chosen]} was selected. Nothing was imported."
                        )
                record["kind"] = kind
                with session_scope() as s:
                    earlier = queries.previous_upload(s, kind, sha)
                    earlier_day = f"{earlier.uploaded_at:%b %d}" if earlier and earlier.uploaded_at else None
                try:
                    record["s3_key"] = _archive(tmp.name, kind, name)
                except Exception as exc:  # the import still runs; the log notes the missed archive
                    record["error"] = f"Not archived to S3: {exc}"
                summary, new = _import(kind, tmp.name)
                if kind in ("clarity_csv", "clarity_pdf"):
                    summary += _group_meals()
                if earlier_day:
                    summary = f"Same file as the {earlier_day} upload. Re-imported, " + (
                        "nothing new." if not new else summary[0].lower() + summary[1:]
                    )
                record.update(status="ok", summary=summary)
                return True, summary
        except UploadRejected as exc:
            record["error"] = str(exc)
            return False, str(exc)
        except Exception as exc:
            record["error"] = f"Import failed: {exc}"[:2000]
            return False, record["error"]
        finally:
            with session_scope() as s:
                queries.record_upload(s, **record)

    def _group_meals() -> str:
        """Group new meal descriptions into foods for the charts. Never fails the upload."""
        from healthsync import meal_tags

        try:
            with session_scope() as s:
                r = meal_tags.process_meals(s)
        except Exception as exc:
            return f" Meal grouping failed, the upload is kept: {exc}"[:300]
        if r.get("skipped"):
            return f" {r['pending']} meals not grouped into foods: {r['skipped']}" if r["pending"] else ""
        done = []
        if r.get("tagged"):
            done.append(f"Grouped {r['tagged']} meals into foods.")
        if r.get("estimated"):
            done.append(f"Estimated nutrition for {r['estimated']} meals.")
        return (" " + " ".join(done)) if done else ""

    def _import(kind: str, path: str) -> tuple[str, int]:
        """Run the importer. Returns the message to show and how many things changed."""
        with session_scope() as s:
            if kind == "clarity_csv":
                from healthsync.collectors import clarity_csv

                p = clarity_csv.load(path, s)
                new = p.added_readings + p.added_events
                return (
                    f"Read {len(p.readings)} readings and {len(p.events)} events: "
                    f"{p.added_readings} new readings, {p.added_events} new events.",
                    new,
                )
            if kind == "clarity_pdf":
                from healthsync.collectors import clarity_pdf

                r = clarity_pdf.load(path, s)
                if not r["meals"]:
                    raise ValueError("No meals found in this PDF. Is it the Clarity daily report?")
                return (
                    f"{r['meals']} meals in the report: {r['matched']} matched, {r['added']} added, "
                    f"{r['unchanged']} already had notes.",
                    r["matched"] + r["added"],
                )
            if kind == "labs_csv":
                from sqlalchemy import func, select

                from healthsync.collectors import labs_csv
                from healthsync.db.models import LabResult

                before = s.scalar(select(func.count()).select_from(LabResult))
                read = labs_csv.load(path, s)
                s.flush()
                new = s.scalar(select(func.count()).select_from(LabResult)) - before
                return f"Read {read} lab results: {new} new.", new
        raise ValueError("Unknown upload type.")

    @app.errorhandler(413)
    def too_large(_exc):
        if session.get("user_id"):
            with session_scope() as s:
                queries.record_upload(
                    s,
                    kind="unknown",
                    filename="",
                    size_bytes=request.content_length,
                    status="failed",
                    summary="",
                    error=f"File is larger than the {MAX_UPLOAD_MB} MB limit. Nothing was imported.",
                )
            flash(f"That file is larger than the {MAX_UPLOAD_MB} MB limit. Nothing was imported.", "err")
            return redirect(url_for("upload"))
        return "File too large", 413

    def _archive(path: str, kind: str, name: str) -> str | None:
        if not settings.s3_bucket:
            return None
        import boto3

        key = f"uploads/u{tenancy.require_user_id()}/{kind}/{datetime.now():%Y%m%dT%H%M%S}-{Path(name).name}"
        boto3.client("s3", region_name=settings.aws_region).upload_file(
            path, settings.s3_bucket, key, ExtraArgs={"ServerSideEncryption": "aws:kms"}
        )
        return key

    @app.route("/dose", methods=["GET", "POST"])
    @login_required
    def dose():
        if request.method == "POST":
            try:
                ts = datetime.fromisoformat(request.form["when"])
                mg = float(request.form["dose_mg"]) if request.form.get("dose_mg") else None
                with session_scope() as s:
                    result = queries.log_dose(s, request.form["drug"], ts, mg, request.form.get("note", ""), "web")
                flash(result["message"], "err" if result["duplicate"] else "message")
            except (KeyError, ValueError) as exc:
                flash(f"Could not log that dose: {exc}", "err")
            return redirect(url_for("dose"))
        with session_scope() as s:
            rows = list(reversed(queries.doses(s)))[:40]
        meds = tenancy.current_profile().medication_list
        return render(
            """<h1>Doses</h1><form method=post><input type=hidden name=csrf value="{{ csrf }}">
            <p><label>Medication<br><input name=drug list=meds value="{{ meds[0] if meds else '' }}" placeholder="Medication" size=28 required></label>
            <datalist id=meds>{% for m in meds %}<option value="{{ m }}">{% endfor %}</datalist></p>
            <p><label>Dose<br><input name=dose_mg size=6 inputmode=decimal placeholder="mg"> mg</label></p>
            <p><label>When<br><input type=datetime-local name=when value="{{ now }}" required></label></p>
            <p><label>Note<br><input name=note placeholder="Optional" size=40></label></p>
            <button>Log dose</button></form>
            <p><small>Brand and generic names are saved under one name. A second dose of the same drug within 6 hours is not added twice.</small></p>
            <h2>Logged doses</h2>
            {% if rows %}<table><tr><th>When</th><th>Drug</th><th>Dose</th><th>Note</th><th>From</th></tr>
            {% for d in rows %}<tr><td>{{ d.ts|wall(false) }}</td><td>{{ d.drug }}</td>
            <td>{{ d.dose_mg ~ ' mg' if d.dose_mg else '' }}</td><td>{{ d.note }}</td><td>{{ d.source }}</td></tr>{% endfor %}</table>
            {% else %}<p>No doses logged yet.</p>{% endif %}""",
            csrf=_csrf(),
            rows=rows,
            meds=meds,
            now=timefmt.now_local().strftime("%Y-%m-%dT%H:%M"),
        )

    def _clear_error(source: str) -> None:
        from sqlalchemy import select

        from healthsync.db.models import SyncState

        with session_scope() as s:
            state = s.scalar(select(SyncState).where(SyncState.source == source))
            if state is not None:
                state.last_error = None

    @app.get("/connections")
    @login_required
    def connections():
        from healthsync.collectors import garmin_bp

        store = user_token_store()
        with session_scope() as s:
            status = {r["source"]: r for r in queries.sync_status(s)}
            claude = queries.claude_connection(s, tenancy.require_user_id())
        key = store.load("garmin_api_key") or {}
        connected = {
            "oura": bool(store.load("oura")),
            "garmin": bool(key.get("key")),
            "garmin_bp": bool((store.load(garmin_bp.TOKEN_NAME) or {}).get("tokens")),
        }
        health = {src: queries.connection_health(status.get(src), connected[src]) for src in connected}
        summary = "ok" if all(h["level"] == "ok" for h in health.values()) else (
            "error" if any(h["level"] == "error" for h in health.values()) else "stale")
        return render(
            CONNECTIONS,
            status=status,
            health=health,
            summary=summary,
            connected=connected,
            key_saved=(key.get("saved_at") or "")[:10],
            needs_code=session.get("garmin_code_until", 0) > datetime.now().timestamp() and garmin_bp.pending_login(store),
            claude=claude,
            next_sync=timefmt.next_sync(),
            mcp_url=settings.public_url.rstrip("/") + "/mcp",
        )

    @app.post("/connections/garmin-key")
    @login_required
    def garmin_key():
        key = request.form.get("garmin_key", "").strip()
        if key:
            store = user_token_store()
            store.save("garmin_api_key", {"key": key, "saved_at": datetime.now().isoformat()})
            store.save("garmin_token", {})
            _clear_error("garmin")
            flash("Garmin key saved. It is stored encrypted and never shown again.")
        return redirect(url_for("connections") + "#garmin")

    @app.post("/connections/garmin-bp")
    @login_required
    def garmin_bp_login():
        from healthsync.collectors import garmin_bp

        store = user_token_store()
        try:
            if request.form.get("action") == "cancel":
                garmin_bp.cancel_login(store)
                session.pop("garmin_code_until", None)
            elif request.form.get("action") == "disconnect":
                store.save(garmin_bp.TOKEN_NAME, {})
                flash("Signed out of Garmin Connect. Blood pressure stops syncing until you sign in again.")
            elif "code" in request.form:
                garmin_bp.finish_login(request.form.get("code", ""), store)
                session.pop("garmin_code_until", None)
                _clear_error("garmin_bp")
                flash("Signed in to Garmin Connect. Blood pressure readings arrive with the next sync.")
            else:
                result = garmin_bp.start_login(request.form.get("email", ""), request.form.get("password", ""), store)
                if result == "needs_code":
                    session["garmin_code_until"] = datetime.now().timestamp() + garmin_bp.PENDING_SECONDS
                    flash("Garmin sent you a one-time code. Enter it below to finish signing in.")
                else:
                    _clear_error("garmin_bp")
                    flash("Signed in to Garmin Connect. Blood pressure readings arrive with the next sync.")
        except garmin_bp.LoginError as exc:
            session.pop("garmin_code_until", None)
            flash(str(exc), "err")
        return redirect(url_for("connections") + "#garmin-bp")

    from healthsync.web import accounts_pages, readout_page

    accounts_pages.register(app, render, login_required, _csrf)
    readout_page.register(app, render, login_required)

    @app.get("/oauth/oura/start")
    @login_required
    def oura_start():
        from healthsync.collectors import oura

        url, state = oura.authorize_url()
        session["oura_state"] = state
        return redirect(url)

    @app.get("/oauth/oura/callback")
    @login_required
    def oura_callback():
        from healthsync.collectors import oura

        if not request.args.get("state") or request.args.get("state") != session.pop("oura_state", None):
            abort(400, "State mismatch. Start the Oura connection again.")
        if "code" not in request.args:
            abort(400, request.args.get("error", "No code returned."))
        oura.exchange_code(request.args["code"], user_token_store())
        flash("Oura connected. The first sync runs on the next timer, or run a backfill.")
        return redirect(url_for("connections"))

    return app
