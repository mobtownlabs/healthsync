"""Health samples sent by the healthsync app from Apple Health (HealthKit) and Health Connect.

POST /api/v1/ingest carries a batch from one platform. Each sample is checked on its own: an
unknown type, a missing unit or an implausible value rejects that sample, never the batch. Units
are converted to the ones the rest of healthsync uses (mg/dL, lb, kcal, metres, ms, bpm, %), and
times keep the local wall-clock time the sample was recorded at, like Clarity, Oura and Garmin.

Every new sample goes into `phone_samples`, keyed by the platform's own id, so a re-send is
counted as a duplicate and changes nothing. Glucose is also copied into `glucose_readings` and
blood pressure into `blood_pressure` (through vitals), following the duplicate rules in
db/dedupe.py: phone readings fill gaps, and Clarity uploads and cuff readings win. The daily
series in queries.py pick one source per day (queries.SOURCE_PRIORITY).

Batches are logged in `uploads` (kind apple_health_app or health_connect_app), one row per platform
and local day with the day's running counts, and every batch marks the platform's row in
`sync_state`, which drives its status light.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from healthsync.db.dedupe import GLUCOSE_WINDOW, PHONE_PLATFORMS, TimeIndex
from healthsync.words import count

MAX_SAMPLES = 2000
MAX_BYTES = 5 * 1024 * 1024
MAX_DURATION = timedelta(hours=24)
LOG_KINDS = {"apple_health": "apple_health_app", "health_connect": "health_connect_app"}

# Unit families: the unit stored, and factors from the units accepted (matched case-insensitively,
# except "Cal", HealthKit's food calorie, which is a kilocalorie while "cal" is a small calorie).
UNITS: dict[str, tuple[str, dict[str, float]]] = {
    "glucose": ("mg/dL", {"mg/dl": 1.0, "mmol/l": 18.0156}),
    "count": ("count", {"count": 1.0, "steps": 1.0, "": 1.0}),
    "bpm": ("bpm", {"bpm": 1.0, "count/min": 1.0, "beats/min": 1.0, "/min": 1.0, "1/min": 1.0}),
    "breaths": ("/min", {"/min": 1.0, "breaths/min": 1.0, "count/min": 1.0, "1/min": 1.0}),
    "ms": ("ms", {"ms": 1.0, "s": 1000.0}),
    "lb": ("lb", {"lb": 1.0, "lbs": 1.0, "kg": 2.20462, "g": 0.00220462, "oz": 0.0625, "st": 14.0}),
    "percent": ("%", {"%": 1.0, "percent": 1.0, "fraction": 100.0}),
    "kcal": ("kcal", {"kcal": 1.0, "kj": 0.239006, "j": 0.000239006, "cal": 0.001}),
    "vo2": ("mL/kg/min", {"ml/kg/min": 1.0, "ml/(kg*min)": 1.0, "ml/(kg·min)": 1.0, "ml/kg·min": 1.0}),
    "g": ("g", {"g": 1.0, "mg": 0.001, "mcg": 0.000001, "kg": 1000.0, "oz": 28.3495}),
    "m": ("m", {"m": 1.0, "km": 1000.0, "mi": 1609.344, "ft": 0.3048, "yd": 0.9144, "cm": 0.01}),
    "mmhg": ("mmHg", {"mmhg": 1.0, "kpa": 7.50062}),
}

# Single-value types: unit family, plausible range after conversion, decimals kept, and whether
# the sample covers an interval (end required).
SCALARS: dict[str, tuple[str, float, float, int, bool]] = {
    "glucose": ("glucose", 20, 600, 1, False),
    "steps": ("count", 0, 100_000, 0, True),
    "heart_rate": ("bpm", 20, 250, 0, False),
    "resting_heart_rate": ("bpm", 20, 200, 0, False),
    "hrv_sdnn": ("ms", 1, 500, 1, False),
    "hrv_rmssd": ("ms", 1, 500, 1, False),
    "weight": ("lb", 40, 900, 2, False),
    "body_fat": ("percent", 2, 75, 1, False),
    "lean_mass": ("lb", 20, 450, 2, False),
    "spo2": ("percent", 50, 100, 1, False),
    "respiratory_rate": ("breaths", 3, 60, 1, False),
    "active_energy": ("kcal", 0, 10_000, 1, True),
    "vo2max": ("vo2", 10, 100, 1, False),
    "dietary_energy": ("kcal", 0, 10_000, 1, False),
    "dietary_carbohydrate": ("g", 0, 2000, 1, False),
    "dietary_protein": ("g", 0, 1000, 1, False),
    "dietary_fat": ("g", 0, 1000, 1, False),
}
# Several values in one sample: each named value with its unit family and stored key.
NUTRITION = {"energy": ("kcal", "kcal"), "carbohydrate": ("g", "carbs_g"), "protein": ("g", "protein_g"), "fat": ("g", "fat_g")}
WORKOUT = {"energy": ("kcal", "kcal"), "distance": ("m", "distance_m")}
TYPES = (*SCALARS, "blood_pressure", "sleep", "workout", "nutrition")

SLEEP_STAGES = {"awake", "light", "deep", "rem", "asleep", "in_bed", "out_of_bed"}
STAGE_ALIASES = {
    "core": "light", "asleep_core": "light", "asleep_deep": "deep", "asleep_rem": "rem", "asleep_unspecified": "asleep",
    "sleeping": "asleep", "awake_in_bed": "awake", "inbed": "in_bed", "unknown": "asleep",
}
ASLEEP = ("light", "deep", "rem", "asleep")


# ---------------------------------------------------------------- the request


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SleepStage(_Strict):
    stage: str = Field(max_length=32, description="awake, light (HealthKit core), deep, rem, asleep (unspecified), in_bed or out_of_bed")
    start: str = Field(description="ISO time with offset")
    end: str = Field(description="ISO time with offset")


class Sample(_Strict):
    """One sample. Scalar types use value and unit; blood_pressure, workout and nutrition use values (with
    units, or one unit for all); sleep uses start, end and stages."""

    type: str = Field(max_length=40, description="One of the supported types; others are rejected one by one")
    external_id: str = Field(min_length=1, max_length=128, description="HealthKit UUID or Health Connect record id")
    start: str = Field(description="ISO time with the offset where it was recorded, e.g. 2026-12-05T07:30:00-05:00")
    end: str | None = Field(None, description="Needed by the interval types, which are steps, active_energy, sleep and workout")
    value: float | None = None
    unit: str | None = Field(None, max_length=24, description="e.g. mg/dL, mmol/L, kg, lb, kcal, kJ, %, fraction, ms, count/min")
    values: dict[str, float | None] | None = Field(None, description="systolic, diastolic and pulse for blood_pressure, energy "
                                                               "and distance for workout, energy, carbohydrate, protein and fat for nutrition")
    units: dict[str, str] | None = Field(None, description="Unit per entry in values, when they differ")
    stages: list[SleepStage] | None = Field(None, max_length=500)
    activity: str | None = Field(None, max_length=64, description="Workout type, e.g. running")
    source_app: str = Field("", max_length=128, description="Bundle id or package name of the app that recorded it")
    device: str = Field("", max_length=128, description="Device name or model")


class IngestIn(_Strict):
    platform: Literal["apple_health", "health_connect"]
    app_version: str = Field("", max_length=32)
    samples: list[Sample] = Field(max_length=MAX_SAMPLES)


class IngestRejected(BaseModel):
    index: int = Field(description="Position in samples")
    external_id: str
    type: str
    reason: str


class IngestResult(BaseModel):
    platform: str
    received: int
    stored: int = Field(description="New samples saved")
    duplicates: int = Field(description="Already stored (or repeated in this batch), so ignored")
    rejected: list[IngestRejected]
    stored_by_type: dict[str, int]
    glucose_readings_added: int = Field(description="Glucose readings added to the CGM data; others were already covered")
    blood_pressure_added: int


# ---------------------------------------------------------------- checking one sample


class Bad(ValueError):
    pass


def convert(family: str, value: float, unit: str | None) -> float:
    target, table = UNITS[family]
    u = (unit or "").strip()
    if family == "kcal" and u == "Cal":
        return value
    factor = table.get(u.lower())
    if factor is None:
        if not u:
            raise Bad(f"unit is required, in {target}")
        raise Bad(f"unit {u} is not accepted here; use {', '.join(k for k in table if k)}")
    return value * factor


def local_time(text: str | None, tz: ZoneInfo) -> datetime:
    """Local wall-clock time. An offset other than UTC is kept as recorded; a UTC time (Z) is moved
    into the person's time zone; a time with no offset is taken as local already."""
    if not text:
        raise Bad("start is required")
    try:
        dt = datetime.fromisoformat(str(text).strip().replace(" ", "T"))
    except ValueError:
        raise Bad(f"{text} is not an ISO date and time") from None
    if dt.tzinfo is not None:
        dt = dt.astimezone(tz) if dt.utcoffset() == timedelta(0) else dt
        dt = dt.replace(tzinfo=None)
    return dt.replace(microsecond=0)


