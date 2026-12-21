"""The Recent view on Home: glucose and sleep cards."""

from datetime import datetime, time, timedelta

from healthsync import recent
from healthsync.db.models import GlucoseReading, SyncState, session_scope
from healthsync.db.upsert import upsert_raw
from tests.conftest import set_profile

NOW = datetime(2026, 12, 21, 13, 40)


def seed_glucose(days: int, today_until: datetime, source: str = "clarity_csv"):
    """Today every 5 minutes at 100 until `today_until`, and earlier days with 280 readings each,
    4 of every 5 at 100 and 1 at 180 (80% in range)."""
    today = NOW.date()
    with session_scope() as s:
        t = datetime.combine(today, time())
        while t <= today_until:
            s.add(GlucoseReading(ts=t, mg_dl=100, device="d1", source=source))
            t += timedelta(minutes=5)
        for back in range(1, days):
            midnight = datetime.combine(today - timedelta(days=back), time())
            for i in range(280):
                s.add(GlucoseReading(ts=midnight + timedelta(minutes=5 * i), mg_dl=180 if i % 5 == 4 else 100,
                                     device="d1", source=source))


def seed_oura_nights(last_night: float | None, earlier: float, nights: int):
    today = NOW.date()
    rows = []
    for back in range(nights):
        hours = last_night if back == 0 else earlier
        if hours is None:
            continue
        day = today - timedelta(days=back)
        rows.append({"source": "oura", "kind": "sleep", "record_id": f"s{back}", "day": day,
                     "payload": {"type": "long_sleep", "total_sleep_duration": round(hours * 3600)}})
    with session_scope() as s:
        upsert_raw(s, rows)
    set_profile(sex="male", birth_date="1980-01-01", height_cm=180)


def test_glucose_ladder_and_verdict(db):
    seed_glucose(days=31, today_until=NOW)
    with session_scope() as s:
        c = recent.glucose_card(s, "today", NOW)
    assert [x["label"] for x in c["cells"]] == ["Today", "3 days", "7 days", "30 days"]
    assert c["cells"][0]["value"] == 100.0 and c["cells"][0]["display"] == "100%" and c["cells"][0]["note"] == "in range"
    assert c["cells"][3]["value"] == 80.0 and c["cells"][3]["note"] == "usual"
    assert c["headline"] == 0 and c["verdict"] == "better" and c["verdict_text"] == "better"
    assert c["footnote"] == "As of 1:35 pm"
    assert c["series"][-1][0] == "2026-12-21T13:35"


def test_glucose_footnote_names_the_phone(db):
    seed_glucose(days=31, today_until=NOW, source="health_connect")
    with session_scope() as s:
        assert recent.glucose_card(s, "today", NOW)["footnote"] == "As of 1:35 pm, from your phone"


def test_glucose_today_needs_twelve_readings(db):
    seed_glucose(days=31, today_until=datetime(2026, 12, 21, 0, 50))  # 11 readings today
    with session_scope() as s:
        c = recent.glucose_card(s, "today", datetime(2026, 12, 21, 0, 55))
    assert c["cells"][0]["value"] is None and c["cells"][0]["display"] == "–" and c["verdict"] is None


def test_glucose_window_needs_half_its_days(db):
    seed_glucose(days=2, today_until=NOW)  # readings on 2 of the last 7 days
    with session_scope() as s:
        assert recent.glucose_card(s, "7d", NOW)["cells"][2]["value"] is None


def test_sleep_ladder_uses_nights(db):
    seed_oura_nights(last_night=6.67, earlier=7.33, nights=31)
    with session_scope() as s:
        c = recent.sleep_card(s, "today", NOW)
    assert [x["label"] for x in c["cells"]] == ["Last night", "3 nights", "7 nights", "30 nights"]
    assert c["cells"][0]["display"] == "6 h 40 m"
    assert c["verdict"] == "worse"  # further from 7 to 9 h than the usual
    assert c["footnote"].startswith("From Oura")
    assert len(c["series"]) == 7


def test_sleep_footnote_has_sync_time(db):
    seed_oura_nights(last_night=6.67, earlier=7.33, nights=31)
    with session_scope() as s:
        s.add(SyncState(source="oura", last_success=datetime(2026, 12, 21, 8, 1)))
    with session_scope() as s:
        assert recent.sleep_card(s, "today", NOW)["footnote"] == "From Oura, synced 8:01 am"


def test_sleep_waiting_before_sync(db):
    seed_oura_nights(last_night=None, earlier=7.33, nights=31)  # no row for today yet
    with session_scope() as s:
        c = recent.sleep_card(s, "today", datetime(2026, 12, 21, 7, 30))
    assert c["cells"][0]["value"] is None and c["verdict"] is None
    assert c["footnote"] == "Waiting for last night"


def test_week_moves_the_headline(db):
    seed_glucose(days=31, today_until=NOW)
    with session_scope() as s:
        assert recent.glucose_card(s, "7d", NOW)["headline"] == 2


def test_verdict_rules():
    assert recent._verdict(100, 80, 2, "up") == "better"
    assert recent._verdict(70, 80, 2, "up") == "worse"
    assert recent._verdict(81, 80, 2, "up") == "usual"
    assert recent._verdict(5000, 4000, 0.07, "neutral", rel=True) == "more"
    assert recent._verdict(3000, 4000, 0.07, "neutral", rel=True) == "less"
    assert recent._verdict(4100, 4000, 0.07, "neutral", rel=True) == "usual"
    assert recent._verdict(None, 80, 2, "up") is None
    assert recent._verdict(80, None, 2, "up") is None
