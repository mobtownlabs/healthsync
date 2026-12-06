"""The private MCP connector: health tools over Streamable HTTP at /mcp, behind OAuth.

Run locally with `healthsync mcp --port 8081`. On AWS, Caddy sends /mcp, /mcp-login,
/authorize, /token, /register, /revoke and /.well-known/* here.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta

from mcp.server.auth.provider import AuthorizeError
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from healthsync import accounts, legal, queries
from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.mcp_server.oauth import SCOPE, OwnerOAuthProvider
from healthsync.security import client_ip, throttle

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


class BPReading(BaseModel):
    """One blood pressure reading."""

    when: str = Field(description="Local date and time of the reading, e.g. 2026-11-20T07:30")
    systolic: int = Field(description="Systolic pressure, mmHg")
    diastolic: int = Field(description="Diastolic pressure, mmHg")
    pulse: int | None = Field(None, description="Pulse, bpm, if shown")
    source: str = Field("", description="garmin_bpm, clinic, or another short source name")
    note: str = Field("", description="Optional note, e.g. arm or position")


class LabRow(BaseModel):
    """One lab result. Only collected, analyte and value are required."""

    collected: str = Field(description="Collection date, YYYY-MM-DD")
    analyte: str = Field(description="Standard analyte name from lab_import_guide, or the lab's own name")
    value: str = Field(description="Result exactly as reported, e.g. 134, 5.4, <0.5, Negative")
    test: str = Field("", description="Panel or order name, e.g. Lipid panel")
    units: str = Field("", description="Units as reported, e.g. mg/dL")
    ref_range: str = Field("", description="Reference range as printed, e.g. <100 or 65-99")
    flag: str = Field("", description="H, L, A, C, or empty")
    ordering_doctor: str = Field("", description="Ordering clinician, if shown")
    source: str = Field("", description="portal, pdf, screenshot or spreadsheet")

def instructions(settings=None) -> str:
    return """The signed-in user's personal health data: Stelo CGM glucose (every 5 min), meals logged in
Stelo with descriptions (with estimated calories and macros; meal_trends shows them over time), Oura sleep/readiness/HRV/activity/blood oxygen, Garmin steps, intensity
minutes, VO2 max, weight and body composition, blood pressure, medication doses and lab results.
Call `my_profile` for the user's time zone, age, sex and medications before interpreting results.
Dates are ISO (YYYY-MM-DD) in the user's time zone. Glucose is mg/dL. Prefer the specific tools;
use run_sql only when none fits. To load lab results from a patient portal, reports or a
spreadsheet, call lab_import_guide first and follow it. Blood pressure readings (clinic visits,
or a cuff not synced automatically) go to add_blood_pressure. To prepare for a doctor's visit
("get me ready for my endocrinology appointment"), call visit_readout and summarize it for a
clinician without diagnosing. This is personal health information, not for sharing."""


def _d(value: str | None, default: date) -> date:
    return date.fromisoformat(value) if value else default


def _range(start: str | None, end: str | None, days: int) -> tuple[date, date]:
    end_d = _d(end, date.today())
    return _d(start, end_d - timedelta(days=days - 1)), end_d


def build_server() -> MCPServer:
    settings = get_settings()
    base = settings.public_url.rstrip("/")
    provider = OwnerOAuthProvider()
    server = MCPServer(
        name="healthsync",
        title="healthsync",
        instructions=instructions(),
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
            ),
            revocation_options=RevocationOptions(enabled=True),
            validate_token_resource=True,
        ),
    )

    # ------------------------------------------------------------ owner login page

    @server.custom_route("/mcp-login", methods=["GET", "POST"])
    async def mcp_login(request: Request) -> Response:
        request_id = request.query_params.get("request", "")
        error = ""
        if request.method == "POST":
            form = await request.form()
            email = str(form.get("email", ""))
            ip = client_ip(request.headers.get("x-forwarded-for"), request.client.host if request.client else "")
            blocked = throttle.blocked(email, ip)
            user = None if blocked else accounts.authenticate(email, str(form.get("password", "")))
            if blocked:
                error = "Too many attempts. Try again in 15 minutes."
            elif user:
                try:
                    return RedirectResponse(provider.complete_authorization(request_id, user.id), status_code=302)
                except AuthorizeError as exc:
                    error = exc.error_description or "Login request expired."
            else:
                throttle.fail(email, ip)
                error = "That email and password do not match."
        page = f"""<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1">
