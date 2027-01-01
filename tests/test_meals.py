"""Meals logged in healthsync, and how they combine with Clarity imports. All data is made up."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from healthsync import accounts, meal_tags, meals, queries, tenancy
from healthsync.collectors import clarity_csv, clarity_pdf
from healthsync.config import get_settings
from healthsync.db import dedupe
from healthsync.db.models import GlucoseReading, HealthEvent, get_engine, session_scope
from tests.conftest import set_profile
from tests.test_charts import FakeClient, NutritionClient
from tests.test_web import _csrf, login

NOON = datetime(2026, 9, 7, 12, 0)


def at(minutes: float) -> datetime:
    return NOON + timedelta(minutes=minutes)


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    """No test may reach the Claude API. Tests that want a key set their own."""
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")


def log(text, ts=NOON, carbs=None, source="web"):
    return meals.log_and_group(text, ts, carbs, source)


def rows() -> list[dict]:
    with session_scope() as s:
        return [{"id": m.id, "ts": m.ts, "detail": m.detail, "carbs": m.carbs_g, "source": m.source}
                for m in s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal").order_by(HealthEvent.ts))]


def import_csv(*found) -> int:
    """(minutes after noon, carbs) pairs, as a Clarity CSV holds them, without descriptions."""
    events = [{"ts": at(m), "kind": "meal", "subtype": None, "carbs_g": c, "duration_min": None, "detail": "", "source": "clarity_csv"}
              for m, c in found]
    with session_scope() as s:
        return clarity_csv.store(clarity_csv.ClarityImport(events=events), s).added_events


def import_pdf(monkeypatch, *found) -> dict:
    """(minutes after noon, carbs, description), as a Clarity PDF report holds them."""
    notes = [clarity_pdf.MealNote(ts=at(m), carbs_g=c, description=d) for m, c, d in found]
    monkeypatch.setattr(clarity_pdf, "parse_file", lambda path: notes)
    with session_scope() as s:
        return clarity_pdf.load("report.pdf", s)


def planned_deletions() -> int:
    with get_engine().connect() as conn:
        return dedupe.summarize(dedupe.plan_database(conn, user_id=1))["health_events_removed"]


# ---------------------------------------------------------------- logging


def test_log_trims_and_defaults_to_now_in_the_users_zone(db):
    set_profile(timezone="Pacific/Auckland")
    r = log("  Chicken   salad \n", None, 20, "mcp")
    assert r["logged"] and not r["duplicate"] and r["meal"]["description"] == "Chicken salad"
    from healthsync import timefmt

    assert abs(datetime.fromisoformat(r["meal"]["ts"]) - timefmt.now_local().replace(tzinfo=None)) < timedelta(minutes=2)
    (row,) = rows()
    assert (row["carbs"], row["source"]) == (20, "mcp")


def test_a_time_with_an_offset_becomes_local(db):
    set_profile(timezone="America/New_York")
    log("Soup", datetime(2026, 9, 7, 16, 0, 30, tzinfo=timezone.utc))
    assert rows()[0]["ts"] == NOON


@pytest.mark.parametrize(
    ("text", "ts", "carbs", "why"),
    [
        ("   ", NOON, None, "Describe"),
        ("x" * 501, NOON, None, "500"),
        ("Soup", datetime.now() + timedelta(days=3), None, "still to come"),
        ("Soup", datetime(26, 9, 7), None, "year"),
        ("Soup", NOON, -1, "Carbs"),
        ("Soup", NOON, 501, "Carbs"),
        ("Soup", NOON, float("nan"), "Carbs"),
    ],
)
def test_refused_meals(db, text, ts, carbs, why):
    with pytest.raises(meals.MealError, match=why):
        log(text, ts, carbs)
    assert rows() == []


def test_a_time_still_to_come_is_refused(db, monkeypatch):
    """10:14 PM picked for a breakfast at 10:14 AM. The chart ends now, so the meal would seem lost."""
    set_profile(timezone="America/New_York")
    now = datetime(2026, 9, 7, 16, 18, tzinfo=timezone.utc)  # 12:18 PM for the person
    monkeypatch.setattr("healthsync.timefmt.now_local", lambda: now.astimezone(ZoneInfo("America/New_York")))
    with pytest.raises(meals.MealError, match="still to come. Check the day, and AM or PM"):
        log("Eggs", datetime(2026, 9, 7, 22, 14))
    assert rows() == []
    meal = log("Eggs", datetime(2026, 9, 7, 10, 14))["meal"]["id"]
    with pytest.raises(meals.MealError, match="AM or PM"):
        meals.change_and_group(meal, when=datetime(2026, 9, 7, 22, 14))
    assert rows()[0]["ts"] == datetime(2026, 9, 7, 10, 14)
    # A clock a few minutes fast is fine, and so is a phone in a zone where it is already tomorrow.
    assert log("Apple", datetime(2026, 9, 7, 12, 27))["logged"]
    tokyo = datetime(2026, 9, 8, 1, 10, tzinfo=ZoneInfo("Asia/Tokyo"))
    assert log("Rice", tokyo)["meal"]["ts"] == "2026-09-07T12:10"


def test_logging_twice_within_two_minutes_is_one_meal(db):
    first = log("Soup")
    again = log("Apple", at(2))
    assert again["duplicate"] and not again["logged"] and again["meal"]["id"] == first["meal"]["id"]
    assert "Soup" in again["message"] and len(rows()) == 1
    assert log("Apple", at(3))["logged"] and len(rows()) == 2


def test_saved_without_a_key_and_when_claude_fails(db, monkeypatch):
    assert "when meal help is available" in log("Soup")["message"]

    def down(*a, **k):
        raise RuntimeError("the secret detail")

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(meal_tags, "process_meals", down)
    r = log("Rice bowl", at(60))
    assert r["logged"] and "try again" in r["message"] and "secret" not in r["message"]
    assert len(rows()) == 2


def test_tags_groups_and_nutrition_are_filled_with_a_key(db, monkeypatch):
    both = SimpleNamespace(made=[])

    class Client:
        def __init__(self, **kw):
            both.made.append(kw)
            tags, food = FakeClient(["soup"]), NutritionClient()
            self.beta = SimpleNamespace(messages=SimpleNamespace(
                create=lambda **c: (food if "nutrition" in c["system"] else tags).beta.messages.create(**c)))

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", Client)
    r = log("Lentil soup")
    assert r["meal"]["food_tags"] == ["soup"] and r["meal"]["est_kcal"] == 500
    assert both.made[0]["timeout"] * 3 < 120  # the web server gives up on a request after 120 seconds
    # A new description is worked out again; moving the meal is not.
    moved = meals.change_and_group(r["meal"]["id"], when=at(5))
    assert len(both.made) == 1 and moved["food_tags"] == ["soup"]
    meals.change_and_group(r["meal"]["id"], description="Tomato soup")
    assert len(both.made) == 2
    told = meals.change_and_tell(r["meal"]["id"], description="Bean soup")
    assert len(both.made) == 3 and told["changed"] and told["meal"]["description"] == "Bean soup"
    assert told["message"].startswith("Meal changed. It is saved as Bean soup, ")
    assert "Estimate: 500 calories" in told["message"] and "Total for Sep 07, 1 meal: 500 calories" in told["message"]
    assert told["day"]["kcal"] == 500


def test_a_changed_meal_says_when_there_is_no_estimate(db):
    r = meals.change_and_tell(log("Oatmeal")["meal"]["id"], description="Cortado")
    assert "worked out when meal help is available" in r["message"] and "Estimate" not in r["message"]


def test_only_the_newest_pending_meals_are_sent(db):
    with session_scope() as s:
        for i in range(5):
            s.add(HealthEvent(ts=at(60 * i), kind="meal", detail=f"Meal number {i}", source="clarity_pdf"))
    client = FakeClient(["soup"])
    with session_scope() as s:
        assert meal_tags.tag_meals(s, client=client, newest=2)["tagged"] == 2
    sent = client.calls[0]["messages"][0]["content"]
    assert "number 4" in sent and "number 3" in sent and "number 2" not in sent
    food = NutritionClient()
    with session_scope() as s:
        assert meal_tags.estimate_nutrition(s, client=food, newest=2)["estimated"] == 2


# ---------------------------------------------------------------- change and delete


def test_change_and_delete(db):
    a, b = log("Soup", carbs=10)["meal"]["id"], log("Apple", at(60))["meal"]["id"]
    m = meals.change_and_group(a, description=" Tomato soup ", when=at(-10), carbs_g=None)
    assert (m["description"], m["ts"], m["carbs_g"]) == ("Tomato soup", "2026-09-07T11:50", None)
    with pytest.raises(meals.MealError, match="Another meal"):
        meals.change_and_group(b, when=at(-9))
    with pytest.raises(meals.MealError, match="Describe"):
        meals.change_and_group(b, description=" ")
    with session_scope() as s:
        assert meals.delete(s, a) == "Meal deleted."
    assert [r["id"] for r in rows()] == [b]
    with session_scope() as s:
        assert meals.delete(s, a) is None
    assert meals.change_and_group(a, description="x") is None


def test_imported_meals_cannot_be_changed_or_deleted(db, monkeypatch):
    import_csv((0, 25))
    meal_id = rows()[0]["id"]
    with pytest.raises(meals.MealError, match="logged in healthsync"):
        meals.change_and_group(meal_id, description="Mine")
    with session_scope() as s, pytest.raises(meals.MealError, match="logged in healthsync"):
        meals.delete(s, meal_id)
    with session_scope() as s:  # nor any other kind of event
        s.add(HealthEvent(ts=NOON, kind="activity", detail="", source="web"))
        s.flush()
        other = s.scalar(select(HealthEvent.id).where(HealthEvent.kind == "activity"))
        assert meals.delete(s, other) is None
    assert len(rows()) == 1


def test_another_users_meals_are_untouchable(db):
    mine = log("Chicken salad", at(10))["meal"]["id"]
    other = accounts.create("sam@example.com", "sam's long test password", name="Sam Example")
    with tenancy.as_user(other.id):
        assert meals.change_and_group(mine, description="Hacked") is None
        assert meals.change_and_tell(mine, description="Hacked") is None
        with session_scope() as s:
            assert meals.delete(s, mine) is None
        import_csv((0, 99))  # their import never joins my meal
        log("Chicken salad", at(12))  # nor is theirs a duplicate of mine
        assert len(rows()) == 1 and rows()[0]["carbs"] == 99
    assert [(r["detail"], r["carbs"]) for r in rows()] == [("Chicken salad", None)]


# ---------------------------------------------------------------- the same meal, from Clarity and from here


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Chicken salad", "chicken salads, with ranch", True),
        ("Eggs & toast", "Toast with two eggs and avocado", True),
        ("Crème brûlée", "creme brulee", True),
        ("Anything", "", True),
        ("Chicken salad", "Chicken soup", False),
        ("Coffee with milk", "Apple with milk", False),
        ("Lunch", "Chicken salad for lunch", False),  # a word like lunch says nothing about the food
        ("Lunch", "lunch", True),
        ("2 cups rice", "2 cups beans", False),
    ],
)
def test_same_meal(a, b, same):
    assert dedupe.same_meal(a, b) is same and dedupe.same_meal(b, a) is same


@pytest.mark.parametrize("first", ["log", "import"])
def test_same_meal_merges_in_either_order(db, monkeypatch, first):
    def clarity():
        import_csv((0, 25))
        import_pdf(monkeypatch, (0, 25, "Chicken salad with ranch dressing"))

    if first == "log":
        log("chicken salad", at(20), 18)
        clarity()
    else:
        clarity()
        log("chicken salad", at(20), 18)
    (row,) = rows()
    # The richer description, the logged carbs, the logged time, and it stays the person's to change.
    assert (row["detail"], row["carbs"], row["ts"], row["source"]) == ("Chicken salad with ranch dressing", 18, at(20), "web")
    clarity()
    assert rows() == [row] and planned_deletions() == 0


@pytest.mark.parametrize("first", ["log", "import"])
def test_clarity_meal_without_a_description_merges(db, first):
    if first == "log":
        log("Rice bowl", at(-30))
        assert import_csv((0, 25)) == 0
    else:
        import_csv((0, 25))
        assert "Clarity" in log("Rice bowl", at(-30))["message"]
    (row,) = rows()
    assert (row["detail"], row["carbs"]) == ("Rice bowl", 25)  # Clarity's carbs fill a blank
    assert import_csv((0, 25)) == 0 and rows() == [row]


@pytest.mark.parametrize("first", ["log", "import"])
def test_different_or_distant_meals_both_stay(db, monkeypatch, first):
    def clarity():
        return import_pdf(monkeypatch, (0, None, "Crackers"), (120, None, "Chicken salad"))

    if first == "import":
        clarity()
    log("Chicken salad", at(20))  # 20 minutes from the crackers
    log("Chicken salad", at(151))  # 31 minutes from the other chicken salad
    if first == "log":
        assert clarity()["added"] == 2
    before = rows()
    assert len(before) == 4
    clarity()
    import_csv((0, None), (120, None))
    assert rows() == before and planned_deletions() == 0


@pytest.mark.parametrize("first", ["log", "import"])
def test_two_minute_rule_holds_whatever_the_descriptions(db, monkeypatch, first):
    if first == "log":
        log("Soup", at(1))
        import_pdf(monkeypatch, (0, 12, "Grilled cheese"))
    else:
        import_pdf(monkeypatch, (0, 12, "Grilled cheese"))
        log("Soup", at(1))
    (row,) = rows()
    assert (row["detail"], row["carbs"]) == ("Grilled cheese", 12)
    import_pdf(monkeypatch, (0, 12, "Grilled cheese"))
    assert rows() == [row]


def test_meals_from_one_source_never_merge(db, monkeypatch):
    log("Chicken salad")
    log("Chicken salad", at(20))
    assert len(rows()) == 2
    # One logged meal takes one Clarity meal, the nearest, and the other stays.
    import_csv((-12, 5), (28, 30))
    import_csv((-12, 5), (28, 30))
    assert [(r["ts"], r["carbs"]) for r in rows()] == [(NOON, 5), (at(20), 30)]
    import_csv((-12, 5), (8, 7), (28, 30))
    assert [r["ts"] for r in rows()] == [NOON, at(8), at(20)]


@pytest.mark.parametrize("first", ["log", "import"])
def test_snack_and_meal_in_clarity_both_stay_beside_one_log(db, monkeypatch, first):
    found = ((0, 5), (25, 40))
    if first == "import":
        import_csv(*found)
    log("Chicken salad", at(20))
    if first == "log":
        import_csv(*found)
    want = [(NOON, 5), (at(20), 40)]
    assert [(r["ts"], r["carbs"]) for r in rows()] == want
    import_csv(*found)
    import_pdf(monkeypatch, (0, 5, "Crackers"), (25, 40, "Chicken salad, bread"))
    import_csv(*found)
    assert [(r["ts"], r["carbs"]) for r in rows()] == want
    assert [r["detail"] for r in rows()] == ["Crackers", "Chicken salad, bread"]


def test_a_later_closer_clarity_meal_takes_over_the_join(db):
    log("Chicken salad", at(20))
    import_csv((0, 5))
    assert len(rows()) == 1
    for _ in range(2):
        import_csv((0, 5), (21, 40))
        assert [(r["ts"], r["carbs"]) for r in rows()] == [(NOON, 5), (at(20), 40)]


def test_pdf_shows_that_a_blank_clarity_meal_was_another_one(db, monkeypatch):
    log("Chicken salad", at(20))
    import_csv((0, 9))
    assert len(rows()) == 1  # the CSV has no descriptions, so it looked like the same meal
    for _ in range(2):
        import_pdf(monkeypatch, (0, 9, "Crackers"))
        import_csv((0, 9))
        # The crackers come back with their carbs, which the salad no longer borrows.
        assert [(r["detail"], r["carbs"]) for r in rows()] == [("Crackers", 9), ("Chicken salad", None)]


def test_changes_to_a_joined_meal_survive_importing_again(db, monkeypatch):
    def clarity():
        import_csv((0, 25))
        import_pdf(monkeypatch, (0, 25, "Chicken salad with ranch dressing"))

    clarity()
    meal_id = log("Chicken salad", at(10))["meal"]["id"]
    meals.change_and_group(meal_id, description="Tofu wrap", when=at(180), carbs_g=None)
    before = rows()
    clarity()
    assert rows() == before and len(before) == 1
    with session_scope() as s:
        assert "Clarity" in meals.delete(s, meal_id)  # says that a new upload brings it back


def test_import_that_enriches_a_description_asks_for_new_tags(db, monkeypatch):
    meal_id = log("Salad", at(5))["meal"]["id"]
    with session_scope() as s:
        m = s.scalar(select(HealthEvent).where(HealthEvent.id == meal_id))
        m.food_tags, m.est_kcal = ["salad"], 100
    import_csv((0, None))
    with session_scope() as s:
        assert s.scalar(select(HealthEvent.est_kcal)) == 100
    import_pdf(monkeypatch, (0, None, "Salad with steak and croutons"))
    with session_scope() as s:
        m = s.scalar(select(HealthEvent).where(HealthEvent.id == meal_id))
        assert m.food_tags is None and m.est_kcal is None


# ---------------------------------------------------------------- lists


def test_meal_list_can_include_meals_without_glucose(db):
    log("Soup")
    import_csv((300, 5))
    with session_scope() as s:
        for m in range(-10, 60, 5):
            s.add(GlucoseReading(ts=at(m), mg_dl=100 + max(0, m), device="d", source="t"))
    with session_scope() as s:
        assert [r["description"] for r in queries.meal_responses(s, NOON.date(), NOON.date())] == ["Soup"]
        soup, blank = queries.meal_responses(s, NOON.date(), NOON.date(), without_glucose=True)
    assert soup["logged_here"] and soup["rise_mg_dl"] == 55
    assert not blank["logged_here"] and blank["rise_mg_dl"] is None and blank["id"] != soup["id"]


# ---------------------------------------------------------------- the website


def test_web_form_logs_changes_and_deletes(web):
    login(web)
    page = web.get("/charts/meals").data
    form = b'action="/meals"'
    assert form in page and form not in web.get("/charts/glucose").data
    assert web.post("/meals", data={"description": "Soup", "when": "2026-09-07T12:00"}).status_code == 400  # no CSRF token
    assert rows() == []
    now = datetime.now().replace(second=0, microsecond=0)
    ok = {"csrf": _csrf(web), "description": "Soup <b>", "when": now.strftime("%Y-%m-%dT%H:%M"), "carbs_g": "12.5"}
    page = web.post("/meals", data=ok, follow_redirects=True).data
    assert b"Meal logged" in page and b"Soup &lt;b&gt;" in page and b"Soup <b>" not in page
    (row,) = rows()
    assert (row["carbs"], row["source"]) == (12.5, "web")
    for bad in ({"description": ""}, {"carbs_g": "lots"}, {"when": "never"}):
        assert b"Could not" in web.post("/meals", data={**ok, **bad}, follow_redirects=True).data
    url = f"/meals/{row['id']}"
    assert web.post(url, data={"description": "x"}).status_code == 400
    assert web.post(url + "/delete").status_code == 400
    page = web.post(url, data={**ok, "description": "Stew", "carbs_g": ""}, follow_redirects=True).data
    assert b"Meal changed" in page
    assert (rows()[0]["detail"], rows()[0]["carbs"]) == ("Stew", None)
    assert b"Meal deleted" in web.post(url + "/delete", data={"csrf": _csrf(web)}, follow_redirects=True).data
    assert rows() == []
    assert web.post(url, data=ok).status_code == 404 and web.post(url + "/delete", data=ok).status_code == 404


def test_count_is_right_after_everything(db):
    """dedupe-report proposes nothing for logged meals near Clarity ones."""
    for i, text in enumerate(["Soup", "Apple", "Chicken salad"]):
        log(text, at(20 * i))
    import_csv((10, 5), (50, 6), (90, 7))
    assert planned_deletions() == 0
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(HealthEvent)) == 4
