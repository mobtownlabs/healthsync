"""Counts in messages read as a person would write them, 1 event and 2 events."""

import re
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from healthsync import charts, ingest, labs, meal_tags, schedules, uploads, vitals
from healthsync.cli import app
from healthsync.collectors import clarity_pdf
from healthsync.db.models import GlucoseReading, HealthEvent, LabResult, MedicationSchedule, Upload, session_scope
from healthsync.words import count
from tests.test_uploads import CLARITY, LABS

ONE_AS_MANY = re.compile(r"(?<![\d.,])1 (?:new |lab |glucose |blood pressure )*\w+s\b")


def test_count():
    assert [count(n, "event") for n in (0, 1, 2)] == ["0 events", "1 event", "2 events"]
    assert count(1, "batch", "batches") == "1 batch" and count(3, "batch", "batches") == "3 batches"


def _file(tmp_path, name: str, data: bytes) -> str:
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def test_clarity_import(db, tmp_path):
    path = _file(tmp_path, "one.csv", CLARITY)
    assert uploads.import_file("clarity_csv", path)[0] == "Read 1 reading and 1 event: 1 new reading, 1 new event."
    assert uploads.import_file("clarity_csv", path)[0] == "Read 1 reading and 1 event: 0 new readings, 0 new events."
    two = CLARITY + b'"3","2026-09-07T09:00:10","EGV","","devA","104",""\n"4","2026-09-07T12:00:30","Meal","","","","30"\n'
    assert uploads.import_file("clarity_csv", _file(tmp_path, "two.csv", two))[0] == "Read 2 readings and 2 events: 1 new reading, 1 new event."
    out = CliRunner().invoke(app, ["import-clarity", path])
    assert "Read 1 reading and 1 event: 0 new readings, 0 new events." in out.output


@pytest.mark.parametrize("n, web, cli", [
    (1, "1 meal in the report: 1 matched", "1 meal in the PDF. 1 matched to a CSV meal, 0 added"),
    (2, "2 meals in the report: 2 matched", "2 meals in the PDF. 2 matched to CSV meals, 0 added"),
])
def test_clarity_pdf_import(db, monkeypatch, tmp_path, n, web, cli):
    monkeypatch.setattr(clarity_pdf, "load", lambda path, s: {"meals": n, "matched": n, "added": 0, "unchanged": 0})
    assert uploads.import_file("clarity_pdf", "x.pdf")[0].startswith(web)
    assert cli in CliRunner().invoke(app, ["import-clarity-pdf", "x.pdf"]).output


def test_lab_imports(db, tmp_path):
    path = _file(tmp_path, "labs.csv", LABS)
    assert uploads.import_file("labs_csv", path)[0] == "Read 1 lab result: 1 new."
    assert "Read 1 lab result." in CliRunner().invoke(app, ["import-labs", path]).output


@pytest.mark.parametrize("result, said", [
    ({"tagged": 1, "estimated": 1}, " Grouped 1 meal into foods. Estimated nutrition for 1 meal."),
    ({"tagged": 2, "estimated": 3}, " Grouped 2 meals into foods. Estimated nutrition for 3 meals."),
    ({"skipped": "no key", "pending": 1}, " 1 meal not grouped into foods: no key"),
])
def test_meal_grouping(db, monkeypatch, result, said):
    monkeypatch.setattr(meal_tags, "process_meals", lambda s: result)
    assert uploads.group_meals() == said


def test_upload_log_of_results_sent_by_claude_or_the_app(db):
    with session_scope() as s:
        labs.add_and_log(s, [{"collected": "2026-07-09", "analyte": "LDL cholesterol", "value": "100", "units": "mg/dL"}])
        vitals.add_and_log(s, [{"when": "2026-07-09T08:00", "systolic": 118, "diastolic": 76}])
    with session_scope() as s:
        assert [u.summary.split(",")[0] for u in s.scalars(select(Upload).order_by(Upload.id))] == [
            "1 lab result added", "1 blood pressure reading added"]


def test_phone_batches_are_still_counted_from_the_log():
    """The day's totals are read back from the sentence, in both its forms and as older versions wrote it."""
    one = {"batches": 1, "stored": 1, "by_type": {"glucose": 1}, "duplicates": 0, "rejected": 0, "glucose": 1, "bp": 1}
    many = {"batches": 2, "stored": 5, "by_type": {"glucose": 3, "steps": 2}, "duplicates": 1, "rejected": 1, "glucose": 3, "bp": 0}
    text = ingest._summary(one, "")
    assert text == ("1 batch today. 1 sample stored (glucose 1), 0 already stored, 0 rejected. "
                    "1 glucose reading and 1 blood pressure reading added.")
    assert "5 samples stored" in ingest._summary(many, "") and "3 glucose readings and 0 blood pressure readings added." in ingest._summary(many, "")
    assert ingest.day_totals(text) == one and ingest.day_totals(ingest._summary(many, "1.0")) == many
    older = text.replace("sample ", "samples ").replace("reading ", "readings ")
    assert "1 samples stored" in older and ingest.day_totals(older) == one


def test_chart_captions(db):
    at = datetime(2026, 9, 7, 8)
    with session_scope() as s:
        for i in range(60):
            s.add(GlucoseReading(ts=at + timedelta(minutes=5 * i - 30), mg_dl=100 + i % 7, device="test", source="clarity_csv"))
        s.add(HealthEvent(ts=at, kind="meal", detail="Oatmeal", food_tags=["oatmeal"], source="clarity_csv"))
        s.add(HealthEvent(ts=at + timedelta(hours=4), kind="meal", detail="Lentil soup", source="clarity_csv"))
        s.add(LabResult(collected=date(2026, 9, 1), test="Panel", analyte="TSH", value="1.9", value_num=1.9, units="mIU/L"))
        vitals.add_readings(s, [{"when": "2026-09-07T08:00", "systolic": 118, "diastolic": 76}])
    with session_scope() as s:
        for tab in charts.TABS:
            for spec in charts.build(s, tab):
                words = [spec.get(k) or "" for k in ("subtitle", "note")] + [(spec.get("ref") or {}).get("label", "")]
                words += [r.get(k) or "" for r in spec.get("rows", []) for k in ("note", "detail")]
                for text in words:
                    assert not ONE_AS_MANY.search(text), (spec.get("id"), text)


def test_schedule_of_every_single_day():
    sched = MedicationSchedule(drug="examplemed", pattern="every_n_days", every_n_days=1, time_of_day="08:00")
    assert schedules.pattern_text(sched) == "Every day at 8:00 am"
    sched.every_n_days = 3
    assert schedules.pattern_text(sched) == "Every 3 days at 8:00 am"
