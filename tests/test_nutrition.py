"""The estimate kept for each meal, food by food, and what they add up to for each day."""

import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from healthsync import charts, meal_tags, meals, queries
from healthsync.config import get_settings
from healthsync.db.models import HealthEvent, session_scope
from tests.test_charts import NutritionClient
from tests.test_meals import FakeClient

DAY = date(2026, 12, 5)


def ts(hour, minute=0, day=5):
    return datetime(2026, 12, day, hour, minute)


def add(when, detail="Rice and chicken", carbs=None):
    with session_scope() as s:
        s.add(HealthEvent(ts=when, kind="meal", detail=detail, carbs_g=carbs, source="app"))


def estimate(client=None):
    with session_scope() as s:
        return meal_tags.estimate_nutrition(s, client=client or NutritionClient())


def only_meal() -> dict:
    with session_scope() as s:
        (m,) = queries.meal_responses(s, DAY, DAY, without_glucose=True)
        return m


class Says:
    """A fake Claude with one fixed list of foods for every meal."""

    def __init__(self, foods):
        self.foods = foods
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        ids = [int(x.split(":")[0]) for x in kw["messages"][0]["content"].split("\n") if x[:1].isdigit()]
        text = json.dumps({"meals": [{"id": i, "foods": self.foods} for i in ids]})
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


def food(**kw):
    return {"food": "Egg", "amount": "2", "kcal": 140, "carbs_g": 1, "protein_g": 12, "fat_g": 10, "fiber_g": 0, **kw}


@pytest.fixture
def with_key(monkeypatch):
    tags, food_client = FakeClient(["rice"]), NutritionClient()
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        create=lambda **c: (food_client if "nutrition" in c["system"] else tags).beta.messages.create(**c))))
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", lambda **kw: client)


def test_each_food_is_kept_and_the_meal_is_their_sum(db):
    add(ts(8))
    assert estimate() == {"estimated": 1}
    m = only_meal()
    assert [(f["food"], f["amount"], f["kcal"]) for f in m["est_foods"]] == [("Rice", "1 cup", 300), ("Chicken", "4 oz", 200)]
    assert (m["est_kcal"], m["est_carbs_g"], m["est_protein_g"], m["est_fat_g"], m["est_fiber_g"]) == (500, 40, 30, 20, 5)


@pytest.mark.parametrize("foods", [[], [food(kcal=-5)], [food(kcal=9000)], [food(fat_g="lots")], [food(), food(protein_g=None)],
                                   [food(kcal=900)] * 5])
def test_a_broken_estimate_is_not_kept(db, foods):
    add(ts(8))
    assert estimate(Says(foods)) == {"estimated": 0, "not_estimated": 1}
    assert only_meal()["est_kcal"] is None and only_meal()["est_foods"] == []


def test_one_failed_call_does_not_lose_the_others(db):
    for i in range(meal_tags.NUTRITION_BATCH * 2):
        add(ts(1 + i // 4, 15 * (i % 4)), f"meal {i}")

    class Half(NutritionClient):
        def create(self, **kw):
            if "meal 0" in kw["messages"][0]["content"]:
                raise RuntimeError("down")
            return super().create(**kw)

    assert estimate(Half()) == {"estimated": meal_tags.NUTRITION_BATCH, "not_estimated": meal_tags.NUTRITION_BATCH}

    class Down(NutritionClient):
        def create(self, **kw):
            raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        estimate(Down())


def test_a_day_adds_up_and_says_what_is_missing(db):
    add(ts(8))
    add(ts(12), carbs=70)
    add(ts(9, day=3))
    estimate()
    add(ts(19), "Cake")  # logged, with no estimate yet
    with session_scope() as s:
        days = queries.meal_days(s, date(2026, 12, 1), date(2026, 12, 6))
    assert days == [
        {"day": "2026-12-03", "meals": 1, "without_estimate": 0, "kcal": 500, "carbs_g": 40, "protein_g": 30, "fat_g": 20, "fiber_g": 5},
        {"day": "2026-12-05", "meals": 3, "without_estimate": 1, "kcal": 1000, "carbs_g": 110, "protein_g": 60, "fat_g": 40, "fiber_g": 10},
    ]


def test_a_day_with_no_estimates_has_no_totals(db):
    add(ts(8))
    with session_scope() as s:
        (day,) = queries.meal_days(s, DAY, DAY)
    assert day["kcal"] is None and day["fiber_g"] is None and day["without_estimate"] == 1


def test_logging_a_meal_answers_with_its_estimate_and_the_day(db, with_key):
    first = meals.log_and_group("Rice and chicken", ts(8), None, "app")
    assert first["message"] == (
        "Meal logged for Dec 05 08:00. Estimate: 500 calories, 40 g carbs, 30 g protein, 20 g fat, 5 g fiber. "
        "Total for Dec 05, 1 meal: 500 calories, 40 g carbs, 30 g protein, 20 g fat, 5 g fiber.")
    assert len(first["meal"]["est_foods"]) == 2
    second = meals.log_and_group("Rice and chicken", ts(12), None, "app")
    assert second["day"]["kcal"] == 1000 and "Total for Dec 05, 2 meals: 1,000 calories, 80 g carbs" in second["message"]


def test_the_totals_follow_a_change_and_a_delete(db, with_key):
    a = meals.log_and_group("Rice and chicken", ts(8), None, "app")["meal"]["id"]
    b = meals.log_and_group("More rice", ts(12), None, "app")["meal"]["id"]
    meals.change_and_group(a, when=ts(8, day=4))
    with session_scope() as s:
        assert [(d["day"], d["kcal"]) for d in queries.meal_days(s, date(2026, 12, 4), DAY)] == [("2026-12-04", 500), ("2026-12-05", 500)]
        meals.delete(s, b)
    with session_scope() as s:
        assert queries.meal_days(s, DAY, DAY) == []


def test_a_new_description_drops_the_old_foods(db):
    meal_id = meals.log_and_group("Rice and chicken", ts(8), None, "app")["meal"]["id"]
    estimate()
    with session_scope() as s:
        assert meals.change(s, meal_id, description="Soup").est_foods is None


def test_daily_charts_need_no_glucose(db):
    for d in (3, 4, 5):
        add(ts(8, day=d))
    estimate()
    with session_scope() as s:
        specs = {c["id"]: c for c in charts.meals_tab(s)}
    assert {"meal-days", *(f"meal-{n}-daily" for n in ("kcal", "carbs", "protein", "fat", "fiber"))} <= set(specs)
    assert specs["meal-kcal-daily"]["series"][0]["points"][-1] == ["2026-12-05", 500]
    assert specs["meal-fiber-daily"]["series"][0]["points"][0] == ["2026-12-03", 5]
    assert specs["meal-kcal-daily"]["table"]["rows"][0] == ["2026-12-05", 500, 40, 30, 20, 5, 1, 0]  # newest first
