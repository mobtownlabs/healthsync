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

# ---------------------------------------------------------------- source priority

PHONE = ("apple_health", "health_connect")

# Which source wins when several have data for the same measure on the same day, best first.
# Phone platforms come last, so they fill the days the wearables miss. "*" stands for any source
# not named (manual entries, Claude, clinic readings). Daily series pick one source per day here in
# queries.py; glucose and blood pressure are settled when readings are stored (db/dedupe.py), since
# both keep one row per reading. A per-user override can replace this later.
SOURCE_PRIORITY: dict[str, tuple[str, ...]] = {
    "sleep": ("oura", "garmin", *PHONE),
    "hrv": ("oura", "garmin", *PHONE),
    "resting_hr": ("oura", "garmin", *PHONE),
    "spo2": ("oura", "garmin", *PHONE),
    "steps": ("garmin", *PHONE),
    "intensity": ("garmin", *PHONE),
    "vo2max": ("garmin", *PHONE),
    "weight": ("garmin", *PHONE),
    "body_composition": ("garmin", *PHONE),
    "glucose": ("clarity_csv", "*", *PHONE),
    "blood_pressure": ("garmin_bpm", "garmin_manual", "*", *PHONE),
    "workouts": ("garmin", "strava", "oura", *PHONE),
}


def source_rank(measure: str, source: str) -> int:
    """Position of a source in SOURCE_PRIORITY[measure], lower is better. Unnamed sources take the
    place of "*", or come after every named one."""
    order = SOURCE_PRIORITY[measure]
    if source in order:
        return order.index(source)
    return order.index("*") if "*" in order else len(order)


def _prefer(measure: str, by_source: dict[str, dict[str, dict]]) -> list[dict]:
    """One row per day from the best source that has that day, each row tagged with its source.
    by_source maps source -> {day: row}."""
    best: dict[str, tuple[int, dict]] = {}
    for source, days in by_source.items():
        rank = source_rank(measure, source)
        for day, row in days.items():
            if day not in best or rank < best[day][0]:
                best[day] = (rank, {**row, "source": source})
    return [best[d][1] for d in sorted(best)]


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


def _readings(session: Session, start: datetime, end: datetime) -> list:
    """Rows with `ts` and `mg_dl` only, since a year of CGM readings as full objects takes a lot of memory."""
    stmt = (
        select(GlucoseReading.ts, GlucoseReading.mg_dl)
        .where(GlucoseReading.ts >= start, GlucoseReading.ts < end)
        .order_by(GlucoseReading.ts)
    )
    return list(session.execute(stmt))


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
    buckets: dict[date, list] = defaultdict(list)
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
        tails = statistics.quantiles(vals, n=20, method="inclusive") if len(vals) >= 4 else [vals[0], vals[-1]]
        out.append({"hour": hour, "n": len(vals), "mean": round(statistics.fmean(vals), 1), "p5": tails[0], "p25": q[0], "median": q[1],
                    "p75": q[2], "p95": tails[-1]})
    return out


# ---------------------------------------------------------------- meals


