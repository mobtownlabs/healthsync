"""The response models of the health data endpoints (healthsync.web.api_models) against what queries.py
returns, for an account with every kind of data, an empty one and a sparse one. All data is made up.

The server sends the plain query result, so a model that is too strict or leaves something out would
tell the app something untrue. Each answer is read into its model and written out again, and must
come back the same, so no field is missing, renamed or converted."""

import typing
from datetime import date, datetime, time, timedelta

import pytest
from pydantic import BaseModel, TypeAdapter

from healthsync import queries, recent
from healthsync.db.models import (
    BloodPressure,
    GlucoseReading,
    HealthEvent,
    LabResult,
    MedicationDose,
    PhoneSample,
    session_scope,
)
from healthsync.db.upsert import upsert_raw
from healthsync.web import api, api_models
from tests.conftest import set_profile
from tests.test_api import _h, _token
from tests.test_readout import END, START, _seed

DAY = date(2026, 9, 5)  # everything the rich account has happens on this day
LATER = date(2026, 9, 20)  # Oura has nothing from here on, the phone does
PRIOR = date(2026, 6, 5)  # in the period before, so every change can be worked out
SPAN = f"start={START}&end={END}"


def _phone(kind: str, n: int, start: datetime, value: float | None, end: datetime | None = None, platform: str = "health_connect", **detail):
    return PhoneSample(platform=platform, external_id=f"{kind}-{n}", type=kind, start_ts=start, end_ts=end, day=(end or start).date(),
                       value=value, detail=detail or None, source_app="com.example.app", device="Example Watch")


def rich(web):
    """Every source and every kind of data, on top of the readout tests' account."""
    set_profile(sex="female", birth_date="1980-01-01", height_cm=170, medications="ExampleMed, OtherMed")
    _seed()
    noon = datetime(DAY.year, DAY.month, DAY.day, 12)
    later = datetime(LATER.year, LATER.month, LATER.day, 7)
    night = (later - timedelta(hours=8), later)
    with session_scope() as s:
        s.add(HealthEvent(ts=noon, kind="meal", detail="Lentil soup", food_tags=["lentil soup"], est_kcal=450,
                          est_foods=[{"food": "Lentil soup", "amount": "1 bowl", "kcal": 450, "carbs_g": 50.5, "protein_g": 20,
                                      "fat_g": 10, "fiber_g": 9}], est_carbs_g=50.5,
                          est_protein_g=20, est_fat_g=12.5, est_fiber_g=9, source="app"))
        s.add(MedicationDose(ts=noon, drug="othermed", dose_mg=None, note="with food", source="app"))
        s.add(LabResult(collected=DAY, test="Panel", analyte="Example analyte", value="Negative"))
        s.add(BloodPressure(ts=noon, systolic=117, diastolic=74, pulse=None, source="garmin_bpm"))
        for n, platform in enumerate(("health_connect", "apple_health")):
            at = later - timedelta(days=n)
            span = (night[0] - timedelta(days=n), night[1] - timedelta(days=n))
            s.add_all([
                _phone("sleep", n, span[0], 420.0, span[1], platform, deep_min=60, rem_min=90, light_min=270, awake_min=20),
                _phone("heart_rate", n, span[0] + timedelta(hours=2), 55.0, platform=platform),
                _phone("hrv_rmssd" if n == 0 else "hrv_sdnn", n, span[0] + timedelta(hours=2), 41.5, platform=platform),
                _phone("resting_heart_rate", n, at, 57.0, platform=platform),
                _phone("steps", n, at, 4000.0, at + timedelta(hours=1), platform),
                _phone("active_energy", n, at, 210.4, at + timedelta(hours=1), platform),
                _phone("vo2max", n, at, 33.3, platform=platform),
                _phone("weight", n, at, 171.2, platform=platform),
                _phone("body_fat", n, at, 24.1, platform=platform),
                _phone("lean_mass", n, at, 129.9, platform=platform),
                _phone("workout", n, at, None, at + timedelta(minutes=30), platform, activity="walking", duration_min=30.0,
                       distance_m=2100.0, kcal=120.0),
            ])
        before = datetime(2026, 6, 20, 7)
        s.add(_phone("sleep", 9, before - timedelta(hours=8), 400.0, before))
        s.add(_phone("hrv_rmssd", 9, before - timedelta(hours=4), 39.0))
    for day in (PRIOR, DAY):
        _wearables(day)
    with session_scope() as s:
        upsert_raw(s, [{"source": "garmin", "kind": "weight_range", "record_id": f"rich-{day}", "day": day, "payload": {
            "weight": grams, "bmi": grams / 2890, "bodyFat": 24.5, "bodyWater": 52.1, "muscleMass": 33000, "boneMass": 2600}}
            for day, grams in ((START, 79500.0), (DAY, 78500.0), (END, 76500.0))])


