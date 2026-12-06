"""Duplicate rules: imports, doses, Garmin weigh-ins, workouts and glucose."""

import csv
import io
from datetime import date, datetime

from sqlalchemy import func, select

from healthsync import config, queries
from healthsync.collectors import clarity_csv, clarity_pdf, garmin
from healthsync.db import dedupe
from healthsync.db.models import GlucoseReading, HealthEvent, MedicationDose, RawRecord, session_scope
from healthsync.db.upsert import upsert_raw

HEADER = ["Index", "Timestamp (YYYY-MM-DDThh:mm:ss)", "Event Type", "Event Subtype", "Source Device ID",
          "Glucose Value (mg/dL)", "Carb Value (grams)", "Duration (hh:mm:ss)"]


def _csv(tmp_path, rows, name="export.csv"):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(rows)
    path = tmp_path / name
    path.write_text(buf.getvalue())
    return path


CSV_ROWS = [
    ["1", "2026-09-07T08:00:10", "EGV", "", "devA", "100", "", ""],
    ["2", "2026-09-07T08:05:10", "EGV", "", "devA", "110", "", ""],
    ["3", "2026-09-07T08:10:30", "Meal", "", "", "", "25", ""],
    ["4", "2026-09-07T12:00:00", "Health", "Illness", "", "", "", ""],
]

PDF_TEXT = """
Mon, Sep 7, 2026
  Time                 Device           Event                            Details

  8:10 AM              CGM              Meal                             25 g • Toast, banana, coffee                                    --              120 mg/dL
"""


def _count(model):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_csv_pdf_csv_keeps_one_meal_with_its_note(db, tmp_path, monkeypatch):
    path = _csv(tmp_path, CSV_ROWS)
    with session_scope() as s:
        first = clarity_csv.load(path, s)
    assert (first.added_readings, first.added_events) == (2, 2)

    monkeypatch.setattr(clarity_pdf, "pdf_text", lambda p: PDF_TEXT)
    with session_scope() as s:
        r = clarity_pdf.load(tmp_path / "report.pdf", s)
    assert (r["matched"], r["added"]) == (1, 0)

    with session_scope() as s:
        again = clarity_csv.load(path, s)
    assert (again.added_readings, again.added_events) == (0, 0)
    with session_scope() as s:
        meals = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal")).all()
        assert len(meals) == 1 and meals[0].detail == "Toast, banana, coffee"

    # The PDF a second time changes nothing either.
    with session_scope() as s:
        r = clarity_pdf.load(tmp_path / "report.pdf", s)
    assert (r["matched"], r["added"], r["unchanged"]) == (0, 0, 1)
    assert _count(HealthEvent) == 2


def test_csv_event_within_two_minutes_is_the_same_event(db, tmp_path):
    with session_scope() as s:
        clarity_csv.load(_csv(tmp_path, CSV_ROWS), s)
    shifted = [["9", "2026-09-07T08:11:50", "Meal", "", "", "", "", ""]]  # 80 s later, no carbs
    with session_scope() as s:
        p = clarity_csv.load(_csv(tmp_path, shifted, "b.csv"), s)
    assert p.added_events == 0
    with session_scope() as s:
        meal = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal")).one()
        assert meal.carbs_g == 25  # never blanked


def test_glucose_dedupes_across_devices_with_source_priority(db, tmp_path):
    with session_scope() as s:
        # A later feed wrote a reading first.
        s.add(GlucoseReading(ts=datetime(2026, 9, 7, 8, 1), mg_dl=99, device="phone", source="health_connect"))
    with session_scope() as s:
        p = clarity_csv.load(_csv(tmp_path, CSV_ROWS), s)
    assert (p.added_readings, p.replaced_readings) == (2, 1)
    with session_scope() as s:
        sources = {r.source for r in s.scalars(select(GlucoseReading))}
    assert sources == {"clarity_csv"}

    # The same device seconds apart keeps both; an exact repeat is skipped.
    close = clarity_csv.ClarityImport(readings=[
        {"ts": datetime(2026, 9, 7, 8, 5, 12), "mg_dl": 130, "device": "devA", "source": "clarity_csv", "flag": None},
        {"ts": datetime(2026, 9, 7, 8, 5, 10), "mg_dl": 110, "device": "devA", "source": "clarity_csv", "flag": None},
    ])
    with session_scope() as s:
        clarity_csv.store(close, s)
    assert close.added_readings == 1 and _count(GlucoseReading) == 3

    # A lower-priority reading arriving later is skipped.
    other = clarity_csv.ClarityImport(readings=[{"ts": datetime(2026, 9, 7, 8, 6), "mg_dl": 111, "device": "phone", "source": "health_connect", "flag": None}])
    with session_scope() as s:
        clarity_csv.store(other, s)
    assert other.added_readings == 0 and _count(GlucoseReading) == 3


