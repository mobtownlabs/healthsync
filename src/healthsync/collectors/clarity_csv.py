"""Import a Dexcom Clarity CSV export (Stelo, G6, G7).

Clarity's export has one header row and then a mix of record types in the "Event Type"
column: patient and device rows, alerts, EGV (the glucose readings, about every 5 minutes),
and user-logged events such as Meal, Activity and Health.
"""

import csv
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

COL_TS = "Timestamp (YYYY-MM-DDThh:mm:ss)"
COL_TYPE = "Event Type"
COL_SUBTYPE = "Event Subtype"
COL_DEVICE = "Device Info"
COL_SOURCE = "Source Device ID"
COL_GLUCOSE = "Glucose Value (mg/dL)"
COL_CARBS = "Carb Value (grams)"
COL_DURATION = "Duration (hh:mm:ss)"

EVENT_TYPES = {"Meal", "Activity", "Health", "Exercise", "Carbs", "Insulin", "Notes"}


@dataclass
class ClarityImport:
    readings: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    # Filled in by load(): what actually changed in the database.
    added_readings: int = 0
    replaced_readings: int = 0
    added_events: int = 0

    @property
    def span(self) -> tuple[datetime, datetime] | None:
        if not self.readings:
            return None
        times = [r["ts"] for r in self.readings]
        return min(times), max(times)


def _duration_minutes(text: str) -> float | None:
    if not text:
        return None
    parts = [int(p) for p in text.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return hours * 60 + minutes + seconds / 60


def _glucose(text: str) -> tuple[float | None, str | None]:
    if text == "Low":
        return 40.0, "low"
    if text == "High":
        return 400.0, "high"
    try:
        return float(text), None
    except ValueError:
        return None, None


def parse_rows(rows: Iterable[dict]) -> ClarityImport:
    result = ClarityImport()
    for row in rows:
        kind = row.get(COL_TYPE, "")
        ts_text = row.get(COL_TS, "")
        if not ts_text:
            continue
        ts = datetime.fromisoformat(ts_text)
        if kind == "EGV":
            value, flag = _glucose(row.get(COL_GLUCOSE, ""))
            if value is None:
                continue
            result.readings.append(
                {
                    "ts": ts,
                    "mg_dl": value,
                    "device": row.get(COL_SOURCE) or row.get(COL_DEVICE) or "unknown",
                    "source": "clarity_csv",
                    "flag": flag,
                }
            )
        elif kind in EVENT_TYPES:
            carbs = row.get(COL_CARBS) or None
            result.events.append(
                {
                    "ts": ts,
                    "kind": kind.lower(),
                    "subtype": row.get(COL_SUBTYPE) or None,
                    "carbs_g": float(carbs) if carbs else None,
                    "duration_min": _duration_minutes(row.get(COL_DURATION, "")),
                    "detail": row.get(COL_SUBTYPE, "") if kind == "Health" else "",
                    "source": "clarity_csv",
                }
            )
    return result


def parse_file(path: str | Path) -> ClarityImport:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return parse_rows(csv.DictReader(handle))


def load(path: str | Path, session) -> ClarityImport:
    """Parse a Clarity export and store what is new. Safe to re-run on the same or an overlapping file."""
    parsed = parse_file(path)
    store(parsed, session)
    return parsed


def store(parsed: ClarityImport, session) -> ClarityImport:
    from datetime import timedelta

    from sqlalchemy import delete, insert, select

    from healthsync.db import dedupe
    from healthsync.db.models import GlucoseReading, HealthEvent

    pad = timedelta(minutes=5)

    # Glucose: across devices, one reading per two-minute window, and a better source replaces a
    # worse one. Within one device only exact repeats are skipped.
    if parsed.readings:
        lo = min(r["ts"] for r in parsed.readings) - pad
        hi = max(r["ts"] for r in parsed.readings) + pad
        index = dedupe.TimeIndex()
        for row in session.execute(
            select(GlucoseReading.id, GlucoseReading.ts, GlucoseReading.device, GlucoseReading.source).where(
                GlucoseReading.ts.between(lo, hi)
            )
        ):
            index.add("g", row.ts, {"id": row.id, "ts": row.ts, "device": row.device, "source": row.source})
        new, drop = [], []
        for r in parsed.readings:
            repeat, rivals = dedupe.glucose_rivals(index, r)
            rank = dedupe.glucose_rank(r["source"])
            if repeat or any(dedupe.glucose_rank(n["source"]) <= rank for n in rivals):
                continue
            for n in rivals:  # every rival here ranks below this reading
                index.remove("g", n)
                if n.get("id"):
                    drop.append(n["id"])
                else:
                    new = [x for x in new if x is not n]
            index.add("g", r["ts"], r)
            new.append(r)
        for i in range(0, len(drop), 500):
            session.execute(delete(GlucoseReading).where(GlucoseReading.id.in_(drop[i : i + 500])))
        if new:
            from healthsync.tenancy import owned

            session.execute(insert(GlucoseReading), owned(new))
        parsed.added_readings = len(new)
        parsed.replaced_readings = len(drop)

    # Events: same kind within two minutes is the same event. Fill blanks, never clear them. A meal
    # that was also logged in healthsync joins that one (healthsync.meals).
    if parsed.events:
        from healthsync import meals

        found = [e for e in parsed.events if e["kind"] == "meal"]
        joined = meals.absorb_imported(session, found)
        logged_here = {id(e) for i, e in enumerate(found) if i in joined}
        lo = min(e["ts"] for e in parsed.events) - pad
        hi = max(e["ts"] for e in parsed.events) + pad
        index = dedupe.TimeIndex()
        for ev in session.scalars(select(HealthEvent).where(HealthEvent.ts.between(lo, hi))):
            index.add(ev.kind, ev.ts, {"obj": ev})
        added = 0
        for e in parsed.events:
            if id(e) in logged_here:
                continue
            near = index.near(e["kind"], e["ts"], dedupe.EVENT_WINDOW)
            if near:
                target = near[0].get("obj")
                if target is not None:
                    if not target.detail and e["detail"]:
                        target.detail = e["detail"]
                    if target.carbs_g is None and e["carbs_g"] is not None:
                        target.carbs_g = e["carbs_g"]
                continue
            index.add(e["kind"], e["ts"], {"obj": None})
            session.add(HealthEvent(**e))
            added += 1
        parsed.added_events = added
    session.flush()
    return parsed