def _wearables(day: date) -> None:
    """One day with everything Oura and Garmin send."""
    iso = day.isoformat()
    raw = [
        ("oura", "daily_sleep", {"score": 82}),
        ("oura", "daily_readiness", {"score": 79, "temperature_deviation": -0.12}),
        ("oura", "daily_activity", {"steps": 7900, "active_calories": 410}),
        ("oura", "workout", {"start_datetime": f"{iso}T17:00:00-04:00", "end_datetime": f"{iso}T17:40:00-04:00", "activity": "cycling",
                             "distance": 9000.5, "calories": 300.2, "intensity": "moderate"}),
        ("oura", "vO2_max", {"vo2_max": 34}),
        ("oura", "daily_cardiovascular_age", {"vascular_age": 41}),
        ("garmin", "steps_daily", {"totalSteps": 8123}),
        ("garmin", "daily_summary", {"restingHeartRate": 58, "intensityMinutes": {"moderate": 15, "vigorous": 4}}),
        ("garmin", "stress_daily", {"values": {"overallStressLevel": 28}}),
        ("garmin", "activities", {"startTimeLocal": f"{iso}T17:03:00", "activityType": {"typeKey": "road_biking"}, "duration": 2400.0,
                                  "distance": 9100.0, "averageHR": 121.0, "calories": 310.0}),
        ("garmin", "vo2max_daily", {"generic": {"vo2MaxPreciseValue": 35.2}}),
        ("garmin", "hrv_daily", {"lastNightAvg": 44}),
        ("strava", "activity", {"id": 1, "name": "Evening ride", "sport_type": "Ride", "start_date_local": f"{iso}T17:04:00Z",
                                "moving_time": 2350, "distance": 9050.0, "total_elevation_gain": 61.0, "kilojoules": 290.0,
                                "external_id": "garmin_ping_1"}),
    ]
    with session_scope() as s:
        upsert_raw(s, [{"source": src, "kind": kind, "record_id": f"rich-{kind}-{day}", "day": day, "payload": p} for src, kind, p in raw])


def sparse(web):
    """A few things with most of their optional parts missing."""
    noon = datetime(DAY.year, DAY.month, DAY.day, 12)
    with session_scope() as s:
        s.add(GlucoseReading(ts=noon, mg_dl=101.0, device="", source="clarity_csv"))  # none overnight, none after the meal
        s.add(HealthEvent(ts=noon + timedelta(minutes=5), kind="meal", detail="", source="clarity_csv"))
        s.add(BloodPressure(ts=noon, systolic=117, diastolic=74, pulse=None, source="manual"))
        s.add(MedicationDose(ts=noon, drug="examplemed", dose_mg=None, note="", source="web"))
        s.add(LabResult(collected=DAY, test="", analyte="Example analyte", value="Negative"))
        s.add(_phone("workout", 1, noon, None))
        s.add(_phone("weight", 1, noon, 171.2))
        s.add(_phone("resting_heart_rate", 1, noon, 57.0))
    raw = [("oura", "daily_sleep", {}), ("oura", "daily_activity", {}), ("oura", "workout", {}), ("oura", "vO2_max", {}),
           ("garmin", "daily_summary", {}), ("garmin", "stress_daily", {}), ("garmin", "activities", {}), ("garmin", "vo2max_daily", {}),
           ("garmin", "hrv_daily", {}), ("strava", "activity", {})]
    with session_scope() as s:
        upsert_raw(s, [{"source": src, "kind": kind, "record_id": kind, "day": DAY + timedelta(days=1), "payload": p} for src, kind, p in raw])
        upsert_raw(s, [{"source": "garmin", "kind": "weight_range", "record_id": "w", "day": DAY + timedelta(days=1), "payload": {"weight": 80.5}}])


def empty(web):
    """An account that has just been made."""


