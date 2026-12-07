"""Chart spec fixtures for the app's chart tests, built by the real charts.build from made-up data.

Write them with:

    python -m tests.app_chart_fixtures

which seeds a temporary SQLite database and writes one JSON file per tab to
apps/app/src/charts/__fixtures__/. tests/test_app_chart_fixtures.py fails when the shapes of the
committed files and of charts.build drift apart. Everything here is invented.
"""

from __future__ import annotations

import json
import math
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "apps" / "app" / "src" / "charts" / "__fixtures__"
TABS = ("glucose", "meals", "body", "labs")
FIRST = date(2026, 8, 30)  # a Sunday
LAST = date(2026, 11, 14)
TODAY = date(2026, 11, 15)

# Made-up meals: description, food tags, carbs logged (or None), estimated kcal, glucose bump.
MEALS = [
    ("Oatmeal with berries", ["oatmeal", "berries"], 45, 380, 38),
    ("Eggs and rye toast", ["eggs", "rye toast"], None, 420, 18),
    ("Greek yogurt and granola", ["yogurt", "granola"], 35, 350, 30),
    ("Turkey sandwich and an apple", ["sandwich", "apple"], 60, 610, 42),
    ("Lentil soup", ["lentil soup"], None, 450, 22),
    ("Chicken salad", ["chicken salad"], 15, 520, 12),
    ("Salmon, rice and greens", ["salmon", "rice"], None, 680, 35),
    ("Pasta with tomato sauce", ["pasta"], 75, 720, 55),
    ("Bean chili", ["chili"], None, 640, 25),
]
GROUPS = {
    "oatmeal": "Grains and cereals", "granola": "Grains and cereals", "rye toast": "Breads", "sandwich": "Breads",
    "rice": "Grains and cereals", "pasta": "Grains and cereals", "berries": "Fruit", "apple": "Fruit",
    "eggs": "Protein", "salmon": "Protein", "chicken salad": "Protein", "yogurt": "Dairy",
    "lentil soup": "Legumes",
}  # "chili" stays ungrouped


class _FixedDate(date):
    @classmethod
    def today(cls):  # noqa: D102
        return TODAY


