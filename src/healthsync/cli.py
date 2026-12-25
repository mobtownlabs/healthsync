"""Command-line entry point: `healthsync --help`."""

import http.server
import json
import urllib.parse
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

import typer
from sqlalchemy import func, select

from healthsync.db.models import GlucoseReading, MedicationDose, get_engine, session_scope
from healthsync.tenancy import user_token_store
from healthsync.words import count

app = typer.Typer(help="Personal health data service.", no_args_is_help=True)
dose_app = typer.Typer(help="Medication dose log.", no_args_is_help=True)


@app.callback()
def _choose_user(
    as_email: str = typer.Option("", "--as", envvar="HEALTHSYNC_AS", help="Act as this account (default: the admin)"),
) -> None:
    """Commands that read or write someone's data act as --as, or the admin account."""
    from healthsync import tenancy

    cache: dict = {}

    def resolve():
        if "id" not in cache:
            from sqlalchemy import select as _select

            from healthsync.db.models import User

            with tenancy.unscoped(), session_scope() as s:
                q = _select(User.id).where(User.email == as_email.strip().lower()) if as_email else (
                    _select(User.id).where(User.role.in_(("owner", "admin"))).order_by(User.role.desc(), User.id))
                cache["id"] = s.scalar(q)
            if cache["id"] is None:
                raise typer.BadParameter(f"No account {as_email!r}." if as_email else "No admin account yet; run create-user --admin.")
        return cache["id"]

    tenancy.set_default_resolver(resolve)


@app.command("create-user")
def create_user(
    email: str = typer.Option(..., prompt=True),
    name: str = typer.Option("", prompt="Name (optional)"),
    admin: bool = typer.Option(False, help="Make this account an admin (the first account is always the owner)"),
) -> None:
    """Create an account. The password is typed here and stored only as a hash."""
    from healthsync import accounts, sql_sandbox

    password = typer.prompt("Password (at least 12 characters)", hide_input=True, confirmation_prompt=True, err=True)
    try:
        user = accounts.create(email, password, name=name, is_admin=admin)
    except accounts.AccountError as exc:
        raise typer.Exit(str(exc)) from exc
    with get_engine().begin() as conn:
        sql_sandbox.ensure_user_views(conn, user.id)
    typer.echo(f"Created account {user.email} (id {user.id}{', admin' if admin else ''}).")


@app.command("migrate-tokens")
def migrate_tokens() -> None:
    """Move tokens saved before accounts (oura, garmin_api_key, ...) to the admin account's names.
    Safe to run repeatedly: a token already under the account is left alone."""
    from healthsync.store.tokens import get_token_store
    from healthsync.tenancy import UserTokenStore, require_user_id

    base = get_token_store()
    mine = UserTokenStore(base, require_user_id())
    moved = []
    for name in ("oura", "garmin_api_key", "garmin_token", "garmin_connect"):
        old = base.load(name)
        if old and not mine.load(name):
            mine.save(name, old)
            moved.append(name)
    typer.echo("Moved: " + (", ".join(moved) if moved else "nothing to move"))
app.add_typer(dose_app, name="dose")


@app.command("init-db")
def init_db() -> None:
    """Bring the database schema up to date (same as `migrate`)."""
    migrate()


@app.command("migrate")
def migrate() -> None:
    """Apply Alembic migrations. A pre-Alembic database is stamped at the baseline first."""
    from healthsync.db.migrate import upgrade

    typer.echo(upgrade())


@app.command("group-meals")
def group_meals(
    limit: int = typer.Option(0, help="Tag at most this many meals; 0 for all"),
    redo: bool = typer.Option(False, help="Forget existing tags and groups and start over"),
) -> None:
    """Group meal descriptions into foods and foods into groups, and estimate each meal's
    nutrition, with the Claude API."""
    from healthsync import meal_tags

    with session_scope() as session:
        if redo:
            meal_tags.reset(session)
            session.commit()
        result = meal_tags.tag_meals(session, limit=limit or None)
        result.update(meal_tags.estimate_nutrition(session, redo=redo))
    typer.echo(json.dumps(result))


@app.command("forget-api-keys")
def forget_api_keys(
    yes: bool = typer.Option(False, "--yes", help="Delete them; without it, only count"),
) -> None:
    """Count, and with --yes delete, the Anthropic keys people saved before healthsync used the
    operator's key for every account. Prints only the number."""
    from healthsync import ai

    found = ai.forget_api_keys(delete=yes)
    typer.echo(f"{found} saved key{'s' if found != 1 else ''} {'deleted' if yes else 'found (nothing deleted; add --yes to delete)'}")