# Path and query string -> the same question put to queries.py.
ANSWERS = {
    f"/readout?days=90&end={END}": lambda s: queries.readout_for(s, 90, END),
    f"/daily-summary?day={DAY}": lambda s: queries.daily_summary(s, DAY),
    f"/daily-summary?day={LATER}": lambda s: queries.daily_summary(s, LATER),
    f"/glucose/summary?{SPAN}": lambda s: queries.glucose_stats(s, START, END),
    f"/glucose/trend?period=week&{SPAN}": lambda s: queries.glucose_by_period(s, START, END, "week"),
    f"/glucose/trend?period=day&{SPAN}": lambda s: queries.glucose_by_period(s, START, END, "day"),
    f"/glucose/by-hour?{SPAN}": lambda s: queries.glucose_by_hour(s, START, END),
    f"/meals?{SPAN}": lambda s: queries.meal_responses(s, START, END),
    f"/meals/days?{SPAN}": lambda s: queries.meal_days(s, START, END),
    f"/meals?without_glucose=true&{SPAN}": lambda s: queries.meal_responses(s, START, END, without_glucose=True),
    f"/meals/trends?period=month&{SPAN}": lambda s: {"note": queries.MEAL_TREND_NOTE, "period": "month",
                                                     "rows": queries.meal_trends(s, START, END, "month")},
    f"/sleep?{SPAN}": lambda s: queries.sleep_recovery(s, START, END),
    f"/activity?{SPAN}": lambda s: queries.activity(s, START, END),
    f"/workouts?{SPAN}": lambda s: queries.workouts(s, START, END),
    f"/body?{SPAN}": lambda s: {"weight": queries.weight(s, START, END), "fitness": queries.fitness(s, START, END)},
    f"/blood-pressure?{SPAN}": lambda s: queries.blood_pressure(s, START, END),
    "/labs": lambda s: queries.labs(s),
    "/dashboard": lambda s: queries.dashboard(s),
    f"/timeline?start={DAY}T00:00&end={DAY}T23:59": lambda s: recent.timeline(s, datetime.combine(DAY, time()), datetime.combine(DAY, time(23, 59))),
    f"/timeline?start={DAY}T00:00&end={LATER}T23:59": lambda s: recent.timeline(s, datetime.combine(DAY, time()), datetime.combine(LATER, time(23, 59))),
}


def _model(path: str):
    return next(r.response for r in api.ROUTES if r.method == "GET" and r.path == path.split("?")[0])


def _read(path: str, data) -> tuple[object, object]:
    """The answer as its model, and that model written out again with only the fields it was given."""
    adapter = TypeAdapter(_model(path))
    value = adapter.validate_python(data)
    return value, adapter.dump_python(value, mode="json", by_alias=True, exclude_unset=True)


@pytest.mark.parametrize("account", [rich, sparse, empty])
def test_models_describe_exactly_what_is_sent(web, account):
    account(web)
    headers = _h(_token(1)["access"])
    for path, ask in ANSWERS.items():
        r = web.get("/api/v1" + path, headers=headers)
        assert r.status_code == 200, (path, r.json)
        with session_scope() as s:
            plain = api.jsonable(ask(s))
        assert r.json == plain, path
        assert _read(path, r.json)[1] == r.json, path


def _seen(value, out: dict[type, set[str]]) -> None:
    if isinstance(value, BaseModel):
        out.setdefault(type(value), set()).update(value.model_fields_set)
        for name in value.model_fields_set:
            _seen(getattr(value, name), out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _seen(v, out)


def test_every_declared_field_is_really_sent(web):
    """No model promises a field queries.py never returns."""
    seen: dict[type, set[str]] = {}
    headers = _h(_token(1)["access"])
    for fill in (empty, rich):
        fill(web)
        for path in ANSWERS:
            _seen(_read(path, web.get("/api/v1" + path, headers=headers).json)[0], seen)
    declared = [m for m in vars(api_models).values() if isinstance(m, type) and issubclass(m, BaseModel) and m.__module__ == api_models.__name__
                and not m.__name__.startswith("Recent")]  # time of day decides these, tests/test_recent.py and test_api.py cover them
    assert declared
    for model in declared:
        subclasses = [m for m in seen if issubclass(m, model)]  # a base class is seen through its subclasses
        assert subclasses, model
        assert set(model.model_fields) <= set().union(*(seen[m] for m in subclasses)), model


def test_a_section_without_data_has_only_has_data(web):
    body = web.get(f"/api/v1/readout?end={END}", headers=_h(_token(1)["access"])).json
    for key in ("glucose", "meals", "weight", "blood_pressure", "sleep", "activity"):
        assert body[key] == {"has_data": False}, key
    # These two keep their lists, so the profile's medications still show.
    assert set(body["medications"]) == {"has_data", "drugs", "listed_without_doses"}
    assert set(body["labs"]) == {"has_data", "in_period", "results"}


def test_no_endpoint_answers_with_a_loose_object():
    """Chart specs are the exception. The app types them by hand (src/charts/types.ts) and checks them with fixtures."""

    def loose(tp, where: str) -> list[str]:
        if tp is dict:
            return [where]
        if isinstance(tp, type) and issubclass(tp, BaseModel):
            return [x for name, f in tp.model_fields.items() for x in loose(f.annotation, f"{tp.__name__}.{name}")]
        return [x for a in typing.get_args(tp) for x in loose(a, where)]

    found = {x for r in api.ROUTES for x in loose(r.response, f"{r.method} {r.path}")}
    assert found == {"ChartsPage.specs"}
