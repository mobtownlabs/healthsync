"""Chart tabs, icons and meal grouping."""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from healthsync import charts, config, meal_tags
from healthsync.db.models import FoodGroup, GlucoseReading, HealthEvent, LabResult, MedicationDose, session_scope
from healthsync.db.upsert import upsert_raw
from tests.test_web import PASS, web  # noqa: F401  (fixture)

START = datetime(2026, 9, 7)


def _seed():
    with session_scope() as s:
        for i in range(14 * 288):  # two weeks of 5-minute readings
            ts = START + timedelta(minutes=5 * i)
            s.add(GlucoseReading(ts=ts, mg_dl=100 + 20 * ((ts.hour % 12) / 12), device="stelo", source="clarity_csv"))
        meals = [
            (START + timedelta(days=d, hours=h), desc, carbs, tags)
            for d in range(0, 12, 2)
            for h, desc, carbs, tags in [
                (8, "Toast, banana, coffee", 40, ["toast"]),
                (19, "Rice bowl with beans", 60, ["rice bowl"]),
            ]
        ] + [(START + timedelta(days=1, hours=12), "Rye crackers", 20, ["rye crackers"])]
        for ts, desc, carbs, tags in meals:
            s.add(HealthEvent(ts=ts, kind="meal", detail=desc, carbs_g=carbs, source="clarity_csv", food_tags=tags))
        for k in range(6):
            s.add(MedicationDose(ts=datetime(2026, 7, 1) + timedelta(days=10 * k + (30 if k >= 4 else 0)), drug="examplemed", dose_mg=5, note="", source="web"))
        s.add(FoodGroup(tag="toast", group_name="Breads"))
        s.add(FoodGroup(tag="rye crackers", group_name="Breads"))
        s.add(FoodGroup(tag="rice bowl", group_name="Grain bowls"))
        s.add(LabResult(collected=date(2025, 12, 1), test="Panel", analyte="Hemoglobin A1c", value="5.7", value_num=5.7, units="%", ref_range="<5.7", ordering_doctor="", source="csv"))
        s.add(LabResult(collected=date(2026, 7, 9), test="Panel", analyte="Hemoglobin A1c", value="5.4", value_num=5.4, units="%", ref_range="<5.7", ordering_doctor="", source="csv"))
    with session_scope() as s:
        upsert_raw(s, [
            {"source": "garmin", "kind": "weight_range", "record_id": f"weight_range:{i}", "day": date(2026, 9, 1 + i), "payload": {"weight": 70000.0 + 100 * i}}
            for i in range(3)
        ] + [
            {"source": "oura", "kind": "sleep", "record_id": f"s{i}", "day": date(2026, 9, 7) + timedelta(days=i),
             "payload": {"type": "long_sleep", "total_sleep_duration": 25200, "average_hrv": 30 + i, "lowest_heart_rate": 54}}
            for i in range(10)
        ])


def test_tabs_build_from_data(db):
    _seed()
    with session_scope() as s:
        g = charts.build(s, "glucose")
        m = charts.build(s, "meals")
        b = charts.build(s, "body")
        lab = charts.build(s, "labs")
    assert [c["id"] for c in g] == ["glucose-tiles", "glucose-by-hour", "glucose-weekly", "glucose-tir-daily"]
    by_hour = g[1]
    assert len(by_hour["series"][0]["points"]) == 24 and by_hour["refs"][0]["y"] == 145
    assert g[2]["spans"] and g[2]["spans"][0]["label"] == "No examplemed doses"
    rise = next(c for c in m if c["id"] == "rise-by-food")
    tiers = [(r["level"], r["label"], r["few"]) for r in rise["rows"]]
    groups = [t for t in tiers if t[0] == 0]
    assert {g[1] for g in groups} == {"Breads", "Grain bowls"}
    breads = tiers.index((0, "Breads", False))
    assert tiers[breads + 1] == (1, "Toast", False) and tiers[breads + 2] == (1, "Rye crackers", True)  # small sample last, marked
    assert rise["ref"]["value"] is not None and rise["table"]["columns"] == ["Group", "Food", "Median rise", "Meals"]
    assert next(c for c in m if c["id"] == "meal-slots")["rows"][0]["label"] == "Breakfast"
    assert {c["id"] for c in b} >= {"weight", "resting-hr", "hrv", "sleep"}
    assert [c["type"] for c in lab] == ["heading", "line"] and lab[0]["title"] == "Glucose and insulin"
    assert lab[1]["id"] == "lab-hemoglobin-a1c" and [z["label"] for z in lab[1]["zones"]] == ["Normal", "Prediabetes", "Diabetes"]
    assert lab[1]["zone_source"].startswith("ADA") and lab[1]["refs"] == []
    json.dumps(g + m + b + lab)  # everything is JSON-serializable