def test_doses_normalized_and_six_hour_duplicates(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_DRUG_ALIASES", "brandmed=examplemed, Other Brand = othermed")
    config.get_settings.cache_clear()
    with session_scope() as s:
        a = queries.log_dose(s, "  ExampleMed ", datetime(2026, 12, 1, 8, 0), 5)
        b = queries.log_dose(s, "BRANDMED", datetime(2026, 12, 1, 13, 59), 5)
        c = queries.log_dose(s, "brandmed", datetime(2026, 12, 1, 14, 1), 5)
        d = queries.log_dose(s, "other brand", datetime(2026, 12, 1, 8, 30), 10)
    assert a["logged"] and a["drug"] == "examplemed"
    assert b["duplicate"] and b["ts"] == "2026-12-01T08:00" and "already logged" in b["message"]
    assert c["logged"] and d["drug"] == "othermed"
    with session_scope() as s:
        assert sorted(x.drug for x in s.scalars(select(MedicationDose))) == ["examplemed", "examplemed", "othermed"]
        assert len(queries.doses(s, drug="BrandMed")) == 2


def test_same_day_weigh_ins_are_all_kept(db):
    summary = {
        "summaryDate": "2026-01-02",
        "latestWeight": {"samplePk": 2, "calendarDate": "2026-01-02", "weight": 80000.0},
        "allWeightMetrics": [
            {"samplePk": 1, "calendarDate": "2026-01-02", "weight": 80400.0},
            {"samplePk": 2, "calendarDate": "2026-01-02", "weight": 80000.0},
        ],
    }
    only_latest = {"summaryDate": "2026-01-03", "latestWeight": {"samplePk": 3, "calendarDate": "2026-01-03", "weight": 79900.0}}
    rows = garmin._weigh_in_records([summary, only_latest], date(2026, 1, 1))
    assert [r["record_id"] for r in rows] == ["weight_range:1", "weight_range:2", "weight_range:3"]
    with session_scope() as s:
        upsert_raw(s, rows)
    with session_scope() as s:
        weights = queries.weight(s, date(2026, 1, 1), date(2026, 1, 3))
    assert [w["day"] for w in weights] == ["2026-01-02", "2026-01-02", "2026-01-03"]


def test_workouts_from_both_sources_merge(db):
    oura = {"id": "o1", "activity": "running", "start_datetime": "2026-11-27T07:31:00.000-05:00",
            "end_datetime": "2026-11-27T08:01:00.000-05:00", "calories": 300, "distance": 5000, "intensity": "moderate"}
    oura_alone = {"id": "o2", "activity": "walking", "start_datetime": "2026-11-27T18:00:00-05:00", "end_datetime": "2026-11-27T18:20:00-05:00"}
    gar = {"activityId": 9, "startTimeLocal": "2026-11-27 07:25:00", "activityType": {"typeKey": "running"},
           "duration": 1860.0, "distance": 5120.0, "averageHR": 150.0, "calories": 320}
    with session_scope() as s:
        upsert_raw(s, [
            {"source": "oura", "kind": "workout", "record_id": "o1", "day": date(2026, 11, 27), "payload": oura},
            {"source": "oura", "kind": "workout", "record_id": "o2", "day": date(2026, 11, 27), "payload": oura_alone},
            garmin._record("activities", gar, date(2026, 11, 1)),
        ])
    with session_scope() as s:
        w = queries.workouts(s, date(2026, 11, 27), date(2026, 11, 27))
    assert len(w) == 2
    run = w[0]
    assert run["sources"] == ["garmin", "oura"]
    assert (run["distance_m"], run["avg_hr_bpm"], run["intensity"], run["kcal"]) == (5120.0, 150.0, "moderate", 320)
    assert w[1]["sources"] == ["oura"] and w[1]["duration_min"] == 20.0


def test_planners():
    t = datetime(2026, 1, 1, 8, 0)
    from datetime import timedelta as td

    events = [
        {"id": 1, "ts": t, "kind": "meal", "detail": "", "carbs_g": None, "source": "clarity_csv"},
        {"id": 2, "ts": t + td(seconds=50), "kind": "meal", "detail": "Soup", "carbs_g": None, "source": "clarity_pdf"},
        {"id": 3, "ts": t + td(seconds=70), "kind": "meal", "detail": "", "carbs_g": 30.0, "source": "clarity_csv"},
        {"id": 4, "ts": t + td(minutes=1), "kind": "activity", "detail": "", "carbs_g": None, "source": "clarity_csv"},
        {"id": 5, "ts": t + td(hours=3), "kind": "meal", "detail": "", "carbs_g": None, "source": "clarity_csv"},
    ]
    delete, updates = dedupe.plan_events(events)
    assert sorted(delete) == [1, 3] and updates == {2: {"carbs_g": 30.0}}

    doses = [
        {"id": 1, "ts": t, "drug": "BrandMed", "dose_mg": None},
        {"id": 2, "ts": t + td(hours=5), "drug": "examplemed", "dose_mg": 5.0},
        {"id": 3, "ts": t + td(hours=7), "drug": "examplemed", "dose_mg": 5.0},
    ]
    delete, updates = dedupe.plan_doses(doses, {"brandmed": "examplemed"})
    assert delete == [2] and updates == {1: {"drug": "examplemed", "dose_mg": 5.0}}

    glucose = [
        {"id": 1, "ts": t, "device": "phone", "source": "health_connect"},
        {"id": 2, "ts": t + td(seconds=60), "device": "stelo", "source": "clarity_csv"},
        {"id": 3, "ts": t + td(minutes=5), "device": "stelo", "source": "clarity_csv"},
        # Same device, seconds apart, different values: both stay.
        {"id": 4, "ts": t + td(minutes=10), "device": "stelo", "source": "clarity_csv"},
        {"id": 5, "ts": t + td(minutes=10, seconds=2), "device": "stelo", "source": "clarity_csv"},
    ]
    assert dedupe.plan_glucose(glucose) == [1]


def test_raw_records_untouched_by_weight_split_helper():
    assert dedupe.split_weight_summary({"summaryDate": "2026-01-01"}) == []
    assert RawRecord.__tablename__ == "raw_records"
