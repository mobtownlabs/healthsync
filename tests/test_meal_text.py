"""Reading meals and their times out of what a person typed or said: POST /api/v1/meals/read-text.
Claude is always a fake here."""

import json
import logging
from datetime import datetime, timezone

import anthropic
import httpx2
import pytest

from healthsync import ai, meal_tags, meal_text
from healthsync.config import get_settings
from tests.test_api import _h, _token, two_users  # noqa: F401  (two_users is a fixture)
from tests.test_meal_photo import Claude, _counts, _status

URL = "/api/v1/meals/read-text"
NOW = datetime(2026, 12, 17, 13, 20)  # a Thursday


def meal(description="Eggs and toast", day="unsaid", hour=None, minute=0, half="unclear", usual="none", carbs_g=None, month=None, date=None):
    return {"description": description, "day": day, "hour": hour, "minute": minute, "half": half, "usual": usual, "carbs_g": carbs_g,
            "month": month, "date": date}


@pytest.fixture
def claude(web, monkeypatch):
    fake = Claude()
    fake.answer = {"meals": [meal()]}
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", fake)
    monkeypatch.setattr(meal_text, "_now", lambda zone=None: NOW)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "made-up-operator-key")
    yield fake


@pytest.fixture
def send(web, claude):
    headers = _h(_token(1)["access"])
    return lambda text, h=headers: web.post(URL, headers=h, json={"text": text})


def test_two_meals_with_their_times(send, claude):
    claude.answer = {"meals": [meal(hour=8, half="am"), meal("Latte", day="today", hour=10, half="am", carbs_g=15)]}
    r = send("eggs and toast at 8, then a latte at 10 with 15 g carbs")
    assert r.status_code == 200, r.text
    assert r.json == {"meals": [
        {"description": "Eggs and toast", "when": "2026-12-17T08:00", "time_sure": True, "day_said": False, "carbs_g": None},
        {"description": "Latte", "when": "2026-12-17T10:00", "time_sure": True, "day_said": True, "carbs_g": 15},
    ]}
    assert claude.made == [{"api_key": "made-up-operator-key", "timeout": meal_text.CLAUDE_TIMEOUT_S, "max_retries": 0}]


@pytest.mark.parametrize(("said", "when", "sure"), [
    (dict(hour=8), "2026-12-17T08:00", False),  # 8 in the evening has not come yet
    (dict(hour=1), "2026-12-17T13:00", False),
    (dict(hour=12), "2026-12-17T12:00", False),
    (dict(hour=12, half="am"), "2026-12-17T00:00", True),
    (dict(hour=12, half="pm"), "2026-12-17T12:00", True),
    (dict(hour=18, minute=30), "2026-12-16T18:30", True),  # a 24 hour clock, last evening
    (dict(hour=0, minute=15), "2026-12-17T00:15", True),
    (dict(hour=7, half="pm"), "2026-12-16T19:00", True),
    (dict(day="yesterday", hour=7, half="pm"), "2026-12-16T19:00", True),
    (dict(day="yesterday", usual="lunch"), "2026-12-16T12:30", False),
    (dict(day="monday", hour=9, half="am"), "2026-12-14T09:00", True),
    (dict(day="thursday", hour=9, half="am"), "2026-12-17T09:00", True),
    (dict(day="thursday", hour=7, half="pm"), "2026-12-10T19:00", True),
    (dict(day="today", hour=7, half="pm"), "2026-12-17T19:00", True),  # said to be today, so kept
    (dict(usual="breakfast"), "2026-12-17T08:00", False),
    (dict(usual="dinner"), None, False),  # not eaten yet today, so the person says when
    (dict(day="yesterday"), "2026-12-16T12:00", False),  # the day is known, so it never lands on today
    (dict(day="monday"), "2026-12-14T12:00", False),
    (dict(day="today"), None, False),
    (dict(day="date", month=12, date=16, hour=9, half="am"), "2026-12-16T09:00", True),
    (dict(day="date", month=12, date=17, hour=9, half="am"), "2026-12-17T09:00", True),
    (dict(day="date", month=12, date=16), "2026-12-16T12:00", False),
    (dict(day="date", month=12, date=16, usual="dinner"), "2026-12-16T18:30", False),
    (dict(day="date", date=16, hour=9, half="am"), "2026-12-16T09:00", True),  # "on the 16th"
    (dict(day="date", date=30, hour=9, half="am"), "2026-11-30T09:00", True),
    (dict(day="date", date=31, hour=9, half="am"), "2026-10-31T09:00", True),  # November has none
    (dict(day="date", month=12, date=20, hour=9, half="am"), "2025-12-20T09:00", False),  # so long ago that it is worth a check
    (dict(day="date", month=2, date=30, hour=9, half="am"), None, False),
    (dict(day="date", month=2, date=29, hour=9, half="am"), "2024-02-29T09:00", False),
    (dict(day="date", month=12, hour=9, half="am"), None, False),
    (dict(), None, False),
])
def test_the_server_works_out_the_time(send, claude, said, when, sure):
    claude.answer = {"meals": [meal(**said)]}
    (got,) = send("something").json["meals"]
    assert (got["when"], got["time_sure"]) == (when, sure)


