"""Chart tabs, icons and meal grouping."""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from healthsync import charts, config, meal_tags
from healthsync.db.models import FoodGroup, GlucoseReading, HealthEvent, LabResult, MedicationDose, session_scope
from healthsync.db.upsert import upsert_raw
from tests.test_web import login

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
    assert [c["id"] for c in g] == ["glucose-tiles", "glucose-by-hour", "glucose-weekly", "glucose-overnight", "glucose-tir-daily"]
    by_hour = g[1]
    assert len(by_hour["series"][0]["points"]) == 24
    assert {"label": "Healthy range", "min": 70, "max": 140, "level": "good"} in by_hour["zones"] and "Stelo" in by_hour["zone_source"]
    assert all(t["status"] for t in g[0]["tiles"])  # each tile names its zone
    assert g[3]["zones"] and g[4]["zones"] and "70 to 140" in g[4]["subtitle"]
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
    login(web)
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
    assert r["pending"] == 1 and "No Anthropic API key" in r["skipped"]


def test_body_zones_follow_age_sex_and_height(db, monkeypatch):
    from healthsync.body_references import zones_for

    monkeypatch.setenv("HEALTHSYNC_SEX", "male")
    monkeypatch.setenv("HEALTHSYNC_BIRTH_DATE", (date.today().replace(year=date.today().year - 47)).isoformat())
    monkeypatch.setenv("HEALTHSYNC_HEIGHT_CM", str(66 * 2.54))
    config.get_settings.cache_clear()
    st = config.get_settings()
    assert st.age == 47
    weight = zones_for("weight_lb", st)
    healthy = next(z for z in weight["zones"] if z["label"] == "Healthy weight")
    assert (healthy["min"], healthy["max"]) == (114.6, 154.9)  # BMI 18.5 and 25 at 5 ft 6 in
    vo2 = zones_for("vo2max", st)
    assert [z.get("min") for z in vo2["zones"]] == [None, 38.5, 42.4, 46.4, 52.5] and "40 to 49" in vo2["note"]
    assert zones_for("sleep_hours", st)["zones"][2] == {"label": "Recommended", "min": 7, "max": 9.5, "level": "good"}
    monkeypatch.setenv("HEALTHSYNC_SEX", "")
    monkeypatch.setenv("HEALTHSYNC_HEIGHT_CM", "0")
    config.get_settings.cache_clear()
    assert zones_for("vo2max", config.get_settings()) is None and zones_for("weight_lb", config.get_settings()) is None


def test_blood_pressure_tool_and_charts(db):
    from healthsync import vitals

    readings = [
        {"when": "2026-11-20T07:30", "systolic": 124, "diastolic": 79, "pulse": 56, "source": "garmin_bpm"},
        {"when": "2026-11-21T07:31", "systolic": 131, "diastolic": 84},
        {"when": "2026-11-21T07:31", "systolic": 130, "diastolic": 83},  # same time
        {"when": "2026-11-22T07:30", "systolic": 70, "diastolic": 90},  # diastolic above systolic
    ]
    with session_scope() as s:
        dry = vitals.add_readings(s, readings, dry_run=True)
    assert (dry["added"], [r["row"] for r in dry["rejected"]]) == (2, [2, 3])
    with session_scope() as s:
        assert vitals.add_readings(s, readings)["added"] == 2
    with session_scope() as s:
        again = vitals.add_readings(s, readings[:1])
        body = charts.build(s, "body")
    assert (again["added"], again["already_stored"]) == (0, 1)
    sysc = next(c for c in body if c.get("id") == "bp-systolic")
    assert [p[1] for p in sysc["series"][0]["points"]] == [124, 131] and sysc["zones"][1]["label"] == "Normal"
    assert any(c.get("title") == "Blood pressure" for c in body if c["type"] == "heading")


