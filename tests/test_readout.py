"""The visit readout: the query sections, the MCP tool and the printable page. All data is made up."""

import asyncio
import json
from datetime import date, datetime, time, timedelta

from healthsync import queries, tenancy
from healthsync.db import models
from healthsync.db.models import (
    BloodPressure,
    GlucoseReading,
    HealthEvent,
    LabResult,
    MedicationDose,
    SyncState,
    session_scope,
)
from healthsync.db.upsert import upsert_raw
from tests.conftest import set_profile
from tests.test_web import login

END = date(2026, 9, 30)
START = END - timedelta(days=89)  # 2026-07-03
MEAL_DAYS = range(1, 13)  # twelve breakfasts in September, rising 10 mg/dL more each day


def _glucose(ts: datetime) -> float:
    after_breakfast = time(8, 15) <= ts.time() <= time(9, 45)
    return 110.0 + 10 * ts.day if ts.month == 9 and ts.day in MEAL_DAYS and after_breakfast else 110.0


def _seed():
    with session_scope() as s:
        t = datetime(2026, 9, 1)
        while t < datetime(2026, 10, 1):  # current period, every 15 minutes in September
            s.add(GlucoseReading(ts=t, mg_dl=_glucose(t), device="stelo", source="clarity_csv"))
            t += timedelta(minutes=15)
        for d in range(10):  # prior period, a flat 100
            for h in range(24):
                s.add(GlucoseReading(ts=datetime(2026, 6, 1 + d, h), mg_dl=100.0, device="stelo", source="clarity_csv"))
        for d in MEAL_DAYS:
            s.add(HealthEvent(ts=datetime(2026, 9, d, 8), kind="meal", detail=f"Test breakfast {d}", carbs_g=10.0 * d, source="clarity_csv"))
        for ts, sys_, dia in [(1, 118, 76), (2, 125, 78), (3, 135, 82), (4, 150, 95)]:
            s.add(BloodPressure(ts=datetime(2026, 8, ts, 7), systolic=sys_, diastolic=dia, pulse=60, source="manual"))
        weekly = [datetime(2026, 7, 6) + timedelta(days=7 * k) for k in range(4)] + [datetime(2026, 8, 31), datetime(2026, 9, 7)]
        for i, ts in enumerate(weekly):
            s.add(MedicationDose(ts=ts, drug="examplemed", dose_mg=2.5 if i < 3 else 5.0, note="", source="web"))
        s.add(LabResult(collected=date(2026, 1, 10), test="Panel", analyte="Hemoglobin A1c", value="5.9", value_num=5.9, units="%", ref_range="<5.7", flag="H"))
        s.add(LabResult(collected=date(2026, 9, 1), test="Panel", analyte="Hemoglobin A1c", value="5.6", value_num=5.6, units="%", ref_range="<5.7"))
        s.add(LabResult(collected=date(2026, 10, 15), test="Panel", analyte="Hemoglobin A1c", value="9.9", value_num=9.9, units="%"))  # after the end
        s.add(SyncState(source="oura", last_success=datetime(2026, 9, 30, 6), last_error="token expired"))
    with session_scope() as s:
        upsert_raw(s, [
            {"source": "garmin", "kind": "weight_range", "record_id": f"w{i}", "day": date(2026, 7, 10) + timedelta(days=20 * i),
             "payload": {"weight": 80000.0 - 1000 * i, "bodyFat": 25.0 - i}}
            for i in range(4)
        ] + [
            {"source": "oura", "kind": "sleep", "record_id": f"s{i}", "day": date(2026, 9, 1) + timedelta(days=i),
             "payload": {"type": "long_sleep", "total_sleep_duration": 27000, "average_hrv": 40, "lowest_heart_rate": 52}}
            for i in range(10)
        ] + [
            {"source": "oura", "kind": "sleep", "record_id": f"p{i}", "day": date(2026, 6, 1) + timedelta(days=i),
             "payload": {"type": "long_sleep", "total_sleep_duration": 25200, "average_hrv": 30, "lowest_heart_rate": 56}}
            for i in range(10)
        ] + [
            {"source": "garmin", "kind": "daily_summary", "record_id": f"d{i}", "day": date(2026, 9, 1) + timedelta(days=i),
             "payload": {"totalSteps": 8000, "restingHeartRate": 58, "intensityMinutes": {"moderate": 20, "vigorous": 5}}}
            for i in range(7)
        ])