@app.command("garmin-login")
def garmin_login(
    aws: bool = typer.Option(True, help="Save the tokens to AWS SSM (the server's store) rather than a local file"),
) -> None:
    """Sign in to Garmin Connect once for blood pressure. Your password and MFA code are typed here,
    used to sign in, and never stored; only the session tokens are saved."""
    from garminconnect import Garmin

    from healthsync.collectors.garmin_bp import TOKEN_NAME
    from healthsync.config import get_settings
    from healthsync.store.tokens import SsmTokenStore

    email = typer.prompt("Garmin Connect email")
    password = typer.prompt("Garmin Connect password", hide_input=True)
    g = Garmin(email, password, prompt_mfa=lambda: typer.prompt("MFA code from Garmin"))
    g.login()
    del password
    settings = get_settings()
    from healthsync.tenancy import UserTokenStore, require_user_id

    store = UserTokenStore(SsmTokenStore(settings.ssm_prefix, settings.aws_region), require_user_id()) if aws else user_token_store()
    store.save(TOKEN_NAME, {"tokens": g.client.dumps()})
    typer.echo("Signed in. Garmin Connect tokens saved" + (" to AWS SSM." if aws else " locally.") + " Your password was not stored.")


@app.command("garmin-bp-sync")
def garmin_bp_sync(start: str = typer.Option("", help="YYYY-MM-DD; default 3 days back")) -> None:
    """Pull blood pressure readings from Garmin Connect (needs garmin-login first)."""
    from healthsync.collectors import garmin_bp

    begin = date.fromisoformat(start) if start else date.today() - timedelta(days=2)
    with session_scope() as session:
        typer.echo(json.dumps(garmin_bp.sync(session, user_token_store(), begin, date.today())))


@app.command("dedupe-report")
def dedupe_report() -> None:
    """Count what the dedupe rules would remove or change for one user (--as). Changes nothing."""
    from healthsync.db import dedupe
    from healthsync.tenancy import current_profile, require_user_id

    uid, aliases = require_user_id(), current_profile().drug_alias_map
    with get_engine().connect() as conn:
        plan = dedupe.plan_database(conn, aliases, user_id=uid)
    typer.echo(json.dumps(dedupe.summarize(plan), indent=2))


@app.command("import-clarity")
def import_clarity(path: Path) -> None:
    """Load a Dexcom Clarity CSV export. Safe to re-run; duplicates are skipped."""
    from healthsync.collectors import clarity_csv

    with session_scope() as session:
        parsed = clarity_csv.load(path, session)
    span = parsed.span
    typer.echo(
        f"Read {count(len(parsed.readings), 'reading')} and {count(len(parsed.events), 'event')}: "
        f"{count(parsed.added_readings, 'new reading')}, {count(parsed.added_events, 'new event')}."
    )
    if span:
        typer.echo(f"Span: {span[0]:%Y-%m-%d %H:%M} to {span[1]:%Y-%m-%d %H:%M}")


@app.command("import-clarity-pdf")
def import_clarity_pdf(path: Path) -> None:
    """Add meal descriptions from a Clarity PDF report. Run after import-clarity."""
    from healthsync.collectors import clarity_pdf

    with session_scope() as session:
        result = clarity_pdf.load(path, session)
    typer.echo(
        f"{count(result['meals'], 'meal')} in the PDF. {result['matched']} matched to {'a CSV meal' if result['matched'] == 1 else 'CSV meals'}, "
        f"{result['added']} added, {result['unchanged']} already had descriptions."
    )


@app.command("glucose-weekly")
def glucose_weekly(since: str = typer.Option("", help="YYYY-MM-DD")) -> None:
    """Print weekly mean glucose and time in 70 to 140."""
    with session_scope() as session:
        stmt = select(GlucoseReading.ts, GlucoseReading.mg_dl).order_by(GlucoseReading.ts)
        if since:
            stmt = stmt.where(GlucoseReading.ts >= datetime.fromisoformat(since))
        weeks: dict[date, list[float]] = {}
        for ts, value in session.execute(stmt):
            week = (ts - timedelta(days=(ts.weekday() + 1) % 7)).date()
            weeks.setdefault(week, []).append(value)
    for week, values in weeks.items():
        in_range = sum(70 <= v <= 140 for v in values) / len(values) * 100
        typer.echo(f"{week}  n={len(values):5d}  mean={sum(values) / len(values):6.1f}  tir70-140={in_range:5.1f}%")


@dose_app.command("add")
def dose_add(
    drug: str,
    dose_mg: float = typer.Option(None, "--mg"),
    when: str = typer.Option("", help="YYYY-MM-DDTHH:MM, default now"),
    note: str = typer.Option(""),
) -> None:
    """Log a dose, for example `healthsync dose add metformin --mg 500`."""
    ts = datetime.fromisoformat(when) if when else datetime.now().replace(second=0, microsecond=0)
    from healthsync import queries

    with session_scope() as session:
        result = queries.log_dose(session, drug, ts, dose_mg, note, source="cli")
    typer.echo(result["message"])


@dose_app.command("list")
def dose_list(drug: str = typer.Option("", help="Filter by drug")) -> None:
    with session_scope() as session:
        stmt = select(MedicationDose).order_by(MedicationDose.ts)
        if drug:
            stmt = stmt.where(MedicationDose.drug == drug.lower())
        rows = session.scalars(stmt).all()
        last = None
        for row in rows:
            gap = f"  (+{(row.ts - last).days} d)" if last else ""
            typer.echo(f"{row.ts:%Y-%m-%d %H:%M}  {row.drug}  {row.dose_mg or ''} mg{gap}")
            last = row.ts