def test_heart_zones_by_age_and_sex(monkeypatch):
    from healthsync.body_references import zones_for

    monkeypatch.setenv("HEALTHSYNC_SEX", "male")
    monkeypatch.setenv("HEALTHSYNC_BIRTH_DATE", (date.today().replace(year=date.today().year - 47)).isoformat())
    config.get_settings.cache_clear()
    st = config.get_settings()
    hr = zones_for("lowest_hr", st)
    assert [z.get("max") for z in hr["zones"]] == [40, 61, 70, 85, None]
    hrv = zones_for("hrv", st)
    assert [z.get("max") for z in hrv["zones"]] == [12, 17, 25, None] and "40s" in hrv["note"]
    for metric in ("bmi", "body_fat_pct", "sleep_hours", "training_hours", "systolic", "diastolic", "glucose_level",
                   "mean_glucose", "gmi", "tir_pct", "cv_pct", "overnight_median"):
        zones = zones_for(metric, st)["zones"]
        assert zones[0].get("min") is None and zones[-1].get("max") is None, metric
        assert all(a["max"] == b["min"] for a, b in zip(zones, zones[1:], strict=False)), metric


def test_garmin_bp_collector_with_fake_client(db):
    from healthsync.collectors import garmin_bp
    from healthsync.db.models import BloodPressure

    class Store:
        def __init__(self):
            self.d = {"garmin_connect": {"tokens": '{"di_token": "old"}'}}

        def load(self, n):
            return self.d.get(n)

        def save(self, n, t):
            self.d[n] = t

    calls = []

    class FakeGarmin:
        def __init__(self):
            self.client = SimpleNamespace(dumps=lambda: '{"di_token": "new"}')

        def login(self, tokens):
            calls.append(("login", tokens))

        def get_blood_pressure(self, s, e):
            calls.append((s, e))
            return {"measurementSummaries": [{"measurements": [
                {"systolic": 124, "diastolic": 79, "pulse": 56, "measurementTimestampLocal": f"{s}T07:30:00.0", "sourceType": "INDEX_BPM"},
                {"systolic": 131, "diastolic": 84, "pulse": None, "measurementTimestampLocal": f"{s}T21:10:00.0", "sourceType": "MANUAL"},
            ]}]}

    store = Store()
    with session_scope() as s:
        r = garmin_bp.sync(s, store, date(2026, 10, 1), date(2026, 11, 15), factory=FakeGarmin)
    assert calls[0] == ("login", '{"di_token": "old"}') and len(calls) == 3  # two 28-day windows
    assert r == {"blood_pressure": 4, "already_stored": 0}
    assert store.d["garmin_connect"] == {"tokens": '{"di_token": "new"}'}  # refreshed tokens saved back
    with session_scope() as s:
        rows = s.query(BloodPressure).order_by(BloodPressure.ts).all()
        assert [(r.systolic, r.source) for r in rows[:2]] == [(124, "garmin_bpm"), (131, "garmin_manual")]
    with session_scope() as s:
        assert garmin_bp.sync(s, store, date(2026, 10, 1), date(2026, 11, 15), factory=FakeGarmin)["already_stored"] == 4
    with session_scope() as s, pytest.raises(RuntimeError, match="Connections page"):
        garmin_bp.sync(s, Store.__new__(Store) if False else type("E", (), {"load": lambda self, n: None})(), date(2026, 10, 1), date(2026, 10, 2))