<title>healthsync sign in</title><style>body{{font:16px system-ui;max-width:360px;margin:15vh auto;padding:0 16px}}
input,button{{font:inherit;width:100%;padding:10px;margin-top:8px;box-sizing:border-box}}.e{{color:#b00}}</style></head>
<body><h2>Connect Claude to your health data</h2><p>Sign in with your healthsync account to let this Claude
client read your data.</p>{f'<p class=e>{html.escape(error)}</p>' if error else ''}
<form method=post action="/mcp-login?request={html.escape(request_id)}">
<input type=email name=email placeholder=Email autofocus autocomplete=username required>
<input type=password name=password placeholder=Password autocomplete=current-password required>
<button>Allow</button></form>
<p style="margin-top:24px;font-size:13px;background:#fbeaea;padding:8px 10px;border-radius:6px">{html.escape(legal.DISCLAIMER_SHORT)}
<a href="/disclaimer" target=_blank>Read the disclaimer</a>. By signing in you agree to the
<a href="/terms" target=_blank>Terms of Use</a> and <a href="/privacy" target=_blank>Privacy Policy</a>.</p>
<p style="margin-top:16px;font-size:13px;color:#666">{legal.COPYRIGHT}</p></body></html>"""
        return HTMLResponse(page, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request) -> Response:
        return Response("ok")

    # ------------------------------------------------------------ tools

    @server.tool(annotations=READ)
    def daily_summary(day: str | None = None) -> dict:
        """Everything for one day (default today): glucose stats, meals with glucose rise,
        sleep and recovery, activity, workouts and doses."""
        with session_scope() as s:
            return queries.daily_summary(s, _d(day, date.today()))

    @server.tool(annotations=READ)
    def glucose_summary(start: str | None = None, end: str | None = None) -> dict:
        """CGM summary for a date range (default last 14 days): mean, GMI, SD, CV, time in
        70-140 and 70-145, time above 180, overnight (2-6 am) median."""
        a, b = _range(start, end, 14)
        with session_scope() as s:
            return queries.glucose_stats(s, a, b)

    @server.tool(annotations=READ)
    def glucose_trend(start: str | None = None, end: str | None = None, period: str = "week") -> list[dict]:
        """Glucose stats per 'day' or 'week' (weeks start Sunday). Default last 90 days."""
        a, b = _range(start, end, 90)
        with session_scope() as s:
            return queries.glucose_by_period(s, a, b, "day" if period == "day" else "week")

    @server.tool(annotations=READ)
    def glucose_by_hour(start: str | None = None, end: str | None = None) -> list[dict]:
        """25th, 50th and 75th percentile glucose by hour of day. Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            return queries.glucose_by_hour(s, a, b)

    @server.tool(annotations=READ)
    def meal_responses(start: str | None = None, end: str | None = None, sort: str = "time") -> list[dict]:
        """Logged meals with pre-meal glucose, 2-hour peak, rise and minutes to peak, plus
        estimated calories, carbs, protein, fat and fiber (estimates from the description;
        carbs_used_g is the logged carb count when there is one).
        sort: 'time' or 'rise' (largest rise first). Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            rows = queries.meal_responses(s, a, b)
        return sorted(rows, key=lambda r: -r["rise_mg_dl"]) if sort == "rise" else rows

    @server.tool(annotations=READ)
    def meal_trends(start: str | None = None, end: str | None = None, period: str = "week") -> dict:
        """How eating and meal glucose responses change over time, per 'day', 'week' (starting
        Sunday) or 'month': meals logged, estimated calories, carbs, protein, fat and fiber per
        logged day, carb share of calories, median glucose rise after meals and the share of meals
        peaking above 140 mg/dL. Use period='day' to line meals up against sleep, activity,
        workouts or weight on the same dates. Read `note` before drawing conclusions.
        Default last 90 days."""
        a, b = _range(start, end, 90)
        with session_scope() as s:
            rows = queries.meal_trends(s, a, b, period if period in ("day", "week", "month") else "week")
        return {"note": queries.MEAL_TREND_NOTE, "period": period, "rows": rows}

    @server.tool(annotations=READ)
    def sleep_recovery(start: str | None = None, end: str | None = None) -> list[dict]:
        """Per night from Oura: sleep score, readiness, hours, HRV, lowest and average HR,
        temperature deviation. Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            return queries.sleep_recovery(s, a, b)

    @server.tool(annotations=READ)
    def activity(start: str | None = None, end: str | None = None) -> list[dict]:
        """Per day steps, active calories, Garmin stress and resting HR. Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            return queries.activity(s, a, b)

    @server.tool(annotations=READ)
    def workouts(start: str | None = None, end: str | None = None) -> list[dict]:
        """Workouts from Oura and Garmin. Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            return queries.workouts(s, a, b)

    @server.tool(annotations=READ)
    def body_and_fitness(start: str | None = None, end: str | None = None) -> dict:
        """Weight and body fat (Garmin scale), VO2 max and HRV (Garmin, Oura). Default 180 days."""
        a, b = _range(start, end, 180)
        with session_scope() as s:
            return {"weight": queries.weight(s, a, b), "fitness": queries.fitness(s, a, b)}

    @server.tool(annotations=READ)
    def medication_doses(start: str | None = None, end: str | None = None, drug: str | None = None) -> list[dict]:
        """Logged medication doses, optionally filtered by drug name and dates."""
        with session_scope() as s:
            return queries.doses(s, _d(start, date(2000, 1, 1)), _d(end, date.today()), drug)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def log_dose(drug: str, when: str, dose_mg: float | None = None, note: str = "") -> dict:
        """Record a medication dose. `when` is ISO local time, e.g. 2026-12-05T08:00.
        Brand and generic names are stored under one name. If the same drug was already logged
        within 6 hours, nothing is added and the result has duplicate=true with the existing dose;
        tell the user rather than retrying."""
        ts = datetime.fromisoformat(when)
        with session_scope() as s:
            return queries.log_dose(s, drug, ts, dose_mg, note, source="mcp")

    @server.tool(annotations=READ)
    def lab_results(analyte: str | None = None) -> list[dict]:
        """Lab results over time, optionally filtered by analyte name (e.g. 'A1c', 'LDL')."""
        with session_scope() as s:
            return queries.labs(s, analyte)

    @server.tool(annotations=READ)
    def lab_import_guide() -> str:
        """Instructions for reading lab results from a patient portal, lab report PDFs, screenshots or a
        spreadsheet and loading them with add_lab_results: the row format, standard analyte names and
        rules. Call this whenever the user wants lab results added to healthsync, before add_lab_results."""
        from healthsync import labs

        return labs.guide("mcp")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def add_lab_results(results: list[LabRow], dry_run: bool = False) -> dict:
        """Store lab results in healthsync directly, one row per analyte per collection date (call
        lab_import_guide first for the rules). This is the way to load lab results: send rows here
        rather than making a CSV file or uploading through the healthsync website. Every row is
        checked; invalid rows come back in `rejected` with the reason, and results already stored are
        skipped. With dry_run true nothing is saved. Send at most 200 rows per call."""
        from healthsync import labs

        if len(results) > 200:
            return {"error": "Send at most 200 rows per call."}
        with session_scope() as s:
            result = labs.add_results(s, [r.model_dump() for r in results], dry_run=dry_run)
            if not dry_run:
                span = " to ".join(result["dates"]) if result["dates"] else "no dates"
                queries.record_upload(
                    s,
                    kind="labs_mcp",
                    filename="",
                    status="ok" if result["added"] or not result["rejected"] else "failed",
                    summary=f"{result['added']} lab results added, {result['already_stored']} already stored, "
                    f"{len(result['rejected'])} rejected; {span}.",
                    error="; ".join(f"row {r['row']}: {r['reason']}" for r in result["rejected"][:10]),
                )
        return result

    @server.tool(annotations=READ)
    def blood_pressure(start: str | None = None, end: str | None = None) -> list[dict]:
        """Blood pressure readings (systolic, diastolic, pulse, source), default the last 365 days."""
        s_d, e_d = _range(start, end, 365)
        with session_scope() as s:
            return queries.blood_pressure(s, s_d, e_d)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def add_blood_pressure(readings: list[BPReading], dry_run: bool = False) -> dict:
        """Store blood pressure readings in healthsync. Garmin's API does not share blood pressure, so
        readings from a Garmin Index BPM cuff come from the Garmin Connect blood pressure page or app,
        and clinic readings from visit notes. Send readings here directly rather than uploading a file.
        Each reading is checked; invalid ones come back in `rejected`, and a reading at the same time
        as a stored one is skipped. dry_run true saves nothing. At most 500 readings per call."""
        from healthsync import vitals

        if len(readings) > 500:
            return {"error": "Send at most 500 readings per call."}
        with session_scope() as s:
            result = vitals.add_readings(s, [r.model_dump() for r in readings], dry_run=dry_run)
            if not dry_run:
                queries.record_upload(
                    s,
                    kind="bp_mcp",
                    filename="",
                    status="ok" if result["added"] or not result["rejected"] else "failed",
                    summary=f"{result['added']} blood pressure readings added, {result['already_stored']} already stored, "
                    f"{len(result['rejected'])} rejected.",
                    error="; ".join(f"row {r['row']}: {r['reason']}" for r in result["rejected"][:10]),
                )
        return result

    @server.tool(annotations=READ)
    def my_profile() -> dict:
        """The signed-in user's profile: name, time zone, age, sex, height and medications. Use it to
        interpret results (healthy ranges depend on age and sex) and to read dates in their time zone."""
        from healthsync.tenancy import current_profile

        p = current_profile()
        return {"name": p.owner_name, "timezone": p.timezone, "age": p.age, "sex": p.sex or None,
                "height_cm": p.height_cm or None, "medications": p.medication_list}

    @server.tool(annotations=READ)
    def visit_readout(days: int = 90, end: str | None = None) -> dict:
        """Everything from the last `days` days (default 90, ending `end` or today) in one readout to
        take to a doctor's appointment, such as an endocrinology visit. Each section is compared with
        the same-length period before it: glucose (stats, weekly trend, highest and lowest hours,
        coverage), meals (largest and gentlest glucose rises, weekly trends), weight and body
        composition, blood pressure with AHA/ACC categories, sleep and recovery, activity, medication
        doses with gaps and dose changes, the latest labs with the previous result and guideline zone,
        data gaps and caveats. Sections with no data have has_data false.
        Present it as a concise, factual summary a clinician can scan: lead with what changed, list
        what is missing from `data_gaps`, and include the `notes` caveats. Do not diagnose or suggest
        treatment changes; offer questions the user could ask the clinician instead.
        The printable version is the Readout page on the healthsync website."""
        days = max(7, min(int(days), 730))
        end_d = _d(end, date.today())
        with session_scope() as s:
            return queries.visit_readout(s, end_d - timedelta(days=days - 1), end_d)

    @server.tool(annotations=READ)
    def sync_status() -> dict:
        """When each data source last synced and any error, plus the latest uploads."""
        with session_scope() as s:
            return {"sources": queries.sync_status(s), "recent_uploads": queries.upload_history(s, 5)}

    @server.tool(annotations=READ)
    def upload_history(limit: int = 20) -> list[dict]:
        """Files uploaded on the web page (Clarity CSV and PDF, lab CSVs), newest first, with each
        import's result or error. Failed uploads are included."""
        with session_scope() as s:
            return queries.upload_history(s, max(1, min(limit, 200)))

    @server.tool(annotations=READ)
    def run_sql(query: str, limit: int = 200) -> dict:
        """Read-only SQL over the signed-in user's own data (Postgres). Tables: glucose_readings, health_events,
        medication_doses, lab_results, blood_pressure, raw_records (source, kind, day, payload JSON), sync_state,
        uploads, food_groups; every row is the user's own.
        Only one SELECT or WITH statement. At most 500 rows."""
        return run_readonly_sql(query, limit)

    return server


_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do|vacuum|set|reset|lock)\b", re.I)


def run_readonly_sql(query: str, limit: int = 200) -> dict:
    """Read-only SQL limited to the signed-in user's rows (see healthsync.sql_sandbox)."""
    from healthsync import sql_sandbox
    from healthsync.db.models import get_engine
    from healthsync.tenancy import require_user_id

    return sql_sandbox.run(get_engine(), require_user_id(), query, limit)


def asgi_app():
    """ASGI entry point for uvicorn: `uvicorn healthsync.mcp_server.app:asgi_app --factory`."""
    return build_server().streamable_http_app(host="0.0.0.0")
