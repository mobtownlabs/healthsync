"""Pricing meals without saving them: POST /api/v1/meals/estimate. Claude is always a fake here."""

import json
import logging

import anthropic
import httpx2
import pytest
from sqlalchemy import func, select

from healthsync import meal_estimate, meal_tags, tenancy
from healthsync.db.models import HealthEvent, session_scope
from tests.test_api import _h, _token, two_users  # noqa: F401  (two_users is a fixture)
from tests.test_meal_photo import Claude, _status

URL = "/api/v1/meals/estimate"


def food(name, amount="1 serving", kcal=100, carbs=10, protein=5, fat=2, fiber=1):
    return {"food": name, "amount": amount, "kcal": kcal, "carbs_g": carbs, "protein_g": protein, "fat_g": fat, "fiber_g": fiber}


@pytest.fixture
def claude(web, monkeypatch):
    fake = Claude()
    fake.answer = {"meals": [{"id": 0, "foods": [food("Toast", "2 slices", 160, 30, 6, 2, 4), food("Latte", "12 oz", 190, 18, 10, 7, 0)]},
                             {"id": 1, "foods": [food("Rice", "1 cup", 200, 44, 4, 0.4, 0.6)]}]}
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", fake)
    meal_estimate.estimate_throttle.reset()
    tenancy.user_token_store(1).save(meal_tags.API_KEY_NAME, {"key": "sk-ant-mine"})
    yield fake
    meal_estimate.estimate_throttle.reset()


@pytest.fixture
def send(web, claude):
    headers = _h(_token(1)["access"])
    return lambda meals, h=headers: web.post(URL, headers=h, json={"meals": meals})


def _events():
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(HealthEvent))


def test_two_meals_are_priced_in_one_call_and_nothing_is_stored(send, claude, caplog):
    caplog.set_level(logging.DEBUG)
    before = _events()
    r = send([{"description": "Toast and a latte"}, {"description": "Secret rice bowl"}])
    assert r.status_code == 200, r.text
    assert len(claude.calls) == 1
    first, second = r.json["meals"]
    assert [f["food"] for f in first["foods"]] == ["Toast", "Latte"]
    assert first["totals"] == {"kcal": 350, "carbs_g": 48, "protein_g": 16, "fat_g": 9, "fiber_g": 4}
    assert second["totals"] == {"kcal": 200, "carbs_g": 44, "protein_g": 4, "fat_g": 0.4, "fiber_g": 0.6}
    assert _events() == before
    assert "Secret rice bowl" in json.dumps(claude.calls[0], default=str)
    assert "Secret" not in caplog.text and "Toast and a latte" not in caplog.text
    assert json.dumps(meal_tags.NUTRITION_SYSTEM) in json.dumps(claude.calls[0], default=str)


def test_given_foods_are_priced_as_given(send, claude):
    assert send([{"description": "Breakfast", "foods": [{"food": "Toast", "amount": "2 slices"}, {"food": "Latte", "amount": "12 oz"}]}]).status_code == 200
    call = json.dumps(claude.calls[0], default=str)
    assert "Toast, 2 slices; Latte, 12 oz" in call and "exactly these foods" in call
    assert "0: Breakfast. Use exactly" in call


def test_logged_carbs_are_a_hint(send, claude):
    send([{"description": "Pasta", "carbs_g": 40}])
    assert "0: Pasta (logged carbs 40 g)" in json.dumps(claude.calls[0], default=str)


def test_a_bad_answer_gives_no_estimate_for_that_meal(send, claude):
    claude.answer = {"meals": [{"id": 0, "foods": [food("Toast")]}, {"id": 1, "foods": [food("Soup", kcal=-5)]}]}
    first, second = send([{"description": "Toast"}, {"description": "Soup"}]).json["meals"]
    assert first["foods"] and first["totals"]["kcal"] == 100
    assert second == {"foods": [], "totals": None}


def test_given_foods_must_come_back_as_many(send, claude):
    # A removed food must not come back: two given and three priced is no estimate for that meal.
    claude.answer = {"meals": [{"id": 0, "foods": [food("Toast"), food("Latte"), food("Butter")]}]}
    given = [{"food": "Toast", "amount": "2 slices"}, {"food": "Latte", "amount": "12 oz"}]
    (meal,) = send([{"description": "Toast, latte and butter", "foods": given}]).json["meals"]
    assert meal == {"foods": [], "totals": None}


def test_no_key_is_400_and_the_daily_limit_is_429(two_users, claude, send):  # noqa: F811
    theirs = _h(_token(two_users)["access"])
    r = send([{"description": "Toast"}], theirs)
    assert r.status_code == 400 and r.json["error"]["code"] == "no_api_key" and claude.made == []
    meal_estimate.estimate_throttle.reset()
    for _ in range(200):
        assert send([{"description": "Toast"}]).status_code == 200
    r = send([{"description": "Toast"}])
    assert r.status_code == 429 and r.json["error"]["code"] == "too_many"


def test_more_than_ten_meals_or_twelve_foods_is_400(send, claude):
    assert send([{"description": f"Meal {i}"} for i in range(11)]).status_code == 400
    assert send([]).status_code == 400
    many = [{"food": f"Food {i}", "amount": "1"} for i in range(13)]
    assert send([{"description": "Buffet", "foods": many}]).status_code == 400
    assert claude.calls == []


@pytest.mark.parametrize(("error", "status", "code"), [
    (_status(anthropic.InternalServerError, 529), 502, "estimate_failed"),
    (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.test")), 504, "timeout"),
])
def test_when_claude_cannot_answer(send, claude, error, status, code):
    claude.answer = error
    r = send([{"description": "Toast"}])
    assert (r.status_code, r.json["error"]["code"]) == (status, code)


def test_a_blank_food_name_is_400(send, claude):
    for name in ("", "   "):
        assert send([{"description": "Toast", "foods": [{"food": name, "amount": "1"}]}]).status_code == 400
    assert send([{"description": "Toast", "foods": [{"food": "Toast", "amount": ""}]}]).status_code == 200  # an empty amount is allowed


def test_a_refused_key_is_400_api_key_refused(send, claude):
    claude.answer = _status(anthropic.AuthenticationError, 401)
    r = send([{"description": "Toast"}])
    assert (r.status_code, r.json["error"]["code"]) == (400, "api_key_refused")