def _number(family: str, value, unit, lo: float, hi: float, what: str, nd: int) -> float:
    if value is None:
        raise Bad(f"{what} is missing")
    v = convert(family, float(value), unit)
    if not lo <= v <= hi:
        raise Bad(f"{what} {round(v, 1)} {UNITS[family][0]} is outside {lo} to {hi}")
    return round(v, nd)


def _stage(name: str) -> str:
    key = name.strip().lower().replace(" ", "_").replace("-", "_")
    key = STAGE_ALIASES.get(key, key)
    if key not in SLEEP_STAGES:
        raise Bad(f"sleep stage {name} is not known")
    return key


def normalize(sample: dict, platform: str, tz: ZoneInfo, now: datetime | None = None) -> dict:
    """The row to store for one sample, or Bad with the reason it was rejected."""
    kind = sample.get("type") or ""
    if kind not in TYPES:
        raise Bad(f"type {kind or '(empty)'} is not supported")
    start = local_time(sample.get("start"), tz)
    end = local_time(sample["end"], tz) if sample.get("end") else None
    now = now or datetime.now(tz).replace(tzinfo=None)
    if start > now + timedelta(days=1):
        raise Bad("start is in the future")
    if start.year < 2000:
        raise Bad("start is before 2000")
    if end is not None and (end < start or end - start > MAX_DURATION):
        raise Bad("end must be after start and within 24 hours of it")
    row = {"platform": platform, "external_id": sample["external_id"], "type": kind, "start_ts": start, "end_ts": end,
           "day": start.date(), "value": None, "unit": "", "detail": None,
           "source_app": (sample.get("source_app") or "")[:128], "device": (sample.get("device") or "")[:128]}
    values, units = sample.get("values") or {}, sample.get("units") or {}

    def unit_of(name: str) -> str | None:
        return units.get(name, sample.get("unit"))

    if kind in SCALARS:
        family, lo, hi, nd, interval = SCALARS[kind]
        if interval and end is None:
            raise Bad(f"{kind} needs an end time")
        row["value"] = _number(family, sample.get("value"), sample.get("unit"), lo, hi, kind, nd)
        row["unit"] = UNITS[family][0]
    elif kind == "blood_pressure":
        from healthsync.vitals import check_reading

        sys_ = _number("mmhg", values.get("systolic"), unit_of("systolic"), 0, 400, "systolic", 0)
        dia = _number("mmhg", values.get("diastolic"), unit_of("diastolic"), 0, 400, "diastolic", 0)
        pulse = _number("bpm", values["pulse"], units.get("pulse", "bpm"), 0, 400, "pulse", 0) if values.get("pulse") is not None else None
        reading, reason = check_reading({"when": start.isoformat(), "systolic": int(sys_), "diastolic": int(dia), "pulse": pulse})
        if reason:
            raise Bad(reason)
        row.update(value=float(reading["systolic"]), unit="mmHg",
                   detail={"systolic": reading["systolic"], "diastolic": reading["diastolic"], "pulse": reading["pulse"]})
    elif kind == "nutrition":
        unknown = set(values) - set(NUTRITION)
        if unknown or not values:
            raise Bad(f"nutrition values must be among {', '.join(NUTRITION)}")
        detail = {}
        for name, (family, key) in NUTRITION.items():
            if values.get(name) is not None:
                detail[key] = _number(family, values[name], unit_of(name), 0, 10_000, name, 1)
        row.update(value=detail.get("kcal"), unit="kcal", detail=detail)
    elif kind == "workout":
        if end is None:
            raise Bad("workout needs an end time")
        unknown = set(values) - set(WORKOUT)
        if unknown:
            raise Bad(f"workout values must be among {', '.join(WORKOUT)}")
        detail = {"activity": (sample.get("activity") or "other").strip().lower()[:64] or "other",
                  "duration_min": round((end - start).total_seconds() / 60, 1)}
        for name, (family, key) in WORKOUT.items():
            detail[key] = _number(family, values[name], unit_of(name), 0, 1_000_000, name, 1) if values.get(name) is not None else None
        row.update(value=detail["duration_min"], unit="min", detail=detail)
    elif kind == "sleep":
        if end is None:
            raise Bad("sleep needs an end time")
        row.update(day=end.date(), unit="min", detail=_sleep_detail(start, end, sample.get("stages") or [], tz))
        row["value"] = row["detail"]["asleep_min"]
    return row


