"""A made-up account with every kind of data the visit report draws, and the report inputs that go
with it. Values follow simple formulas, so nothing here describes a real person."""

import math
from datetime import date, datetime, timedelta

from healthsync.db.models import BloodPressure, GlucoseReading, HealthEvent, LabResult, MedicationDose, session_scope
from healthsync.db.upsert import upsert_raw
from tests.conftest import set_profile

VISIT = date(2026, 10, 1)
END = date(2026, 9, 30)
DRUG = "examplemed"
GAP = (date(2026, 7, 20), date(2026, 8, 24))  # 35 days with no dose

INPUTS = {
    "visit_kind": "Endocrinology",
    "visit_date": VISIT.isoformat(),
    "days": 90,
    "questions": [
        {"topic": "Sample medicine", "text": "Is a dose every 7 days still right for me?"},
        {"topic": "Sample medicine", "text": "What should I do after a missed dose?"},
        {"topic": "Sleep", "text": "Could a later dinner affect my nights?"},
        {"topic": "", "text": "When should I come back?"},
    ],
    "symptoms": "Dry mouth on most mornings since about August.\nNo change with more water in the evening.",
    "goals": "A plan for missed doses and a date for the next blood test.",
    "labs_to_request": ["A1c", "Lipid panel", "Vitamin D"],
}

FOODS = ["oatmeal", "rice bowl", "lentil soup", "fruit and nuts"]


def meal_rise(day: int, slot: int) -> float:
    return 20.0 + 6 * slot + 4 * (day % 4)


def seed_glucose(first: date = date(2026, 4, 5), last: date = END, every: int = 15) -> None:
    """A daily wave with a higher level from the dose gap on, and a bump after each September meal."""
    with session_scope() as s:
        t, stop = datetime.combine(first, datetime.min.time()), datetime.combine(last, datetime.min.time()) + timedelta(days=1)
        while t < stop:
            base = 100.0 if t.date() < GAP[0] else 112.0
            v = base + 8 * math.sin((t.hour + t.minute / 60 - 4) / 24 * 2 * math.pi) + 3 * math.sin(t.toordinal())
            if t.month == 9:
                for slot, hour in enumerate((8, 12, 18)):
                    if timedelta(0) < t - t.replace(hour=hour, minute=0) <= timedelta(minutes=90):
                        v += meal_rise(t.day, slot)
            s.add(GlucoseReading(ts=t, mg_dl=round(v, 1), device="sample", source="clarity_csv"))
            t += timedelta(minutes=every)


def seed_meals() -> None:
    with session_scope() as s:
        for day in range(1, 25):
            for slot, (hour, name) in enumerate(((8, "breakfast"), (12, "lunch"), (18, "dinner"))):
                food = FOODS[(day + slot) % len(FOODS)]
                s.add(HealthEvent(ts=datetime(2026, 9, day, hour), kind="meal", detail=f"Sample {name}, {food}", carbs_g=30.0 + 5 * slot,
                                  source="clarity_csv", food_tags=[food]))


def seed_doses() -> None:
    weekly = [date(2026, 4, 6) + timedelta(days=7 * k) for k in range(16)]  # to Jul 20
    weekly += [GAP[1] + timedelta(days=7 * k) for k in range(6)]  # Aug 24 to Sep 28
    with session_scope() as s:
        for i, d in enumerate(weekly):
            s.add(MedicationDose(ts=datetime(d.year, d.month, d.day, 8), drug=DRUG, dose_mg=2.0 if i < 8 else 4.0, note="", source="web"))


def seed_labs() -> None:
    rows = []
    for i, (d, a1c, ldl, tg, hdl) in enumerate([
        (date(2022, 3, 1), 5.9, 142, 180, 41), (date(2023, 3, 1), 5.8, 131, 171, 43), (date(2024, 4, 2), 5.8, 126, 149, 44),
        (date(2025, 5, 6), 5.6, 108, 138, 47), (date(2026, 8, 12), 5.5, 96, 121, 52),
    ]):
        rows += [("Hemoglobin A1c", d, a1c, "%", "<5.7", "H" if a1c >= 5.7 else ""), ("LDL cholesterol", d, ldl, "mg/dL", "<100", "H" if ldl >= 100 else ""),
                 ("Triglycerides", d, tg, "mg/dL", "<150", "H" if tg >= 150 else ""), ("HDL cholesterol", d, hdl, "mg/dL", ">=40", "")]
        if i > 2:
            rows += [("TSH", d, 1.5 + i / 10, "mIU/L", "0.40-4.50", ""), ("Creatinine", d, 0.9, "mg/dL", "0.60-1.29", ""),
                     ("Vitamin D, 25-OH", d, 27 + i, "ng/mL", "30-100", "")]
    with session_scope() as s:
        for analyte, d, v, units, ref, flag in rows:
            s.add(LabResult(collected=d, test="Sample panel", analyte=analyte, value=f"{v:g}", value_num=float(v), units=units,
                            ref_range=ref, flag=flag or None))


def seed_wearables() -> None:
    first = END - timedelta(days=364)
    raw = []
    for i in range(365):
        d = first + timedelta(days=i)
        swing = math.sin(i / 365 * 2 * math.pi)
        raw.append({"source": "oura", "kind": "sleep", "record_id": f"s{i}", "day": d, "payload": {
            "type": "long_sleep", "total_sleep_duration": 25200 + 60 * (i % 30), "average_hrv": round(40 + 5 * swing),
            "lowest_heart_rate": round(54 - 3 * swing), "average_heart_rate": round(60 - 3 * swing)}})
        raw.append({"source": "oura", "kind": "daily_readiness", "record_id": f"r{i}", "day": d, "payload": {"score": 78 + i % 9}})
        raw.append({"source": "garmin", "kind": "daily_summary", "record_id": f"d{i}", "day": d, "payload": {
            "totalSteps": 7000 + 10 * (i % 200), "restingHeartRate": 57, "intensityMinutes": {"moderate": 12, "vigorous": 4}}})
        if i % 9 == 0:
            raw.append({"source": "garmin", "kind": "weight_range", "record_id": f"w{i}", "day": d,
                        "payload": {"weight": 82000.0 - 12 * i, "bmi": 25.5 - i / 250, "bodyFat": 24.0 - i / 200}})
        if i % 12 == 0:
            raw.append({"source": "garmin", "kind": "vo2max_daily", "record_id": f"v{i}", "day": d,
                        "payload": {"generic": {"vo2MaxPreciseValue": round(40 + i / 100, 1)}}})
        if i % 4 == 1:
            raw.append({"source": "garmin", "kind": "activities", "record_id": f"a{i}", "day": d, "payload": {
                "startTimeLocal": f"{d.isoformat()} 07:30:00", "duration": 60.0 * (30 + i % 45),
                "activityType": {"typeKey": ("running", "cycling", "hiking")[i % 3]}}})
    with session_scope() as s:
        upsert_raw(s, raw)


def seed_blood_pressure() -> None:
    with session_scope() as s:
        for i in range(8):
            s.add(BloodPressure(ts=datetime(2026, 7, 10, 7) + timedelta(days=10 * i), systolic=116 + 2 * i, diastolic=72 + i, pulse=60, source="manual"))


def seed_all() -> None:
    set_profile(name="Alex Sample", sex="female", birth_date="1980-02-03", height_cm=170, medications="Examplemed, Othermed")
    for seed in (seed_glucose, seed_meals, seed_doses, seed_labs, seed_wearables, seed_blood_pressure):
        seed()