def seed() -> None:
    """Fill the current user's tables with eleven weeks of invented data."""
    from healthsync import tenancy
    from healthsync.db.models import (
        BloodPressure,
        FoodGroup,
        GlucoseReading,
        HealthEvent,
        LabResult,
        MedicationDose,
        User,
        session_scope,
    )
    from healthsync.db.upsert import upsert_raw
    from healthsync.tenancy import current_user_id

    rnd = random.Random(11)
    with session_scope() as s:
        user = s.get(User, current_user_id())
        user.sex, user.birth_date, user.height_cm = "female", "1980-04-01", 168.0
    days = [FIRST + timedelta(days=i) for i in range((LAST - FIRST).days + 1)]
    with session_scope() as s:
        meal_bumps: list[tuple[datetime, float]] = []
        for n, day in enumerate(days):
            for slot, hour in enumerate((8, 13, 19)):
                if rnd.random() < 0.12:  # some meals are not logged
                    continue
                desc, tags, carbs, kcal, bump = MEALS[slot * 3 + rnd.randrange(3)]
                if slot == 2:  # chili twice, so it shows as a small sample
                    desc, tags, carbs, kcal, bump = MEALS[8 if n in (5, 33) else 6 + rnd.randrange(2)]
                ts = datetime.combine(day, time(hour, 10))
                meal_bumps.append((ts, bump * (0.8 + 0.4 * rnd.random()) - n * 0.08))
                s.add(HealthEvent(ts=ts, kind="meal", detail=desc, source="clarity_pdf", carbs_g=carbs, food_tags=tags,
                                  est_kcal=kcal, est_carbs_g=carbs or kcal * 0.11, est_protein_g=kcal * 0.05,
                                  est_fat_g=kcal * 0.035, est_fiber_g=6))
        s.add(HealthEvent(ts=datetime.combine(LAST, time(21)), kind="meal", detail="Evening snack", source="clarity_pdf"))
        for tag, group in GROUPS.items():
            s.add(FoodGroup(tag=tag, group_name=group))
        by_day: dict[date, list[tuple[datetime, float]]] = {}
        for t, b in meal_bumps:
            by_day.setdefault(t.date(), []).append((t, b))

        start = datetime.combine(FIRST, time())
        for i in range(len(days) * 288):
            ts = start + timedelta(minutes=5 * i)
            h = ts.hour + ts.minute / 60
            base = 98 - 4 * (i / (len(days) * 288)) + 6 * math.sin((h - 5) / 24 * 2 * math.pi)
            bump = sum(b * math.exp(-(((ts - t).total_seconds() / 3600 - 0.75) ** 2) / 0.35) for t, b in by_day.get(ts.date(), [])
                       if timedelta(0) <= ts - t <= timedelta(hours=3))
            s.add(GlucoseReading(ts=ts, mg_dl=round(base + bump + rnd.gauss(0, 4)), device="example-cgm", source="clarity_csv"))

        for day in days:
            s.add(MedicationDose(ts=datetime.combine(day, time(8)), drug="examplamide", dose_mg=5, note="", source="app"))
        weekly = [d for d in days if d.weekday() == 6 and not date(2026, 9, 20) < d < date(2026, 10, 25)]
        for day in weekly:
            s.add(MedicationDose(ts=datetime.combine(day, time(21)), drug="samplestatin", dose_mg=10, note="", source="app"))

        for i, day in enumerate(days[::4]):
            s.add(BloodPressure(ts=datetime.combine(day, time(7, 30)), systolic=124 - i // 3 + rnd.randint(-5, 5),
                                diastolic=80 - i // 5 + rnd.randint(-3, 3), pulse=60 + rnd.randint(-3, 3), source="garmin_bpm"))

        labs = [
            ("Hemoglobin A1c", "%", "<5.7", [5.9, 5.8, 5.6, 5.5]),
            ("Glucose", "mg/dL", "65-99", [104, 99, 96, 94]),
            ("LDL cholesterol", "mg/dL", "<100", [131, 118, 104, 97]),
            ("Total cholesterol", "mg/dL", "<200", [214, 201, 188, 180]),
            ("HDL cholesterol", "mg/dL", ">=50", [52, 55, 54, 58]),
            ("Potassium", "mmol/L", "3.5-5.3", [4.1, 4.4, 4.0, 4.3]),
            ("Vitamin D, 25-OH", "ng/mL", "30-100", [24, 33, 38, None]),
        ]
        dates = [date(2025, 3, 10), date(2025, 9, 15), date(2026, 3, 2), date(2026, 9, 8)]
        for analyte, units, ref, values in labs:
            for d, v in zip(dates, values, strict=True):
                if v is None:
                    continue
                s.add(LabResult(collected=d, test="Panel", analyte=analyte, value=f"{v:g}", value_num=float(v), units=units,
                                ref_range=ref, flag="H" if analyte == "LDL cholesterol" and v > 129 else None,
                                ordering_doctor="", source="csv"))
        s.add(LabResult(collected=dates[3], test="Panel", analyte="Non-HDL cholesterol", value="122", value_num=122.0,
                        units="mg/dL", ref_range="<130", ordering_doctor="", source="csv"))
        s.add(LabResult(collected=dates[3], test="Panel", analyte="TSH", value="1.9", value_num=1.9, units="mIU/L",
                        ref_range="0.45-4.5", ordering_doctor="", source="csv"))
        s.add(LabResult(collected=dates[2], test="Panel", analyte="Urine color", value="Yellow", value_num=None, units="",
                        ref_range="", ordering_doctor="", source="csv"))

    rows = []
    for n, day in enumerate(days):
        if n % 3 == 0:
            rows.append({"source": "garmin", "kind": "weight_range", "record_id": f"w{n}", "day": day, "payload": {
                "weight": 74000 - 35 * n + rnd.randint(-300, 300), "bmi": round(26.2 - 0.012 * n, 1), "bodyFat": 31.5 - 0.03 * n,
                "bodyWater": 49.0 + 0.02 * n, "muscleMass": 46500 + 5 * n, "boneMass": 2600}})
        if n % 7 == 3:
            rows.append({"source": "garmin", "kind": "vo2max_daily", "record_id": f"v{n}", "day": day,
                         "payload": {"generic": {"vo2MaxPreciseValue": 31.0 + n * 0.03}}})
        rows += [
            {"source": "oura", "kind": "sleep", "record_id": f"s{n}", "day": day, "payload": {
                "type": "long_sleep", "total_sleep_duration": int(3600 * (6.9 + rnd.random() * 0.8)),
                "deep_sleep_duration": 3600 + rnd.randint(-600, 900), "rem_sleep_duration": 5400 + rnd.randint(-900, 900),
                "light_sleep_duration": 15000, "average_hrv": 34 + n * 0.05 + rnd.gauss(0, 3),
                "lowest_heart_rate": 57 - n // 30 + rnd.randint(-2, 2)}},
            {"source": "oura", "kind": "daily_spo2", "record_id": f"o{n}", "day": day, "payload": {
                "spo2_percentage": {"average": 96 + rnd.random()}, "breathing_disturbance_index": 3 + rnd.random() * 4}},
            {"source": "garmin", "kind": "steps_daily", "record_id": f"st{n}", "day": day,
             "payload": {"calendarDate": day.isoformat(), "totalSteps": 7000 + 20 * n + rnd.randint(-2500, 2500)}},
            {"source": "garmin", "kind": "daily_summary", "record_id": f"ds{n}", "day": day,
             "payload": {"intensityMinutes": {"moderate": rnd.randint(0, 40), "vigorous": rnd.randint(0, 15)}}},
        ]
        if day.weekday() in (1, 3, 5):
            rows.append({"source": "garmin", "kind": "activities", "record_id": f"a{n}", "day": day, "payload": {
                "startTimeLocal": f"{day.isoformat()}T07:00:00", "activityType": {"typeKey": "walking"},
                "duration": 1800 + rnd.randint(0, 1800)}})
    with session_scope() as s:
        upsert_raw(s, rows)
    tenancy._profile_cache.clear()


def build_all() -> dict[str, list[dict]]:
    """charts.build for every tab, with today fixed so the fixtures do not change by the day."""
    from unittest import mock

    from healthsync import charts
    from healthsync.db.models import session_scope

    with mock.patch.object(charts, "date", _FixedDate), session_scope() as s:
        return {tab: json.loads(json.dumps(charts.build(s, tab), default=str)) for tab in TABS}


def shape(value):
    """The structure of a JSON value: key names and value types, merged across list items."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        merged: dict = {}
        for item in value:
            for k, v in _flat(shape(item), "").items():
                merged.setdefault(k, set()).update(v)
        return {k: sorted(v) for k, v in sorted(merged.items())}
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return "string"


def _flat(sh, prefix: str) -> dict[str, set]:
    if isinstance(sh, dict):
        out: dict[str, set] = {}
        for k, v in sh.items():
            for kk, vv in _flat(v, f"{prefix}.{k}").items():
                out.setdefault(kk, set()).update(vv)
        return out or {prefix: {"{}"}}
    if isinstance(sh, list):
        return {prefix: set(sh)}
    return {prefix: {sh}}


def spec_shapes(tabs: dict[str, list[dict]]) -> dict[str, dict]:
    """Per tab, per chart type, the merged shape of its specs."""
    out: dict[str, dict] = {}
    for tab, specs in tabs.items():
        by_type: dict[str, dict[str, set]] = {}
        for spec in specs:
            for k, v in _flat(shape(spec), "").items():
                by_type.setdefault(spec["type"], {}).setdefault(k, set()).update(v)
        out[tab] = {t: {k: sorted(v) for k, v in sorted(paths.items())} for t, paths in sorted(by_type.items())}
    return out


def main() -> None:
    import os
    import tempfile

    from healthsync import config, tenancy
    from healthsync.db import models

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["HEALTHSYNC_DATABASE_URL"] = f"sqlite:///{tmp}/fixtures.sqlite"
        os.environ["HEALTHSYNC_TOKEN_DIR"] = f"{tmp}/tokens"
        config.get_settings.cache_clear()
        models._engine = None
        models.Base.metadata.create_all(models.get_engine())
        with models.session_scope() as s:
            s.add(models.User(id=1, email="owner@example.com", password_hash="", name="Sam Example", role="owner", timezone="UTC"))
        tenancy._profile_cache.clear()
        with tenancy.as_user(1):
            seed()
            tabs = build_all()
        models._engine = None
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for tab, specs in tabs.items():
        (FIXTURE_DIR / f"{tab}.json").write_text(json.dumps(specs, indent=1, ensure_ascii=False) + "\n")
        print(f"{tab}: {len(specs)} specs, types {sorted({s['type'] for s in specs})}")


if __name__ == "__main__":
    main()
