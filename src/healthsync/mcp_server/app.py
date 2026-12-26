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
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from healthsync import accounts, assistants, queries
from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.labs import LabRow
from healthsync.mcp_server import passkey_login, visit_report_tool
from healthsync.mcp_server.oauth import APP_CLIENT_ID, SCOPE, OwnerOAuthProvider
from healthsync.security import client_ip, throttle
from healthsync.vitals import BPReading

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
MAX_ID = 2**31 - 1  # Postgres refuses a larger integer
NO_SUCH_MEAL = "No such meal. Look up its id with meal_responses, with without_glucose true."


def instructions(settings=None) -> str:
    return """The signed-in user's personal health data: CGM glucose (Dexcom Stelo or FreeStyle Libre, every 5 min), meals logged in
Stelo or healthsync with descriptions (with estimated calories and macros; meal_trends shows them over time), Oura sleep/readiness/HRV/activity/blood oxygen, Garmin steps, intensity
minutes, VO2 max, weight and body composition, blood pressure, medication doses and lab results.
The healthsync phone app may also send Apple Health or Health Connect data. The tools already merge it,
one source per day (Oura then Garmin for sleep, HRV and heart rate, Garmin for steps and weight,
Clarity then Libre for glucose, the phone filling the days the others miss), and rows carry `source`.
Apple's HRV (hrv_sdnn_ms) is SDNN, not comparable with Oura's RMSSD.
Call `my_profile` for the user's time zone, age, sex and medications before interpreting results.
Dates are ISO (YYYY-MM-DD) in the user's time zone. Glucose is mg/dL. Prefer the specific tools;
use run_sql only when none fits. To load lab results from a patient portal, reports or a
spreadsheet, call lab_import_guide first and follow it. Blood pressure readings (clinic visits,
or a cuff not synced automatically) go to add_blood_pressure. To prepare for a doctor's visit
("get me ready for my endocrinology appointment"), call visit_readout and summarize it for a
clinician without diagnosing. To make a PDF report to bring along, call make_visit_report. For "when is my next dose?" or "how long since my last dose?", call
dose_schedule: it gives each scheduled drug's last dose, next due time (in the user's time zone) and
whether it is due or overdue. When the user says what they ate, or shares a photo of a meal, and wants it
logged, call log_meal. To correct or remove a logged meal, call change_meal or delete_meal. This is personal health information, not for sharing."""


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
        ip = client_ip(request.headers.get("x-forwarded-for"), request.client.host if request.client else "")
        headers = {"Cache-Control": "no-store", "X-Frame-Options": "DENY"}
        errors: list[str] = []
        status = 200
        if request.method == "GET" and request.query_params.get("create") == "1" and provider.pending_client(request_id):
            # The app's "Create an account" starts a sign-in with prompt=create (see CreatePrompt).
            return RedirectResponse(f"/signup?request={request_id}", status_code=302)
        step = request.query_params.get("passkey", "") if request.method == "POST" else ""
        if step in ("options", "verify", "register-options", "register-verify"):
            return await _passkey_json(request, request_id, step, ip)
        if step == "continue":
            form = await request.form()
            try:
                return RedirectResponse(passkey_login.finish(request_id, form.get("offer"), form.get("not_now") == "1"),
                                        status_code=302)
            except passkey_login.PasskeyError as exc:
                errors, status = [str(exc)], 400
        elif request.method == "POST":
            form = await request.form()
            email = str(form.get("email", ""))
            blocked = throttle.blocked(email, ip)
            # password_sign_in refuses a switched-off or dormant account's right password exactly as a wrong one.
            user = None if blocked else accounts.password_sign_in(email, str(form.get("password", "")))
            if blocked:
                errors = [passkey_login.TOO_MANY, passkey_login.HINT]
            elif user and provider.pending_client(request_id) is None:
                errors = [passkey_login.EXPIRED]
            elif user and accounts.passkey_offer_due(user):
                offer = passkey_login.start_offer(request_id, user.id)
                return HTMLResponse(passkey_login.offer_html(request_id, offer, user.email), headers=headers)
            elif user:
                try:
                    return RedirectResponse(provider.complete_authorization(request_id, user.id), status_code=302)
                except AuthorizeError as exc:
                    errors = [exc.error_description or passkey_login.EXPIRED]
            else:
                throttle.fail(email, ip)
                errors = [passkey_login.NO_MATCH, passkey_login.HINT]
        # The same page signs in AI assistants and the healthsync app; only the wording differs.
        if provider.pending_client(request_id) == APP_CLIENT_ID:
            heading, lede, button = ("Sign in to the healthsync app", "Sign in with your healthsync account.", "Sign in")
        else:
            name = provider.pending_assistant(request_id)
            who = "your AI assistant" if name == assistants.UNKNOWN else name
            heading, lede, button = (f"Connect {html.escape(who)} to your health data",
                                     f"Sign in with your healthsync account to let {html.escape(who)} read your data.", "Allow")
        here = passkey_login.url(request_id)
        problems = "".join(f"<p class=e>{html.escape(e)}</p>" for e in errors)
        body = f"""<h2>{heading}</h2><p>{lede}</p>{problems}
<p><button type=button data-passkey="signin" data-options-url="{html.escape(passkey_login.url(request_id, 'options'))}"
data-verify-url="{html.escape(passkey_login.url(request_id, 'verify'))}" hidden>Sign in with a passkey</button></p>
<p id="pk-error" class=e role=alert hidden></p>
<span id="pk-support" hidden></span>
<p class=m data-passkey="or" hidden>Or sign in with your email and password</p>
<form method=post action="{html.escape(here)}">
<input type=email name=email placeholder=Email autofocus autocomplete=username required>
<input type=password name=password placeholder=Password autocomplete=current-password required>
<button>{button}</button></form>
<p class=m><a href="/forgot">Forgot your password?</a></p>
<p>New to healthsync? <a href="/signup?request={html.escape(request_id)}">Create an account</a></p>
<script src="/static/passkeys.js"></script>"""
        return HTMLResponse(passkey_login.page(body), status_code=status, headers=headers)

    async def _passkey_json(request: Request, request_id: str, step: str, ip: str) -> Response:
        """The passkey script's JSON steps: {"redirect": url} or {"error": message}."""
        try:
            body = await request.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        # The offer token comes in the body only: access logs keep URLs and request headers.
        offer = body.get("offer")
        try:
            if step == "options":
                return JSONResponse(passkey_login.options(request_id))
            if step == "verify":
                return JSONResponse({"redirect": passkey_login.verify(request_id, body, ip)})
            if step == "register-options":
                return JSONResponse(passkey_login.register_options(request_id, offer))
            passkey_login.register_verify(request_id, offer, body, request.headers.get("user-agent", ""))
            # The passkey is added; finish the sign-in, as Continue does.
            return JSONResponse({"redirect": passkey_login.finish(request_id, offer, not_now=False)})
        except passkey_login.TooMany as exc:
            return JSONResponse({"error": str(exc)}, status_code=429)
        except passkey_login.PasskeyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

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
    def meal_responses(start: str | None = None, end: str | None = None, sort: str = "time",
                       without_glucose: bool = False) -> list[dict]:
        """Logged meals with pre-meal glucose, 2-hour peak, rise and minutes to peak, plus
        estimated calories, carbs, protein, fat and fiber (estimates from the description;
        carbs_used_g is the logged carb count when there is one).
        sort: 'time' or 'rise' (largest rise first). Meals with no glucose readings around them, such
        as one just logged, are left out unless without_glucose is true. Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            rows = queries.meal_responses(s, a, b, without_glucose=without_glucose)
        return queries.largest_rise_first(rows) if sort == "rise" else rows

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
    def nutrition_by_day(start: str | None = None, end: str | None = None) -> list[dict]:
        """Total calories, carbs, protein, fat and fiber for each day with a logged meal, oldest first.
        Estimates from the meal descriptions, except carbs the user counted. without_estimate is the
        number of meals the totals leave out, and unlogged meals are never in them, so say so before
        calling a day low. For the foods of each meal see est_foods in meal_responses.
        Default last 30 days."""
        a, b = _range(start, end, 30)
        with session_scope() as s:
            return queries.meal_days(s, a, b)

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
        """Workouts from Garmin, Strava, Oura and the phone, each session counted once. Default last 30 days."""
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

    @server.tool(annotations=READ)
    def dose_schedule() -> dict:
        """The user's medication schedules with a countdown for each: the pattern (such as 'Every Sunday at
        8:00 am'), the last logged dose, when the next is due (local time and next_due_text such as 'Sunday
        8:00 am'), state (ok, due from an hour before to two hours after, or overdue), seconds since the last
        dose and until the next, and a one-line summary. The next due time counts from the last logged dose.
        Use it to answer 'when is my next dose?'. Schedules are set on the Doses page of the website or app."""
        from healthsync import schedules

        with session_scope() as s:
            out = schedules.status(s)
        for row in out["schedules"]:
            row.pop("reminders", None)  # the phone's notification plan, not useful here
        return out

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def log_dose(drug: str, when: str, dose_mg: float | None = None, note: str = "") -> dict:
        """Record a medication dose. `when` is ISO local time, e.g. 2026-12-05T08:00.
        Brand and generic names are stored under one name. If the same drug was already logged
        within 6 hours, nothing is added and the result has duplicate=true with the existing dose;
        tell the user rather than retrying."""
        ts = datetime.fromisoformat(when)
        with session_scope() as s:
            return queries.log_dose(s, drug, ts, dose_mg, note, source="mcp")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def log_meal(description: str, when: str | None = None, carbs_g: float | None = None) -> dict:
        """Record a meal or snack the user ate. `description` names the foods in a few words, with amounts
        when known, e.g. 'Two eggs, rye toast with butter, black coffee'. If the user shares a photo of the
        meal, describe what you see and pass that description; ask when something important is unclear.
        healthsync never receives or stores the photo. `when` is ISO local time in the user's time zone,
        e.g. 2026-12-05T12:30; leave it out for now. `carbs_g` is only for a count the user gives or reads
        from a label. Do not estimate it, because healthsync estimates nutrition itself.
        Log everything from one sitting as one meal. If a meal was already logged within 2 minutes, nothing
        is added and the result has duplicate=true with that meal; tell the user rather than retrying. A
        meal that also came from Dexcom Clarity is kept as one. To correct a meal already logged, use
        change_meal with its id rather than logging it again. Tell the user what `message` says."""
        from healthsync import meals

        try:
            return meals.log_and_group(description, datetime.fromisoformat(when) if when else None, carbs_g, "mcp")
        except ValueError as exc:
            return {"logged": False, "error": str(exc)}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
    def change_meal(meal_id: int, description: str | None = None, when: str | None = None,
                    carbs_g: float | None = None, clear_carbs: bool = False) -> dict:
        """Correct a meal logged in healthsync. Send only what changes; everything left out stays as it is.
        `meal_id` is the `id` in log_meal's `meal`, or in meal_responses (with without_glucose true, so
        that recent meals are included). `description` replaces the whole description, so name every food of the
        meal, not only the corrected one; its nutrition is then estimated again. `when` is ISO local time in
        the user's time zone. `carbs_g` is only for a count the user gives or reads from a label, and
        clear_carbs removes that count. Meals imported from Dexcom Clarity cannot be changed. If it is unclear
        which meal the user means, ask. Tell the user what `message` says, or the `error`."""
        from healthsync import meals

        if clear_carbs and carbs_g is not None:
            return {"changed": False, "error": "Send carbs_g or clear_carbs, not both."}
        fields = {k: v for k, v in (("description", description), ("carbs_g", carbs_g)) if v is not None}
        if clear_carbs:
            fields["carbs_g"] = None
        if when:
            try:
                fields["when"] = datetime.fromisoformat(when)
            except ValueError:
                return {"changed": False, "error": "Send when as an ISO time, e.g. 2026-12-05T12:30."}
        if not fields:
            return {"changed": False, "error": "Say what to change, the description, when or the carbs."}
        try:
            done = meals.change_and_tell(meal_id, **fields) if 0 < meal_id <= MAX_ID else None
        except meals.MealError as exc:
            return {"changed": False, "error": str(exc)}
        return done or {"changed": False, "error": NO_SUCH_MEAL}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
    def delete_meal(meal_id: int) -> dict:
        """Delete a meal logged in healthsync, for good. Use it only when the user asks to delete a meal, and
        confirm which one first, by its description and time. To correct a meal, use change_meal instead.
        `meal_id` is the `id` in log_meal's `meal`, or in meal_responses (with without_glucose true, so
        that recent meals are included). Meals imported from Dexcom Clarity cannot be deleted. Tell the user what
        `message` says, or the `error`."""
        from healthsync import meals

        try:
            with session_scope() as s:
                message = meals.delete(s, meal_id) if 0 < meal_id <= MAX_ID else None
        except meals.MealError as exc:
            return {"deleted": False, "error": str(exc)}
        return {"deleted": True, "message": message} if message else {"deleted": False, "error": NO_SUCH_MEAL}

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

        if len(results) > labs.MAX_ROWS:
            return {"error": f"Send at most {labs.MAX_ROWS} rows per call."}
        with session_scope() as s:
            return labs.add_and_log(s, [r.model_dump() for r in results], dry_run=dry_run, kind="labs_mcp")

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

        if len(readings) > vitals.MAX_READINGS:
            return {"error": f"Send at most {vitals.MAX_READINGS} readings per call."}
        with session_scope() as s:
            return vitals.add_and_log(s, [r.model_dump() for r in readings], dry_run=dry_run, kind="bp_mcp")

    @server.tool(annotations=READ)
    def my_profile() -> dict:
        """The signed-in user's profile: name, time zone, age, sex, height and medications. Use it to
        interpret results (healthy ranges depend on age and sex) and to read dates in their time zone."""
        return queries.profile_summary()

    @server.tool(annotations=READ)
    def visit_readout(days: int = 90, end: str | None = None) -> dict:
        """Everything from the last `days` days (default 90, ending `end` or today) in one readout to
        take to a doctor's appointment, such as an endocrinology visit. Each section is compared with
        the same-length period before it: glucose (stats, weekly trend, highest and lowest hours,
        coverage), meals (largest and gentlest glucose rises, weekly trends), weight and body
        composition, blood pressure with AHA/ACC categories, sleep and recovery (HRV split by source,
        hrv_ms_oura and hrv_ms_phone, with `sources` naming where the nights came from), activity, medication
        doses with gaps and dose changes, the latest labs with the previous result and guideline zone,
        data gaps and caveats. Sections with no data have has_data false.
        Present it as a concise, factual summary a clinician can scan: lead with what changed, list
        what is missing from `data_gaps`, and include the `notes` caveats. Do not diagnose or suggest
        treatment changes; offer questions the user could ask the clinician instead.
        The printable version is the Readout page on the healthsync website."""
        with session_scope() as s:
            return queries.readout_for(s, days, _d(end, date.today()))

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
        medication_doses, medication_schedules, lab_results, blood_pressure, raw_records (source, kind, day, payload JSON), sync_state,
        uploads, food_groups, visit_reports; every row is the user's own.
        Only one SELECT or WITH statement. At most 500 rows."""
        return run_readonly_sql(query, limit)

    visit_report_tool.register(server)
    # Every way of serving it (uvicorn, the tests, the local server) gets the sign-up prompt.
    make_app = server.streamable_http_app

    def streamable_http_app(*args, **kwargs):
        app = make_app(*args, **kwargs)
        app.add_middleware(CreatePrompt)
        return app

    server.streamable_http_app = streamable_http_app
    return server


