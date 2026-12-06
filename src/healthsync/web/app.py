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

from healthsync import accounts, queries, tenancy
from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.security import throttle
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
.err{background:#fbeaea}</style></head><body>
{% if signed_in %}<nav><a href="{{ url_for('home') }}">Home</a><a href="{{ url_for('upload') }}">Upload</a>
<a href="{{ url_for('charts_page', tab='glucose') }}">Charts</a>
<a href="{{ url_for('dose') }}">Doses</a><a href="{{ url_for('connections') }}">Connections</a>
<form method=post action="{{ url_for('logout') }}" style="display:inline"><input type=hidden name=csrf value="{{ csrf }}"><button>Sign out</button></form></nav>{% endif %}
{% for cat, msg in get_flashed_messages(with_categories=true) %}<p class="flash {{ cat }}">{{ msg }}</p>{% endfor %}
{{ body|safe }}</body></html>"""


MAX_UPLOAD_MB = 100

# Upload and import log, shared by the home and upload pages.
UPLOAD_TABLE = """{% if uploads %}<table><tr><th>When</th><th>Type</th><th>File</th><th>Result</th><th>Status</th></tr>
    {% for u in uploads %}<tr><td>{{ u.uploaded_at|local(false) }}</td><td>{{ kinds.get(u.kind, u.kind) }}</td>
    <td>{{ u.filename or ('via the Claude connector' if u.kind.endswith('_mcp') else '') }}</td>
    <td>{{ u.summary if u.status == 'ok' else u.error }}</td>
    <td{% if u.status != 'ok' %} class=err{% endif %}>{{ u.status }}</td></tr>{% endfor %}</table>
    {% else %}<p>No uploads yet.</p>{% endif %}"""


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
            PAGE, body=render_template_string(body, **ctx), signed_in=session.get("user_id"), csrf=_csrf(),
            me=session.get("email", ""), is_admin=session.get("is_admin", False)
        )

    def _csrf() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    def login_required(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("user_id") or accounts.get(session["user_id"]) is None:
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
            user = None if throttle.blocked() else accounts.authenticate(request.form.get("email", ""), request.form.get("password", ""))
            if throttle.blocked():
                flash("Too many attempts. Try again in 15 minutes.", "err")
            elif user:
                session.clear()
                session.permanent = True
                session.update(user_id=user.id, email=user.email, is_admin=bool(user.is_admin))
                nxt = request.args.get("next", "/")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
            else:
                throttle.fail()
                flash("That email and password do not match.", "err")
        return render(
            """<h1>healthsync</h1><form method=post><input type=hidden name=csrf value="{{ csrf }}">
            <p><input type=email name=email placeholder=Email autofocus autocomplete=username required size=32></p>
            <p><input type=password name=password placeholder=Password autocomplete=current-password required size=32></p>
            <button>Sign in</button></form>"""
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
            <td{% if r.last_error %} class=err{% endif %}>{% if r.last_error %}Problem: {{ r.last_error[:160] }}<br><b>{{ r.fix }}</b>{% else %}OK{% endif %}</td></tr>{% endfor %}</table>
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
                r = meal_tags.tag_meals(s)
        except Exception as exc:
            return f" Meal grouping failed, the upload is kept: {exc}"[:300]
        if r.get("skipped"):
            return f" {r['pending']} meals not grouped into foods: {r['skipped']}" if r["pending"] else ""
        return f" Grouped {r['tagged']} meals into foods." if r["tagged"] else ""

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

        key = f"uploads/{kind}/{datetime.now():%Y%m%dT%H%M%S}-{Path(name).name}"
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

    @app.route("/connections", methods=["GET", "POST"])
    @login_required
    def connections():
        store = user_token_store()
        if request.method == "POST":
            key = request.form.get("garmin_key", "").strip()
            if key:
                store.save("garmin_api_key", {"key": key, "saved_at": datetime.now().isoformat()})
                store.save("garmin_token", {})
                flash("Garmin key saved. It is stored encrypted and never shown again.")
            return redirect(url_for("connections"))
        with session_scope() as s:
            status = {r["source"]: r for r in queries.sync_status(s)}
        return render(
            """<h1>Connections</h1>
            <h2>Oura ring</h2>
            <p>{{ 'Connected.' if oura else 'Not connected.' }} {% if status.oura %}Last synced {{ status.oura.last_success|local }}.{% endif %}</p>
            {% if status.oura and status.oura.last_error %}<p class="flash err">{{ status.oura.last_error[:200] }}</p>{% endif %}
            <form method=get action="{{ url_for('oura_start') }}"><button>{{ 'Reconnect' if oura else 'Connect' }} Oura</button></form>

            <h2>Garmin</h2>
            <p>{{ 'Personal API key stored.' if garmin else 'No key yet.' }} {% if status.garmin %}Last synced {{ status.garmin.last_success|local }}.{% endif %}
            Brings steps, intensity minutes, VO2 max, the Index scale and workouts.</p>
            {% if status.garmin and status.garmin.last_error %}<p class="flash err">{{ status.garmin.last_error[:200] }}</p>{% endif %}
            <p><small>Create or renew a key in Garmin Connect on the web: Settings, Personal API Key. Keys last up to a year.</small></p>
            <form method=post><input type=hidden name=csrf value="{{ csrf }}">
            <input type=password name=garmin_key placeholder="Paste Garmin personal API key" size=40 autocomplete=off>
            <button>{{ 'Replace key' if garmin else 'Save key' }}</button></form>

            <h2>Garmin blood pressure</h2>
            <p>{{ 'Signed in to Garmin Connect.' if garmin_connect else 'Not signed in.' }}
            {% if status.garmin_bp %}Last synced {{ status.garmin_bp.last_success|local }}.{% endif %}
            Brings Index BPM cuff readings, which Garmin's official API does not share.</p>
            {% if status.garmin_bp and status.garmin_bp.last_error %}<p class="flash err">{{ status.garmin_bp.last_error[:200] }}</p>{% endif %}
            <p><small>To sign in or sign in again, run this in a terminal on your computer, from the healthsync folder
            (the first line builds the image once). Your password and code are typed there and not stored.</small></p>
            <pre style="white-space:pre-wrap;font-size:13px">docker build -t healthsync .
docker run -it --rm -v ~/.aws:/home/app/.aws:ro -e AWS_REGION={{ region }} healthsync healthsync garmin-login</pre>
            <p><small>This uses the unofficial python-garminconnect library; if Garmin changes its sign-in, an error appears here and on the home page.</small></p>

            <h2>Claude</h2>
            <p>Add healthsync to Claude under Settings, Connectors, Add custom connector, with this address:</p>
            <pre style="white-space:pre-wrap;font-size:13px">{{ mcp_url }}</pre>
            <p><small>After healthsync gains new tools, remove and re-add the connector so Claude sees them.</small></p>""",
            oura=bool(store.load("oura")),
            garmin=bool(store.load("garmin_api_key")),
            garmin_connect=bool((store.load("garmin_connect") or {}).get("tokens")),
            status=status,
            region=settings.aws_region,
            mcp_url=settings.public_url.rstrip("/") + "/mcp",
            csrf=_csrf(),
        )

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