def _sleep_detail(start: datetime, end: datetime, stages: list[dict], tz: ZoneInfo) -> dict:
    minutes = dict.fromkeys(SLEEP_STAGES, 0.0)
    kept = []
    for st in stages:
        name = _stage(st.get("stage") or "")
        s, e = local_time(st.get("start"), tz), local_time(st.get("end"), tz)
        if e < s or s < start - timedelta(minutes=1) or e > end + timedelta(minutes=1):
            raise Bad("each sleep stage must lie within the session")
        minutes[name] += (e - s).total_seconds() / 60
        kept.append({"stage": name, "start": s.isoformat(), "end": e.isoformat()})
    asleep = sum(minutes[k] for k in ASLEEP)
    if not stages:
        asleep_min = round((end - start).total_seconds() / 60, 1)
    else:
        asleep_min = round(asleep, 1) if asleep else None  # only in bed or awake: not counted as sleep
    out = {"asleep_min": asleep_min, "stages": kept}
    out.update({f"{k}_min": round(v, 1) for k, v in minutes.items() if v})
    return out


# ---------------------------------------------------------------- storing a batch


def _glucose(session, platform: str, rows: list[dict]) -> int:
    """Copy new phone glucose into glucose_readings where no reading is within the window already."""
    from healthsync.db.models import GlucoseReading
    from healthsync.db.upsert import insert_ignore

    if not rows:
        return 0
    pad = timedelta(minutes=5)
    lo, hi = min(r["start_ts"] for r in rows) - pad, max(r["start_ts"] for r in rows) + pad
    index = TimeIndex()
    for g in session.execute(select(GlucoseReading.ts, GlucoseReading.device).where(GlucoseReading.ts.between(lo, hi))):
        index.add("g", g.ts, {"ts": g.ts, "device": g.device})
    new = []
    for r in sorted(rows, key=lambda r: r["start_ts"]):
        if index.near("g", r["start_ts"], GLUCOSE_WINDOW):
            continue
        reading = {"ts": r["start_ts"], "mg_dl": r["value"], "source": platform, "flag": None,
                   # Prefixed so a phone copy never shares a device name with a Clarity export.
                   "device": f"{platform}/{r['device'] or r['source_app'] or 'phone'}"[:64]}
        index.add("g", reading["ts"], reading)
        new.append(reading)
    insert_ignore(session, GlucoseReading, new)
    return len(new)


