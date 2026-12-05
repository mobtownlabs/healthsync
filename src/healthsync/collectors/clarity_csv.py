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
    """Parse a Clarity export and insert it, skipping readings already stored."""
    from healthsync.db.models import GlucoseReading, HealthEvent
    from healthsync.db.upsert import insert_ignore

    parsed = parse_file(path)
    insert_ignore(session, GlucoseReading, parsed.readings)
    insert_ignore(session, HealthEvent, parsed.events)
    return parsed
