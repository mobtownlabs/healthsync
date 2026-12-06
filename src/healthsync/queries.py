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
    Upload,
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
        out.append({"hour": hour, "n": len(vals), "mean": round(statistics.fmean(vals), 1), "p25": q[0], "median": q[1], "p75": q[2]})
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
                "food_tags": m.food_tags or [],
                "carbs_g": m.carbs_g,
                **meal_nutrition(m),
                "pre_mg_dl": base,
                "peak_mg_dl": peak.mg_dl,
                "rise_mg_dl": round(peak.mg_dl - base, 1),
                "minutes_to_peak": int((peak.ts - m.ts).total_seconds() // 60),
            }
        )
    return out


def meal_nutrition(m: HealthEvent) -> dict:
    """A meal's estimated nutrition. carbs_used is the logged carb count when there is one."""
    return {
        "est_kcal": m.est_kcal,
        "est_carbs_g": m.est_carbs_g,
        "est_protein_g": m.est_protein_g,
        "est_fat_g": m.est_fat_g,
        "est_fiber_g": m.est_fiber_g,
        "carbs_used_g": m.carbs_g if m.carbs_g is not None else m.est_carbs_g,
    }


def _period_key(d: date, period: str) -> date:
    if period == "week":
        return d - timedelta(days=(d.weekday() + 1) % 7)  # weeks start Sunday, matching Clarity
    if period == "month":
        return d.replace(day=1)
    return d


MEAL_TREND_NOTE = (
    "Intake figures come only from meals logged in the glucose app, so they are per logged day and "
    "undercount days when meals went unlogged; compare meals_per_logged_day before reading a drop in "
    "calories as eating less, and prefer the per-meal figures when logging was uneven. Calories, protein, fat and fiber are estimated from the meal descriptions; "
    "carbs use the logged count when there is one, otherwise the estimate. Glucose response uses meals "
    "with readings before and after: median rise to the 2-hour peak, and the share of meals peaking above 140 mg/dL."
)