def test_ref_lines():
    assert charts._ref_lines("65-99") == [{"y": 65.0, "label": "low end 65"}, {"y": 99.0, "label": "high end 99"}]
    assert charts._ref_lines(">=40") == [{"y": 40.0, "label": "40 or more"}]
    assert charts._ref_lines("") == []


def test_chart_pages_and_icons(web):  # noqa: F811
    assert web.get("/favicon.ico").status_code == 200
    assert web.get("/apple-touch-icon.png").headers["Content-Type"] == "image/png"
    assert web.get("/charts/glucose").status_code == 302  # login required
    web.post("/login", data={"passphrase": PASS})
    _seed()
    for tab in charts.TABS:
        r = web.get(f"/charts/{tab}")
        assert r.status_code == 200 and b'id=chart-data' in r.data and b"charts.js" in r.data
    assert web.get("/charts/nope").status_code == 404
    assert b"favicon.svg" in web.get("/").data


class FakeClient:
    def __init__(self, reply, stop="end_turn"):
        self.calls = []
        self.reply, self.stop = reply, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        prompt = kw["messages"][0]["content"]
        if "Food tags to assign" in prompt:
            tags = prompt.split("Food tags to assign, one per line:\n")[1].split("\n")
            text = json.dumps({"tags": [{"tag": t, "group": "test group"} for t in tags if t]})
            return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="text", text=text)])
        ids = [int(line.split(":")[0]) for line in prompt.split("\n") if line[:1].isdigit()]
        text = json.dumps({"meals": [{"id": i, "tags": self.reply} for i in ids]})
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="text", text=text)])


def test_meal_tagging(db):
    with session_scope() as s:
        s.add(HealthEvent(ts=START, kind="meal", detail="Eggs and  rye toast", source="clarity_pdf", food_tags=["eggs and toast"]))
        s.add(HealthEvent(ts=START + timedelta(hours=5), kind="meal", detail="Chicken wrap", source="clarity_pdf"))
        s.add(HealthEvent(ts=START + timedelta(hours=9), kind="meal", detail="", source="clarity_csv"))
    client = FakeClient([" Chicken Wrap ", "x", "y", "z"])
    with session_scope() as s:
        assert meal_tags.tag_meals(s, client=client) == {"tagged": 1, "pending": 0, "grouped": 4}
    sent = client.calls[0]
    assert "eggs and toast" in sent["messages"][0]["content"]  # existing vocabulary offered
    assert "Chicken wrap" in sent["messages"][0]["content"] and "2026" not in sent["messages"][0]["content"]
    assert sent["fallbacks"] == "default" and sent["output_config"]["format"]["type"] == "json_schema"
    with session_scope() as s:
        tags = {e.detail: e.food_tags for e in s.query(HealthEvent)}
    assert tags["Chicken wrap"] == ["chicken wrap", "x", "y"]
    with session_scope() as s:
        assert meal_tags.tag_meals(s, client=client) == {"tagged": 0, "pending": 0, "grouped": 0}  # nothing left to do
        groups = {g.tag: g.group_name for g in s.query(FoodGroup)}
    assert len(client.calls) == 2  # one tagging call, one grouping call
    assert groups == {"chicken wrap": "Test group", "x": "Test group", "y": "Test group", "eggs and toast": "Test group"}
    with session_scope() as s:
        meal_tags.reset(s)
    with session_scope() as s:
        assert s.query(FoodGroup).count() == 0 and all(e.food_tags is None for e in s.query(HealthEvent))
        assert meal_tags.tag_meals(s, client=client)["tagged"] == 2  # both described meals tagged again
    with session_scope() as s:
        # A JSON null written by older code still counts as untagged.
        s.execute(HealthEvent.__table__.update().values(food_tags=sa.text("'null'")))
    with session_scope() as s:
        assert meal_tags.tag_meals(s, client=client)["tagged"] == 2


def test_meal_tagging_refusal_and_missing_key(db, monkeypatch):
    with session_scope() as s:
        s.add(HealthEvent(ts=START, kind="meal", detail="Soup", source="clarity_pdf"))
    with session_scope() as s, pytest.raises(RuntimeError, match="declined"):
        meal_tags.tag_meals(s, client=FakeClient(["soup"], stop="refusal"))
    monkeypatch.setenv("HEALTHSYNC_ANTHROPIC_API_KEY", "")
    config.get_settings.cache_clear()
    with session_scope() as s:
        r = meal_tags.tag_meals(s)
    assert r["pending"] == 1 and "No Claude API key" in r["skipped"]