@app.command("oura-auth")
def oura_auth(port: int = 8080) -> None:
    """One-time Oura login. Opens a browser and catches the redirect on localhost."""
    from healthsync.collectors import oura

    url, state = oura.authorize_url()
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result["code"] = query.get("code", [""])[0]
            result["state"] = query.get("state", [""])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Oura connected. You can close this tab.")

        def log_message(self, *args):
            pass

    typer.echo("Opening Oura sign-in in your browser...")
    webbrowser.open(url)
    with http.server.HTTPServer(("localhost", port), Handler) as server:
        server.handle_request()
    if not result.get("code") or result.get("state") != state:
        raise typer.Exit("Oura login failed or state did not match.")
    oura.exchange_code(result["code"], user_token_store())
    typer.echo("Oura tokens saved.")


@app.command("oura-sync")
def oura_sync(
    days: int = typer.Option(3, help="Days back from today"),
    start: str = typer.Option("", help="YYYY-MM-DD; overrides --days for backfills"),
) -> None:
    """Pull Oura documents into raw_records."""
    from healthsync.collectors import oura

    end = date.today()
    first = date.fromisoformat(start) if start else end - timedelta(days=days)
    with session_scope() as session:
        counts = oura.sync(session, user_token_store(), first, end)
    for kind, n in counts.items():
        typer.echo(f"{kind:28s} {n}")


@app.command("garmin-key")
def garmin_key() -> None:
    """Store your Garmin personal API key (prompted, not echoed)."""

    key = typer.prompt("Garmin personal API key", hide_input=True).strip()
    store = user_token_store()
    store.save("garmin_api_key", {"key": key, "saved_at": datetime.now().isoformat()})
    store.save("garmin_token", {})
    typer.echo("Garmin key saved.")


@app.command("garmin-sync")
def garmin_sync(
    days: int = typer.Option(3, help="Days back from today"),
    start: str = typer.Option("", help="YYYY-MM-DD; overrides --days for backfills"),
) -> None:
    """Pull Garmin Personal API documents into raw_records."""
    from healthsync.collectors import garmin

    end = date.today()
    first = date.fromisoformat(start) if start else end - timedelta(days=days)
    with session_scope() as session:
        result = garmin.sync(session, user_token_store(), first, end)
    for kind, n in result.items():
        typer.echo(f"{kind:20s} {n}")


@app.command("sync-all")
def sync_all(days: int = typer.Option(3, help="Days back from today")) -> None:
    """Pull every connected source and record the outcome. Run by the systemd timer."""
    import json

    from healthsync import jobs

    typer.echo(json.dumps(jobs.sync_all(days), default=str, indent=2))


@app.command("sync-libre")
def sync_libre() -> None:
    """Pull FreeStyle Libre for every user who connected it. Run every 5 minutes by its own timer."""
    import json

    from healthsync import jobs

    typer.echo(json.dumps(jobs.sync_libre(), default=str))


@app.command("import-labs")
def import_labs(path: Path) -> None:
    """Load lab results from a CSV (collected, test, analyte, value, units, ref_range, flag, ordering_doctor)."""
    from healthsync.collectors import labs_csv

    with session_scope() as session:
        n = labs_csv.load(path, session)
    typer.echo(f"Read {count(n, 'lab result')}. Duplicates skipped.")


@app.command("hash-passphrase")
def hash_passphrase_cmd() -> None:
    """Make the HEALTHSYNC_OWNER_PASSPHRASE_HASH value for the web UI and MCP login."""
    from healthsync.security import hash_passphrase

    first = typer.prompt("New passphrase", hide_input=True, err=True)
    if len(first) < 12:
        raise typer.Exit("Use at least 12 characters.")
    if typer.prompt("Repeat it", hide_input=True, err=True) != first:
        raise typer.Exit("The two entries did not match.")
    typer.echo(hash_passphrase(first))


@app.command("web")
def web(port: int = 8080) -> None:
    """Run the web UI locally (development server)."""
    from healthsync.web.app import create_app

    create_app().run(host="127.0.0.1", port=port, debug=False)


@app.command("mcp")
def mcp(port: int = 8081) -> None:
    """Run the MCP server locally."""
    import uvicorn

    uvicorn.run("healthsync.mcp_server.app:asgi_app", factory=True, host="127.0.0.1", port=port)


@app.command("openapi")
def openapi_cmd(out: Path = typer.Option(Path("apps/api/openapi.json"), help="Where to write it")) -> None:
    """Write the /api/v1 OpenAPI document (the app generates its typed client from it)."""
    from healthsync.web.api import openapi_text

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(openapi_text())
    typer.echo(f"Wrote {out}")


@app.command("status")
def status() -> None:
    """Row counts per table."""
    with session_scope() as session:
        n = session.scalar(select(func.count()).select_from(GlucoseReading))
        d = session.scalar(select(func.count()).select_from(MedicationDose))
    typer.echo(f"glucose_readings={n}  medication_doses={d}")


if __name__ == "__main__":
    app()
