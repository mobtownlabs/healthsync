"""Home page highlights: each measure against the person's own recent baseline."""

from datetime import date, timedelta

import pytest

from healthsync import queries
from healthsync.db.models import session_scope
from tests.conftest import set_profile
from tests.test_web import login

TODAY = date(2026, 12, 6)


def _series(recent: float, baseline: float, days: int = 35, end: date = TODAY, recent_days: int = 7):
    return [(end - timedelta(days=i), recent if i < recent_days else baseline) for i in range(days)][::-1]


@pytest.fixture
def fake(monkeypatch):
    data: dict[str, list] = {}
    monkeypatch.setattr(queries, "_daily_series", lambda session, key, start, end: data.get(key, []))
    return data


def _metric(result, key):
    return next(m for m in result["metrics"] if m["key"] == key)


def test_direction_follows_the_measure(db, fake):
    set_profile(sex="male", birth_date="1980-01-01", height_cm=180)
    fake["hrv"] = _series(50, 40)  # higher HRV is better
    fake["resting_hr"] = _series(58, 62)  # lower resting heart rate is better
    fake["steps"] = _series(6000, 9000)  # fewer steps is worse
    fake["tir"] = _series(95, 94)  # within 2 points is steady
    with session_scope() as s:
        h = queries.home_highlights(s, TODAY)
    assert _metric(h, "hrv")["direction"] == "better" and _metric(h, "hrv")["change_text"].startswith("up 10 ms")
    assert _metric(h, "resting_hr")["direction"] == "better" and "down" in _metric(h, "resting_hr")["change_text"]
    assert _metric(h, "steps")["direction"] == "worse"
    assert _metric(h, "tir")["direction"] == "steady"
    assert h["summary"] == {"improving": 2, "worse": 1, "steady": 1, "total": 4,
                            "text": "Better on 2 of 4 measures than your own recent baseline, worse on 1, steady on 1."}
    assert _metric(h, "sleep")["display"] == "No recent data"


def test_range_measures_judge_by_distance_to_healthy(db, fake):
    set_profile(sex="male", birth_date="1980-01-01", height_cm=180)
    fake["sleep"] = _series(7.5, 6.0)  # into the 7 to 9 hour range
    fake["weight"] = _series(205, 215)  # toward a healthy BMI at 180 cm
    with session_scope() as s:
        h = queries.home_highlights(s, TODAY)
    assert _metric(h, "sleep")["direction"] == "better"
    assert _metric(h, "weight")["direction"] == "better" and _metric(h, "weight")["zone"]["label"]


def test_weight_without_height_is_not_judged(db, fake):
    set_profile(height_cm=0)
    fake["weight"] = _series(205, 215)
    with session_scope() as s:
        m = _metric(queries.home_highlights(s, TODAY), "weight")
    assert m["direction"] is None and m["change_text"].startswith("down 10.0 lb")


def test_windows_end_at_each_measures_latest_data(db, fake):
    fake["tir"] = _series(90, 80, end=TODAY - timedelta(days=4))  # an upload from four days ago still counts
    fake["hrv"] = _series(50, 40, end=TODAY - timedelta(days=20))  # too old
    with session_scope() as s:
        h = queries.home_highlights(s, TODAY)
    assert _metric(h, "tir")["as_of"] == (TODAY - timedelta(days=4)).isoformat() and _metric(h, "tir")["direction"] == "better"
    assert _metric(h, "hrv")["display"] == "No recent data" and _metric(h, "hrv")["direction"] is None


def test_no_baseline_means_no_comparison(db, fake):
    fake["hrv"] = _series(50, 40, days=7)  # only a week of data
    with session_scope() as s:
        h = queries.home_highlights(s, TODAY)
    assert _metric(h, "hrv")["value"] == 50 and _metric(h, "hrv")["direction"] is None
    assert h["summary"]["total"] == 0 and "Not enough recent data" in h["summary"]["text"]


def test_home_page_shows_tiles_and_links(web, fake):
    fake["hrv"] = _series(50, 40, end=date.today())
    login(web)
    page = web.get("/").text
    assert "Better on 1 of 1 measures" in page and "HRV" in page and "<svg class=spark" in page
    assert 'href="/charts/body#hrv"' in page and 'href="/connections"' in page and 'href="/dose"' in page and 'href="/readout"' in page