def meal_responses(session: Session, start: date, end: date, window_min: int = 120, without_glucose: bool = False) -> list[dict]:
    """Each logged meal with its pre-meal glucose, 2-hour peak and rise. Meals with no readings before
    or after are left out, unless without_glucose, which lists them with those values empty."""
    from healthsync.db.dedupe import LOGGED_MEAL_SOURCES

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
        measured = bool(before and after)
        if not measured and not without_glucose:
            continue
        base = before[-1] if measured else None
        peak = max(after, key=lambda r: r.mg_dl) if measured else None
        out.append(
            {
                "id": m.id,
                "logged_here": m.source in LOGGED_MEAL_SOURCES,  # so the person can change or delete it
                "ts": m.ts.isoformat(timespec="minutes"),
                "description": m.detail,
                "food_tags": m.food_tags or [],
                "carbs_g": m.carbs_g,
                **meal_nutrition(m),
                "pre_mg_dl": base,
                "peak_mg_dl": peak.mg_dl if measured else None,
                "rise_mg_dl": round(peak.mg_dl - base, 1) if measured else None,
                "minutes_to_peak": int((peak.ts - m.ts).total_seconds() // 60) if measured else None,
            }
        )
    return out


def largest_rise_first(meals: list[dict]) -> list[dict]:
    """meal_responses rows by rise, those without glucose last."""
    return sorted(meals, key=lambda r: (r["rise_mg_dl"] is None, -(r["rise_mg_dl"] or 0)))


def meal_nutrition(m: HealthEvent) -> dict:
    """A meal's estimated nutrition. carbs_used is the logged carb count when there is one."""
    return {
        "est_kcal": m.est_kcal,
        "est_carbs_g": m.est_carbs_g,
        "est_protein_g": m.est_protein_g,
        "est_fat_g": m.est_fat_g,
        "est_fiber_g": m.est_fiber_g,
        "est_foods": m.est_foods or [],
        "carbs_used_g": m.carbs_g if m.carbs_g is not None else m.est_carbs_g,
    }


def meal_days(session: Session, start: date, end: date) -> list[dict]:
    """What the logged meals of each day add up to, oldest day first. Days with no meal are left out.
    Added up from the meals every time, so it follows every change. Carbs use the counted grams when
    there are any. A total is null when no meal of the day has that value, and without_estimate says how
    many meals the totals miss."""
    days: dict[date, list[HealthEvent]] = defaultdict(list)
    for m in session.scalars(
        select(HealthEvent)
        .where(
            HealthEvent.kind == "meal",
            HealthEvent.ts >= datetime.combine(start, time()),
            HealthEvent.ts < datetime.combine(end + timedelta(days=1), time()),
        )
        .order_by(HealthEvent.ts)
    ):
        days[m.ts.date()].append(m)

    def total(ms: list[HealthEvent], key: str) -> float | None:
        known = [v for m in ms if (v := meal_nutrition(m)[key]) is not None]
        return round(sum(known), 1) if known else None

    return [
        {
            "day": day.isoformat(),
            "meals": len(ms),
            "without_estimate": sum(m.est_kcal is None for m in ms),
            "kcal": total(ms, "est_kcal"),
            "carbs_g": total(ms, "carbs_used_g"),
            "protein_g": total(ms, "est_protein_g"),
            "fat_g": total(ms, "est_fat_g"),
            "fiber_g": total(ms, "est_fiber_g"),
        }
        for day, ms in days.items()
    ]


def _period_key(d: date, period: str) -> date:
    if period == "week":
        return d - timedelta(days=(d.weekday() + 1) % 7)  # weeks start Sunday, matching Clarity
    if period == "month":
        return d.replace(day=1)
    return d


MEAL_TREND_NOTE = (
    "Intake figures come only from logged meals, so they are per logged day and "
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


# ---------------------------------------------------------------- phone samples (Apple Health, Health Connect)


def _phone(session: Session, types: Iterable[str], start: date, end: date) -> list:
    """Phone sample rows (platform, type, day, start_ts, end_ts, value, detail, source_app, device), oldest first."""
    from healthsync.db.models import PhoneSample as P

    stmt = (
        select(P.platform, P.type, P.day, P.start_ts, P.end_ts, P.value, P.detail, P.source_app, P.device)
        .where(P.type.in_(list(types)), P.day >= start, P.day <= end)
        .order_by(P.start_ts, P.id)
    )
    return list(session.execute(stmt))


def _phone_totals(session: Session, kind: str, start: date, end: date) -> dict[str, dict[str, float]]:
    """Cumulative samples (steps, active energy) per platform and day. Each recording app and device
    is summed on its own and the largest total kept, since a phone and a watch count the same steps."""
    sums: dict[tuple, float] = defaultdict(float)
    for r in _phone(session, [kind], start, end):
        sums[(r.platform, r.day.isoformat(), r.source_app, r.device)] += r.value or 0
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for (platform, day, _, _), total in sums.items():
        out[platform][day] = max(out[platform].get(day, 0.0), total)
    return out


def _phone_means(session: Session, kind: str, start: date, end: date, nd: int = 1) -> dict[str, dict[str, float]]:
    values: dict[tuple, list[float]] = defaultdict(list)
    for r in _phone(session, [kind], start, end):
        if r.value is not None:
            values[(r.platform, r.day.isoformat())].append(r.value)
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for (platform, day), vs in values.items():
        out[platform][day] = round(statistics.fmean(vs), nd)
    return out


def _phone_nights(session: Session, start: date, end: date) -> dict[str, dict[str, dict]]:
    """Sleep per platform and night (the day it ends). One app's overlapping sessions are one night
    (the longest is kept, since the app may send a session again as it grows). When several apps
    recorded the night, the one with the most sleep wins."""
    by_app: dict[tuple, list] = defaultdict(list)
    for r in _phone(session, ["sleep"], start, end):
        if r.value and r.end_ts:
            by_app[(r.platform, r.day.isoformat(), r.source_app)].append(r)
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for (platform, day, _), sessions in by_app.items():
        kept: list = []
        for x in sorted(sessions, key=lambda x: -x.value):
            if not any(x.start_ts < k.end_ts and k.start_ts < x.end_ts for k in kept):
                kept.append(x)
        night = {"asleep_min": sum(k.value for k in kept), "sessions": [(k.start_ts, k.end_ts) for k in kept]}
        for stage in ("deep", "rem", "light", "awake"):
            night[f"{stage}_min"] = sum((k.detail or {}).get(f"{stage}_min", 0) for k in kept)
        if night["asleep_min"] > out[platform].get(day, {}).get("asleep_min", 0):
            out[platform][day] = night
    return out


def _phone_recovery(session: Session, start: date, end: date) -> dict[str, dict[str, dict]]:
    """Rows shaped like sleep_recovery's, per platform and day. Hours asleep, overnight HRV (RMSSD,
    from Health Connect; Apple's SDNN is a different measure and stays in hrv_sdnn_ms), and the lowest
    and average heart rate while asleep (the day's resting heart rate when there is no sleep)."""
    nights = _phone_nights(session, start, end)
    samples = _phone(session, ["heart_rate", "hrv_rmssd", "hrv_sdnn", "resting_heart_rate"], start - timedelta(days=1), end)
    out: dict[str, dict[str, dict]] = {}
    for platform in PHONE:
        by_day: dict[date, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        for x in samples:
            if x.platform == platform and x.value is not None:
                by_day[x.day][x.type].append(x)
        mine = nights.get(platform, {})
        days = set(mine) | {d.isoformat() for d, t in by_day.items() if start <= d <= end
                            and any(t.get(k) for k in ("hrv_rmssd", "hrv_sdnn", "resting_heart_rate"))}
        rows = {}
        for day in days:
            d, night = date.fromisoformat(day), mine.get(day)
            near = {k: by_day[d - timedelta(days=1)].get(k, []) + by_day[d].get(k, []) for k in ("heart_rate", "hrv_rmssd", "hrv_sdnn")}
            spans = night["sessions"] if night else []

            def asleep(kind: str, near=near, spans=spans) -> list[float]:
                return [x.value for x in near[kind] if any(a <= x.start_ts <= b for a, b in spans)]

            def overnight(kind: str, d=d, asleep=asleep, by_day=by_day) -> list[float]:
                return asleep(kind) or [x.value for x in by_day[d].get(kind, [])]

            hr = asleep("heart_rate")
            rest = [x.value for x in by_day[d].get("resting_heart_rate", [])]
            row = {
                "day": day,
                "sleep_hours": round(night["asleep_min"] / 60, 2) if night else None,
                "avg_hrv_ms": _mean(overnight("hrv_rmssd")),
                "hrv_sdnn_ms": _mean(overnight("hrv_sdnn")),
                "lowest_hr_bpm": min(hr) if hr else _mean(rest, 0),
                "avg_hr_bpm": _mean(hr, 0),
            }
            if any(v is not None for k, v in row.items() if k != "day"):
                rows[day] = row
        if rows:
            out[platform] = rows
    return out


def _phone_workouts(session: Session, start: date, end: date) -> list[dict]:
    out = []
    for r in _phone(session, ["workout"], start, end):
        d = r.detail or {}
        out.append(_workout(r.platform, r.day, r.start_ts, d.get("activity"), d.get("duration_min"),
                            distance_m=d.get("distance_m"), kcal=d.get("kcal")))
    return out


def sleep_recovery(session: Session, start: date, end: date) -> list[dict]:
    """Per night: sleep score, readiness, duration, HRV, lowest heart rate. Each night comes from one
    source (SOURCE_PRIORITY["sleep"]), Oura first, the phone for nights Oura missed. `source` says which."""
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
    return _prefer("sleep", {"oura": {k: {"day": k, **v} for k, v in days.items()}, **_phone_recovery(session, start, end)})


def activity(session: Session, start: date, end: date) -> list[dict]:
    """Per day: steps and active calories (Oura), Garmin steps and stress when present, and the phone's
    steps, active energy and resting heart rate (steps_phone, active_kcal_phone, resting_hr_bpm_phone)."""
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
    # The phone's figures sit in their own fields (the first platform in PHONE order when there are two).
    for key, figures in (("steps_phone", _phone_totals(session, "steps", start, end)),
                         ("active_kcal_phone", _phone_totals(session, "active_energy", start, end)),
                         ("resting_hr_bpm_phone", _phone_means(session, "resting_heart_rate", start, end, 0))):
        for platform in reversed(PHONE):
            for day, v in figures.get(platform, {}).items():
                days[day][key] = round(v) if key == "steps_phone" else round(v, 1)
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
GARMIN_UPLOAD_WINDOW = timedelta(minutes=30)  # Garmin and its Strava copy can disagree on the start after a pause

# Strava's sport_type to Garmin's type key, so counts by type do not split one sport in two. Other
# sport types are kept, lowercased.
STRAVA_KINDS: dict[str, str] = {
    "Run": "running", "TrailRun": "running", "VirtualRun": "running",
    "Ride": "cycling", "GravelRide": "cycling", "MountainBikeRide": "cycling", "EBikeRide": "cycling",
    "EMountainBikeRide": "cycling", "VirtualRide": "virtual_ride",
    "Walk": "walking", "Hike": "hiking", "Swim": "lap_swimming", "WeightTraining": "strength_training",
    "Yoga": "yoga", "Rowing": "rowing", "VirtualRow": "rowing", "Elliptical": "elliptical",
}

# Broad groups of workout kinds, with the spellings Garmin (typeKey), Oura (camelCase) and Health
# Connect (snake_case) use. Overlapping workouts are one session only when their kinds share a group
# or one kind is unknown: not listed here, empty, "other" or "other_workout".
KIND_GROUPS: dict[str, str] = {
    **dict.fromkeys(("running", "trail_running", "treadmill_running"), "run"),
    **dict.fromkeys(("cycling", "indoor_cycling", "mountain_biking", "virtual_ride", "mountainBiking", "biking"), "ride"),
    **dict.fromkeys(("walking", "hiking", "snow_shoe_ws"), "walk"),
    "lap_swimming": "swim",
    **dict.fromkeys(("strength_training", "strengthTraining"), "strength"),
    **dict.fromkeys(("resort_skiing", "backcountry_skiing", "cross_country_skiing_ws", "stand_up_paddleboarding_v2",
                     "kayaking_v2", "soccer", "downhillSkiing", "crossCountrySkiing", "paddleSports", "climbing", "yoga",
                     "houseWork", "yardwork", "cardiovascularExercise", "rock_climbing"), "other"),
}


def _kind_group(kind: str | None) -> str | None:
    """The kind's group, or None when unknown."""
    return KIND_GROUPS.get(kind) if kind else None


def _workout(source: str, day: date, t: datetime | None, activity: str | None, duration_min: float | None, **fields) -> dict:
    """One source's workout, with `_t` (start) and `_end` (start plus duration, when known) for merging."""
    row = {"day": day.isoformat(), "start": t.isoformat(timespec="minutes") if t else None, "activity": activity,
           "duration_min": duration_min, "distance_m": None, "avg_hr_bpm": None, "kcal": None, "intensity": None,
           "name": None, "elevation_gain_m": None, **fields}
    row["sources"] = [source]
    row["_t"] = t
    row["_end"] = t + timedelta(minutes=duration_min) if t and duration_min else None
    return row


def _same_session(s: dict, w: dict) -> bool:
    """Whether workout `w` is session `s` again: starts within 10 minutes, or overlaps by at least half of
    the shorter one with kinds in the same group (or one unknown), or is Strava's copy of a Garmin upload."""
    if not (s["_t"] and w["_t"]):
        return False
    gap = abs(s["_t"] - w["_t"])
    if gap <= WORKOUT_MERGE_WINDOW:
        return True
    if (w["sources"][0] == "strava" and s["sources"][0] == "garmin" and gap <= GARMIN_UPLOAD_WINDOW
            and str(w.get("_external_id") or "").lower().startswith("garmin")):
        return True
    if s["_end"] and w["_end"]:
        overlap = min(s["_end"], w["_end"]) - max(s["_t"], w["_t"])
        shorter = min(s["_end"] - s["_t"], w["_end"] - w["_t"])
        a, b = _kind_group(s["_kind"]), _kind_group(w["activity"])
        if overlap.total_seconds() > 0 and overlap >= shorter / 2 and (a is None or b is None or a == b):
            return True
    return False


def workouts(session: Session, start: date, end: date) -> list[dict]:
    """Workouts from Garmin, Strava, Oura and the phone. A session recorded by several is one entry with
    `sources` naming them all (see `_same_session`). Sources join in SOURCE_PRIORITY["workouts"] order,
    each field comes from the first that has it, and one session takes at most one Garmin, Strava or
    Oura workout."""
    by_source: dict[str, list[dict]] = defaultdict(list)
    for r in _raw(session, "garmin", ["activities", "activity_summary"], start, end):
        p = r.payload
        by_source["garmin"].append(_workout(
            "garmin", r.day, _local_dt(p.get("startTimeLocal")), _dig(p, "activityType.typeKey", "activityType", "activityName"),
            round((_dig(p, "duration", "durationInSeconds") or 0) / 60, 1) or None,
            distance_m=_dig(p, "distance", "distanceInMeters"), avg_hr_bpm=_dig(p, "averageHR", "averageHeartRateInBeatsPerMinute"),
            kcal=_dig(p, "calories")))
    for r in _raw(session, "strava", ["activity"], start, end):
        p = r.payload
        sport = p.get("sport_type") or p.get("type")
        kind = STRAVA_KINDS.get(sport, str(sport).lower()) if sport else None
        moving = p.get("moving_time")
        w = _workout("strava", r.day, _local_dt(p.get("start_date_local")), kind, round(moving / 60, 1) if moving else None,
                     distance_m=p.get("distance"), avg_hr_bpm=p.get("average_heartrate"),
                     kcal=p.get("kilojoules") if _kind_group(kind) == "ride" else None,
                     name=p.get("name"), elevation_gain_m=p.get("total_elevation_gain"))
        w["_external_id"] = p.get("external_id")
        by_source["strava"].append(w)
    for r in _raw(session, "oura", ["workout"], start, end):
        p = r.payload
        s_dt, e_dt = _local_dt(p.get("start_datetime")), _local_dt(p.get("end_datetime"))
        by_source["oura"].append(_workout(
            "oura", r.day, s_dt, p.get("activity"), round((e_dt - s_dt).total_seconds() / 60, 1) if s_dt and e_dt else None,
            distance_m=p.get("distance"), kcal=p.get("calories"), intensity=p.get("intensity")))
    for w in _phone_workouts(session, start, end):
        by_source[w["sources"][0]].append(w)

    def order(x):
        # Strava's copies of Garmin uploads go first, so an unrelated Strava activity nearby cannot take
        # the Garmin session's one Strava slot before its real copy is matched (only Strava rows have an id).
        copy = str(x.get("_external_id") or "").lower().startswith("garmin")
        return (not copy, x["_t"] is None, x["_t"] or datetime.min)

    sessions: list[dict] = []
    for source in SOURCE_PRIORITY["workouts"]:
        for w in sorted(by_source.get(source, []), key=order):
            # One session takes at most one Garmin, Strava or Oura workout. Phone copies all join (Garmin
            # Connect and Oura can each write the same session to one phone).
            near = [s for s in sessions if (source in PHONE or source not in s["sources"]) and _same_session(s, w)]
            match = min(near, key=lambda s: abs(s["_t"] - w["_t"]), default=None)
            if match is None:
                sessions.append({**w, "_kind": w["activity"]})
                continue
            for k, v in w.items():
                if not k.startswith("_") and k != "sources" and match[k] is None:
                    match[k] = v
            if source not in match["sources"]:
                match["sources"].append(source)
    out = [{k: v for k, v in s.items() if not k.startswith("_")} for s in sessions]
    return sorted(out, key=lambda w: (w["day"], w["start"] or ""))


def weight(session: Session, start: date, end: date) -> list[dict]:
    """Each weigh-in with its body composition, oldest first. A day with a Garmin scale weigh-in uses
    only Garmin's, other days use the phone's (SOURCE_PRIORITY["weight"]). `source` says which."""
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
                "source": "garmin",
            }
        )
    out.sort(key=lambda w: (w["day"], w["ts"]))
    by_source: dict[str, dict[str, list[dict]]] = {"garmin": defaultdict(list)}
    for w in out:
        w.pop("ts")
        by_source["garmin"][w["day"]].append(w)
    by_source.update(_phone_weigh_ins(session, start, end))
    best: dict[str, tuple[int, list[dict]]] = {}
    for source, days in by_source.items():
        rank = source_rank("weight", source)
        for day, weigh_ins in days.items():
            if day not in best or rank < best[day][0]:
                best[day] = (rank, weigh_ins)
    return [w for day in sorted(best) for w in best[day][1]]


WEIGH_IN_WINDOW = timedelta(minutes=10)


def _phone_weigh_ins(session: Session, start: date, end: date) -> dict[str, dict[str, list[dict]]]:
    """Phone weigh-ins per platform and day, with body fat and lean mass recorded within 10 minutes.
    The same weigh-in written by two apps within 10 minutes counts once. BMI uses the profile's height."""
    from healthsync.tenancy import current_profile

    height_m = (current_profile().height_cm or 0) / 100
    rows = _phone(session, ["weight", "body_fat", "lean_mass"], start, end)
    out: dict[str, dict[str, list[dict]]] = {}
    for platform in PHONE:
        mine = [r for r in rows if r.platform == platform]
        kept: list = []
        for w in (r for r in mine if r.type == "weight"):
            if any(abs(w.start_ts - k.start_ts) <= WEIGH_IN_WINDOW for k in kept):
                continue
            kept.append(w)

            def near(kind: str, w=w, mine=mine) -> float | None:
                close = [r for r in mine if r.type == kind and abs(r.start_ts - w.start_ts) <= WEIGH_IN_WINDOW]
                return min(close, key=lambda r: abs(r.start_ts - w.start_ts)).value if close else None

            lb, lean = round(w.value, 1), near("lean_mass")
            out.setdefault(platform, defaultdict(list))[w.day.isoformat()].append({
                "day": w.day.isoformat(),
                "weight_lb": lb,
                "bmi": round(lb / 2.20462 / height_m**2, 1) if height_m else None,
                "body_fat_pct": near("body_fat"),
                "body_water_pct": None,
                "muscle_mass_lb": None,
                "bone_mass_lb": None,
                "lean_mass_lb": round(lean, 1) if lean is not None else None,
                "source": platform,
            })
    return out


def steps(session: Session, start: date, end: date) -> list[dict]:
    """Daily step counts, one source per day (SOURCE_PRIORITY["steps"]), Garmin, then the phone."""
    by_source: dict[str, dict[str, dict]] = {"garmin": {}}
    for r in _raw(session, "garmin", ["steps_daily"], start, end):
        n = _dig(r.payload, "totalSteps")
        if n is not None:
            by_source["garmin"][r.day.isoformat()] = {"day": r.day.isoformat(), "steps": int(n)}
    for platform, days in _phone_totals(session, "steps", start, end).items():
        by_source[platform] = {d: {"day": d, "steps": int(round(v))} for d, v in days.items()}
    return _prefer("steps", by_source)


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
    """Nightly average blood oxygen and breathing disturbance index from Oura, and the phone's average
    blood oxygen for days Oura has none (SOURCE_PRIORITY["spo2"])."""
    by_source: dict[str, dict[str, dict]] = {"oura": {}}
    for r in _raw(session, "oura", ["daily_spo2"], start, end):
        avg = _dig(r.payload, "spo2_percentage.average")
        bdi = _dig(r.payload, "breathing_disturbance_index")
        if avg or bdi is not None:
            by_source["oura"][r.day.isoformat()] = {"day": r.day.isoformat(), "spo2_avg_pct": avg or None,
                                                    "breathing_disturbance_index": bdi}
    for platform, days in _phone_means(session, "spo2", start, end).items():
        by_source[platform] = {d: {"day": d, "spo2_avg_pct": v, "breathing_disturbance_index": None} for d, v in days.items()}
    return _prefer("spo2", by_source)


def sleep_stages(session: Session, start: date, end: date) -> list[dict]:
    """Main sleep per night, deep, REM and light minutes and their share of total sleep. Oura first,
    then the phone's staged sleep for nights Oura missed (SOURCE_PRIORITY["sleep"])."""
    out: list[dict] = []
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
    by_source: dict[str, dict[str, dict]] = {"oura": {o["day"]: o for o in out}}
    for platform, nights in _phone_nights(session, start, end).items():
        for day, n in nights.items():
            total = n["asleep_min"]
            if total < 180 or not (n["deep_min"] or n["rem_min"]):
                continue  # short, or no stages recorded
            by_source.setdefault(platform, {})[day] = {
                "day": day, "deep_min": round(n["deep_min"]), "rem_min": round(n["rem_min"]), "light_min": round(n["light_min"]),
                "deep_pct": round(100 * n["deep_min"] / total, 1), "rem_pct": round(100 * n["rem_min"] / total, 1)}
    return _prefer("sleep", by_source)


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
    """Garmin VO2 max and overnight HRV, Oura VO2 max and vascular age, and the phone's VO2 max for days
    Garmin has none (SOURCE_PRIORITY["vo2max"]). Rows are per day and kind, and `source` says where each came from."""
    out: list[dict] = []
    for r in _raw(session, "garmin", ["vo2max_daily", "hrv_daily"], start, end):
        p = r.payload
        if r.kind == "vo2max_daily":
            out.append({"day": r.day.isoformat(), "vo2max": _dig(p, "generic.vo2MaxPreciseValue", "generic.vo2MaxValue", "vo2MaxValue"),
                        "source": "garmin"})
        else:
            out.append({"day": r.day.isoformat(), "hrv_last_night_ms": _dig(p, "lastNightAvg", "hrvSummary.lastNightAvg"),
                        "source": "garmin"})
    for r in _raw(session, "oura", ["vO2_max", "daily_cardiovascular_age"], start, end):
        p = r.payload
        out.append(
            {"day": r.day.isoformat(), "oura_vo2max": p.get("vo2_max"), "oura_vascular_age": p.get("vascular_age"), "source": "oura"}
        )
    by_source: dict[str, dict[str, dict]] = {"garmin": {f["day"]: f for f in out if f.get("vo2max") is not None}}
    for platform, days in _phone_means(session, "vo2max", start, end).items():
        by_source[platform] = {d: {"day": d, "vo2max": v} for d, v in days.items()}
    out += [f for f in _prefer("vo2max", by_source) if f["source"] != "garmin"]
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
    "strava": ("Strava", "Runs, rides and other workouts recorded on Strava"),
    "garmin_bp": ("Garmin blood pressure", "Index BPM cuff readings, through Garmin Connect"),
    "apple_health": ("Apple Health", "Glucose, steps, heart rate, HRV, sleep, workouts, weight, blood pressure and more, sent by the healthsync app on iPhone"),
    "health_connect": ("Health Connect", "Glucose, steps, heart rate, HRV, sleep, workouts, weight, blood pressure and more, sent by the healthsync app on Android"),
}
PHONE_HINT = "Open the healthsync app on your phone and check that it may still read your health data."
FIX_HINTS = {
    "oura": "Reconnect Oura on the Connections page.",
    "garmin": "Check the Garmin key on the Connections page; keys expire after at most a year.",
    "strava": "Reconnect Strava on the Connections page.",
    "garmin_bp": "Garmin's sign-in may have expired or changed. Sign in again on the Connections page.",
    "libre": "Sign in to LibreLinkUp again on the Connections page.",
    "apple_health": PHONE_HINT,
    "health_connect": PHONE_HINT,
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
    from healthsync.ingest import latest_day

    for platform in PHONE:
        newest[platform] = latest_day(session, platform)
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
PHONE_STALE_AFTER = timedelta(days=2)  # the app sends when the phone lets it, so allow longer
LIBRE_STALE_AFTER = timedelta(hours=1)  # synced every 5 minutes, and LibreLinkUp keeps only 12 hours


def connection_health(status: dict | None, connected: bool, now: datetime | None = None) -> dict:
    """A traffic light for one source, from its credentials and its last sync.

    level is "ok" (connected and syncing), "stale" (connected, but no success in over a day, or
    for Apple Health and Health Connect nothing received from the app in 2 days), "error" (the last
    sync failed, so it needs fixing) or "off" (not connected)."""
    if not connected:
        return {"level": "off", "label": "Not connected"}
    status = status or {}
    if (status.get("last_error") or "").startswith("busy: "):
        return {"level": "stale", "label": "Busy, the next sync continues"}
    if status.get("last_error"):
        return {"level": "error", "label": "Needs fixing"}
    last = status.get("last_success")
    if not last:
        return {"level": "stale", "label": "Waiting for first sync"}
    last_dt = datetime.fromisoformat(last)
    now = now or datetime.now(last_dt.tzinfo)
    if status.get("source") in PHONE:
        if now - last_dt > PHONE_STALE_AFTER:
            return {"level": "stale", "label": "Nothing received in 2 days"}
    elif status.get("source") == "libre":
        if now - last_dt > LIBRE_STALE_AFTER:
            return {"level": "stale", "label": "Not syncing"}
    elif now - last_dt > STALE_AFTER:
        return {"level": "stale", "label": "Not syncing"}
    return {"level": "ok", "label": "Healthy"}


def claude_connection(session: Session, user_id: int) -> dict:
    """Whether this user has a live AI assistant sign-in (Claude, ChatGPT and others), and which assistants."""
    import time

    from healthsync import assistants
    from healthsync.db.models import OAuthClient, OAuthGrant
    from healthsync.mcp_server.oauth import APP_CLIENT_ID

    grants = session.scalars(
        # Live sign-ins are unexpired access and refresh tokens; the healthsync app's own are not Claude.
        select(OAuthGrant).where(OAuthGrant.kind.in_(["access", "refresh"]), OAuthGrant.client_id != APP_CLIENT_ID,
                                 OAuthGrant.expires_at > time.time())
    ).all()
    mine = [g for g in grants if (g.data or {}).get("user_id") == user_id]
    ids = {g.client_id for g in mine}
    names = set()
    for c in session.scalars(select(OAuthClient).where(OAuthClient.client_id.in_(ids))).all() if ids else []:
        uris = (c.info or {}).get("redirect_uris") or [""]
        names.add(assistants.name_for(str(uris[0])))
    return {"connected": bool(mine), "clients": len(ids), "assistants": sorted(names)}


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


# ---------------------------------------------------------------- visit readout


def dose_gaps(times: list[datetime]) -> tuple[float | None, list[tuple[datetime, datetime]]]:
    """The usual days between doses and the stretches with no logged dose, for drugs taken on a
    schedule: a gap over twice the usual interval and over 10 days. Daily drugs (usual interval under
    two days) and drugs with fewer than four doses get no gaps, since their gaps are logging lapses."""
    if len(times) < 4:
        return None, []
    usual = statistics.median((b - a).days for a, b in zip(times, times[1:], strict=False))
    if usual < 2:
        return usual, []
    return usual, [(a, b) for a, b in zip(times, times[1:], strict=False) if (b - a).days > max(2 * usual, 10)]


VISIT_NOTES = [
    "Ranges and zone labels are general context from published guidelines and studies, not a diagnosis.",
    "Meal calories and macronutrients are estimated from short meal descriptions. A logged carb count is used when there is one.",
    "Intake and meal figures cover logged meals only, so days with unlogged meals undercount.",
    "Glucose comes from an over-the-counter CGM. Readings can differ from a lab draw.",
    "Sleep, heart rate and HRV figures are wearable estimates and are best read as trends.",
]


def _mean(values: Iterable[float | None], nd: int = 1) -> float | None:
    known = [float(v) for v in values if v is not None]
    return round(statistics.fmean(known), nd) if known else None


def _diff(now: float | None, before: float | None, nd: int = 1) -> float | None:
    return round(now - before, nd) if now is not None and before is not None else None


def _compare(now: dict, before: dict, keys: Iterable[str]) -> dict:
    return {k: _diff(now.get(k), before.get(k), 2) for k in keys if now.get(k) is not None and before.get(k) is not None}


GLUCOSE_COMPARE = ("mean_mg_dl", "gmi_pct", "sd_mg_dl", "cv_pct", "time_70_140_pct", "time_70_145_pct",
                   "time_above_180_pct", "time_below_70_pct", "overnight_median_mg_dl")


def _readout_glucose(session: Session, start: date, end: date, prior: tuple[date, date], days: int) -> dict:
    now = glucose_stats(session, start, end)
    if not now["readings"]:
        return {"has_data": False}
    before = glucose_stats(session, *prior)
    rows = _readings(session, datetime.combine(start, time()), datetime.combine(end + timedelta(days=1), time()))
    covered = len({r.ts.date() for r in rows})
    hours = sorted(glucose_by_hour(session, start, end), key=lambda h: h["mean"])
    weekly = [
        {k: w.get(k) for k in ("period_start", "readings", "mean_mg_dl", "gmi_pct", "cv_pct", "time_70_140_pct",
                                "time_above_180_pct", "time_below_70_pct", "overnight_median_mg_dl")}
        for w in glucose_by_period(session, start, end, "week")
    ]
    return {
        "has_data": True,
        "current": now,
        "prior": before,
        "change": _compare(now, before, GLUCOSE_COMPARE),
        "weekly": weekly,
        "highest_hours": [{"hour": h["hour"], "mean": h["mean"], "median": h["median"]} for h in reversed(hours[-3:])],
        "lowest_hours": [{"hour": h["hour"], "mean": h["mean"], "median": h["median"]} for h in hours[:3]],
        "coverage": {"days_with_readings": covered, "days_in_period": days, "pct": round(100 * covered / days)},
    }


def _readout_meals(session: Session, start: date, end: date) -> dict:
    trends = meal_trends(session, start, end, "week")
    logged = sum(t["meals_logged"] for t in trends)
    if not logged:
        return {"has_data": False}
    responses = meal_responses(session, start, end)

    def brief(r: dict) -> dict:
        return {"date": r["ts"][:10], "time": r["ts"][11:16], "description": r["description"], "carbs_g": r["carbs_used_g"],
                "carbs_logged": r["carbs_g"] is not None, "pre_mg_dl": r["pre_mg_dl"], "peak_mg_dl": r["peak_mg_dl"],
                "rise_mg_dl": r["rise_mg_dl"], "minutes_to_peak": r["minutes_to_peak"]}

    ranked = sorted(responses, key=lambda r: -r["rise_mg_dl"])
    rises = [r["rise_mg_dl"] for r in responses]
    return {
        "has_data": True,
        "meals_logged": logged,
        "days_logged": sum(t["days_logged"] for t in trends),
        "meals_with_glucose": len(responses),
        "median_rise_mg_dl": round(statistics.median(rises), 1) if rises else None,
        "pct_peak_over_140": round(100 * sum(r["peak_mg_dl"] > HIGH_STRICT for r in responses) / len(responses)) if responses else None,
        "largest_rises": [brief(r) for r in ranked[:10]],
        # The gentlest meals come from the rest, so a short list does not repeat the largest ones.
        "gentlest": [brief(r) for r in sorted(ranked[10:], key=lambda r: r["rise_mg_dl"])[:10]],
        "weekly": trends,
        "note": MEAL_TREND_NOTE,
    }


def _weekly_avg(rows: list[dict], key: str) -> list[dict]:
    weeks: dict[date, list[float]] = defaultdict(list)
    for r in rows:
        if r.get(key) is not None:
            weeks[_period_key(date.fromisoformat(r["day"]), "week")].append(r[key])
    return [{"week_start": k.isoformat(), key: round(statistics.fmean(v), 1), "n": len(v)} for k, v in sorted(weeks.items())]


def _readout_weight(session: Session, start: date, end: date) -> dict:
    rows = weight(session, start, end)
    if not rows:
        return {"has_data": False}
    first, last = rows[0], rows[-1]
    keys = ("weight_lb", "bmi", "body_fat_pct", "muscle_mass_lb", "body_water_pct")
    return {
        "has_data": True,
        "weigh_ins": len(rows),
        "first": {k: first.get(k) for k in ("day", *keys)},
        "latest": {k: last.get(k) for k in ("day", *keys)},
        "change": {k: _diff(last.get(k), first.get(k)) for k in keys if last.get(k) is not None and first.get(k) is not None},
        "weekly": _weekly_avg(rows, "weight_lb"),
    }


BP_CATEGORIES = ("Normal", "Elevated", "Stage 1 hypertension", "Stage 2 hypertension")


def bp_category(systolic: float, diastolic: float) -> str:
    """2025 AHA/ACC category (unchanged from 2017). The higher of the systolic and diastolic category applies."""
    if systolic >= 140 or diastolic >= 90:
        return "Stage 2 hypertension"
    if systolic >= 130 or diastolic >= 80:
        return "Stage 1 hypertension"
    if systolic >= 120:
        return "Elevated"
    return "Normal"


def _readout_bp(session: Session, start: date, end: date) -> dict:
    from healthsync.body_references import BP_SOURCE, BP_URL

    rows = blood_pressure(session, start, end)
    if not rows:
        return {"has_data": False}
    counts = {c: 0 for c in BP_CATEGORIES}
    for r in rows:
        counts[bp_category(r["systolic"], r["diastolic"])] += 1
    avg_sys, avg_dia = _mean(r["systolic"] for r in rows), _mean(r["diastolic"] for r in rows)
    return {
        "has_data": True,
        "readings": len(rows),
        "first": rows[0]["ts"][:10],
        "last": rows[-1]["ts"][:10],
        "avg_systolic": avg_sys,
        "avg_diastolic": avg_dia,
        "avg_pulse": _mean(r["pulse"] for r in rows),
        "avg_category": bp_category(avg_sys, avg_dia),
        "categories": [{"category": c, "readings": n} for c, n in counts.items()],
        "above_180_or_120": sum(r["systolic"] > 180 or r["diastolic"] > 120 for r in rows),
        "sources": sorted({r["source"] for r in rows if r["source"]}),
        "source": BP_SOURCE,
        "url": BP_URL,
    }


SLEEP_KEYS = ("sleep_hours", "sleep_score", "readiness_score", "hrv_ms_oura", "hrv_ms_phone", "hrv_ms_garmin", "lowest_overnight_hr_bpm",
              "resting_hr_bpm_garmin")


def _sleep_averages(session: Session, start: date, end: date) -> dict:
    """Averages over the nights in the period. Each night comes from one source (SOURCE_PRIORITY),
    so sleep hours and heart rate may mix Oura and phone nights; `sources` names them. HRV stays split
    by source: hrv_ms_oura is Oura only, hrv_ms_phone is phone RMSSD (Health Connect) only."""
    nights = sleep_recovery(session, start, end)
    daily = activity(session, start, end)
    garmin_hrv = [f["hrv_last_night_ms"] for f in fitness(session, start, end) if f.get("hrv_last_night_ms") is not None]
    return {
        "nights": sum(1 for n in nights if n.get("sleep_hours")),
        "sleep_hours": _mean((n.get("sleep_hours") for n in nights), 2),
        "sleep_score": _mean(n.get("sleep_score") for n in nights),
        "readiness_score": _mean(n.get("readiness_score") for n in nights),
        "hrv_ms_oura": _mean(n.get("avg_hrv_ms") for n in nights if n.get("source") == "oura"),
        "hrv_ms_phone": _mean(n.get("avg_hrv_ms") for n in nights if n.get("source") in PHONE),
        "hrv_ms_garmin": _mean(garmin_hrv),
        "lowest_overnight_hr_bpm": _mean(n.get("lowest_hr_bpm") for n in nights),
        "resting_hr_bpm_garmin": _mean(d.get("resting_hr_bpm") for d in daily),
        "sources": sorted({n["source"] for n in nights if n.get("source")}),
    }


def _readout_sleep(session: Session, start: date, end: date, prior: tuple[date, date]) -> dict:
    now = _sleep_averages(session, start, end)
    if all(now[k] is None for k in SLEEP_KEYS):
        return {"has_data": False}
    before = _sleep_averages(session, *prior)
    return {"has_data": True, "current": now, "prior": before, "change": _compare(now, before, SLEEP_KEYS)}


ACTIVITY_KEYS = ("avg_steps", "intensity_minutes_per_week", "workouts")


def _activity_averages(session: Session, start: date, end: date, days: int) -> dict:
    daily = activity(session, start, end)
    per_day = [next((d[k] for k in ("steps_garmin", "steps_oura", "steps_phone") if d.get(k) is not None), None) for d in daily]
    im = intensity_minutes(session, start, end)
    sessions = workouts(session, start, end)
    vo2 = [f["vo2max"] for f in fitness(session, start, end) if f.get("vo2max") is not None]
    by_kind: dict[str, int] = defaultdict(int)
    for w in sessions:
        by_kind[str(w["activity"] or "other").replace("_", " ")] += 1
    return {
        "days_with_steps": sum(1 for s in per_day if s is not None),
        "avg_steps": _mean(per_day, 0),
        "intensity_minutes_per_week": round(sum(r["equivalent"] for r in im) * 7 / days) if im else None,
        "days_with_intensity_minutes": len(im),
        "workouts": len(sessions),
        "workout_minutes": round(sum(w["duration_min"] or 0 for w in sessions)),
        "workouts_by_type": [{"activity": k, "count": n} for k, n in sorted(by_kind.items(), key=lambda kv: -kv[1])],
        "vo2max_latest": vo2[-1] if vo2 else None,
    }


def _readout_activity(session: Session, start: date, end: date, prior: tuple[date, date], days: int) -> dict:
    now = _activity_averages(session, start, end, days)
    if not (now["days_with_steps"] or now["days_with_intensity_minutes"] or now["workouts"] or now["vo2max_latest"]):
        return {"has_data": False}
    before = _activity_averages(session, prior[0], prior[1], days)
    return {"has_data": True, "current": now, "prior": {k: before[k] for k in ACTIVITY_KEYS},
            "change": _compare(now, before, ACTIVITY_KEYS)}


def _readout_medications(session: Session, start: date, end: date) -> dict:
    from healthsync.tenancy import current_profile

    by_drug: dict[str, list[dict]] = defaultdict(list)
    for d in doses(session, start, end):
        by_drug[d["drug"]].append(d)
    drugs = []
    for drug, ds in sorted(by_drug.items()):
        usual, gaps = dose_gaps([datetime.fromisoformat(d["ts"]) for d in ds])
        changes: list[dict] = []
        for d in ds:
            if d["dose_mg"] is not None and (not changes or d["dose_mg"] != changes[-1]["dose_mg"]):
                changes.append({"date": d["ts"][:10], "dose_mg": d["dose_mg"]})
        drugs.append(
            {
                "drug": drug,
                "doses": len(ds),
                "first": ds[0]["ts"],
                "last": ds[-1]["ts"],
                "usual_interval_days": usual,
                "dose_mg_changes": changes,
                "gaps": [{"from": a.date().isoformat(), "to": b.date().isoformat(), "days": (b - a).days} for a, b in gaps],
            }
        )
    logged = {normalize_drug(d) for d in by_drug}
    listed = current_profile().medication_list
    return {"has_data": bool(drugs), "drugs": drugs, "listed_without_doses": [m for m in listed if normalize_drug(m) not in logged]}


def _readout_labs(session: Session, start: date, end: date) -> dict:
    """The latest result of every analyte up to the end date (labs are sparse, so older results
    count), with the result before it."""
    from healthsync import labs as lab_rules
    from healthsync.charts import _zone_label
    from healthsync.tenancy import current_profile

    sex = current_profile().sex
    by_analyte: dict[str, dict[date, LabResult]] = defaultdict(dict)
    for r in session.scalars(select(LabResult).where(LabResult.collected <= end).order_by(LabResult.collected, LabResult.id)):
        by_analyte[r.analyte][r.collected] = r  # one per day
    out = []
    for analyte in sorted(by_analyte, key=lambda a: (lab_rules.category_of(a)[:2], a.lower())):
        results = [by_analyte[analyte][d] for d in sorted(by_analyte[analyte])]
        latest, prev = results[-1], (results[-2] if len(results) > 1 else None)
        direction = None
        if (prev and latest.value_num is not None and prev.value_num is not None
                and lab_rules.unit_key(latest.units) == lab_rules.unit_key(prev.units)):
            direction = "up" if latest.value_num > prev.value_num else "down" if latest.value_num < prev.value_num else "same"
        out.append(
            {
                "analyte": analyte,
                "category": lab_rules.category_of(analyte)[2],
                "latest": latest.value,
                "latest_date": latest.collected.isoformat(),
                "in_period": latest.collected >= start,
                "units": latest.units,
                "flag": latest.flag or "",
                "ref_range": latest.ref_range,
                "zone": _zone_label(latest, sex),
                "previous": prev.value if prev else None,
                "previous_date": prev.collected.isoformat() if prev else None,
                "previous_units": prev.units if prev else None,
                "direction": direction,
                "results": len(results),
            }
        )
    return {"has_data": bool(out), "in_period": sum(r["in_period"] for r in out), "results": out}


def _readout_gaps(session: Session, end: date, sections: dict) -> list[dict]:
    """What is missing or out of date, so the reader knows what the readout cannot show."""
    gaps = []
    latest = glucose_freshness(session)["latest_reading"]
    if latest is None:
        gaps.append({"source": "CGM glucose", "issue": "No glucose readings are stored. Upload a Clarity export."})
    elif latest.date() < end - timedelta(days=1):
        gaps.append({"source": "CGM glucose", "issue": f"Readings stop on {latest.date().isoformat()}. Upload a newer Clarity export."})
    cov = sections["glucose"].get("coverage")
    if cov and cov["days_with_readings"] < cov["days_in_period"]:
        gaps.append({"source": "CGM glucose", "issue": f"Readings on {cov['days_with_readings']} of {cov['days_in_period']} days in this period."})
    seen = set()
    for s in sync_status(session):
        seen.add(s["source"])
        if s["last_error"]:
            gaps.append({"source": s["label"], "issue": f"The last sync failed. {s['fix']}".strip()})
        elif not s["last_success"]:
            gaps.append({"source": s["label"], "issue": "Connected, but no sync has succeeded yet."})
        elif s["data_through"] and date.fromisoformat(s["data_through"]) < end - timedelta(days=2):
            gaps.append({"source": s["label"], "issue": f"Data stops on {s['data_through']}."})
    for src in ("oura", "garmin"):
        if src not in seen and session.scalars(select(RawRecord.id).where(RawRecord.source == src).limit(1)).first() is None:
            gaps.append({"source": SOURCES[src][0], "issue": f"Not connected. {SOURCES[src][1]} may be missing."})
    labels = {"meals": "Meals", "weight": "Weight and body composition", "blood_pressure": "Blood pressure",
              "sleep": "Sleep and recovery", "activity": "Activity", "medications": "Medication doses"}
    gaps += [{"source": label, "issue": "Nothing recorded in this period."} for key, label in labels.items() if not sections[key]["has_data"]]
    if not sections["labs"]["has_data"]:
        gaps.append({"source": "Labs", "issue": "No lab results stored."})
    elif not sections["labs"]["in_period"]:
        gaps.append({"source": "Labs", "issue": "No lab results collected in this period. The latest results shown are older."})
    return gaps


def visit_readout(session: Session, start: date, end: date) -> dict:
    """Everything from start to end (inclusive) in one summary to take to a clinician, compared with
    the same-length period before it. Sections without data have has_data false."""
    from healthsync.tenancy import current_profile

    if end < start:
        raise ValueError("end is before start")
    days = (end - start).days + 1
    prior = (start - timedelta(days=days), start - timedelta(days=1))
    p = current_profile()
    sections = {
        "glucose": _readout_glucose(session, start, end, prior, days),
        "meals": _readout_meals(session, start, end),
        "weight": _readout_weight(session, start, end),
        "blood_pressure": _readout_bp(session, start, end),
        "sleep": _readout_sleep(session, start, end, prior),
        "activity": _readout_activity(session, start, end, prior, days),
        "medications": _readout_medications(session, start, end),
        "labs": _readout_labs(session, start, end),
    }
    return {
        "period": {"start": start.isoformat(), "end": end.isoformat(), "days": days,
                   "prior_start": prior[0].isoformat(), "prior_end": prior[1].isoformat()},
        "profile": {"age": p.age, "sex": p.sex or None, "height_cm": p.height_cm or None,
                    "medications": p.medication_list, "timezone": p.timezone},
        **sections,
        "data_gaps": _readout_gaps(session, end, sections),
        "notes": VISIT_NOTES,
    }


READOUT_MIN_DAYS, READOUT_MAX_DAYS = 7, 730


def readout_for(session: Session, days: int, end: date) -> dict:
    """visit_readout for the `days` days ending `end`, with days held to 7 through 730."""
    days = max(READOUT_MIN_DAYS, min(int(days), READOUT_MAX_DAYS))
    return visit_readout(session, end - timedelta(days=days - 1), end)


# ---------------------------------------------------------------- profile and home page


def profile_summary() -> dict:
    """The signed-in user's profile as Claude and the app see it."""
    from healthsync.tenancy import current_profile

    p = current_profile()
    return {"name": p.owner_name, "timezone": p.timezone, "age": p.age, "sex": p.sex or None,
            "height_cm": p.height_cm or None, "medications": p.medication_list}


STALE_GLUCOSE_DAYS = 7


# ---------------------------------------------------------------- home page highlights

# Each highlight: label, unit, how to show the value, the healthy-range metric for its zone,
# which way is better ("up", "down" or "range": toward the good zone), what counts as no real
# change (absolute, or relative when rel=True), the recent and baseline windows in days, and
# where the tile links (a tab) and the id of its chart there, which the app and website scroll to.
HIGHLIGHTS = [
    {"key": "tir", "label": "Glucose in range", "unit": "%", "fmt": "{:.0f}%", "zone": "tir_pct", "better": "up",
     "steady": 2, "recent": 7, "baseline": 28, "link": "charts/glucose", "chart": "glucose-tir-daily", "change_fmt": "{:.0f} points"},
    {"key": "sleep", "label": "Sleep", "unit": "h", "fmt": "{:.1f} h", "zone": "sleep_hours", "better": "range",
     "steady": 0.25, "recent": 7, "baseline": 28, "link": "charts/body", "chart": "sleep"},
    {"key": "hrv", "label": "HRV", "unit": "ms", "fmt": "{:.0f} ms", "zone": "hrv", "better": "up",
     "steady": 0.05, "rel": True, "recent": 7, "baseline": 28, "link": "charts/body", "chart": "hrv"},
    {"key": "resting_hr", "label": "Resting heart rate", "unit": "bpm", "fmt": "{:.0f} bpm", "zone": "lowest_hr", "better": "down",
     "steady": 1.5, "recent": 7, "baseline": 28, "link": "charts/body", "chart": "resting-hr"},
    {"key": "steps", "label": "Steps", "unit": "steps", "fmt": "{:,.0f}", "zone": "steps", "better": "up",
     "steady": 0.07, "rel": True, "recent": 7, "baseline": 28, "link": "charts/body", "chart": "steps"},
    {"key": "weight", "label": "Weight", "unit": "lb", "fmt": "{:.1f} lb", "zone": "weight_lb", "better": "range",
     "steady": 0.005, "rel": True, "recent": 7, "baseline": 28, "link": "charts/body", "chart": "weight", "min_baseline": 1, "stale": 21},
    {"key": "systolic", "label": "Blood pressure (systolic)", "unit": "mmHg", "fmt": "{:.0f} mmHg", "zone": "systolic", "better": "down",
     "steady": 3, "recent": 30, "baseline": 90, "link": "charts/body", "chart": "bp-systolic", "min_baseline": 1, "stale": 45},
]
HIGHLIGHT_STALE_DAYS = 10  # older than this, a metric shows as "no recent data" (unless it sets its own "stale")


def _daily_series(session: Session, key: str, start: date, end: date) -> list[tuple[date, float]]:
    """One value per day for a highlight (days without data are left out)."""
    by_day: dict[date, list[float]] = defaultdict(list)
    if key == "tir":
        for d in glucose_by_period(session, start, end, "day"):
            if d.get("time_70_140_pct") is not None:
                by_day[date.fromisoformat(d["period_start"])].append(d["time_70_140_pct"])
    elif key in ("sleep", "hrv", "resting_hr"):
        field = {"sleep": "sleep_hours", "hrv": "avg_hrv_ms", "resting_hr": "lowest_hr_bpm"}[key]
        for n in sleep_recovery(session, start, end):
            if n.get(field):
                by_day[date.fromisoformat(n["day"])].append(float(n[field]))
    elif key == "steps":
        for r in steps(session, start, end):
            by_day[date.fromisoformat(r["day"])].append(float(r["steps"]))
    elif key == "weight":
        for w in weight(session, start, end):
            if w.get("weight_lb"):
                by_day[date.fromisoformat(w["day"][:10])].append(float(w["weight_lb"]))
    elif key == "systolic":
        for r in blood_pressure(session, start, end):
            by_day[date.fromisoformat(r["ts"][:10])].append(float(r["systolic"]))
    return sorted((d, statistics.fmean(v)) for d, v in by_day.items())


def _zone(metric: str, value: float | None) -> dict | None:
    from healthsync.body_references import zones_for
    from healthsync.tenancy import current_profile

    ref = zones_for(metric, current_profile()) if value is not None else None
    for z in (ref or {}).get("zones", []):
        if (z.get("min") is None or value >= z["min"]) and (z.get("max") is None or value < z["max"]):
            return {"label": z["label"], "level": z.get("level", "")}
    return None


def _distance_to_good(metric: str, value: float) -> float | None:
    """How far a value is from the nearest good zone (0 inside it), or None without zones."""
    from healthsync.body_references import zones_for
    from healthsync.tenancy import current_profile

    goods = [z for z in (zones_for(metric, current_profile()) or {}).get("zones", []) if z.get("level") == "good"]
    if not goods:
        return None
    return min(max((z.get("min") if z.get("min") is not None else value) - value, 0)
               + max(value - (z.get("max") if z.get("max") is not None else value), 0) for z in goods)


def home_highlights(session: Session, today: date | None = None) -> dict:
    """Key measures for the home page: each one's recent average against the person's own
    baseline just before it, whether that is better, worse or steady, its healthy-range zone,
    and a short daily series for a sparkline. Each measure's window ends at its own latest data,
    so a glucose upload from a few days ago still counts. Data older than ten days (21 for weight,
    45 for blood pressure, which are measured less often) counts as no recent data."""
    today = today or date.today()
    metrics, judged = [], []
    for h in HIGHLIGHTS:
        span = h["recent"] + h["baseline"]
        stale_after = h.get("stale", HIGHLIGHT_STALE_DAYS)
        series = _daily_series(session, h["key"], today - timedelta(days=span + stale_after), today)
        item = {"key": h["key"], "label": h["label"], "unit": h["unit"], "link": h["link"], "chart": h["chart"], "value": None, "baseline": None,
                "change": None, "direction": None, "display": "", "change_text": "", "zone": None, "as_of": None, "spark": []}
        if not series or (today - series[-1][0]).days > stale_after:
            item["display"] = "No recent data"
            metrics.append(item)
            continue
        anchor = series[-1][0]
        recent = [v for d, v in series if (anchor - d).days < h["recent"]]
        base = [v for d, v in series if h["recent"] <= (anchor - d).days < span]
        value = statistics.fmean(recent)
        item.update(value=round(value, 2), as_of=anchor.isoformat(), display=h["fmt"].format(value), zone=_zone(h["zone"], value),
                    spark=[[d.isoformat(), round(v, 2)] for d, v in series if (anchor - d).days < span])
        if len(base) >= h.get("min_baseline", 3):
            baseline = statistics.fmean(base)
            change = value - baseline
            item.update(baseline=round(baseline, 2), change=round(change, 2))
            limit = h["steady"] * abs(baseline) if h.get("rel") else h["steady"]
            if abs(change) <= limit:
                direction = "steady"
            elif h["better"] == "range":
                near_now, near_before = _distance_to_good(h["zone"], value), _distance_to_good(h["zone"], baseline)
                if near_now is None:
                    direction = None  # no healthy range to judge by (for example, no height set)
                elif near_now < near_before:
                    direction = "better"
                elif near_now > near_before:
                    direction = "worse"
                else:
                    direction = "steady"  # moved within the healthy range
            else:
                direction = "better" if (change > 0) == (h["better"] == "up") else "worse"
            item["direction"] = direction
            amount = h.get("change_fmt", h["fmt"]).format(abs(change))
            item["change_text"] = (f"{'up' if change > 0 else 'down'} {amount} from your previous "
                                   f"{h['baseline'] // 7 if h['baseline'] % 7 == 0 else h['baseline']} "
                                   f"{'weeks' if h['baseline'] % 7 == 0 else 'days'}") if direction != "steady" else "about the same as before"
            if direction is not None:
                judged.append(direction)
        metrics.append(item)
    better, worse, steady = judged.count("better"), judged.count("worse"), judged.count("steady")
    if judged:
        text = f"Better on {better} of {len(judged)} measures than your own recent baseline"
        text += f", worse on {worse}" if worse else ""
        text += f", steady on {steady}." if steady else "."
    else:
        text = "Not enough recent data to compare yet. Connect your devices and check back in a week."
    return {"window": {"recent_days": 7, "baseline_days": 28},
            "summary": {"improving": better, "worse": worse, "steady": steady, "total": len(judged), "text": text},
            "metrics": metrics}


def dashboard(session: Session, now: datetime | None = None) -> dict:
    """What the home page shows: each automatic source with its traffic light, glucose freshness
    and the latest 7 days of readings, recent uploads and doses, the next scheduled dose, and the
    sync schedule."""
    from healthsync import schedules, timefmt

    status = sync_status(session)
    for r in status:
        r["health"] = connection_health(r, True)
    fresh = glucose_freshness(session)
    latest = fresh["latest_reading"]
    week = None
    if latest:
        end = latest.date()
        week = glucose_stats(session, end - timedelta(days=6), end)
    now = now or datetime.now()
    return {
        "sync": status,
        "glucose": {
            "latest_reading": latest,
            "last_upload": fresh["last_upload"],
            "stale": latest is not None and (now - latest).days >= STALE_GLUCOSE_DAYS,
            "last_7_days": week,
        },
        "highlights": home_highlights(session, (now or datetime.now()).date()),
        "recent_uploads": upload_history(session, 10),
        "recent_doses": list(reversed(doses(session, date.today() - timedelta(days=60), date.today())[-5:])),
        "next_dose": schedules.next_dose(session),
        "schedule": timefmt.schedule_text(),
        "next_sync": timefmt.next_sync(),
    }
