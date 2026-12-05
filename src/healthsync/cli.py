"""Command-line entry point: `healthsync --help`."""

import http.server
import urllib.parse
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

import typer
from sqlalchemy import func, select

from healthsync.db.models import Base, GlucoseReading, MedicationDose, get_engine, session_scope

app = typer.Typer(help="Personal health data service.", no_args_is_help=True)
dose_app = typer.Typer(help="Medication dose log.", no_args_is_help=True)
app.add_typer(dose_app, name="dose")


@app.command("init-db")
def init_db() -> None:
    """Create tables that do not exist yet."""
    Base.metadata.create_all(get_engine())
    typer.echo("Tables ready.")


@app.command("import-clarity")
def import_clarity(path: Path) -> None:
    """Load a Dexcom Clarity CSV export. Safe to re-run; duplicates are skipped."""
    from healthsync.collectors import clarity_csv

    with session_scope() as session:
        parsed = clarity_csv.load(path, session)
    span = parsed.span
    typer.echo(f"Read {len(parsed.readings)} readings and {len(parsed.events)} events.")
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
    """Log a dose, for example `healthsync dose add examplemed --mg 2.5`."""
    ts = datetime.fromisoformat(when) if when else datetime.now().replace(second=0, microsecond=0)
    with session_scope() as session:
        session.add(MedicationDose(ts=ts, drug=drug.lower(), dose_mg=dose_mg, note=note))
    typer.echo(f"Logged {drug} {dose_mg or ''} mg at {ts:%Y-%m-%d %H:%M}.")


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


@app.command("status")
def status() -> None:
    """Row counts per table."""
    with session_scope() as session:
        n = session.scalar(select(func.count()).select_from(GlucoseReading))
        d = session.scalar(select(func.count()).select_from(MedicationDose))
    typer.echo(f"glucose_readings={n}  medication_doses={d}")


if __name__ == "__main__":
    app()