def meal_trends(session: Session, start: date, end: date, period: str = "week") -> list[dict]:
    """Meal totals per day, week (starting Sunday) or month: how much was logged, estimated intake
    per logged day, and how glucose responded. See MEAL_TREND_NOTE for how to read them."""
    if period not in ("day", "week", "month"):
        raise ValueError("period must be day, week or month")
    meals = session.scalars(
        select(HealthEvent)
        .where(
            HealthEvent.kind == "meal",
            HealthEvent.ts >= datetime.combine(start, time()),
            HealthEvent.ts < datetime.combine(end + timedelta(days=1), time()),
        )
        .order_by(HealthEvent.ts)
    ).all()
    responses = {r["ts"]: r for r in meal_responses(session, start, end)}
    buckets: dict[date, list[HealthEvent]] = defaultdict(list)
    for m in meals:
        buckets[_period_key(m.ts.date(), period)].append(m)

    def per_day(values: list[float | None], days: int) -> float | None:
        known = [v for v in values if v is not None]
        return round(sum(known) / days, 1) if known and days else None

    def per_meal(values: list[float | None]) -> float | None:
        known = [v for v in values if v is not None]
        return round(statistics.fmean(known), 1) if known else None

    out = []
    for key, ms in sorted(buckets.items()):
        days = len({m.ts.date() for m in ms})
        nut = [meal_nutrition(m) for m in ms]
        kcal = per_day([n["est_kcal"] for n in nut], days)
        carbs = per_day([n["carbs_used_g"] for n in nut], days)
        rises = [responses[r]["rise_mg_dl"] for r in (m.ts.isoformat(timespec="minutes") for m in ms) if r in responses]
        peaks = [responses[r]["peak_mg_dl"] for r in (m.ts.isoformat(timespec="minutes") for m in ms) if r in responses]
        out.append(
            {
                "period_start": key.isoformat(),
                "meals_logged": len(ms),
                "days_logged": days,
                "meals_per_logged_day": round(len(ms) / days, 1),
                "kcal_per_logged_day": kcal,
                "kcal_per_meal": per_meal([n["est_kcal"] for n in nut]),
                "carbs_g_per_logged_day": carbs,
                "carbs_g_per_meal": per_meal([n["carbs_used_g"] for n in nut]),
                "protein_g_per_logged_day": per_day([n["est_protein_g"] for n in nut], days),
                "fat_g_per_logged_day": per_day([n["est_fat_g"] for n in nut], days),
                "fiber_g_per_logged_day": per_day([n["est_fiber_g"] for n in nut], days),
                "carb_share_of_kcal_pct": round(100 * carbs * 4 / kcal) if kcal and carbs is not None else None,
                "meals_with_glucose": len(rises),
                "median_rise_mg_dl": round(statistics.median(rises), 1) if rises else None,
                "pct_meals_peak_over_140": round(100 * sum(p > HIGH_STRICT for p in peaks) / len(peaks)) if peaks else None,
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


def _local_dt(text: str | None) -> datetime | None:
    """Wall-clock time from an ISO string with or without an offset ("2026-11-27T07:30:00-05:00")."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace(" ", "T").replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


WORKOUT_MERGE_WINDOW = timedelta(minutes=10)


def workouts(session: Session, start: date, end: date) -> list[dict]:
    """Workouts from Oura and Garmin. A session both recorded, starting within 10 minutes, is one
    entry with `sources` naming both. Garmin's distance, heart rate and duration win."""
    oura, garmin = [], []
    for r in _raw(session, "oura", ["workout"], start, end):
        p = r.payload
        s_dt, e_dt = _local_dt(p.get("start_datetime")), _local_dt(p.get("end_datetime"))
        oura.append(
            {
                "day": r.day.isoformat(),
                "start": s_dt.isoformat(timespec="minutes") if s_dt else None,
                "activity": p.get("activity"),
                "duration_min": round((e_dt - s_dt).total_seconds() / 60, 1) if s_dt and e_dt else None,
                "distance_m": p.get("distance"),
                "avg_hr_bpm": None,
                "kcal": p.get("calories"),
                "intensity": p.get("intensity"),
                "sources": ["oura"],
                "_t": s_dt,
            }
        )
    for r in _raw(session, "garmin", ["activities", "activity_summary"], start, end):
        p = r.payload
        s_dt = _local_dt(p.get("startTimeLocal"))
        garmin.append(
            {
                "day": r.day.isoformat(),
                "start": s_dt.isoformat(timespec="minutes") if s_dt else None,
                "activity": _dig(p, "activityType.typeKey", "activityType", "activityName"),
                "duration_min": round((_dig(p, "duration", "durationInSeconds") or 0) / 60, 1) or None,
                "distance_m": _dig(p, "distance", "distanceInMeters"),
                "avg_hr_bpm": _dig(p, "averageHR", "averageHeartRateInBeatsPerMinute"),
                "kcal": _dig(p, "calories"),
                "intensity": None,
                "sources": ["garmin"],
                "_t": s_dt,
            }
        )
    out = []
    unmatched_oura = list(oura)
    for g in garmin:
        match = None
        if g["_t"]:
            near = [o for o in unmatched_oura if o["_t"] and abs(o["_t"] - g["_t"]) <= WORKOUT_MERGE_WINDOW]
            match = min(near, key=lambda o: abs(o["_t"] - g["_t"]), default=None)
        if match:
            unmatched_oura.remove(match)
            merged = {k: (g[k] if g[k] is not None else match[k]) for k in g if k not in ("sources", "_t")}
            merged["intensity"] = match["intensity"]
            merged["sources"] = ["garmin", "oura"]
            out.append(merged)
        else:
            out.append({k: v for k, v in g.items() if k != "_t"})
    out.extend({k: v for k, v in o.items() if k != "_t"} for o in unmatched_oura)
    return sorted(out, key=lambda w: (w["day"], w["start"] or ""))


def weight(session: Session, start: date, end: date) -> list[dict]:
    """Each Garmin weigh-in with the scale's body composition, oldest first."""
    g_to_lb = 2.20462 / 1000
    out = []
    for r in _raw(session, "garmin", ["weight_range"], start, end):
        p = r.payload
        grams = _dig(p, "weight", "latestWeight.weight")
        if not grams:
            continue
        kg = grams / 1000 if grams > 1000 else grams
        muscle = _dig(p, "muscleMass", "latestWeight.muscleMass")
        bone = _dig(p, "boneMass", "latestWeight.boneMass")
        out.append(
            {
                "day": r.day.isoformat(),
                "ts": _dig(p, "timestampGMT", "date") or 0,
                "weight_lb": round(kg * 2.20462, 1),
                "bmi": round(_dig(p, "bmi", "latestWeight.bmi"), 1) if _dig(p, "bmi", "latestWeight.bmi") else None,
                "body_fat_pct": _dig(p, "bodyFat", "latestWeight.bodyFat"),
                "body_water_pct": _dig(p, "bodyWater", "latestWeight.bodyWater"),
                "muscle_mass_lb": round(muscle * g_to_lb, 1) if (muscle or 0) > 1000 else None,
                "bone_mass_lb": round(bone * g_to_lb, 1) if (bone or 0) > 100 else None,
            }
        )
    out.sort(key=lambda w: (w["day"], w["ts"]))
    for w in out:
        w.pop("ts")
    return out


def steps(session: Session, start: date, end: date) -> list[dict]:
    """Garmin daily step counts."""
    out = []
    for r in _raw(session, "garmin", ["steps_daily"], start, end):
        n = _dig(r.payload, "totalSteps")
        if n is not None:
            out.append({"day": r.day.isoformat(), "steps": int(n)})
    return out


def intensity_minutes(session: Session, start: date, end: date) -> list[dict]:
    """Garmin daily intensity minutes: moderate, vigorous, and moderate + 2 x vigorous."""
    out = []
    for r in _raw(session, "garmin", ["daily_summary"], start, end):
        mod = _dig(r.payload, "intensityMinutes.moderate")
        vig = _dig(r.payload, "intensityMinutes.vigorous")
        if mod is None and vig is None:
            continue
        mod, vig = mod or 0, vig or 0
        out.append({"day": r.day.isoformat(), "moderate": mod, "vigorous": vig, "equivalent": mod + 2 * vig})
    return out


def spo2(session: Session, start: date, end: date) -> list[dict]:
    """Oura nightly average blood oxygen and breathing disturbance index."""
    out = []
    for r in _raw(session, "oura", ["daily_spo2"], start, end):
        avg = _dig(r.payload, "spo2_percentage.average")
        bdi = _dig(r.payload, "breathing_disturbance_index")
        if avg or bdi is not None:
            out.append({"day": r.day.isoformat(), "spo2_avg_pct": avg or None, "breathing_disturbance_index": bdi})
    return out


def sleep_stages(session: Session, start: date, end: date) -> list[dict]:
    """Oura main sleep per night: deep, REM and light minutes and their share of total sleep."""
    out = []
    for r in _raw(session, "oura", ["sleep"], start, end):
        p = r.payload
        if p.get("type") not in (None, "long_sleep"):
            continue
        total = p.get("total_sleep_duration") or 0
        if total < 3 * 3600:
            continue  # short or partial records skew the shares
        deep, rem, light = (p.get(k) or 0 for k in ("deep_sleep_duration", "rem_sleep_duration", "light_sleep_duration"))
        out.append(
            {
                "day": r.day.isoformat(),
                "deep_min": round(deep / 60),
                "rem_min": round(rem / 60),
                "light_min": round(light / 60),
                "deep_pct": round(100 * deep / total, 1),
                "rem_pct": round(100 * rem / total, 1),
            }
        )
    return out


def blood_pressure(session: Session, start: date, end: date) -> list[dict]:
    from healthsync.db.models import BloodPressure

    rows = session.scalars(
        select(BloodPressure)
        .where(BloodPressure.ts >= datetime.combine(start, time()), BloodPressure.ts < datetime.combine(end + timedelta(days=1), time()))
        .order_by(BloodPressure.ts)
    )
    return [
        {"ts": r.ts.isoformat(timespec="minutes"), "systolic": r.systolic, "diastolic": r.diastolic, "pulse": r.pulse, "source": r.source}
        for r in rows
    ]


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
        stmt = stmt.where(MedicationDose.drug.ilike(f"%{normalize_drug(drug)}%"))
    return [
        {"ts": d.ts.isoformat(timespec="minutes"), "drug": d.drug, "dose_mg": d.dose_mg, "note": d.note, "source": d.source}
        for d in session.scalars(stmt)
    ]


def normalize_drug(name: str) -> str:
    """Trim, case-fold and map aliases (settings.drug_aliases) to one canonical name."""
    from healthsync.db.dedupe import normalize_drug as _normalize
    from healthsync.tenancy import current_profile

    return _normalize(name, current_profile().drug_alias_map)


def log_dose(session: Session, drug: str, ts: datetime, dose_mg: float | None, note: str = "", source: str = "manual") -> dict:
    """Record a dose. A dose of the same drug within six hours is treated as already logged."""
    from healthsync.db.dedupe import DOSE_WINDOW

    name = normalize_drug(drug)
    if not name:
        raise ValueError("Drug name is empty.")
    existing = session.scalars(
        select(MedicationDose)
        .where(MedicationDose.drug == name, MedicationDose.ts.between(ts - DOSE_WINDOW, ts + DOSE_WINDOW))
        .order_by(MedicationDose.ts)
    ).first()
    if existing:
        return {
            "logged": False,
            "duplicate": True,
            "drug": existing.drug,
            "ts": existing.ts.isoformat(timespec="minutes"),
            "dose_mg": existing.dose_mg,
            "message": f"{existing.drug} was already logged at {existing.ts:%b %d %H:%M}, within 6 hours. Not added again.",
        }
    session.add(MedicationDose(drug=name, ts=ts, dose_mg=dose_mg, note=note, source=source))
    session.flush()
    return {
        "logged": True,
        "duplicate": False,
        "drug": name,
        "ts": ts.isoformat(timespec="minutes"),
        "dose_mg": dose_mg,
        "message": f"Logged {name} at {ts:%b %d %H:%M}.",
    }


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


SOURCES = {
    "oura": ("Oura ring", "Sleep, readiness, HRV, overnight heart rate, blood oxygen, workouts"),
    "garmin": ("Garmin", "Steps, intensity minutes, VO2 max, weight and body composition, sleep, workouts"),
    "garmin_bp": ("Garmin blood pressure", "Index BPM cuff readings, through Garmin Connect"),
}
FIX_HINTS = {
    "oura": "Reconnect Oura on the Connections page.",
    "garmin": "Check the Garmin key on the Connections page; keys expire after at most a year.",
    "garmin_bp": "Garmin's sign-in may have expired or changed. Sign in again on the Connections page.",
}


def sync_status(session: Session) -> list[dict]:
    """Each automatic source: last success, last error, a fix hint, and the newest data stored."""
    from sqlalchemy import func

    from healthsync.db.models import BloodPressure

    newest = {
        "oura": session.scalar(select(func.max(RawRecord.day)).where(RawRecord.source == "oura")),
        "garmin": session.scalar(select(func.max(RawRecord.day)).where(RawRecord.source == "garmin")),
        "garmin_bp": session.scalar(select(func.max(BloodPressure.ts))),
    }
    out = []
    for s in session.scalars(select(SyncState).order_by(SyncState.source)):
        label, brings = SOURCES.get(s.source, (s.source, ""))
        through = newest.get(s.source)
        out.append(
            {
                "source": s.source,
                "label": label,
                "brings": brings,
                "last_success": s.last_success.isoformat() if s.last_success else None,
                "last_error": s.last_error,
                "fix": FIX_HINTS.get(s.source, "") if s.last_error else "",
                "data_through": (through.date() if isinstance(through, datetime) else through).isoformat() if through else None,
            }
        )
    return out


STALE_AFTER = timedelta(hours=26)  # two syncs a day, so a day with no success means something is off


def connection_health(status: dict | None, connected: bool, now: datetime | None = None) -> dict:
    """A traffic light for one source, from its credentials and its last sync.

    level is "ok" (connected and syncing), "stale" (connected, but no success in over a day),
    "error" (the last sync failed, so it needs fixing) or "off" (not connected)."""
    if not connected:
        return {"level": "off", "label": "Not connected"}
    status = status or {}
    if status.get("last_error"):
        return {"level": "error", "label": "Needs fixing"}
    last = status.get("last_success")
    if not last:
        return {"level": "stale", "label": "Waiting for first sync"}
    last_dt = datetime.fromisoformat(last)
    now = now or datetime.now(last_dt.tzinfo)
    if now - last_dt > STALE_AFTER:
        return {"level": "stale", "label": "Not syncing"}
    return {"level": "ok", "label": "Healthy"}


def claude_connection(session: Session, user_id: int) -> dict:
    """Whether this user has a live Claude connector sign-in, and when it was last renewed."""
    import time

    from healthsync.db.models import OAuthGrant

    grants = session.scalars(
        # Live sign-ins are every grant past the pending and code stages that has not expired.
        select(OAuthGrant).where(OAuthGrant.kind.not_in(["pending", "code"]), OAuthGrant.expires_at > time.time())
    ).all()
    mine = [g for g in grants if (g.data or {}).get("user_id") == user_id]
    return {"connected": bool(mine), "clients": len({g.client_id for g in mine})}


def glucose_freshness(session: Session) -> dict:
    """Newest CGM reading and the last Clarity upload, for the upload reminder."""
    from sqlalchemy import func

    last = session.scalar(select(func.max(GlucoseReading.ts)))
    upload = session.scalars(
        select(Upload).where(Upload.kind.in_(["clarity_csv", "clarity_pdf"]), Upload.status == "ok").order_by(Upload.id.desc())
    ).first()
    return {"latest_reading": last, "last_upload": upload.uploaded_at if upload else None}


def upload_history(session: Session, limit: int = 20) -> list[dict]:
    """Upload attempts from the web page, newest first, including failures."""
    rows = session.scalars(select(Upload).order_by(Upload.uploaded_at.desc(), Upload.id.desc()).limit(limit))
    return [
        {
            "uploaded_at": u.uploaded_at.isoformat(timespec="minutes") if u.uploaded_at else None,
            "kind": u.kind,
            "filename": u.filename,
            "size_bytes": u.size_bytes,
            "status": u.status,
            "summary": u.summary,
            "error": u.error,
        }
        for u in rows
    ]


def previous_upload(session: Session, kind: str, sha256: str) -> Upload | None:
    """The earliest successful upload of the same file and kind, if any."""
    return session.scalars(
        select(Upload).where(Upload.kind == kind, Upload.sha256 == sha256, Upload.status == "ok").order_by(Upload.id)
    ).first()


def record_upload(session: Session, **fields: Any) -> None:
    session.add(Upload(**fields))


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
