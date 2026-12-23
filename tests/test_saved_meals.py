"""Saved meals: meals logged before, offered again. All data is made up."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from healthsync import accounts, meals, saved_meals, tenancy
from healthsync.config import get_settings
from healthsync.db.models import FoodGroup, HealthEvent, HiddenMeal, session_scope

NOW = datetime(2026, 12, 23, 7, 45)


def food(name, amount, kcal=100.0):
    return {"food": name, "amount": amount, "kcal": kcal, "carbs_g": 10.0, "protein_g": 5.0, "fat_g": 3.0, "fiber_g": 1.0}


BOWL = [food("Greek yogurt", "1 cup", 150), food("Chia seeds", "1 tbsp", 60), food("Oat milk cortado", "1 small", 80)]
BOWL_SPACED = [food("  greek YOGURT ", " 1 Cup", 150), food("chia seeds", "1 tbsp ", 60), food("Oat Milk Cortado", "1 small", 80)]
OATS = [food("Oatmeal", "1 bowl", 300)]


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")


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


# ---------------------------------------------------------------- logging again


class CountingClaude:
    """Stands in for anthropic.Anthropic and records every request, by any method; a re-log must make none."""

    calls: list = []

    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        CountingClaude.calls.append(name)
        return self

    def __call__(self, *a, **k):
        raise RuntimeError("no Claude call expected")


@pytest.fixture
def claude(monkeypatch):
    import anthropic

    CountingClaude.calls = []
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "made-up-key")
    monkeypatch.setattr(anthropic, "Anthropic", CountingClaude)
    return CountingClaude


def tagged(description, ts, foods, tags=("yogurt bowl",)):
    """A meal logged earlier and fully grouped, as the first log of it would have been."""
    meal_id = put(description, ts, foods)
    with session_scope() as s:
        s.get(HealthEvent, meal_id).food_tags = list(tags)
        for tag in tags:
            if s.scalar(select(FoodGroup.id).where(FoodGroup.tag == tag)) is None:
                s.add(FoodGroup(tag=tag, group_name="Breakfast bowls"))
    return meal_id


def meal(meal_id):
    with session_scope() as s:
        m = s.get(HealthEvent, meal_id)
        return {"tags": m.food_tags, "kcal": m.est_kcal, "foods": m.est_foods} if m else None


def test_relog_unchanged_makes_no_claude_call(db, claude):
    first = tagged("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    out = meals.log_and_group("Yogurt bowl", NOW, None, "app", foods=BOWL, from_meal=first)
    assert out["logged"]
    again = meal(out["meal"]["id"])
    assert again["tags"] == ["yogurt bowl"] and again["kcal"] == 290
    assert claude.calls == []


def test_relog_with_changed_amounts_copies_tags(db, claude):
    first = tagged("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    bigger = [food("Greek yogurt", "2 cups", 300), *BOWL[1:]]
    out = meals.log_and_group("Yogurt bowl", NOW, None, "app", foods=bigger, from_meal=first)
    assert meal(out["meal"]["id"])["tags"] == ["yogurt bowl"]
    assert claude.calls == []


def test_relog_with_an_added_food_is_grouped_again(db):
    first = tagged("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    with session_scope() as s:
        m, _ = meals.store(s, "Yogurt bowl and a banana", NOW, None, "app", [*BOWL, food("Banana", "1")], from_meal=first)
        assert m.food_tags is None


def test_from_meal_of_another_user_is_ignored(db):
    other = accounts.create("sam@example.com", "another made up passphrase", name="Sam Example")
    with tenancy.as_user(other.id):
        theirs = tagged("Their bowl", NOW - timedelta(days=1), BOWL, tags=("their secret tag",))
    with session_scope() as s:
        m, outcome = meals.store(s, "Yogurt bowl", NOW, None, "app", BOWL, from_meal=theirs)
        assert outcome == "logged" and m.food_tags is None


def test_from_meal_deleted_still_logs(db):
    first = tagged("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    with session_scope() as s:
        assert meals.delete(s, first) == "Meal deleted."
    with session_scope() as s:
        m, outcome = meals.store(s, "Yogurt bowl", NOW, None, "app", BOWL, from_meal=first)
        assert outcome == "logged" and m.est_kcal == 290 and m.food_tags is None


def test_double_tap_is_a_duplicate(db, claude):
    first = tagged("Yogurt bowl", NOW - timedelta(days=1), BOWL)
    assert meals.log_and_group("Yogurt bowl", NOW, None, "app", foods=BOWL, from_meal=first)["logged"]
    out = meals.log_and_group("Yogurt bowl", NOW + timedelta(seconds=40), None, "app", foods=BOWL, from_meal=first)
    assert out["duplicate"] and not out["logged"]


# ---------------------------------------------------------------- the website


def test_web_lists_saved_meals_and_logs_one_again(web, claude):
    from tests.test_web import _csrf, login

    login(web)
    now = datetime.now().replace(second=0, microsecond=0)
    first = tagged("Yogurt bowl <b>", now - timedelta(days=1), BOWL)
    page = web.get("/charts/meals").data
    assert b"Your " in page and b"Yogurt bowl &lt;b&gt;" in page and b"Yogurt bowl <b>" not in page
    assert web.get("/charts/glucose").data.count(b"Log again") == 0

    url = f"/meals/again/{first}"
    when = now.strftime("%Y-%m-%dT%H:%M")
    assert web.post(url, data={"when": when}).status_code == 400  # no CSRF token
    page = web.post(url, data={"csrf": _csrf(web), "when": when}, follow_redirects=True).data
    assert b"Meal logged" in page
    with session_scope() as s:
        latest = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal").order_by(HealthEvent.id.desc())).first()
        assert (latest.detail, latest.source, latest.est_kcal, latest.food_tags) == ("Yogurt bowl <b>", "web", 290, ["yogurt bowl"])
        assert latest.ts == now
    assert claude.calls == []
    assert web.post("/meals/again/999999", data={"csrf": _csrf(web), "when": when}).status_code == 404


def test_web_cannot_log_another_users_meal_again(web):
    from tests.test_web import _csrf, login

    other = accounts.create("sam@example.com", "another made up passphrase", name="Sam Example")
    with tenancy.as_user(other.id):
        theirs = tagged("Their bowl", NOW - timedelta(days=1), BOWL)
    login(web)
    assert b"Their bowl" not in web.get("/charts/meals").data
    assert web.post(f"/meals/again/{theirs}", data={"csrf": _csrf(web), "when": "2026-12-23T08:00"}).status_code == 404
    assert b"Their bowl" not in web.get("/charts/meals").data


def test_web_hide_and_unhide(web):
    from tests.test_web import _csrf, login

    login(web)
    tagged("Yogurt bowl", datetime.now() - timedelta(days=1), BOWL)
    key = saved_meals.meal_key(BOWL)
    assert web.post("/meals/saved/hide", data={"key": key}).status_code == 400  # no CSRF token
    page = web.post("/meals/saved/hide", data={"csrf": _csrf(web), "key": key}, follow_redirects=True).data
    assert b"Hidden meals" in page and b"Suggest again" in page and b"Log again" not in page
    page = web.post("/meals/saved/unhide", data={"csrf": _csrf(web), "key": key}, follow_redirects=True).data
    assert b"Log again" in page
    assert web.post("/meals/saved/hide", data={"csrf": _csrf(web), "key": "nothex"}).status_code == 400


def test_web_log_again_left_at_the_page_time_uses_now(web, claude):
    """A Meals page left open from breakfast logs lunch at lunch time, not at the time the page showed."""
    from tests.test_web import _csrf, login

    login(web)
    now = datetime.now().replace(second=0, microsecond=0)
    first = tagged("Yogurt bowl", now - timedelta(days=1), BOWL)
    shown = (now - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M")  # the page was rendered 4 hours ago
    web.get("/charts/meals")
    web.post(f"/meals/again/{first}", data={"csrf": _csrf(web), "when": shown, "shown": shown})
    with session_scope() as s:
        latest = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal").order_by(HealthEvent.id.desc())).first()
        assert latest.ts >= now
    changed = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")  # a time the person chose is kept
    web.post(f"/meals/again/{first}", data={"csrf": _csrf(web), "when": changed, "shown": shown})
    with session_scope() as s:
        latest = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal").order_by(HealthEvent.id.desc())).first()
        assert latest.ts.strftime("%Y-%m-%dT%H:%M") == changed
