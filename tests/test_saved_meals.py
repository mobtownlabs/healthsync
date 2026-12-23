"""Saved meals: meals logged before, offered again. All data is made up."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from healthsync import accounts, meal_tags, meals, saved_meals, tenancy
from healthsync.db.models import HealthEvent, HiddenMeal, session_scope

NOW = datetime(2026, 12, 23, 7, 45)


def food(name, amount, kcal=100.0):
    return {"food": name, "amount": amount, "kcal": kcal, "carbs_g": 10.0, "protein_g": 5.0, "fat_g": 3.0, "fiber_g": 1.0}


BOWL = [food("Greek yogurt", "1 cup", 150), food("Chia seeds", "1 tbsp", 60), food("Oat milk cortado", "1 small", 80)]
BOWL_SPACED = [food("  greek YOGURT ", " 1 Cup", 150), food("chia seeds", "1 tbsp ", 60), food("Oat Milk Cortado", "1 small", 80)]
OATS = [food("Oatmeal", "1 bowl", 300)]


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    monkeypatch.setattr(meal_tags, "api_key_for_current_user", lambda: "")


def put(description, ts, foods, source="app"):
    with session_scope() as s:
        meal, outcome = meals.store(s, description, ts, None, source, foods)
        assert outcome == "logged"
        return meal.id


def listed(now=NOW):
    with session_scope() as s:
        return saved_meals.saved(s, now)


def test_meal_time_boundaries():
    t = lambda hh, mm: datetime(2026, 12, 1, hh, mm)  # noqa: E731
    assert saved_meals.meal_time(t(10, 29)) == "breakfast"
    assert saved_meals.meal_time(t(10, 30)) == "lunch"
    assert saved_meals.meal_time(t(14, 29)) == "lunch"
    assert saved_meals.meal_time(t(14, 30)) == "snack"
    assert saved_meals.meal_time(t(17, 0)) == "dinner"
    assert saved_meals.meal_time(t(21, 29)) == "dinner"
    assert saved_meals.meal_time(t(21, 30)) == "snack"
    assert saved_meals.meal_time(t(3, 0)) == "breakfast"


def test_same_foods_make_one_entry_with_a_count(db):
    for days, foods in ((3, BOWL), (2, BOWL_SPACED), (1, BOWL)):
        put("Yogurt bowl and cortado", NOW - timedelta(days=days, minutes=15), foods)
    put("Oatmeal", NOW - timedelta(days=4), OATS)
    got = listed()
    assert got["group_now"] == "breakfast"
    first, second = got["meals"]
    assert (first["count"], first["group"], first["description"]) == (3, "breakfast", "Yogurt bowl and cortado")
    assert first["kcal"] == 290
    assert first["last_logged"] == (NOW - timedelta(days=1, minutes=15)).strftime("%Y-%m-%dT%H:%M")
    assert second["count"] == 1 and second["description"] == "Oatmeal"
    assert first["key"] == saved_meals.meal_key(BOWL) == saved_meals.meal_key(BOWL_SPACED)


def test_changed_amounts_are_another_entry(db):
    put("Yogurt bowl", NOW - timedelta(days=2), BOWL)
    put("Yogurt bowl", NOW - timedelta(days=1), [food("Greek yogurt", "2 cups", 300), *BOWL[1:]])
    assert len(listed()["meals"]) == 2


def test_left_out(db):
    put("Old bowl", NOW - timedelta(days=91), BOWL)
    put("Clarity bowl", NOW - timedelta(days=1), OATS, source="clarity")
    with session_scope() as s:
        s.add(HealthEvent(ts=NOW - timedelta(days=2), kind="meal", detail="No foods", source="app"))
    assert listed()["meals"] == []


def test_group_is_the_most_common_time(db):
    day = NOW.replace(hour=0, minute=0)
    put("Toast", day - timedelta(days=3, hours=-8), OATS)
    put("Toast", day - timedelta(days=2, hours=-8), OATS)
    put("Toast", day - timedelta(days=1, hours=-15), OATS)
    assert listed()["meals"][0]["group"] == "breakfast"
    put("Soup", day - timedelta(days=3, hours=-8, minutes=-30), BOWL)
    put("Soup", day - timedelta(days=2, hours=-15, minutes=-30), BOWL)
    soup = next(m for m in listed()["meals"] if m["description"] == "Soup")
    assert soup["group"] == "snack"


def test_hide_and_unhide(db):
    put("Yogurt bowl", NOW - timedelta(days=2), BOWL)
    key = saved_meals.meal_key(BOWL)
    with session_scope() as s:
        saved_meals.hide(s, key)
    with session_scope() as s:
        saved_meals.hide(s, key)  # twice is fine
    got = listed()
    assert got["meals"] == [] and [m["key"] for m in got["hidden"]] == [key]
    put("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    assert listed()["meals"] == []
    with session_scope() as s:
        saved_meals.unhide(s, key)
    assert [m["key"] for m in listed()["meals"]] == [key]
    assert listed()["hidden"] == []


def test_other_users_meals_never_show(db):
    other = accounts.create("sam@example.com", "another made up passphrase", name="Sam Example")
    with tenancy.as_user(other.id):
        put("Their bowl", NOW - timedelta(days=1), BOWL)
        with session_scope() as s:
            saved_meals.hide(s, saved_meals.meal_key(OATS))
    put("My oats", NOW - timedelta(days=1), OATS)
    got = listed()
    assert [m["description"] for m in got["meals"]] == ["My oats"]
    assert got["hidden"] == []
    with session_scope() as s:
        saved_meals.unhide(s, saved_meals.meal_key(OATS))  # mine, none hidden
    with tenancy.as_user(other.id), session_scope() as s:
        assert s.scalars(select(HiddenMeal.meal_key)).all() == [saved_meals.meal_key(OATS)]


def test_at_most_20_per_group(db):
    for i in range(22):
        put(f"Breakfast {i}", NOW - timedelta(days=1, minutes=i * 3), [food(f"Food {i}", "1")])
    assert len(listed()["meals"]) == 20
