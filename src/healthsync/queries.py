"""Read-side queries shared by the CLI, the MCP server and the dashboard.

Every function takes a SQLAlchemy session and returns plain dicts and lists, so results
can go straight to JSON. Provider payloads are read from `raw_records` with tolerant key
lookups because Oura and Garmin field names drift between API versions.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from healthsync.db.models import (
    GlucoseReading,
    HealthEvent,
    LabResult,
    MedicationDose,
    RawRecord,
    SyncState,
)

LOW, HIGH_STRICT, HIGH_CLARITY = 70, 140, 145


def _dig(doc: dict, *paths: str) -> Any:
    """Return the first non-null value among dotted paths, e.g. 'contributors.hrv_balance'."""
    for path in paths:
        cur: Any = doc
        for part in path.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur is not None:
            return cur
    return None


# ---------------------------------------------------------------- glucose


def _readings(session: Session, start: datetime, end: datetime) -> list[GlucoseReading]:
    stmt = (
        select(GlucoseReading)
        .where(GlucoseReading.ts >= start, GlucoseReading.ts < end)
        .order_by(GlucoseReading.ts)
    )
    return list(session.scalars(stmt))


def glucose_stats_from(values: list[float], overnight: list[float] | None = None) -> dict:
    if not values:
        return {"readings": 0}
    mean = statistics.fmean(values)
    sd = statistics.pstdev(values) if len(values) > 1 else 0.0
    out = {
        "readings": len(values),
        "mean_mg_dl": round(mean, 1),
        "gmi_pct": round(3.31 + 0.02392 * mean, 2),
        "sd_mg_dl": round(sd, 1),
        "cv_pct": round(100 * sd / mean, 1) if mean else None,
        "time_70_140_pct": round(100 * sum(LOW <= v <= HIGH_STRICT for v in values) / len(values), 1),
        "time_70_145_pct": round(100 * sum(LOW <= v <= HIGH_CLARITY for v in values) / len(values), 1),
        "time_above_180_pct": round(100 * sum(v > 180 for v in values) / len(values), 1),
        "time_below_70_pct": round(100 * sum(v < LOW for v in values) / len(values), 1),
        "max_mg_dl": max(values),
        "min_mg_dl": min(values),
    }
    if overnight:
        out["overnight_median_mg_dl"] = statistics.median(overnight)
    return out


def glucose_stats(session: Session, start: date, end: date) -> dict:
    """Summary for [start, end] inclusive. Overnight = 2 am to 6 am."""
    rows = _readings(session, datetime.combine(start, time()), datetime.combine(end + timedelta(days=1), time()))
    values = [r.mg_dl for r in rows]
    overnight = [r.mg_dl for r in rows if 2 <= r.ts.hour < 6]
    return {"start": start.isoformat(), "end": end.isoformat(), **glucose_stats_from(values, overnight)}


def glucose_by_period(session: Session, start: date, end: date, period: str = "week") -> list[dict]:
    """Stats per day or per week (weeks start Sunday, matching Clarity)."""
    rows = _readings(session, datetime.combine(start, time()), datetime.combine(end + timedelta(days=1), time()))
    buckets: dict[date, list[GlucoseReading]] = defaultdict(list)
    for r in rows:
        d = r.ts.date()
        key = d - timedelta(days=(d.weekday() + 1) % 7) if period == "week" else d
        buckets[key].append(r)
    return [
        {
            "period_start": key.isoformat(),
            **glucose_stats_from([r.mg_dl for r in rs], [r.mg_dl for r in rs if 2 <= r.ts.hour < 6]),
        }
        for key, rs in sorted(buckets.items())
    ]


def glucose_by_hour(session: Session, start: date, end: date) -> list[dict]:
    rows = _readings(session, datetime.combine(start, time()), datetime.combine(end + timedelta(days=1), time()))
    by_hour: dict[int, list[float]] = defaultdict(list)
    for r in rows:
        by_hour[r.ts.hour].append(r.mg_dl)
    out = []
    for hour in range(24):
        vals = sorted(by_hour.get(hour, []))
        if not vals:
            continue
        q = statistics.quantiles(vals, n=4) if len(vals) >= 4 else [vals[0], statistics.median(vals), vals[-1]]
        out.append({"hour": hour, "n": len(vals), "p25": q[0], "median": q[1], "p75": q[2]})
    return out


# ---------------------------------------------------------------- meals


def meal_responses(session: Session, start: date, end: date, window_min: int = 120) -> list[dict]:
    """Each logged meal with its pre-meal glucose, 2-hour peak and rise."""
    meals = session.scalars(
        select(HealthEvent)
        .where(
            HealthEvent.kind == "meal",
            HealthEvent.ts >= datetime.combine(start, time()),
            HealthEvent.ts < datetime.combine(end + timedelta(days=1), time()),
        )
        .order_by(HealthEvent.ts)
    ).all()
    out = []
    for m in meals:
        rows = _readings(session, m.ts - timedelta(minutes=15), m.ts + timedelta(minutes=window_min))
        before = [r.mg_dl for r in rows if r.ts <= m.ts]
        after = [r for r in rows if r.ts > m.ts]
        if not before or not after:
            continue
        base = before[-1]
        peak = max(after, key=lambda r: r.mg_dl)
        out.append(
            {
                "ts": m.ts.isoformat(timespec="minutes"),
                "description": m.detail,
                "carbs_g": m.carbs_g,
                "pre_mg_dl": base,
                "peak_mg_dl": peak.mg_dl,
                "rise_mg_dl": round(peak.mg_dl - base, 1),
                "minutes_to_peak": int((peak.ts - m.ts).total_seconds() // 60),
            }
        )
    return out


# ---------------------------------------------------------------- wearables


def _raw(session: Session, source: str, kinds: Iterable[str], start: date, end: date) -> list[RawRecord]:
    stmt = (
        select(RawRecord)
        .where(
            RawRecord.source == source,
            RawRecord.kind.in_(list(kinds)),
            RawRecord.day >= start,
            RawRecord.day <= end,
        )
        .order_by(RawRecord.day)
    )
    return list(session.scalars(stmt))


def sleep_recovery(session: Session, start: date, end: date) -> list[dict]:
    """Per night from Oura: sleep score, readiness, duration, HRV, lowest heart rate."""
    days: dict[str, dict] = defaultdict(dict)
    for r in _raw(session, "oura", ["daily_sleep", "daily_readiness", "sleep"], start, end):
        d = days[r.day.isoformat()]
        p = r.payload
        if r.kind == "daily_sleep":
            d["sleep_score"] = p.get("score")
        elif r.kind == "daily_readiness":
            d["readiness_score"] = p.get("score")
            d["temp_deviation_c"] = p.get("temperature_deviation")
        elif r.kind == "sleep" and p.get("type") in (None, "long_sleep"):
            d["sleep_hours"] = round((p.get("total_sleep_duration") or 0) / 3600, 2) or None
            d["avg_hrv_ms"] = p.get("average_hrv")
            d["lowest_hr_bpm"] = p.get("lowest_heart_rate")
            d["avg_hr_bpm"] = p.get("average_heart_rate")
    return [{"day": k, **v} for k, v in sorted(days.items())]


def activity(session: Session, start: date, end: date) -> list[dict]:
    """Per day: steps and active calories (Oura), Garmin steps and stress when present."""
    days: dict[str, dict] = defaultdict(dict)
    for r in _raw(session, "oura", ["daily_activity"], start, end):
        days[r.day.isoformat()].update(
            steps_oura=r.payload.get("steps"), active_kcal=r.payload.get("active_calories")
        )
    for r in _raw(session, "garmin", ["steps_daily", "stress_daily", "daily_summary"], start, end):
        p = r.payload
        d = days[r.day.isoformat()]
        if r.kind == "steps_daily":
            d["steps_garmin"] = _dig(p, "totalSteps", "values.totalSteps", "steps")
        elif r.kind == "stress_daily":
            d["stress_avg"] = _dig(p, "values.overallStressLevel", "overallStressLevel", "averageStressLevel")
        else:
            d.setdefault("steps_garmin", _dig(p, "totalSteps", "steps"))
            d["resting_hr_bpm"] = _dig(p, "restingHeartRate", "heartRate.restingValue")
    return [{"day": k, **v} for k, v in sorted(days.items())]


def workouts(session: Session, start: date, end: date) -> list[dict]:
    out = []
    for r in _raw(session, "oura", ["workout"], start, end):
        p = r.payload
        out.append(
            {
                "day": r.day.isoformat(),
                "source": "oura",
                "activity": p.get("activity"),
                "start": p.get("start_datetime"),
                "kcal": p.get("calories"),
                "distance_m": p.get("distance"),
                "intensity": p.get("intensity"),
            }
        )
    for r in _raw(session, "garmin", ["activities", "activity_summary"], start, end):
        p = r.payload
        out.append(
            {
                "day": r.day.isoformat(),
                "source": "garmin",
                "activity": _dig(p, "activityType.typeKey", "activityType", "activityName"),
                "start": p.get("startTimeLocal"),
                "kcal": _dig(p, "calories"),
                "duration_min": round((_dig(p, "duration", "durationInSeconds") or 0) / 60, 1) or None,
                "distance_m": _dig(p, "distance", "distanceInMeters"),
                "avg_hr_bpm": _dig(p, "averageHR", "averageHeartRateInBeatsPerMinute"),
            }
        )
    return sorted(out, key=lambda w: w["day"])


def weight(session: Session, start: date, end: date) -> list[dict]:
    out = []
    for r in _raw(session, "garmin", ["weight_range"], start, end):
        p = r.payload
        grams = _dig(p, "weight", "latestWeight.weight")
        if grams:
            kg = grams / 1000 if grams > 1000 else grams
            out.append(
                {
                    "day": r.day.isoformat(),
                    "weight_lb": round(kg * 2.20462, 1),
                    "body_fat_pct": _dig(p, "bodyFat", "latestWeight.bodyFat"),
                    "muscle_mass_lb": round(_dig(p, "muscleMass", "latestWeight.muscleMass") / 1000 * 2.20462, 1)
                    if (_dig(p, "muscleMass", "latestWeight.muscleMass") or 0) > 1000
                    else None,
                }
            )
    return out


def fitness(session: Session, start: date, end: date) -> list[dict]:
    out = []
    for r in _raw(session, "garmin", ["vo2max_daily", "hrv_daily"], start, end):
        p = r.payload
        if r.kind == "vo2max_daily":
            out.append({"day": r.day.isoformat(), "vo2max": _dig(p, "generic.vo2MaxPreciseValue", "generic.vo2MaxValue", "vo2MaxValue")})
        else:
            out.append({"day": r.day.isoformat(), "hrv_last_night_ms": _dig(p, "lastNightAvg", "hrvSummary.lastNightAvg")})
    for r in _raw(session, "oura", ["vO2_max", "daily_cardiovascular_age"], start, end):
        p = r.payload
        out.append(
            {"day": r.day.isoformat(), "oura_vo2max": p.get("vo2_max"), "oura_vascular_age": p.get("vascular_age")}
        )
    return sorted(out, key=lambda x: x["day"])


# ---------------------------------------------------------------- meds, labs, status


def doses(session: Session, start: date | None = None, end: date | None = None, drug: str | None = None) -> list[dict]:
    stmt = select(MedicationDose).order_by(MedicationDose.ts)
    if start:
        stmt = stmt.where(MedicationDose.ts >= datetime.combine(start, time()))
    if end:
        stmt = stmt.where(MedicationDose.ts < datetime.combine(end + timedelta(days=1), time()))
    if drug:
        stmt = stmt.where(MedicationDose.drug.ilike(f"%{drug}%"))
    return [
        {"ts": d.ts.isoformat(timespec="minutes"), "drug": d.drug, "dose_mg": d.dose_mg, "note": d.note, "source": d.source}
        for d in session.scalars(stmt)
    ]


def log_dose(session: Session, drug: str, ts: datetime, dose_mg: float | None, note: str = "", source: str = "manual") -> dict:
    from healthsync.db.upsert import insert_ignore

    insert_ignore(session, MedicationDose, [{"drug": drug, "ts": ts, "dose_mg": dose_mg, "note": note, "source": source}])
    return {"logged": True, "drug": drug, "ts": ts.isoformat(timespec="minutes"), "dose_mg": dose_mg}


def labs(session: Session, analyte: str | None = None) -> list[dict]:
    stmt = select(LabResult).order_by(LabResult.collected, LabResult.analyte)
    if analyte:
        stmt = stmt.where(LabResult.analyte.ilike(f"%{analyte}%"))
    return [
        {
            "collected": r.collected.isoformat(),
            "test": r.test,
            "analyte": r.analyte,
            "value": r.value,
            "units": r.units,
            "ref_range": r.ref_range,
            "flag": r.flag,
            "ordering_doctor": r.ordering_doctor,
        }
        for r in session.scalars(stmt)
    ]


def sync_status(session: Session) -> list[dict]:
    return [
        {
            "source": s.source,
            "last_success": s.last_success.isoformat() if s.last_success else None,
            "last_error": s.last_error,
        }
        for s in session.scalars(select(SyncState).order_by(SyncState.source))
    ]


def daily_summary(session: Session, day: date) -> dict:
    """Everything known about one day."""
    meals = meal_responses(session, day, day)
    return {
        "day": day.isoformat(),
        "glucose": glucose_stats(session, day, day),
        "meals": meals,
        "sleep_recovery": next(iter(sleep_recovery(session, day, day)), {}),
        "activity": next(iter(activity(session, day, day)), {}),
        "workouts": workouts(session, day, day),
        "doses": doses(session, day, day),
    }