def test_steps_intensity_spo2_and_sleep_stage_charts(db):
    from healthsync import queries

    rows = []
    for i in range(14):
        d = date(2026, 11, 1) + timedelta(days=i)
        rows += [
            {"source": "garmin", "kind": "steps_daily", "record_id": f"st{i}", "day": d, "payload": {"calendarDate": d.isoformat(), "totalSteps": 8000 + 100 * i}},
            {"source": "garmin", "kind": "daily_summary", "record_id": f"ds{i}", "day": d, "payload": {"intensityMinutes": {"moderate": 20, "vigorous": 5}}},
            {"source": "oura", "kind": "daily_spo2", "record_id": f"o{i}", "day": d, "payload": {"spo2_percentage": {"average": 96.5}, "breathing_disturbance_index": 4}},
            {"source": "oura", "kind": "sleep", "record_id": f"sl{i}", "day": d, "payload": {"type": "long_sleep", "total_sleep_duration": 25200,
             "deep_sleep_duration": 3600, "rem_sleep_duration": 5400, "light_sleep_duration": 16200}},
        ]
    rows.append({"source": "oura", "kind": "sleep", "record_id": "nap", "day": date(2026, 11, 3),
                 "payload": {"type": "long_sleep", "total_sleep_duration": 3000, "deep_sleep_duration": 2000}})  # partial, skipped
    with session_scope() as s:
        upsert_raw(s, rows)
    with session_scope() as s:
        st = queries.sleep_stages(s, date(2026, 11, 1), date(2026, 11, 14))
        assert len(st) == 14 and st[0]["deep_pct"] == 14.3 and st[0]["rem_pct"] == 21.4 and st[0]["deep_min"] == 60
        assert queries.intensity_minutes(s, date(2026, 11, 1), date(2026, 11, 1))[0]["equivalent"] == 30
        body = charts.build(s, "body", ) if False else charts.body_tab(s, today=date(2026, 11, 14))
    ids = [c["id"] for c in body if c["type"] != "heading"]
    assert {"deep-sleep", "rem-sleep", "spo2", "bdi", "steps", "intensity"} <= set(ids)
    intensity = next(c for c in body if c.get("id") == "intensity")
    assert intensity["series"][0]["points"][0] == ["2026-11-01", 210.0]  # 7 days x (20 + 2 x 5)
    headings = [c["title"] for c in body if c["type"] == "heading"]
    assert headings.index("Sleep") < headings.index("Activity")


def test_sleep_oxygen_activity_zones(monkeypatch):
    from healthsync.body_references import zones_for

    monkeypatch.setenv("HEALTHSYNC_BIRTH_DATE", (date.today().replace(year=date.today().year - 47)).isoformat())
    config.get_settings.cache_clear()
    st = config.get_settings()
    assert [z.get("max") for z in zones_for("spo2", st)["zones"]] == [88, 90, 94, None]
    assert [z["label"] for z in zones_for("bdi", st)["zones"]] == ["Normal", "Mild", "Moderate", "Severe"]
    assert zones_for("deep_pct", st)["zones"][-1] == {"label": "Typical", "min": 13, "level": "good"}
    assert zones_for("steps", st)["zones"][-1]["min"] == 8000
    monkeypatch.setenv("HEALTHSYNC_BIRTH_DATE", (date.today().replace(year=date.today().year - 65)).isoformat())
    config.get_settings.cache_clear()
    assert zones_for("steps", config.get_settings())["zones"][-1]["min"] == 6000  # plateau from 60