def test_sections(db):
    set_profile(sex="female", birth_date="1980-01-01", height_cm=170, medications="ExampleMed, OtherMed")
    _seed()
    with session_scope() as s:
        r = queries.visit_readout(s, START, END)
    json.dumps(r)  # plain JSON all the way down
    assert r["period"] == {"start": "2026-07-03", "end": "2026-09-30", "days": 90, "prior_start": "2026-04-04", "prior_end": "2026-07-02"}
    assert r["profile"]["sex"] == "female" and r["profile"]["height_cm"] == 170 and "email" not in r["profile"]

    g = r["glucose"]
    assert g["has_data"] and g["current"]["readings"] == 30 * 96
    assert g["prior"]["mean_mg_dl"] == 100.0 and g["change"]["mean_mg_dl"] > 10
    assert g["coverage"] == {"days_with_readings": 30, "days_in_period": 90, "pct": 33}
    assert g["highest_hours"][0]["hour"] in (8, 9) and len(g["lowest_hours"]) == 3
    assert [w["period_start"] for w in g["weekly"]][0] == "2026-08-30"  # weeks start Sunday

    m = r["meals"]
    assert m["meals_logged"] == 12 and m["meals_with_glucose"] == 12
    assert [x["description"] for x in m["largest_rises"]][:2] == ["Test breakfast 12", "Test breakfast 11"]
    assert len(m["largest_rises"]) == 10 and [x["rise_mg_dl"] for x in m["gentlest"]] == [10.0, 20.0]
    assert m["note"] == queries.MEAL_TREND_NOTE and m["weekly"]

    w = r["weight"]
    assert w["weigh_ins"] == 4 and w["change"]["weight_lb"] < 0 and w["change"]["body_fat_pct"] == -3.0

    bp = r["blood_pressure"]
    assert bp["readings"] == 4 and bp["avg_systolic"] == 132.0
    assert [c["readings"] for c in bp["categories"]] == [1, 1, 1, 1]

    sl = r["sleep"]
    assert sl["current"]["hrv_ms_oura"] == 40.0 and sl["prior"]["hrv_ms_oura"] == 30.0 and sl["change"]["hrv_ms_oura"] == 10.0
    assert sl["current"]["resting_hr_bpm_garmin"] == 58.0

    a = r["activity"]
    assert a["current"]["avg_steps"] == 8000 and a["current"]["intensity_minutes_per_week"] == round(7 * 30 * 7 / 90)

    med = r["medications"]["drugs"][0]
    assert med["drug"] == "examplemed" and med["doses"] == 6 and med["usual_interval_days"] == 7
    assert [c["dose_mg"] for c in med["dose_mg_changes"]] == [2.5, 5.0]
    assert med["gaps"] == [{"from": "2026-07-27", "to": "2026-08-31", "days": 35}]
    assert r["medications"]["listed_without_doses"] == ["OtherMed"]

    lab = r["labs"]["results"][0]
    assert lab["analyte"] == "Hemoglobin A1c" and lab["latest"] == "5.6" and lab["previous"] == "5.9"  # not the later 9.9
    assert lab["direction"] == "down" and lab["in_period"] and lab["zone"].startswith("Normal")

    issues = {x["source"]: x["issue"] for x in r["data_gaps"]}
    assert "failed" in issues["Oura ring"] and "Garmin" not in issues  # Garmin data is stored, so it is connected
    assert "30 of 90 days" in " ".join(x["issue"] for x in r["data_gaps"] if x["source"] == "CGM glucose")
    assert r["notes"]


def test_empty(db):
    with session_scope() as s:
        r = queries.visit_readout(s, START, END)
    for key in ("glucose", "meals", "weight", "blood_pressure", "sleep", "activity", "medications", "labs"):
        assert r[key]["has_data"] is False, key
    issues = " ".join(x["issue"] for x in r["data_gaps"])
    assert "No glucose readings are stored" in issues and "No lab results stored" in issues and "Not connected" in issues
    json.dumps(r)


def test_other_users_data_stays_out(db):
    _seed()
    with tenancy.unscoped(), session_scope() as s:
        s.add(models.User(id=2, email="other@example.com", password_hash="!", name="Other"))
    with tenancy.as_user(2), session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 9, 2, 12), mg_dl=300.0, device="other", source="test"))
        s.add(LabResult(collected=date(2026, 9, 2), test="Panel", analyte="TSH", value="9.0", value_num=9.0, units="uIU/mL"))
        s.add(BloodPressure(ts=datetime(2026, 9, 2, 7), systolic=190, diastolic=110, source="manual"))
    with session_scope() as s:
        mine = queries.visit_readout(s, START, END)
    assert mine["glucose"]["current"]["max_mg_dl"] < 300
    assert [x["analyte"] for x in mine["labs"]["results"]] == ["Hemoglobin A1c"]
    assert mine["blood_pressure"]["readings"] == 4
    with tenancy.as_user(2), session_scope() as s:
        theirs = queries.visit_readout(s, START, END)
    assert theirs["glucose"]["current"]["readings"] == 1 and not theirs["meals"]["has_data"]
    assert [x["analyte"] for x in theirs["labs"]["results"]] == ["TSH"]


def test_mcp_tool(db):
    from healthsync.mcp_server.app import READ, build_server, instructions

    _seed()
    server = build_server()
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert tools["visit_readout"].annotations == READ
    assert "visit_readout" in instructions()
    result = asyncio.run(server.call_tool("visit_readout", {"days": 90, "end": "2026-09-30"}))
    data = json.loads(result.content[0].text)
    assert data["period"]["start"] == "2026-07-03" and data["glucose"]["has_data"]
    short = json.loads(asyncio.run(server.call_tool("visit_readout", {"days": 1, "end": "2026-09-30"})).content[0].text)
    assert short["period"]["days"] == 7  # clamped to at least a week


def test_page(web, monkeypatch):
    assert web.get("/readout").status_code == 302  # login required
    _seed()

    class Today(date):
        @classmethod
        def today(cls):
            return END

    monkeypatch.setattr("healthsync.web.readout_page.date", Today)
    login(web)
    page = web.get("/readout").text
    assert "Health data readout" in page and "Test Owner" in page and 'href="/readout"' in page
    assert "Largest glucose rises" in page and "Test breakfast 12" in page and "Stage 2 hypertension" in page
    assert "Hemoglobin A1c" in page and "@media print" in page and "What is missing" in page
    assert "90 days" in page and "Jul 3, 2026" in page
    assert "Jul 3, 2026" in web.get("/readout?days=120").text  # an unknown choice falls back to 90 days
    assert "Sep 1, 2026 to Sep 30, 2026" in web.get("/readout?days=30").text
