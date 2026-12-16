"""Medication schedules: the next due time, state, countdown, reminders and suggestions. Made-up data."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from healthsync import schedules
from healthsync.db.models import MedicationDose, MedicationSchedule, session_scope
from tests.conftest import set_profile
from tests.test_web import _csrf, login


def test_website_doses_page_and_home_line(web):
    login(web)
    page = web.get("/dose").text
    assert "Add a schedule" in page and 'class="card dose-card"' not in page
    form = {"csrf": _csrf(web), "drug": "ExampleMed", "pattern": "weekly", "weekday": "6", "time_of_day": "08:00",
            "dose_mg": "2.5", "remind_before": ["720", "60"], "overdue_after_hours": "4"}
    r = web.post("/dose/schedule", data=form, follow_redirects=True)
    assert "Saved the schedule for examplemed, every Sunday at 8:00 am." in r.text
    bad = web.post("/dose/schedule", data={**form, "drug": "othermed", "weekday": ""}, follow_redirects=True)
    assert "Could not save that schedule" in bad.text

    # No dose yet: a countdown with no progress bar.
    page = web.get("/dose").text
    assert 'class="card dose-card"' in page and "No dose logged yet" in page and "Log dose now" in page
    assert "role=progressbar" not in page
    # Log dose now uses the current time.
    web.post("/dose", data={"csrf": _csrf(web), "drug": "examplemed", "dose_mg": "2.5"})
    page = web.get("/dose").text
    assert "Last dose less than a minute ago" in page and "role=progressbar" in page and "On track" in page
    assert "Next dose in " in page and "8:00 am" in page
    assert "value=720 checked" in page

    home = web.get("/").text
    assert "Next dose</span>" in home and 'href="/dose">examplemed,' in home

    with session_scope() as s:
        sid = s.scalars(select(MedicationSchedule.id)).one()
    r = web.post("/dose/schedule", data={**form, "id": str(sid), "has_active": "1", "pattern": "daily"}, follow_redirects=True)
    assert "every day at 8:00 am" in r.text  # unchecked Active pauses it
    assert "is paused" in r.text and "Next dose</span>" not in web.get("/").text
    assert web.post(f"/dose/schedule/{sid}/delete", data={"csrf": _csrf(web)}).status_code == 302
    assert web.post(f"/dose/schedule/{sid}/delete", data={"csrf": _csrf(web)}).status_code == 404

NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")


def sched(pattern="daily", time_of_day="08:00", every_n_days=None, weekday=None, **kw):
    base = {"id": 1, "drug": "examplemed", "dose_mg": None, "notes": "", "remind_before": [60], "overdue_after_hours": 4, "show_name": False, "active": True}
    return SimpleNamespace(pattern=pattern, time_of_day=time_of_day, every_n_days=every_n_days, weekday=weekday,
                           **{**base, **kw})


def at(y, mo, d, h=0, mi=0, tz=UTC):
    return datetime(y, mo, d, h, mi, tzinfo=tz)


# ---------------------------------------------------------------- next due, per pattern


def test_daily_counts_from_the_last_dose():
    s = sched("daily")
    now = at(2026, 6, 10, 12)
    assert schedules.next_due(s, datetime(2026, 6, 10, 8, 5), now) == datetime(2026, 6, 11, 8, 0)
    # Early (7:30) and late (11:00) doses both count for today's 8:00.
    assert schedules.next_due(s, datetime(2026, 6, 10, 7, 30), now) == datetime(2026, 6, 11, 8, 0)
    assert schedules.next_due(s, datetime(2026, 6, 10, 11, 0), now) == datetime(2026, 6, 11, 8, 0)
    # A missed day stays due (in the past) rather than skipping ahead.
    assert schedules.next_due(s, datetime(2026, 6, 8, 8, 0), now) == datetime(2026, 6, 9, 8, 0)


def test_daily_with_no_dose_is_the_next_scheduled_time():
    s = sched("daily")
    assert schedules.next_due(s, None, at(2026, 6, 10, 7)) == datetime(2026, 6, 10, 8, 0)
    assert schedules.next_due(s, None, at(2026, 6, 10, 9)) == datetime(2026, 6, 11, 8, 0)


def test_every_n_days_moves_with_late_and_early_doses():
    s = sched("every_n_days", "21:00", every_n_days=3)
    now = at(2026, 6, 10, 12)
    assert schedules.next_due(s, datetime(2026, 6, 9, 21, 0), now) == datetime(2026, 6, 12, 21, 0)
    # A day late moves the next one a day later.
    assert schedules.next_due(s, datetime(2026, 6, 10, 21, 0), now) == datetime(2026, 6, 13, 21, 0)
    # A little early counts for that evening.
    assert schedules.next_due(s, datetime(2026, 6, 9, 19, 0), now) == datetime(2026, 6, 12, 21, 0)
    assert schedules.next_due(s, None, at(2026, 6, 10, 22)) == datetime(2026, 6, 11, 21, 0)


def test_weekly_late_and_early_doses_count_for_the_nearest_sunday():
    s = sched("weekly", weekday=6)  # Sunday 8:00
    now = at(2026, 6, 10, 12)  # a Wednesday
    assert schedules.next_due(s, datetime(2026, 6, 7, 8, 0), now) == datetime(2026, 6, 14, 8, 0)
    assert schedules.next_due(s, datetime(2026, 6, 8, 19, 0), now) == datetime(2026, 6, 14, 8, 0)  # Monday, late
    assert schedules.next_due(s, datetime(2026, 6, 6, 9, 0), now) == datetime(2026, 6, 14, 8, 0)  # Saturday, early
    # Thursday is nearer the following Sunday, so it counts for that one.
    assert schedules.next_due(s, datetime(2026, 6, 11, 9, 0), now) == datetime(2026, 6, 21, 8, 0)
    assert schedules.next_due(s, None, now) == datetime(2026, 6, 14, 8, 0)
    assert schedules.next_due(s, None, at(2026, 6, 14, 9)) == datetime(2026, 6, 21, 8, 0)


# ---------------------------------------------------------------- daylight saving


def test_weekly_keeps_its_local_time_across_spring_forward():
    s = sched("weekly", weekday=6)
    dose = datetime(2026, 3, 1, 8, 0)  # Sunday before the US change on March 8
    now = datetime(2026, 3, 4, 12, 0, tzinfo=NY)
    due = schedules.next_due(s, dose, now)
    assert due == datetime(2026, 3, 8, 8, 0)
    placed = schedules.place(due, NY)
    assert placed.utcoffset() == timedelta(hours=-4)
    assert placed.astimezone(UTC) - schedules.place(dose, NY).astimezone(UTC) == timedelta(days=7) - timedelta(hours=1)
    row = schedules.schedule_status(s, SimpleNamespace(ts=dose, dose_mg=None), now)
    assert row["next_due_at"] == "2026-03-08T08:00:00-04:00"
    assert row["seconds_until_next"] == int((placed.astimezone(UTC) - now.astimezone(UTC)).total_seconds())
    assert row["seconds_until_next"] == 3 * 86400 + 19 * 3600  # Wednesday noon to Sunday 8:00, an hour short


def test_daily_across_fall_back_and_a_skipped_time():
    s = sched("daily", "01:30")
    now = datetime(2026, 10, 31, 12, 0, tzinfo=NY)
    due = schedules.next_due(s, datetime(2026, 10, 31, 1, 30), now)
    assert due == datetime(2026, 11, 1, 1, 30)
    assert schedules.place(due, NY).utcoffset() == timedelta(hours=-4)  # the first 1:30
    # 2:30 does not exist on March 8; it moves to 3:30 daylight time.
    assert schedules.place(datetime(2026, 3, 8, 2, 30), NY) == datetime(2026, 3, 8, 3, 30, tzinfo=NY)


# ---------------------------------------------------------------- state, words and reminders


def test_state_window():
    due = at(2026, 6, 10, 8)
    assert schedules.state_of(due, due - timedelta(hours=2)) == "ok"
    assert schedules.state_of(due, due - timedelta(minutes=30)) == "due"
    assert schedules.state_of(due, due + timedelta(hours=1)) == "due"
    assert schedules.state_of(due, due + timedelta(hours=3)) == "overdue"


def test_duration_and_when_text():
    assert schedules.duration_text(3 * 86400 + 4 * 3600 + 120) == "3 days 4 hours"
    assert schedules.duration_text(3600) == "1 hour"
    assert schedules.duration_text(2 * 3600 + 5 * 60) == "2 hours 5 minutes"
    assert schedules.duration_text(20) == "less than a minute"
    now = at(2026, 6, 10, 12)
    assert schedules.when_text(datetime(2026, 6, 14, 8, 0), now) == "Sunday 8:00 am"
    assert schedules.when_text(datetime(2026, 6, 11, 20, 0), now) == "tomorrow 8:00 pm"


def test_status_countdown_and_reminder_plan():
    s = sched("weekly", weekday=6, remind_before=[720, 60])
    now = at(2026, 6, 11, 12)  # Thursday noon
    row = schedules.schedule_status(s, SimpleNamespace(ts=datetime(2026, 6, 7, 8, 0), dose_mg=2.5), now)
    assert row["state"] == "ok"
    assert row["since_text"] == "Last dose 4 days 4 hours ago"
    assert row["summary"] == "Next dose in 2 days 20 hours, Sunday 8:00 am"
    assert 0.5 < row["progress"] < 0.7
    plan = row["reminders"]
    first = [(r["kind"], r["at"]) for r in plan[:4]]
    assert first == [("heads_up", "2026-06-13T20:00:00+00:00"), ("heads_up", "2026-06-14T07:00:00+00:00"),
                     ("due", "2026-06-14T08:00:00+00:00"), ("overdue", "2026-06-14T12:00:00+00:00")]
    # Without show_name the text never names the drug.
    assert all("examplemed" not in r["body"] for r in plan)
    assert plan[0]["body"] == "Your dose is due in 12 hours." and plan[0]["title"] == "Dose reminder"
    # The plan covers the week ahead, with one overdue nudge only.
    assert [r["kind"] for r in plan].count("overdue") == 1
    named = schedules.schedule_status(sched("weekly", weekday=6, show_name=True), None, now)["reminders"]
    assert named[0]["body"] == "Your examplemed dose is due in 1 hour."


def test_overdue_plan_keeps_only_future_times():
    s = sched("daily")
    now = at(2026, 6, 10, 9, 30)  # due at 8:00 today, not taken yet
    row = schedules.schedule_status(s, SimpleNamespace(ts=datetime(2026, 6, 9, 8, 0), dose_mg=None), now)
    assert row["state"] == "due" and row["seconds_until_next"] == -5400
    assert row["summary"].startswith("Due now")
    assert row["reminders"][0]["kind"] == "overdue"
    assert all(r["at"] > now.isoformat() for r in row["reminders"])
    later = schedules.schedule_status(s, SimpleNamespace(ts=datetime(2026, 6, 9, 8, 0), dose_mg=None), at(2026, 6, 10, 11))
    assert later["state"] == "overdue" and later["summary"] == "Overdue by 3 hours, due today 8:00 am"


# ---------------------------------------------------------------- suggestions


def test_suggestions_need_three_regular_doses():
    weekly = [datetime(2026, 5, 3, 8, 10) + timedelta(days=7 * i, minutes=10 * (i % 2)) for i in range(4)]
    found = schedules.suggest_for(weekly, [2.5] * 4)
    assert found["pattern"] == "weekly" and found["weekday"] == 6 and found["time_of_day"] == "08:15"
    assert found["dose_mg"] == 2.5 and found["based_on_doses"] == 4
    assert schedules.suggest_for(weekly[:2], [2.5, 2.5]) is None
    daily = [datetime(2026, 5, 1, 23, 50) + timedelta(days=i, minutes=20 * (i % 2)) for i in range(5)]
    assert schedules.suggest_for(daily, [None] * 5)["pattern"] == "daily"
    assert schedules.suggest_for(daily, [None] * 5)["time_of_day"] == "00:00"
    every3 = [datetime(2026, 5, 1, 21) + timedelta(days=3 * i) for i in range(3)]
    assert schedules.suggest_for(every3, [None] * 3)["every_n_days"] == 3
    irregular = [datetime(2026, 5, 1), datetime(2026, 5, 2), datetime(2026, 5, 9), datetime(2026, 5, 10)]
    assert schedules.suggest_for(irregular, [None] * 4) is None


def test_create_update_and_status_from_the_database(db):
    set_profile(timezone="America/New_York", drug_aliases="brandmed=examplemed")
    with session_scope() as s:
        created = schedules.create(s, drug="BrandMed", pattern="weekly", weekday=6, time_of_day="8:00")
        assert created["drug"] == "examplemed" and created["time_of_day"] == "08:00"
        assert created["remind_before"] == [60] and created["overdue_after_hours"] == 4
        with pytest.raises(schedules.ScheduleError):
            schedules.create(s, drug="examplemed", pattern="daily", time_of_day="09:00")
        with pytest.raises(schedules.ScheduleError):
            schedules.create(s, drug="othermed", pattern="every_n_days", time_of_day="09:00")
        changed = schedules.update(s, created["id"], pattern="daily")
        assert changed["weekday"] is None and changed["description"] == "Every day at 8:00 am"
        for i in range(3):
            s.add(MedicationDose(drug="examplemed", ts=datetime(2026, 6, 1, 8, 0) + timedelta(days=i), source="test"))
        s.add(MedicationDose(drug="examplemed", ts=datetime(2030, 1, 1, 8, 0), source="test"))  # in the future, ignored
    now = datetime(2026, 6, 3, 20, 0, tzinfo=NY)
    with session_scope() as s:
        out = schedules.status(s, now)
        assert out["timezone"] == "America/New_York"
        assert out["schedules"][0]["last_dose"] == "2026-06-03T08:00"
        assert out["schedules"][0]["next_due"] == "2026-06-04T08:00"
        assert schedules.next_dose(s, now)["drug"] == "examplemed"
        assert schedules.suggestions(s)[0]["scheduled"] is True
        assert schedules.delete(s, created["id"]) and schedules.next_dose(s, now) is None


def test_mcp_dose_schedule_tool(db):
    import asyncio
    import json

    from healthsync.mcp_server.app import READ, build_server, instructions

    with session_scope() as s:
        schedules.create(s, drug="examplemed", pattern="daily", time_of_day="08:00")
        s.add(MedicationDose(drug="examplemed", ts=datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0) - timedelta(hours=3),
                             source="test"))
    server = build_server()
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert tools["dose_schedule"].annotations == READ
    assert "dose_schedule" in instructions()
    data = json.loads(asyncio.run(server.call_tool("dose_schedule", {})).content[0].text)
    row = data["schedules"][0]
    assert row["drug"] == "examplemed" and row["since_text"] == "Last dose 3 hours ago"
    assert row["next_due"] and "reminders" not in row