def _blood_pressure(session, platform: str, rows: list[dict]) -> int:
    from healthsync import vitals

    if not rows:
        return 0
    readings = [{"when": r["start_ts"].isoformat(), "systolic": r["detail"]["systolic"], "diastolic": r["detail"]["diastolic"],
                 "pulse": r["detail"]["pulse"], "source": platform, "note": ""} for r in rows]
    return vitals.add_readings(session, readings)["added"]


def mark_synced(session, platform: str) -> None:
    from healthsync.db.models import SyncState

    state = session.scalar(select(SyncState).where(SyncState.source == platform))
    if state is None:
        state = SyncState(source=platform)
        session.add(state)
    state.last_success = datetime.now(timezone.utc)
    state.last_error = None


def ingest(session, platform: str, samples: list[dict], app_version: str = "", size_bytes: int | None = None,
           now: datetime | None = None) -> dict:
    """Check, convert and store a batch from one platform, then log it. See the module docstring."""
    from healthsync.db.models import PhoneSample
    from healthsync.db.upsert import insert_ignore
    from healthsync.tenancy import current_profile

    if platform not in PHONE_PLATFORMS:
        raise ValueError(f"platform must be one of {', '.join(PHONE_PLATFORMS)}")
    try:
        tz = ZoneInfo(current_profile().timezone or "UTC")
    except Exception:  # an unknown zone name in an old profile
        tz = ZoneInfo("UTC")
    rows, rejected, seen, repeats = [], [], set(), 0
    for i, sample in enumerate(samples):
        try:
            row = normalize(sample, platform, tz, now)
        except Bad as exc:
            rejected.append({"index": i, "external_id": str(sample.get("external_id") or ""), "type": str(sample.get("type") or ""),
                             "reason": str(exc)})
            continue
        if row["external_id"] in seen:
            repeats += 1
            continue
        seen.add(row["external_id"])
        rows.append(row)

    stored: set[str] = set()
    ids = [r["external_id"] for r in rows]
    for i in range(0, len(ids), 500):
        stored |= set(session.scalars(select(PhoneSample.external_id).where(
            PhoneSample.platform == platform, PhoneSample.external_id.in_(ids[i:i + 500]))))
    new = [r for r in rows if r["external_id"] not in stored]
    insert_ignore(session, PhoneSample, new)
    glucose_added = _glucose(session, platform, [r for r in new if r["type"] == "glucose"])
    bp_added = _blood_pressure(session, platform, [r for r in new if r["type"] == "blood_pressure"])
    by_type: dict[str, int] = {}
    for r in new:
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1
    mark_synced(session, platform)

    result = {"platform": platform, "received": len(samples), "stored": len(new), "duplicates": len(rows) - len(new) + repeats,
              "rejected": rejected, "stored_by_type": by_type, "glucose_readings_added": glucose_added,
              "blood_pressure_added": bp_added}
    if samples:
        _log_batch(session, platform, tz, now, result, bool(rows), app_version, size_bytes)
    session.flush()
    return result


