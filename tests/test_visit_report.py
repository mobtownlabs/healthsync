"""The clinician visit report: its stored inputs, the fixed rules that write its text, the PDF, and
the website, API and MCP ways to make it. All data is made up."""

import asyncio
import csv
import io
import json
import re
import statistics
import subprocess
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from healthsync import accounts, queries, tenancy
from healthsync.db import models
from healthsync.db.models import GlucoseReading, LabResult, MedicationDose, VisitReport, session_scope
from healthsync.visit_report import facts, pdf, reports
from healthsync.visit_report.document import build
from healthsync.visit_report.reports import ReportIn
from tests import visit_report_data as sample
from tests.test_api import _h, _token
from tests.test_web import login

TODAY = date(2026, 12, 1)
START, END = sample.END - timedelta(days=89), sample.END


def make(inputs=None, today=sample.END) -> dict:
    """The document for these inputs, without storing them."""
    fields = dict(inputs or sample.INPUTS)
    source = fields.pop("source", "web")
    with session_scope() as s:
        return build(s, ReportIn(**fields), source=source, today=today)


def section(doc: dict, key: str) -> dict:
    return next(x for x in doc["sections"] if x["key"] == key)


def keys(doc: dict) -> list[str]:
    return [x["key"] for x in doc["sections"]]


def words(sec: dict) -> str:
    """Everything a section says, in one string."""
    out = [sec.get("title", "")]
    for b in sec["blocks"]:
        out += [b.get("text", ""), b.get("title", ""), b.get("subtitle", ""), b.get("note", "")]
        out += [f"{i.get('label', '')} {i['text']}" if isinstance(i, dict) else i for i in b.get("items", [])]
        out += [" | ".join(r) for r in b.get("rows", [])]
    return "\n".join(x for x in out if x)


def bullet(sec: dict, label: str) -> str:
    for b in sec["blocks"]:
        for i in b.get("items", []):
            if isinstance(i, dict) and i.get("label") == label:
                return i["text"]
    raise AssertionError(f"no bullet {label!r} in {words(sec)}")


def chart(sec: dict, name: str) -> dict:
    return next(b for b in sec["blocks"] if b["kind"] == "chart" and b["name"] == name)


def row(sec: dict, first: str) -> list[str]:
    return next(r for b in sec["blocks"] if b["kind"] == "table" for r in b["rows"] if r[0] == first)


def pdf_text(data: bytes, tmp_path) -> str:
    f = tmp_path / "r.pdf"
    f.write_bytes(data)
    return subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True, text=True, check=True).stdout


# ---------------------------------------------------------------- inputs


def test_inputs_are_cleaned_and_limited():
    r = ReportIn(**{**sample.INPUTS, "visit_kind": "  annual\x00 physical ", "goals": "One\r\ntwo\x07\u202e", "labs_to_request": ["A1c", " ", ""]})
    assert r.visit_kind == "annual physical" and r.goals == "One\ntwo" and r.labs_to_request == ["A1c"]
    assert r.visit_date == sample.VISIT
    for bad in ({"days": 6}, {"days": 366}, {"visit_kind": " "}, {"goals": "x" * 2001}, {"symptoms": "x" * 4001}, {"summary": "x" * 2001},
                {"questions": [{"text": "x" * 501}]}, {"questions": [{"text": "q"}] * 41}, {"labs_to_request": ["x"] * 41},
                {"findings": [{"section": "nowhere", "text": "x"}]}, {"surprise": 1}, {"visit_date": "soon"}, {"visit_date": "1901-01-01"}):
        with pytest.raises(ValidationError):
            ReportIn(**{**sample.INPUTS, **bad})


def test_questions_from_lines():
    parsed = reports.questions_from_lines("First one?\n\nSleep:\n- Why so short?\n2. Is it normal?\nFood:\n")
    assert parsed == [{"topic": "", "text": "First one?"}, {"topic": "Sleep", "text": "Why so short?"}, {"topic": "Sleep", "text": "Is it normal?"}]
    assert reports.questions_to_lines(parsed) == "First one?\nSleep:\nWhy so short?\nIs it normal?"
    assert reports.questions_from_lines(reports.questions_to_lines(parsed)) == parsed


# ---------------------------------------------------------------- the document, number by number