_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do|vacuum|set|reset|lock)\b", re.I)


def run_readonly_sql(query: str, limit: int = 200) -> dict:
    """Read-only SQL limited to the signed-in user's rows (see healthsync.sql_sandbox)."""
    from healthsync import sql_sandbox
    from healthsync.db.models import get_engine
    from healthsync.tenancy import require_user_id

    return sql_sandbox.run(get_engine(), require_user_id(), query, limit)


class CreatePrompt:
    """`prompt=create` on /authorize (OpenID's way to ask for sign-up) opens the sign-up form instead
    of the sign-in form: the redirect to /mcp-login gets create=1. The OAuth handler drops parameters
    it does not know, so this is done around it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from urllib.parse import parse_qs

        wanted = (scope["type"] == "http" and scope["path"] == "/authorize"
                  and "create" in parse_qs(scope.get("query_string", b"").decode()).get("prompt", []))
        if not wanted:
            return await self.app(scope, receive, send)

        async def add_create(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [
                    (k, v + b"&create=1" if k.lower() == b"location" and b"/mcp-login?request=" in v else v)
                    for k, v in message.get("headers", [])]}
            await send(message)

        await self.app(scope, receive, add_create)


def asgi_app():
    """ASGI entry point for uvicorn: `uvicorn healthsync.mcp_server.app:asgi_app --factory`."""
    return build_server().streamable_http_app(host="0.0.0.0")
