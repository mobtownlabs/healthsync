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

app = typer.Typer(help="Personal health data service.", no_args_is_help=True)
dose_app = typer.Typer(help="Medication dose log.", no_args_is_help=True)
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
    """Group meal descriptions into foods, and foods into groups, with the Claude API."""
    from healthsync import meal_tags

    with session_scope() as session:
        if redo:
            meal_tags.reset(session)
        result = meal_tags.tag_meals(session, limit=limit or None)
    typer.echo(json.dumps(result))


@app.command("garmin-login")
def garmin_login(
    aws: bool = typer.Option(True, help="Save the tokens to AWS SSM (the server's store) rather than a local file"),
) -> None:
    """Sign in to Garmin Connect once for blood pressure. Your password and MFA code are typed here,
    used to sign in, and never stored; only the session tokens are saved."""
    from garminconnect import Garmin

    from healthsync.collectors.garmin_bp import TOKEN_NAME
    from healthsync.config import get_settings
    from healthsync.store.tokens import SsmTokenStore, get_token_store

    email = typer.prompt("Garmin Connect email")
    password = typer.prompt("Garmin Connect password", hide_input=True)
    g = Garmin(email, password, prompt_mfa=lambda: typer.prompt("MFA code from Garmin"))
    g.login()
    del password
    settings = get_settings()
    store = SsmTokenStore(settings.ssm_prefix, settings.aws_region) if aws else get_token_store()
    store.save(TOKEN_NAME, {"tokens": g.client.dumps()})
    typer.echo("Signed in. Garmin Connect tokens saved" + (" to AWS SSM." if aws else " locally.") + " Your password was not stored.")


@app.command("garmin-bp-sync")
def garmin_bp_sync(start: str = typer.Option("", help="YYYY-MM-DD; default 3 days back")) -> None:
    """Pull blood pressure readings from Garmin Connect (needs garmin-login first)."""
    from healthsync.collectors import garmin_bp
    from healthsync.store.tokens import get_token_store

    begin = date.fromisoformat(start) if start else date.today() - timedelta(days=2)
    with session_scope() as session:
        typer.echo(json.dumps(garmin_bp.sync(session, get_token_store(), begin, date.today())))


@app.command("dedupe-report")
def dedupe_report() -> None:
    """Count what the dedupe rules would remove or change. Changes nothing."""
    from healthsync.config import get_settings
    from healthsync.db import dedupe

    with get_engine().connect() as conn:
        plan = dedupe.plan_database(conn, get_settings().drug_alias_map)
    typer.echo(json.dumps(dedupe.summarize(plan), indent=2))


@app.command("import-clarity")
def import_clarity(path: Path) -> None:
    """Load a Dexcom Clarity CSV export. Safe to re-run; duplicates are skipped."""
    from healthsync.collectors import clarity_csv

    with session_scope() as session:
        parsed = clarity_csv.load(path, session)
    span = parsed.span
    typer.echo(
        f"Read {len(parsed.readings)} readings and {len(parsed.events)} events: "
        f"{parsed.added_readings} new readings, {parsed.added_events} new events."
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
        f"{result['meals']} meals in the PDF. {result['matched']} matched to CSV meals, "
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
    from healthsync.store.tokens import get_token_store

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
    oura.exchange_code(result["code"], get_token_store())
    typer.echo("Oura tokens saved.")


@app.command("oura-sync")
def oura_sync(
    days: int = typer.Option(3, help="Days back from today"),
    start: str = typer.Option("", help="YYYY-MM-DD; overrides --days for backfills"),
) -> None:
    """Pull Oura documents into raw_records."""
    from healthsync.collectors import oura
    from healthsync.store.tokens import get_token_store

    end = date.today()
    first = date.fromisoformat(start) if start else end - timedelta(days=days)
    with session_scope() as session:
        counts = oura.sync(session, get_token_store(), first, end)
    for kind, n in counts.items():
        typer.echo(f"{kind:28s} {n}")


@app.command("garmin-key")
def garmin_key() -> None:
    """Store your Garmin personal API key (prompted, not echoed)."""
    from healthsync.store.tokens import get_token_store

    key = typer.prompt("Garmin personal API key", hide_input=True).strip()
    store = get_token_store()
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
    from healthsync.store.tokens import get_token_store

    end = date.today()
    first = date.fromisoformat(start) if start else end - timedelta(days=days)
    with session_scope() as session:
        result = garmin.sync(session, get_token_store(), first, end)
    for kind, n in result.items():
        typer.echo(f"{kind:20s} {n}")


@app.command("sync-all")
def sync_all(days: int = typer.Option(3, help="Days back from today")) -> None:
    """Pull every connected source and record the outcome. Run by the systemd timer."""
    import json

    from healthsync import jobs

    typer.echo(json.dumps(jobs.sync_all(days), default=str, indent=2))


@app.command("import-labs")
def import_labs(path: Path) -> None:
    """Load lab results from a CSV (collected, test, analyte, value, units, ref_range, flag, ordering_doctor)."""
    from healthsync.collectors import labs_csv

    with session_scope() as session:
        n = labs_csv.load(path, session)
    typer.echo(f"Read {n} lab results. Duplicates skipped.")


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


@app.command("status")
def status() -> None:
    """Row counts per table."""
    with session_scope() as session:
        n = session.scalar(select(func.count()).select_from(GlucoseReading))
        d = session.scalar(select(func.count()).select_from(MedicationDose))
    typer.echo(f"glucose_readings={n}  medication_doses={d}")


if __name__ == "__main__":
    app()