def test_summary_numbers_come_from_the_queries(db):
    sample.seed_all()
    doc = make()
    assert doc["title"] == "Endocrinology visit report, Oct 1, 2026" and doc["name"] == "Alex Sample"
    with session_scope() as s:
        r = queries.visit_readout(s, START, END)
        meals = queries.meal_responses(s, START, END)
    now, before = r["glucose"]["current"], r["glucose"]["prior"]
    bullets = {b["label"]: b["text"] for b in doc["summary"]["bullets"]}
    assert bullets["Glucose, last 90 days."] == (
        f"Mean {now['mean_mg_dl']:.0f} mg/dL, GMI {now['gmi_pct']:.1f}%, {now['time_70_140_pct']:.0f}% of readings in 70 to 140, "
        f"CV {now['cv_pct']:.0f}%. The 90 days before averaged {before['mean_mg_dl']:.0f} mg/dL and GMI {before['gmi_pct']:.1f}%.")
    assert bullets["Examplemed."] == "22 doses logged from Apr 6 to Sep 28, 2026. No doses logged for 35 days, Jul 20 to Aug 24."
    rise = statistics.median(m["rise_mg_dl"] for m in meals)
    assert bullets["Meals."].startswith(f"72 meals logged. Glucose rose a median of {rise:.0f} mg/dL afterward")
    w = r["weight"]["latest"]
    assert bullets["Weight."].startswith(f"{w['weight_lb']:g} lb on ") and f"BMI {w['bmi']:g}" in bullets["Weight."]
    bp = r["blood_pressure"]
    assert bullets["Blood pressure."] == f"{bp['readings']} readings, averaging {bp['avg_systolic']:.0f} over {bp['avg_diastolic']:.0f}."
    assert "A1c was 5.5% on Aug 12, 2026" in bullets["Labs."]
    assert doc["summary"]["wants"]["text"] == sample.INPUTS["goals"] and "Alex" in doc["summary"]["wants"]["label"]


def test_dose_gap_comparison(db):
    sample.seed_all()
    sec = section(make(), "medication")
    with session_scope() as s:
        around = [queries.glucose_stats(s, a, b) for a, b in (
            (date(2026, 4, 4), date(2026, 7, 19)), (date(2026, 7, 20), date(2026, 8, 23)), (date(2026, 8, 24), END))]
    a, b, c = (f"{x['mean_mg_dl']:.0f}" for x in around)
    assert bullet(sec, "Glucose around the gap.") == (
        f"Mean glucose was {a} mg/dL before the 35 days without a logged dose, {b} during them and {c} after.")
    table = next(b for b in sec["blocks"] if b["kind"] == "table" and b["columns"][0] == "Period")
    assert [r[2] for r in table["rows"]] == [a, b, c]
    assert [r[4] for r in table["rows"]] == [f"{x['time_70_140_pct']:.0f}%" for x in around]
    assert [r[1] for r in table["rows"]] == ["Logged", "None logged", "Logged"]
    wk = chart(sec, "weekly_glucose")
    assert wk["title"] == f"Mean glucose was {b} mg/dL in 35 days with no doses logged and {a} before"
    assert wk["bands"] == [{"from": "2026-07-20", "to": "2026-08-24", "label": "No doses logged, 35 days"}]
    assert len(wk["markers"][0]["dates"]) == 22
    with session_scope() as s:
        weeks = {w["period_start"]: w["mean_mg_dl"] for w in queries.glucose_by_period(s, date(2026, 4, 4), END, "week")}
    points = dict(map(tuple, wk["panels"][0]["points"]))
    assert points and all(v is None or v == weeks[d] for d, v in points.items())
    assert "not show what caused" in words(sec)
    assert "2 mg from Apr 6, 4 mg from Jun 1" in words(sec)


def test_glucose_section(db):
    sample.seed_all()
    sec = section(make(), "glucose")
    with session_scope() as s:
        r = queries.visit_readout(s, START, END)["glucose"]
        hours = queries.glucose_by_hour(s, START, END)
    now, before = r["current"], r["prior"]
    assert row(sec, "Mean glucose")[1:] == [f"{before['mean_mg_dl']:.0f} mg/dL", f"{now['mean_mg_dl']:.0f} mg/dL"]
    assert row(sec, "SD and CV")[2] == f"{now['sd_mg_dl']:.0f} mg/dL, {now['cv_pct']:.0f}%"
    assert row(sec, "Median from 2 to 6 am")[1:] == [f"{x['overnight_median_mg_dl']:.0f} mg/dL" for x in (before, now)]
    assert row(sec, "Days with readings")[2] == f"{r['coverage']['days_with_readings']} of 90"
    top, low = max(hours, key=lambda h: h["median"]), min(hours, key=lambda h: h["median"])
    c = chart(sec, "glucose_by_hour")
    assert c["hours"] == [{k: h[k] for k in ("hour", "p5", "p25", "median", "p75", "p95")} for h in hours]
    assert c["title"] == f"Glucose is highest around {facts.clock(top['hour'])} and lowest around {facts.clock(low['hour'])}"
    assert f"above {top['p75']:.0f}" in bullet(sec, "Highest hour.")
    assert bullet(sec, "Below 70.") == "No readings were below 70 mg/dL."