# ---------------------------------------------------------------- the upload log, one row a day


_COUNTS = re.compile(r"(\d+) batch(?:es)? today\. (\d+) samples? stored(?: \(([^)]*)\))?, (\d+) already stored, (\d+) rejected\. "
                     r"(\d+) glucose readings? and (\d+) blood pressure readings? added\.")


def day_totals(summary: str) -> dict:
    """The running counts kept in a day's log summary (written by _summary)."""
    m = _COUNTS.match(summary or "")
    if not m:
        return {"batches": 0, "stored": 0, "by_type": {}, "duplicates": 0, "rejected": 0, "glucose": 0, "bp": 0}
    by_type = {}
    for part in filter(None, (m.group(3) or "").split(", ")):
        name, _, n = part.rpartition(" ")
        by_type[name] = int(n)
    return {"batches": int(m.group(1)), "stored": int(m.group(2)), "by_type": by_type, "duplicates": int(m.group(4)),
            "rejected": int(m.group(5)), "glucose": int(m.group(6)), "bp": int(m.group(7))}


def _summary(t: dict, app_version: str) -> str:
    types = ", ".join(f"{k} {v}" for k, v in sorted(t["by_type"].items()))
    return (f"{count(t['batches'], 'batch', 'batches')} today. {count(t['stored'], 'sample')} stored"
            f"{f' ({types})' if types else ''}, {t['duplicates']} already stored, {t['rejected']} rejected. "
            f"{count(t['glucose'], 'glucose reading')} and {count(t['bp'], 'blood pressure reading')} added."
            + (f" App {app_version}." if app_version else ""))


def _log_batch(session, platform: str, tz: ZoneInfo, now: datetime | None, result: dict, any_valid: bool,
               app_version: str, size_bytes: int | None) -> None:
    """Keep one upload log row per platform and local day. The day's first batch creates it, and later
    batches add their counts to it and move its time forward, so hourly batches never crowd out real
    uploads. sync_state is marked on every batch elsewhere."""
    from healthsync.db.models import Upload

    local_now = now.replace(tzinfo=tz) if now else datetime.now(tz)
    row = session.scalars(select(Upload).where(Upload.kind == LOG_KINDS[platform]).order_by(Upload.id.desc()).limit(1)).first()
    if row is not None:
        last = row.uploaded_at
        if last is None:
            row = None
        else:
            last = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
            if last.astimezone(tz).date() != local_now.date():
                row = None
    t = day_totals(row.summary if row is not None else "")
    t["batches"] += 1
    t["stored"] += result["stored"]
    t["duplicates"] += result["duplicates"]
    t["rejected"] += len(result["rejected"])
    t["glucose"] += result["glucose_readings_added"]
    t["bp"] += result["blood_pressure_added"]
    for k, v in result["stored_by_type"].items():
        t["by_type"][k] = t["by_type"].get(k, 0) + v
    if row is None:
        row = Upload(kind=LOG_KINDS[platform], filename="", size_bytes=0, status="failed", summary="", error="")
        session.add(row)
    row.uploaded_at = local_now.astimezone(timezone.utc)
    row.size_bytes = (row.size_bytes or 0) + (size_bytes or 0)
    row.summary = _summary(t, app_version)
    errors = "; ".join(f"sample {r['index']} ({r['type']}): {r['reason']}" for r in result["rejected"][:10])
    if errors:
        row.error = errors[:2000]  # the latest batch's reasons
    # Failed only while every sample sent today was rejected.
    row.status = "ok" if t["stored"] or t["duplicates"] or any_valid else "failed"


def latest_day(session, platform: str) -> date | None:
    from sqlalchemy import func

    from healthsync.db.models import PhoneSample

    return session.scalar(select(func.max(PhoneSample.day)).where(PhoneSample.platform == platform))
