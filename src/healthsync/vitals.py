"""Blood pressure readings sent by Claude through the add_blood_pressure MCP tool.

Garmin's Personal API has no blood pressure endpoint, so readings from a Garmin Index BPM cuff
(visible in Garmin Connect) or from clinic visits arrive this way. Each reading is checked;
a reading at the same time as a stored one is skipped.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select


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
    stored = set()
    if good:
        stored = set(session.scalars(select(BloodPressure.ts).where(BloodPressure.ts.in_([r["ts"] for r in good]))))
    new = [r for r in good if r["ts"] not in stored]
    if new and not dry_run:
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