def test_hour_percentiles(db):
    with session_scope() as s:
        for i in range(101):
            s.add(GlucoseReading(ts=datetime(2026, 9, 1) + timedelta(days=i // 60, minutes=i % 60), mg_dl=100.0 + i, device="t", source="t"))
    with session_scope() as s:
        (h,) = queries.glucose_by_hour(s, date(2026, 9, 1), date(2026, 9, 3))
    assert h["p5"] == pytest.approx(105.0) and h["median"] == 150.0 and h["p95"] == pytest.approx(195.0)


def test_meals_section(db):
    sample.seed_all()
    sec = section(make(), "meals")
    with session_scope() as s:
        meals = queries.meal_responses(s, START, END)
    by_slot = defaultdict(list)
    for m in meals:
        by_slot[int(m["ts"][11:13])].append(m)
    c = chart(sec, "meals")
    dinner = next(r for r in c["rows"] if r["label"] == "Dinner")
    assert dinner == {"group": "By meal", "label": "Dinner", "n": 24, "before": statistics.median(m["pre_mg_dl"] for m in by_slot[18]),
                      "peak": statistics.median(m["peak_mg_dl"] for m in by_slot[18]), "rise": statistics.median(m["rise_mg_dl"] for m in by_slot[18])}
    assert c["title"] == "Glucose rose most after dinner, a median of " + f"{dinner['rise']:.0f} mg/dL"
    foods = [r for r in c["rows"] if r["group"] == "By food"]
    assert {r["label"] for r in foods} == {"Oatmeal", "Rice bowl", "Lentil soup", "Fruit and nuts"}
    assert [r["rise"] for r in foods] == sorted((r["rise"] for r in foods), reverse=True)
    largest = sorted(meals, key=lambda m: -m["rise_mg_dl"])[:5]
    table = next(b for b in sec["blocks"] if b["kind"] == "table")
    assert [r[4] for r in table["rows"]] == [f"{m['rise_mg_dl']:.0f}" for m in largest]
    assert table["rows"][0][3] == f"{largest[0]['pre_mg_dl']:.0f}, {largest[0]['peak_mg_dl']:.0f}"
    over = 100 * sum(m["peak_mg_dl"] > 140 for m in meals) / len(meals)
    assert f"{over:.0f}% of the meals peaked above 140 mg/dL" in words(sec)


def test_labs_section(db):
    sample.seed_all()
    sec = section(make(), "labs")
    assert chart(sec, "a1c")["title"] == "A1c was 5.5% on Aug 12, 2026, about the same as 5.6% on May 6, 2025"
    assert chart(sec, "a1c")["panels"][0]["ref"] == {"y": 5.7, "label": "Prediabetes range starts at 5.7%"}
    lipids = chart(sec, "lipids")
    assert lipids["title"] == "LDL cholesterol was 100 mg/dL or higher in 4 of 5 tests"
    assert [p["label"] for p in lipids["panels"]] == ["LDL cholesterol, guideline under 100", "Triglycerides, guideline under 150",
                                                      "HDL cholesterol, guideline 50 or more"]
    assert [v for _, v in lipids["panels"][0]["points"]] == [142, 131, 126, 108, 96]
    assert row(sec, "Hemoglobin A1c") == ["Hemoglobin A1c", "5.5%", "Aug 12, 2026", "5.6% on May 6, 2025", "<5.7"]
    assert row(sec, "TSH")[1] == "1.9 mIU/L"


def test_lab_values_that_are_not_plain_numbers(db):
    with session_scope() as s:
        for d, v in ((date(2025, 1, 1), "<4.0"), (date(2025, 6, 1), "5.4"), (date(2026, 6, 1), "5.8")):
            s.add(LabResult(collected=d, test="P", analyte="Hemoglobin A1c", value=v, value_num=4.0 if "<" in v else float(v), units="%", flag="H" if v == "5.8" else None))
        s.add(LabResult(collected=date(2025, 6, 1), test="P", analyte="LDL cholesterol", value="3.1", value_num=3.1, units="mmol/L"))
        s.add(LabResult(collected=date(2026, 6, 1), test="P", analyte="LDL cholesterol", value="120", value_num=120, units="mg/dL"))
    sec = section(make(), "labs")
    assert [v for _, v in chart(sec, "a1c")["panels"][0]["points"]] == [5.4, 5.8]  # "<4.0" is not a measurement
    assert row(sec, "Hemoglobin A1c")[1] == "5.8% (high)"
    assert not [b for b in sec["blocks"] if b.get("name") == "lipids"]  # one result per unit, nothing to draw


def test_exercise_and_body_sections(db):
    sample.seed_all()
    doc = make()
    ex, body = section(doc, "exercise"), section(doc, "body")
    with session_scope() as s:
        r = queries.visit_readout(s, START, END)
        wo = queries.workouts(s, START, END)
        vo2 = [f for f in queries.fitness(s, date(2025, 10, 1), END) if f.get("vo2max")]
        nights = queries.sleep_recovery(s, date(2025, 10, 1), END)
        weights = queries.weight(s, date(2025, 10, 1), END)
        bp = queries.blood_pressure(s, START, END)
    hours = sum(w["duration_min"] for w in wo) / 60 * 7 / 90
    assert row(ex, "Workout hours a week")[2] == f"{hours:.1f}"
    assert row(ex, "Steps a day")[1:] == [f"{r['activity'][k]['avg_steps']:,.0f}" for k in ("prior", "current")]
    c = chart(ex, "fitness")
    assert c["title"] == f"VO2 max was {vo2[-1]['vo2max']:.1f} on Sep 26, 2026, up from {vo2[0]['vo2max']:.1f} on Oct 1, 2025"
    assert sum(v for _, v in c["panels"][1]["points"]) == pytest.approx(
        sum(w["duration_min"] for w in _workouts(date(2025, 10, 1), END)) / 60, abs=0.5)

    w = chart(body, "weight")
    assert [v for _, v in w["panels"][0]["points"]] == [x["weight_lb"] for x in weights]
    assert w["title"] == f"Weight went from {weights[0]['weight_lb']:g} lb on Oct 1, 2025 to {weights[-1]['weight_lb']:g} lb on Sep 26, 2026"
    months = defaultdict(list)
    for n in nights:
        months[n["day"][:7]].append(n["lowest_hr_bpm"])
    hr = chart(body, "overnight")["panels"][0]["points"]
    assert hr == [[f"{m}-01", round(statistics.fmean(v), 1)] for m, v in sorted(months.items())]
    high = sum(x["systolic"] >= 130 or x["diastolic"] >= 80 for x in bp)
    assert high == 1 and f"{high} of {len(bp)} readings was at or above 130 systolic or 80 diastolic" in bullet(body, "Blood pressure.")
    assert row(body, "Sleep a night")[2] == f"{r['sleep']['current']['sleep_hours']:.1f} h"


def _workouts(a, b):
    with session_scope() as s:
        return queries.workouts(s, a, b)


def test_supplied_inputs_appear_as_given(db):
    sample.seed_all()
    doc = make({**sample.INPUTS, "summary": "Written for this visit.", "source": "mcp",
                "findings": [{"section": "meals", "text": "Dinners were late in September."}, {"section": "symptoms", "text": "Worse after travel."}]})
    assert doc["summary"]["paragraph"] == "Written for this visit."
    assert bullet(section(doc, "meals"), "Added with Claude.") == "Dinners were late in September."
    assert "Worse after travel." in words(section(doc, "symptoms"))
    assert "Dry mouth on most mornings" in words(section(doc, "symptoms"))
    q = next(b for b in section(doc, "questions")["blocks"])
    assert [(g["topic"], len(g["items"])) for g in q["groups"]] == [("Sample medicine", 2), ("Sleep", 1), ("", 1)]
    assert section(doc, "labs_to_request")["blocks"][-1]["items"] == ["A1c", "Lipid panel", "Vitamin D"]
    assert "not checked against the data" in words(section(doc, "sources"))
    assert "not checked" not in words(section(make(), "sources"))


NO_DIAGNOSIS = re.compile(r"\b(because|caused? by|due to|you (have|should)|diabetic|hypertension|suggests?|indicates?|likely|abnormal)\b", re.I)


def test_rules_make_no_claims_about_cause_or_diagnosis(db):
    sample.seed_all()
    doc = make({**sample.INPUTS, "questions": [], "symptoms": "", "goals": ""})
    text = json.dumps(doc["summary"]) + "\n".join(words(s) for s in doc["sections"])
    assert not NO_DIAGNOSIS.search(text), NO_DIAGNOSIS.search(text)
    assert doc["footer"].endswith("This report describes the data and is not a diagnosis.")


# ---------------------------------------------------------------- little or no data


def test_empty_account(db, tmp_path):
    doc = make({"visit_kind": "Primary care", "visit_date": "2026-10-01"})
    assert keys(doc) == ["sources"]
    assert doc["summary"]["bullets"] == [] and "no health data for these dates" in doc["summary"]["paragraph"]
    assert "glucose" in words(section(doc, "sources")).lower()
    text = pdf_text(pdf.render(doc), tmp_path)
    assert "Primary care visit report" in text and re.search(r"\b1 ?/ ?1\b", text)


def test_one_section_only(db, tmp_path):
    sample.seed_labs()
    doc = make({"visit_kind": "Primary care", "visit_date": "2026-10-01"})
    assert keys(doc) == ["labs", "sources"]
    assert "Hemoglobin A1c" in pdf_text(pdf.render(doc), tmp_path)


def test_too_little_glucose_says_so(db):
    with session_scope() as s:
        for h in range(48):
            s.add(GlucoseReading(ts=datetime(2026, 9, 1) + timedelta(hours=h), mg_dl=100 + h, device="t", source="t"))
    doc = make()
    sec = section(doc, "glucose")
    assert "2 of 90 days" in words(sec) and "too few to describe a pattern" in words(sec)
    assert not [b for b in sec["blocks"] if b["kind"] == "chart"]
    assert "too few" in next(b["text"] for b in doc["summary"]["bullets"] if b["label"].startswith("Glucose"))


def test_few_prior_days_are_not_compared(db):
    sample.seed_glucose(first=date(2026, 6, 30))  # three days before the period starts
    text = words(section(make({"visit_kind": "Primary care", "visit_date": "2026-10-01"}), "glucose"))
    assert "had readings on 3 days" in text and "higher than" not in text and "lower than" not in text


def test_period_ends_at_the_visit_or_today(db):
    assert make(today=date(2026, 9, 15))["period"] == {"start": "2026-06-18", "end": "2026-09-15", "days": 90,
                                                       "prior_start": "2026-03-20", "prior_end": "2026-06-17"}
    assert make(today=TODAY)["period"]["end"] == "2026-10-01"


def test_trailing_gap_is_shown(db):
    sample.seed_glucose()
    with session_scope() as s:
        for k in range(8):
            s.add(MedicationDose(ts=datetime(2026, 6, 1, 8) + timedelta(days=7 * k), drug="examplemed", dose_mg=1, note="", source="web"))
    sec = section(make(), "medication")
    assert chart(sec, "weekly_glucose")["bands"][0] == {"from": "2026-07-20", "to": "2026-09-30", "label": "No doses logged, 72 days"}
    assert "Jul 20, 2026, 72 days before the end of this report" in words(sec)


def test_daily_drug_gets_no_gaps_or_markers(db):
    sample.seed_glucose(first=date(2026, 7, 1))
    with session_scope() as s:
        for k in [*range(20), *range(45, 60)]:
            s.add(MedicationDose(ts=datetime(2026, 7, 5, 8) + timedelta(days=k), drug="dailymed", dose_mg=1, note="", source="web"))
    doc = make()
    sec = section(doc, "medication")
    assert not [b for b in sec["blocks"] if b["kind"] == "chart"] and "gap" not in words(sec).lower()
    assert chart(section(doc, "glucose"), "weekly_glucose")["bands"] == []


# ---------------------------------------------------------------- the PDF


def test_pdf_is_the_same_every_time_and_has_every_section(db, tmp_path):
    sample.seed_all()
    a, b = pdf.render(make()), pdf.render(make())
    assert a == b and a.startswith(b"%PDF")
    text = pdf_text(a, tmp_path)
    for s in make()["sections"]:
        assert s["title"] in text, s["title"]
    pages = text.count("\f")
    assert all(re.search(rf"\b{n} ?/ ?{pages}\b", text) for n in range(1, pages + 1))
    fonts = subprocess.run(["pdffonts", str(tmp_path / "r.pdf")], capture_output=True, text=True, check=True).stdout
    assert "SourceSerif" in fonts and all(line.split()[-5] == "yes" for line in fonts.splitlines()[2:])  # all embedded


def test_layout_has_no_stranded_headings_split_tables_or_half_empty_pages(db):
    sample.seed_all()
    pages = pdf.layout(make())
    for i, page in enumerate(pages):
        assert page[-1].atom.keep_with_next is False, f"page {i + 1} ends with a heading"
        if i < len(pages) - 1:
            assert page[-1].bottom <= pdf.BODY_HEIGHT * 0.5 + pdf.MARGIN, f"page {i + 1} is more than half empty"
    tables = [p.atom for page in pages for p in page if isinstance(p.atom, pdf.TableAtom)]
    assert tables and not any(t.continued for t in tables)


def test_long_tables_repeat_their_header(db):
    with session_scope() as s:
        for i in range(120):
            s.add(LabResult(collected=date(2026, 9, 1), test="P", analyte=f"Made up test {i:03d}", value=str(i), value_num=i, units="U/L"))
    pages = pdf.layout(make())
    parts = [p.atom for page in pages for p in page if isinstance(p.atom, pdf.TableAtom)]
    assert len(parts) > 2 and all(t.columns == parts[0].columns for t in parts)
    assert sum(len(t.rows) for t in parts) == 120


def test_very_long_text_and_odd_characters(db, tmp_path):
    long = {"visit_kind": "X" * 60, "visit_date": "2026-10-01", "symptoms": ("word " * 800)[:4000], "goals": "W" * 2000,
            "summary": "line\n" * 400, "questions": [{"topic": "T" * 80, "text": "q" * 500}] * 40, "labs_to_request": ["L" * 120] * 40,
            "findings": [{"section": "glucose", "text": "日本語 😀 עברית " * 60}] * 12}
    data = pdf.render(make(long))
    text = pdf_text(data, tmp_path)
    assert text.count("word") == 800 and text.replace("\n", "").replace(" ", "").count("q") >= 500 * 40
    assert len(data) < 2_000_000


HOSTILE = '<img src="file:///etc/passwd"/><script>alert(1)</script> & <b>bold</b> {{ 7*7 }} &lt;i&gt;'


def test_hostile_text_is_only_text(db, tmp_path, monkeypatch):
    sample.seed_labs()
    from tests.conftest import set_profile

    set_profile(name=HOSTILE)
    with session_scope() as s:
        s.add(LabResult(collected=date(2026, 9, 1), test="P", analyte="<para><img src='x'/>", value="<b>1</b>", units="&amp;", ref_range="<5"))
    doc = make({"visit_kind": "<b>Eye</b>", "visit_date": "2026-10-01", "symptoms": HOSTILE, "goals": HOSTILE, "summary": HOSTILE,
                "questions": [{"topic": HOSTILE[:80], "text": HOSTILE}], "labs_to_request": [HOSTILE],
                "findings": [{"section": "labs", "text": HOSTILE}]})
    data = pdf.render(doc)
    assert b"/Image" not in data.replace(b"/ImageB", b"").replace(b"/ImageC", b"").replace(b"/ImageI", b"")
    text = pdf_text(data, tmp_path)
    assert text.count("<script>alert(1)</script>") >= 5 and "{{ 7*7 }}" in text and "&lt;i&gt;" in text


# ---------------------------------------------------------------- storage, export, deletion, SQL


def _other() -> int:
    return accounts.create("other@example.com", "another long passphrase", name="Other Person").id


def test_reports_are_stored_per_user_exported_and_deleted(db, tmp_path):
    other = _other()
    with session_scope() as s:
        mine = reports.create(s, ReportIn(**sample.INPUTS), source="web")
    with tenancy.as_user(other):
        with session_scope() as s:
            theirs = reports.create(s, ReportIn(**{**sample.INPUTS, "visit_kind": "Cardiology"}), source="web")
            assert [r["visit_kind"] for r in reports.listing(s)] == ["Cardiology"]
            assert reports.get(s, mine["id"]) is None and reports.delete(s, mine["id"]) is False
            assert reports.update(s, mine["id"], {"goals": "stolen"}) is None
    with session_scope() as s:
        assert reports.get(s, mine["id"])["goals"] == sample.INPUTS["goals"]

    accounts.export_zip(other, str(tmp_path / "x.zip"))
    with zipfile.ZipFile(tmp_path / "x.zip") as zf:
        rows = list(csv.DictReader(io.StringIO(zf.read("visit_reports.csv").decode())))
    assert [r["visit_kind"] for r in rows] == ["Cardiology"] and int(rows[0]["id"]) == theirs["id"]
    assert accounts.delete_account(other)["rows"]["visit_reports"] == 1
    with session_scope() as s:
        assert [r.id for r in s.scalars(select(VisitReport))] == [mine["id"]]


def test_update_changes_only_what_is_sent(db):
    with session_scope() as s:
        r = reports.create(s, ReportIn(**sample.INPUTS), source="app")
        u = reports.update(s, r["id"], {"goals": " New goal ", "days": 30})
    assert u["goals"] == "New goal" and u["days"] == 30 and u["questions"] == r["questions"] and u["source"] == "app"
    with session_scope() as s, pytest.raises(ValidationError):
        reports.update(s, r["id"], {"days": 1})


def test_number_of_reports_is_limited(db, monkeypatch):
    monkeypatch.setattr(reports, "MAX_REPORTS", 2)
    with session_scope() as s:
        for _ in range(2):
            reports.create(s, ReportIn(**sample.INPUTS), source="web")
        with pytest.raises(reports.ReportError, match="Delete an earlier report"):
            reports.create(s, ReportIn(**sample.INPUTS), source="web")


def test_run_sql_sees_only_my_reports(db):
    from healthsync.mcp_server.app import run_readonly_sql

    with tenancy.as_user(_other()), session_scope() as s:
        reports.create(s, ReportIn(**{**sample.INPUTS, "visit_kind": "Cardiology"}), source="web")
    with session_scope() as s:
        reports.create(s, ReportIn(**sample.INPUTS), source="web")
    out = run_readonly_sql("SELECT visit_kind, days FROM visit_reports")
    assert out["rows"] == [{"visit_kind": "Endocrinology", "days": 90}]


# ---------------------------------------------------------------- the API


def test_api_round_trip(web):
    sample.seed_labs()
    h = _h(_token(1)["access"])
    made = web.post("/api/v1/visit-reports", json=sample.INPUTS, headers=h)
    assert made.status_code == 201, made.json
    rid = made.json["id"]
    assert made.json["title"] == "Endocrinology visit report, Oct 1, 2026" and made.json["source"] == "app"
    assert [r["id"] for r in web.get("/api/v1/visit-reports", headers=h).json] == [rid]
    full = web.get(f"/api/v1/visit-reports/{rid}", headers=h).json
    assert full["questions"] == sample.INPUTS["questions"] and [s["key"] for s in full["content"]["sections"]][0] == "labs"
    assert "panels" not in json.dumps(full["content"])  # charts are in the PDF; the content has their findings
    changed = web.patch(f"/api/v1/visit-reports/{rid}", json={"days": 30}, headers=h)
    assert changed.status_code == 200 and changed.json["days"] == 30 and changed.json["goals"] == sample.INPUTS["goals"]
    got = web.get(f"/api/v1/visit-reports/{rid}/pdf", headers=h)
    assert got.mimetype == "application/pdf" and got.data.startswith(b"%PDF")
    assert got.headers["Content-Disposition"] == "attachment; filename=visit-report-2026-10-01.pdf" and got.headers["Cache-Control"] == "no-store"
    assert web.post("/api/v1/visit-reports", json={**sample.INPUTS, "days": 2}, headers=h).status_code == 400
    assert web.patch(f"/api/v1/visit-reports/{rid}", json={"days": None}, headers=h).status_code == 400
    assert web.delete(f"/api/v1/visit-reports/{rid}", headers=h).status_code == 200
    assert web.get(f"/api/v1/visit-reports/{rid}", headers=h).status_code == 404


def test_api_hides_other_peoples_reports(web):
    with session_scope() as s:
        rid = reports.create(s, ReportIn(**sample.INPUTS), source="web")["id"]
    theirs = _h(_token(_other())["access"])
    path = f"/api/v1/visit-reports/{rid}"
    for r in (web.get(path, headers=theirs), web.get(path + "/pdf", headers=theirs), web.delete(path, headers=theirs),
              web.patch(path, json={"goals": "x"}, headers=theirs), web.get("/api/v1/visit-reports/abc/pdf", headers=theirs),
              web.get("/api/v1/visit-reports/99999999999999999999", headers=theirs)):
        assert r.status_code == 404 and r.json["error"]["code"] == "not_found"
    assert web.get("/api/v1/visit-reports", headers=theirs).json == []
    assert web.get(path + "/pdf").status_code == 401


# ---------------------------------------------------------------- the website


def _csrf(page: str) -> str:
    return re.search(r'name=csrf value="([^"]+)"', page).group(1)


def test_website_make_preview_download_change_delete(web, tmp_path):
    assert web.get("/visit-reports").status_code == 302 and web.get("/visit-reports/1.pdf").status_code == 302
    login(web)
    page = web.get("/visit-reports").text
    assert "Make a report" in page and 'href="/visit-reports"' in web.get("/readout").text
    form = {"csrf": _csrf(page), "visit_kind": "Endocrinology", "visit_date": "2026-10-01", "days": "90", "symptoms": "<script>x</script>",
            "goals": "A goal", "questions": "Sleep:\nWhy?\nHow?", "labs_to_request": "A1c\nLipid panel"}
    assert web.post("/visit-reports", data={k: v for k, v in form.items() if k != "csrf"}).status_code == 400
    made = web.post("/visit-reports", data=form)
    assert made.status_code == 302
    path = made.headers["Location"]
    shown = web.get(path).text
    assert "<script>x</script>" not in shown and "&lt;script&gt;x" in shown and f'src="{path}.pdf"' in shown and "Sleep:\nWhy?" in shown
    got = web.get(path + ".pdf")
    assert got.mimetype == "application/pdf" and got.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert got.headers["Content-Disposition"].startswith("inline") and web.get(path).headers["X-Frame-Options"] == "DENY"
    down = web.get(path + ".pdf?download=1")
    assert down.headers["Content-Disposition"].startswith("attachment") and down.data == got.data
    rid = int(path.rsplit("/", 1)[1])
    api = web.get(f"/api/v1/visit-reports/{rid}/pdf", headers=_h(_token(1)["access"]))
    assert api.data == got.data  # every copy is identical
    assert web.post(path, data={**form, "goals": "Another goal"}).status_code == 302 and "Another goal" in web.get(path).text
    bad = web.post(path, data={**form, "visit_kind": "", "goals": "Another goal"}).text
    assert "Say what kind of visit it is" in bad and "Another goal" in bad
    assert web.post(path + "/delete", data={"csrf": form["csrf"]}).status_code == 302 and web.get(path).status_code == 404


def test_website_keeps_what_was_typed_when_it_is_refused(web):
    login(web)
    page = web.get("/visit-reports").text
    r = web.post("/visit-reports", data={"csrf": _csrf(page), "visit_kind": "", "visit_date": "2026-10-01", "days": "90", "goals": "Keep me"})
    assert r.status_code == 400 and "Keep me" in r.text and "Say what kind of visit it is" in r.text


def test_website_hides_other_peoples_reports(web):
    with tenancy.as_user(_other()), session_scope() as s:
        rid = reports.create(s, ReportIn(**sample.INPUTS), source="web")["id"]
    login(web)
    page = web.get("/visit-reports").text
    assert "Oct 1, 2026" not in page
    token = {"csrf": _csrf(page)}
    assert web.get(f"/visit-reports/{rid}").status_code == 404 and web.get(f"/visit-reports/{rid}.pdf").status_code == 404
    assert web.post(f"/visit-reports/{rid}", data=token).status_code == 404
    assert web.post(f"/visit-reports/{rid}/delete", data=token).status_code == 404


# ---------------------------------------------------------------- Claude (MCP)


def _call(server, **args) -> dict:
    return json.loads(asyncio.run(server.call_tool("make_visit_report", args)).content[0].text)


def test_mcp_makes_and_revises_a_report(web):
    from healthsync.mcp_server.app import build_server, instructions

    sample.seed_labs()
    server = build_server()
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "make_visit_report")
    assert tool.annotations.read_only_hint is False and tool.annotations.destructive_hint is False
    assert "make_visit_report" in instructions() and "diagnos" in tool.description and "Ask" in tool.description
    out = _call(server, visit_kind="Endocrinology", visit_date="2026-10-01", goals="A plan", summary="Claude wrote this. <b>",
                questions=[{"topic": "Sleep", "text": "Why?"}], findings=[{"section": "labs", "text": "Note."}], labs_to_request=["A1c"])
    rid = out["id"]
    assert out["pdf_url"] == f"https://health.test/visit-reports/{rid}.pdf" and "sign in" in out["how_to_open"].lower()
    assert out["content"]["summary"]["paragraph"] == "Claude wrote this. <b>"
    anonymous = web.get(f"/visit-reports/{rid}.pdf")
    assert anonymous.status_code == 302 and "/login" in anonymous.headers["Location"]
    login(web)
    assert web.get(f"/visit-reports/{rid}.pdf").data.startswith(b"%PDF")

    again = _call(server, report_id=rid, goals="Another plan")
    assert again["id"] == rid and again["content"]["summary"]["wants"]["text"] == "Another plan"
    assert again["content"]["summary"]["paragraph"] == "Claude wrote this. <b>"
    assert "error" in _call(server, report_id=999, goals="x")
    assert "visit_kind" in _call(server, visit_date="2026-10-01")["error"]
    assert "error" in _call(server, visit_kind="Eye", visit_date="2026-10-01", days=3)


def test_mcp_report_belongs_to_the_signed_in_user(db):
    from healthsync.mcp_server.app import build_server

    other = _other()
    server = build_server()
    rid = _call(server, visit_kind="Endocrinology", visit_date="2026-10-01")["id"]
    with tenancy.as_user(other):
        assert "error" in _call(server, report_id=rid, goals="x")
    with session_scope() as s:
        assert reports.get(s, rid)["source"] == "mcp"


def test_migration_and_models_agree():
    assert issubclass(VisitReport, models.UserOwned)