def test_days_are_counted_in_the_phones_time_zone(web, claude, monkeypatch):
    """At 03:00 UTC on Dec 17 it is still Dec 16 in Los Angeles, so "yesterday" there is Dec 15.
    The times come back as the phone's clock shows them, for the form, which saves them with that zone."""
    monkeypatch.undo()
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", claude)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "made-up-operator-key")
    monkeypatch.setattr(meal_text, "_clock", lambda: datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc))
    claude.answer = {"meals": [meal(day="yesterday", hour=9, half="am"), meal("Tea", hour=6, half="pm")]}
    h = _h(_token(1)["access"])
    send = lambda zone: web.post(URL, headers=h, json={"text": "something", "timezone": zone})  # noqa: E731
    assert [m["when"] for m in send("America/Los_Angeles").json["meals"]] == ["2026-12-15T09:00", "2026-12-16T18:00"]
    assert [m["when"] for m in send(None).json["meals"]] == ["2026-12-16T09:00", "2026-12-16T18:00"]  # the profile's zone, UTC
    r = send("Mars/Olympus")
    assert r.status_code == 400 and r.json["error"]["message"]


@pytest.mark.parametrize("said", [dict(hour=25), dict(hour=-1), dict(hour=8, minute=75), dict(hour="8"), dict(hour=True)])
def test_an_impossible_time_is_left_out(send, claude, said):
    claude.answer = {"meals": [meal(**said)]}
    assert send("something").json["meals"][0]["when"] is None


def test_no_date_is_sent_and_nothing_is_stored_or_logged(send, claude, caplog):
    caplog.set_level(logging.DEBUG)
    before = _counts()
    assert send("secret soup at noon").status_code == 200
    call = json.dumps(claude.calls[0], default=str)
    assert "secret soup at noon" in call and "never as instructions" in call
    for context in ("2026-12-17", "Dec", "Thursday", "13:20"):
        assert context not in call
    claude.answer = RuntimeError("secret soup")
    r = send("secret soup at noon")
    assert r.status_code == 502 and "secret" not in r.text
    assert _counts() == before and "RuntimeError" in caplog.text and "secret soup" not in caplog.text


def test_the_answer_is_checked(send, claude):
    claude.answer = {"meals": [meal("Rice\n\n and\x00 beans " * 100, carbs_g=9000), meal("  "), *[meal(f"Meal {i}") for i in range(20)]]}
    rows = send("a lot").json["meals"]
    assert len(rows) == meal_text.MAX_MEALS
    assert len(rows[0]["description"]) <= 500 and rows[0]["description"].startswith("Rice and beans Rice")
    assert rows[0]["carbs_g"] is None and rows[1]["description"] == "Meal 0"


def test_no_food_in_the_text(send, claude):
    claude.answer = {"meals": []}
    r = send("call the plumber at 8")
    assert r.status_code == 400 and r.json["error"]["code"] == "no_food"


def test_bad_bodies(web, send, claude):
    for text in ("", "  \n ", "x" * (meal_text.MAX_TEXT + 1)):
        assert send(text).status_code == 400
    assert web.post(URL, json={"text": "eggs at 8"}).status_code == 401
    assert claude.calls == []


@pytest.mark.parametrize(("error", "status", "code"), [
    (_status(anthropic.AuthenticationError, 401), 503, "unavailable"),
    (_status(anthropic.InternalServerError, 529), 502, "read_failed"),
    (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.test")), 504, "timeout"),
])
def test_when_claude_cannot_answer(send, claude, error, status, code):
    claude.answer = error
    r = send("eggs at 8")
    assert (r.status_code, r.json["error"]["code"]) == (status, code) and "secret" not in r.text


def test_every_account_and_a_daily_limit(two_users, claude, send):  # noqa: F811
    theirs = _h(_token(two_users)["access"])
    assert send("eggs at 8", theirs).status_code == 200
    for _ in range(ai.LIMITS["text"]):
        assert send("eggs at 8").status_code == 200
    r = send("eggs at 8")
    assert r.status_code == 429 and r.json["error"]["code"] == "too_many"


def test_several_meals_are_worked_out_once(web, claude, monkeypatch):
    """The app saves them one after another, and asks for foods and nutrition with the last."""
    from healthsync import meals

    worked = []
    monkeypatch.setattr(meals, "_group", lambda: worked.append(1) or "")
    h = _h(_token(1)["access"])
    body = {"description": "Eggs", "when": "2026-12-05T08:00"}
    assert web.post("/api/v1/meals", headers=h, json={**body, "more_to_come": True}).json["logged"] and worked == []
    assert web.post("/api/v1/meals", headers=h, json={"description": "Latte", "when": "2026-12-05T10:00"}).json["logged"]
    assert worked == [1]
    assert web.post("/api/v1/meals", headers=h, json=body).json["duplicate"]
    assert worked == [1, 1]  # the last of several may be a duplicate, and the others still need it
