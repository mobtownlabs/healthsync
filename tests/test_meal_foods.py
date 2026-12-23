"""Saving the foods a person approved with a meal: POST /meals and PATCH /meals/{id} with `foods`."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from healthsync import meal_tags, meals
from healthsync.config import get_settings
from healthsync.db.models import HealthEvent, session_scope
from tests.test_api import _h, _token, two_users  # noqa: F401  (two_users is a fixture)
from tests.test_charts import FakeClient, NutritionClient
from tests.test_meal_estimate import food

URL = "/api/v1/meals"


@pytest.fixture
def claude(web, monkeypatch):
    """A fake Claude that counts its calls by kind, from the system prompt."""
    seen = SimpleNamespace(nutrition=0, tags=0)

    class Client:
        def __init__(self, **kw):
            tags, priced = FakeClient(["soup"]), NutritionClient()

            def create(**c):
                if "nutrition" in c["system"]:
                    seen.nutrition += 1
                    return priced.create(**c)
                if "Food tags to assign" not in c["messages"][0]["content"]:  # not the grouping of tags
                    seen.tags += 1
                return tags.create(**c)

            self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", Client)
    return seen


@pytest.fixture
def h(web):
    return _h(_token(1)["access"])


def _when(minutes_ago=50):
    return (datetime.now() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M")


TWO = [food("Toast", "2 slices", 160, 30, 6, 2, 4), food("Jam", "1 tbsp", 50, 13, 0, 0, 0.5)]


def _row(meal_id):
    with session_scope() as s:
        m = s.get(HealthEvent, meal_id)
        return {"foods": m.est_foods, "kcal": m.est_kcal, "carbs": m.est_carbs_g, "detail": m.detail, "tags": m.food_tags, "sub": m.subtype}


def test_a_meal_saved_with_foods_keeps_them_and_asks_claude_nothing(web, h, claude):
    r = web.post(URL, headers=h, json={"description": "Toast with jam", "when": _when(), "foods": TWO})
    assert r.status_code == 200, r.text
    meal = r.json["meal"]
    assert meal["est_foods"] == TWO
    assert (meal["est_kcal"], meal["est_carbs_g"], meal["est_protein_g"], meal["est_fat_g"], meal["est_fiber_g"]) == (210, 43, 6, 2, 4.5)
    assert claude.nutrition == 0 and claude.tags == 1 and meal["food_tags"] == ["soup"]
    assert r.json["day"]["kcal"] == 210


def test_patch_with_only_foods_replaces_the_estimate(web, h, claude):
    meal = web.post(URL, headers=h, json={"description": "Toast with jam", "when": _when()}).json["meal"]
    assert meal["est_kcal"] == 500 and claude.nutrition == 1
    r = web.patch(f"{URL}/{meal['id']}", headers=h, json={"foods": TWO})
    assert r.status_code == 200, r.text
    assert r.json["est_foods"] == TWO and r.json["est_kcal"] == 210 and r.json["description"] == "Toast with jam"
    assert r.json["food_tags"] == ["soup"] and claude.nutrition == 1 and claude.tags == 1


def test_patch_with_foods_marks_a_clarity_join_edited(web, h, claude):
    meal = web.post(URL, headers=h, json={"description": "Toast with jam", "when": _when()}).json["meal"]
    with session_scope() as s:
        m = s.get(HealthEvent, meal["id"])
        m.subtype = str(meals.Join(m.ts))
    assert web.patch(f"{URL}/{meal['id']}", headers=h, json={"foods": TWO}).status_code == 200
    assert _row(meal["id"])["sub"].endswith(" edited")


def test_patch_with_new_words_and_no_foods_estimates_again(web, h, claude):
    meal = web.post(URL, headers=h, json={"description": "Toast with jam", "when": _when(), "foods": TWO}).json["meal"]
    assert claude.nutrition == 0
    r = web.patch(f"{URL}/{meal['id']}", headers=h, json={"description": "Toast with butter"})
    assert r.status_code == 200 and claude.nutrition == 1
    assert r.json["est_kcal"] == 500 and r.json["description"] == "Toast with butter"


def test_patch_with_new_words_and_foods_keeps_the_foods_and_tags_again(web, h, claude):
    meal = web.post(URL, headers=h, json={"description": "Toast with jam", "when": _when()}).json["meal"]
    r = web.patch(f"{URL}/{meal['id']}", headers=h, json={"description": "Toast", "foods": TWO[:1]})
    assert r.status_code == 200 and r.json["est_kcal"] == 160 and r.json["food_tags"] == ["soup"]
    assert claude.nutrition == 1 and claude.tags == 2


def _bad_lists():
    thirteen = [food(f"Food {i}", kcal=10) for i in range(13)]
    over = [food(f"Feast {i}", kcal=1000) for i in range(5)]
    return [thirteen, [food("Toast", kcal=-1)], over, []]


@pytest.mark.parametrize("bad", _bad_lists(), ids=["13 foods", "negative kcal", "over the limit", "empty"])
def test_bad_foods_are_refused_and_nothing_changes(web, h, claude, bad):
    def count():
        with session_scope() as s:
            return s.scalar(select(func.count()).select_from(HealthEvent))

    r = web.post(URL, headers=h, json={"description": "Toast", "when": _when(), "foods": bad})
    assert r.status_code == 400 and r.json["error"]["message"].startswith("Check the foods"), r.text
    assert count() == 0

    meal = web.post(URL, headers=h, json={"description": "Toast", "when": _when(), "foods": TWO}).json["meal"]
    before = _row(meal["id"])
    r = web.patch(f"{URL}/{meal['id']}", headers=h, json={"description": "Other words", "foods": bad})
    assert r.status_code == 400 and r.json["error"]["message"].startswith("Check the foods"), r.text
    assert _row(meal["id"]) == before and count() == 1


def test_foods_on_another_users_meal_is_404(web, h, two_users, claude):  # noqa: F811
    meal = web.post(URL, headers=h, json={"description": "Toast", "when": _when()}).json["meal"]
    other = _h(_token(two_users)["access"])
    assert web.patch(f"{URL}/{meal['id']}", headers=other, json={"foods": TWO}).status_code == 404
    assert _row(meal["id"])["foods"] != TWO


def test_a_description_must_not_be_empty_to_estimate(web, h):
    r = web.post(f"{URL}/estimate", headers=h, json={"meals": [{"description": ""}]})
    assert r.status_code == 400 and "description" in r.json["error"]["message"]


@pytest.mark.parametrize("name", ["", "  "])
def test_a_blank_food_name_is_refused(web, h, claude, name):
    bad = [food(name)]
    r = web.post(URL, headers=h, json={"description": "Toast", "when": _when(), "foods": bad})
    assert r.status_code == 400
    meal = web.post(URL, headers=h, json={"description": "Toast", "when": _when(), "foods": TWO}).json["meal"]
    assert web.patch(f"{URL}/{meal['id']}", headers=h, json={"foods": bad}).status_code == 400
    assert _row(meal["id"])["foods"] == TWO


def test_a_food_with_an_empty_amount_is_kept(web, h, claude):
    r = web.post(URL, headers=h, json={"description": "Toast", "when": _when(), "foods": [food("Toast", "")]})
    assert r.status_code == 200 and r.json["meal"]["est_foods"][0]["amount"] == ""


def test_patching_a_meal_that_does_not_exist_is_404(web, h, claude):
    r = web.patch(f"{URL}/999999", headers=h, json={"foods": TWO})
    assert r.status_code == 404 and r.json["error"]["code"] == "not_found"


def test_foods_join_an_imported_clarity_meal(web, h, claude):

    when = datetime.now().replace(second=0, microsecond=0) - timedelta(hours=2)
    with session_scope() as s:
        s.add(HealthEvent(ts=when + timedelta(minutes=10), kind="meal", detail="Toast with jam", source="clarity_pdf"))
    r = web.post(URL, headers=h, json={"description": "Toast with jam", "when": when.strftime("%Y-%m-%dT%H:%M"), "foods": TWO})
    assert r.status_code == 200, r.text
    with session_scope() as s:
        rows = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal")).all()
        assert len(rows) == 1 and rows[0].est_foods == TWO