class NutritionClient:
    """Fake Claude that estimates every meal as 500 kcal, 40 g carbs (or the logged count), in two foods."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        meals = []
        for line in kw["messages"][0]["content"].split("\n"):
            if not line[:1].isdigit():
                continue
            logged = line.split("logged carbs ")[1].split(" g")[0] if "logged carbs" in line else None
            meals.append({"id": int(line.split(":")[0]), "foods": [
                {"food": "Rice", "amount": "1 cup", "kcal": 300, "carbs_g": float(logged or 40), "protein_g": 5, "fat_g": 1, "fiber_g": 1},
                {"food": "Chicken", "amount": "4 oz", "kcal": 200, "carbs_g": 0, "protein_g": 25, "fat_g": 19, "fiber_g": 4}]})
        meals.append({"id": 999999, "foods": [{"food": "x", "amount": "", "kcal": 1, "carbs_g": 1, "protein_g": 1, "fat_g": 1, "fiber_g": 1}]})
        text = json.dumps({"meals": meals})
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


def _meal_week(s, day, n, carbs=None):
    for i in range(n):
        s.add(HealthEvent(ts=datetime.combine(day, datetime.min.time()) + timedelta(hours=8 + 4 * i), kind="meal",
                          detail=f"meal {i}", carbs_g=carbs, source="clarity_pdf"))


def test_nutrition_estimates_and_trends(db):
    from datetime import date

    from healthsync import queries

    with session_scope() as s:
        _meal_week(s, date(2026, 11, 1), 3, carbs=60)  # Sunday: 3 meals, carbs logged
        _meal_week(s, date(2026, 11, 2), 1)  # Monday: 1 meal, no carbs logged
        _meal_week(s, date(2026, 11, 8), 2)  # next Sunday: 2 meals
        s.add(HealthEvent(ts=datetime(2026, 11, 9, 9), kind="meal", detail="", source="clarity_csv"))  # no description
    client = NutritionClient()
    with session_scope() as s:
        assert meal_tags.estimate_nutrition(s, client=client) == {"estimated": 6}
    prompt = client.calls[0]["messages"][0]["content"]
    assert "logged carbs 60 g" in prompt and "2026" not in prompt  # no dates sent
    assert client.calls[0]["output_config"]["effort"] == "medium"
    with session_scope() as s:
        assert meal_tags.estimate_nutrition(s, client=client) == {"estimated": 0}  # nothing left
        weeks = queries.meal_trends(s, date(2026, 11, 1), date(2026, 11, 14), "week")
        days = queries.meal_trends(s, date(2026, 11, 1), date(2026, 11, 14), "day")
    assert [w["period_start"] for w in weeks] == ["2026-11-01", "2026-11-08"]
    w = weeks[0]
    assert (w["meals_logged"], w["days_logged"], w["meals_per_logged_day"]) == (4, 2, 2.0)
    assert w["kcal_per_logged_day"] == 1000.0  # 4 meals x 500 kcal over 2 logged days
    assert w["carbs_g_per_logged_day"] == (3 * 60 + 40) / 2  # logged carbs win over the estimate
    assert w["carb_share_of_kcal_pct"] == round(100 * 110 * 4 / 1000)
    assert weeks[1]["meals_logged"] == 3 and weeks[1]["kcal_per_logged_day"] == 500.0  # the undescribed meal adds no calories
    assert len(days) == 4 and days[0]["period_start"] == "2026-11-01"
    with pytest.raises(ValueError):
        queries.meal_trends(s, date(2026, 11, 1), date(2026, 11, 14), "year")


def test_meal_trend_charts(db):
    from datetime import date

    with session_scope() as s:
        for wk in range(3):
            day = date(2026, 11, 1) + timedelta(days=7 * wk)
            _meal_week(s, day, 2)
            for meal_hour in (8, 12):
                for minute in range(-15, 121, 5):
                    ts = datetime.combine(day, datetime.min.time()) + timedelta(hours=meal_hour, minutes=minute)
                    s.add(GlucoseReading(ts=ts, mg_dl=100 + max(0, min(minute, 60)) * (1 + wk) / 2, device="d", source="t"))
    with session_scope() as s:
        meal_tags.estimate_nutrition(s, client=NutritionClient())
        specs = {c["id"]: c for c in charts.meals_tab(s)}
    assert {"meal-trends", "meal-rise-weekly", "meal-over-140-weekly", "meal-kcal-weekly", "meal-carbs-weekly", "meal-count-weekly"} <= set(specs)
    rises = [p[1] for p in specs["meal-rise-weekly"]["series"][0]["points"]]
    assert rises == sorted(rises) and len(rises) == 3  # the fake rises grow each week
    assert "Estimated by Claude" in specs["meal-kcal-weekly"]["note"]
    assert specs["meal-over-140-weekly"]["y"]["max"] == 100


def test_weekly_charts_are_marked(db):
    with session_scope() as s:
        for d in range(21):
            day = datetime(2026, 11, 1) + timedelta(days=d)
            for h in range(0, 24, 2):
                s.add(GlucoseReading(ts=day + timedelta(hours=h), mg_dl=100, device="d", source="t"))
    with session_scope() as s:
        specs = {c["id"]: c for c in charts.build(s, "glucose")}
    assert specs["glucose-weekly"]["x"]["period"] == "week"
    assert "period" not in specs["glucose-tir-daily"]["x"]


def test_every_home_tile_names_a_chart_on_its_tab(db):
    """A tile keeps its tab link, which older app builds read, and names its chart, so the app and website
    scroll to it."""
    from healthsync import queries
    from tests import app_chart_fixtures

    app_chart_fixtures.seed()
    tabs = app_chart_fixtures.build_all()
    for h in queries.HIGHLIGHTS:
        assert "#" not in h["link"], h["key"]
        assert h["chart"] in {c.get("id") for c in tabs[h["link"].removeprefix("charts/")]}, h["key"]
    with session_scope() as s:
        tiles = queries.home_highlights(s)["metrics"]
    assert {t["key"]: t["chart"] for t in tiles}["hrv"] == "hrv"
