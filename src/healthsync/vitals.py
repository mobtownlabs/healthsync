"""Blood pressure readings sent by Claude (the add_blood_pressure MCP tool) or the healthsync app.

Garmin's Personal API has no blood pressure endpoint, so readings from a Garmin Index BPM cuff
(visible in Garmin Connect) or from clinic visits arrive this way. Each reading is checked;
a reading at the same time as a stored one is skipped. Readings from Apple Health and Health
Connect (healthsync.ingest) also arrive here, and give way to cuff and manual readings.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select

from healthsync.words import count


class BPReading(BaseModel):
    """One blood pressure reading."""

    when: str = Field(description="Local date and time of the reading, e.g. 2026-11-20T07:30")
    systolic: int = Field(description="Systolic pressure, mmHg")
    diastolic: int = Field(description="Diastolic pressure, mmHg")
    pulse: int | None = Field(None, description="Pulse, bpm, if shown")
    source: str = Field("", description="garmin_bpm, clinic, or another short source name")
    note: str = Field("", description="Optional note, e.g. arm or position")


def check_reading(raw: dict) -> tuple[dict | None, str | None]:
    try:
        ts = datetime.fromisoformat(str(raw.get("when", "")).strip().replace("Z", "+00:00")).replace(tzinfo=None, second=0, microsecond=0)
    except ValueError:
        return None, "when must be an ISO date and time, e.g. 2026-11-20T07:30"
    if ts > datetime.now() + timedelta(days=1):
        return None, "when is in the future"
    try:
        sys_, dia = int(raw.get("systolic")), int(raw.get("diastolic"))
        pulse = int(raw["pulse"]) if raw.get("pulse") not in (None, "") else None
    except (TypeError, ValueError):
        return None, "systolic, diastolic and pulse must be whole numbers"
    if not 60 <= sys_ <= 260 or not 30 <= dia <= 160:
        return None, "systolic must be 60 to 260 and diastolic 30 to 160 mmHg"
    if dia >= sys_:
        return None, "diastolic must be lower than systolic"
    if pulse is not None and not 25 <= pulse <= 220:
        return None, "pulse must be 25 to 220 bpm"
    source = (str(raw.get("source") or "").strip() or "claude")[:32]
    return {"ts": ts, "systolic": sys_, "diastolic": dia, "pulse": pulse, "source": source, "note": str(raw.get("note") or "")[:500]}, None


def add_readings(session, readings: list[dict], dry_run: bool = False) -> dict:
    """Check and store readings. A reading at the time of a stored one is skipped. Phone readings
    (Apple Health, Health Connect) only fill gaps: one within dedupe.BP_WINDOW of any other reading
    is skipped, and a cuff or manual reading replaces phone readings within that window."""
    from sqlalchemy import delete

    from healthsync.db.dedupe import BP_WINDOW, PHONE_PLATFORMS
    from healthsync.db.models import BloodPressure
    from healthsync.db.upsert import insert_ignore

    good, rejected, seen = [], [], set()
    for i, raw in enumerate(readings):
        row, reason = check_reading(raw)
        if reason:
            rejected.append({"row": i, "reason": reason})
        elif row["ts"] in seen:
            rejected.append({"row": i, "reason": "repeats an earlier reading in this batch (same time)"})
        else:
            seen.add(row["ts"])
            good.append(row)
    stored: list[dict] = []
    if good:
        lo, hi = min(r["ts"] for r in good) - BP_WINDOW, max(r["ts"] for r in good) + BP_WINDOW
        stored = [{"id": r.id, "ts": r.ts, "phone": r.source in PHONE_PLATFORMS}
                  for r in session.scalars(select(BloodPressure).where(BloodPressure.ts.between(lo, hi)))]
    new, drop = [], []
    for r in sorted(good, key=lambda r: r["ts"]):
        if r["source"] in PHONE_PLATFORMS:
            if any(abs(o["ts"] - r["ts"]) <= BP_WINDOW for o in stored):
                continue
        else:
            if any(o["ts"] == r["ts"] and not o["phone"] for o in stored):
                continue
            beaten = [o for o in stored if o["phone"] and abs(o["ts"] - r["ts"]) <= BP_WINDOW]
            drop += [o["id"] for o in beaten if o.get("id")]
            new = [n for n in new if not any(o.get("row") is n for o in beaten)]
            stored = [o for o in stored if o not in beaten]
        stored.append({"ts": r["ts"], "phone": r["source"] in PHONE_PLATFORMS, "row": r})
        new.append(r)
    if new and not dry_run:
        if drop:
            session.execute(delete(BloodPressure).where(BloodPressure.id.in_(drop)))
        insert_ignore(session, BloodPressure, new)
        session.flush()
    times = sorted(r["ts"] for r in good)
    return {
        "dry_run": dry_run,
        "received": len(readings),
        "added": len(new),
        "already_stored": len(good) - len(new),
        "rejected": rejected,
        "span": [times[0].isoformat(timespec="minutes"), times[-1].isoformat(timespec="minutes")] if times else [],
    }


MAX_READINGS = 500


def add_and_log(session, readings: list[dict], dry_run: bool = False, kind: str = "bp_mcp") -> dict:
    """add_readings, then record the import in the upload log (unless it is a dry run). Used by the
    add_blood_pressure MCP tool ("bp_mcp") and the app's POST /api/v1/blood-pressure ("bp_app")."""
    from healthsync import queries

    result = add_readings(session, readings, dry_run=dry_run)
    if not dry_run:
        queries.record_upload(
            session,
            kind=kind,
            filename="",
            status="ok" if result["added"] or not result["rejected"] else "failed",
            summary=f"{count(result['added'], 'blood pressure reading')} added, {result['already_stored']} already stored, "
            f"{len(result['rejected'])} rejected.",
            error="; ".join(f"row {r['row']}: {r['reason']}" for r in result["rejected"][:10]),
        )
    return result
