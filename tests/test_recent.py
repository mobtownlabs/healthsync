"""The Recent view on Home: glucose, sleep, activity and meals cards."""

from datetime import date, datetime, time, timedelta, timezone

import pytest

from healthsync import recent
from healthsync.db.models import GlucoseReading, HealthEvent, PhoneSample, SyncState, session_scope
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


def test_sleep_missing_after_noon(db):
    seed_oura_nights(last_night=None, earlier=7.33, nights=31)
    with session_scope() as s:
        assert recent.sleep_card(s, "today", datetime(2026, 12, 21, 12, 0))["footnote"] == "No sleep recorded last night"


def seed_garmin_nights(hours: float, nights: int):
    today = NOW.date()
    rows = [{"source": "garmin", "kind": "sleep_daily", "record_id": f"gs{b}", "day": today - timedelta(days=b),
             "payload": {"sleepTimeSeconds": round(hours * 3600)}} for b in range(nights)]
    with session_scope() as s:
        upsert_raw(s, rows)


def test_sleep_card_for_a_garmin_only_sleeper(db):
    seed_garmin_nights(hours=6.5, nights=10)
    with session_scope() as s:
        c = recent.sleep_card(s, "today", NOW)
        nights = recent.timeline(s, NOW - timedelta(days=7), NOW)["sleep"]
    assert c["cells"][0]["display"] == "6 h 30 m" and c["footnote"].startswith("From Garmin")
    assert c["cells"][0]["value"] == nights[-1]["hours"]  # card and chart agree


def test_empty_garmin_night_does_not_hide_a_phone_night(db):
    with session_scope() as s:
        upsert_raw(s, [{"source": "garmin", "kind": "sleep_daily", "record_id": "empty", "day": NOW.date(), "payload": {}}])
        s.add(PhoneSample(platform="health_connect", external_id="sl-e", type="sleep", start_ts=datetime(2026, 12, 21, 0, 10),
                          end_ts=datetime(2026, 12, 21, 7, 10), day=NOW.date(), value=400, source_app="a", device="d"))
    with session_scope() as s:
        c = recent.sleep_card(s, "today", NOW)
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"]
    assert c["cells"][0]["display"] == "6 h 40 m" and c["footnote"].startswith("From your phone")
    assert [x["source"] for x in n] == ["health_connect"]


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


# ---------------------------------------------------------------- activity and meals

_ids = iter(range(1, 1_000_000))


def seed_phone_steps(days: int, per_hour: int, today_per_hour: int, until: datetime):
    """One sample an hour from 7 am. Today has `today_per_hour` up to `until`, each earlier day
    `per_hour` for 7 am to 9 pm."""
    today = NOW.date()
    with session_scope() as s:
        for back in range(0, days + 1):
            day = today - timedelta(days=back)
            for hour in range(7, 22):
                start = datetime.combine(day, time(hour))
                if back == 0 and start > until:
                    break
                s.add(PhoneSample(platform="health_connect", external_id=f"st{next(_ids)}", type="steps",
                                  start_ts=start, end_ts=start + timedelta(hours=1), day=day,
                                  value=today_per_hour if back == 0 else per_hour, unit="count",
                                  source_app="app1", device="d1"))


def seed_garmin_steps(days: int, steps: int):
    today = NOW.date()
    rows = [{"source": "garmin", "kind": "steps_daily", "record_id": f"g{b}", "day": today - timedelta(days=b),
             "payload": {"totalSteps": steps}} for b in range(days)]
    with session_scope() as s:
        upsert_raw(s, rows)


def seed_phone_workout(start: datetime, minutes: int, activity: str):
    with session_scope() as s:
        s.add(PhoneSample(platform="health_connect", external_id=f"wo{next(_ids)}", type="workout", start_ts=start,
                          end_ts=start + timedelta(minutes=minutes), day=start.date(), value=None,
                          detail={"activity": activity, "duration_min": minutes}))


def seed_meals(days: int, per_day: list[tuple[int, int]], today: list[tuple[int, int]],
               last_week_per_day: list[tuple[int, int]] | None = None, descriptions: dict | None = None):
    """Meals as (hour, kcal) on each of `days` earlier days, and `today`. last_week_per_day replaces
    per_day on the 7 days before today."""
    base = NOW.date()
    with session_scope() as s:
        for back in range(1, days + 1):
            meals = last_week_per_day if last_week_per_day and back <= 7 else per_day
            for hour, kcal in meals:
                s.add(HealthEvent(ts=datetime.combine(base - timedelta(days=back), time(hour)), kind="meal",
                                  source="app", est_kcal=kcal, detail="food"))
        for hour, kcal in today:
            s.add(HealthEvent(ts=datetime.combine(base, time(hour)), kind="meal", source="app", est_kcal=kcal,
                              detail=(descriptions or {}).get(hour, "food")))


def test_steps_compared_by_this_time(db):
    seed_phone_steps(days=30, per_hour=300, today_per_hour=400, until=NOW)
    with session_scope() as s:
        c = recent.activity_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "2,800" and c["cells"][0]["note"] == "usual 2,100 by 1:40 pm"
    assert c["verdict"] == "better"
    assert c["cells"][1]["note"] == "a day"
    assert c["cells"][3]["note"] == "usual"
    assert [x["label"] for x in c["cells"]] == ["Today", "3 days", "7 days", "30 days"]


def test_steps_without_phone_samples_has_no_verdict(db):
    seed_garmin_steps(days=31, steps=9000)
    with session_scope() as s:
        c = recent.activity_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "9,000" and c["cells"][0]["note"] == "steps" and c["verdict"] is None


def test_steps_by_time_needs_seven_days(db):
    seed_phone_steps(days=5, per_hour=300, today_per_hour=400, until=NOW)
    with session_scope() as s:
        c = recent.activity_card(s, "today", NOW)
    assert c["verdict"] is None and c["cells"][0]["note"] == "steps"


def test_garmin_steps_footnote_has_sync_time(db):
    seed_garmin_steps(days=31, steps=9000)
    with session_scope() as s:
        s.add(SyncState(source="garmin", last_success=datetime(2026, 12, 21, 13, 5)))
    with session_scope() as s:
        assert recent.activity_card(s, "today", NOW)["footnote"] == "Steps from Garmin, synced 1:05 pm"


def test_usual_by_time_is_mean_running_total():
    d1, d2 = datetime(2026, 12, 19), datetime(2026, 12, 20)
    totals = {d1.date(): [(d1.replace(hour=8), 100.0), (d1.replace(hour=14), 500.0)],
              d2.date(): [(d2.replace(hour=9), 300.0)]}
    assert recent._usual_by_time(totals, time(12, 0)) == 200.0
    assert recent._usual_by_time({}, time(12, 0)) is None


def test_activity_footnote_lists_todays_workouts(db):
    seed_phone_workout(start=datetime(2026, 12, 21, 10, 30), minutes=52, activity="running")
    with session_scope() as s:
        assert "1 workout today, Running 52 min" in recent.activity_card(s, "today", NOW)["footnote"]


def test_meals_today_against_usual_by_time(db):
    seed_meals(days=10, per_day=[(8, 500), (13, 700), (19, 900)], today=[(8, 500), (12, 600)])
    with session_scope() as s:
        c = recent.meals_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "1,100 kcal" and c["cells"][0]["note"] == "2 meals"
    assert c["verdict"] == "usual"
    assert c["cells"][3]["note"] == "usual"


def test_no_meals_yet(db):
    seed_meals(days=10, per_day=[(8, 500)], today=[])
    with session_scope() as s:
        c = recent.meals_card(s, "today", datetime(2026, 12, 21, 7, 0))
    assert c["cells"][0]["display"] == "No meals yet" and c["verdict"] is None


def test_meals_week_is_neutral(db):
    seed_meals(days=40, per_day=[(8, 1000), (13, 1000)], today=[], last_week_per_day=[(8, 1500), (13, 1500)])
    with session_scope() as s:
        c = recent.meals_card(s, "7d", NOW)
    assert c["verdict"] == "more" and c["verdict_text"] == "more than usual"


def test_meals_footnote_names_the_biggest_rise(db):
    seed_meals(days=10, per_day=[(8, 500)], today=[(8, 500)], descriptions={8: "Bagel"})
    with session_scope() as s:
        day = datetime.combine(NOW.date(), time())
        for i in range(0, 40):
            s.add(GlucoseReading(ts=day + timedelta(hours=7, minutes=5 * i), mg_dl=100 if i < 13 else 158,
                                 device="d1", source="clarity_csv"))
    with session_scope() as s:
        assert "Biggest rise today, Bagel, +58 mg/dL" in recent.meals_card(s, "today", NOW)["footnote"]


def test_no_step_verdict_before_the_usual_day_starts(db):
    early = datetime(2026, 12, 21, 6, 30)
    seed_phone_steps(days=30, per_hour=300, today_per_hour=400, until=early)  # baseline steps start at 7 am
    with session_scope() as s:
        s.add(PhoneSample(platform="health_connect", external_id=f"st{next(_ids)}", type="steps",
                          start_ts=datetime(2026, 12, 21, 6, 0), end_ts=datetime(2026, 12, 21, 6, 10),
                          day=early.date(), value=50, unit="count", source_app="app1", device="d1"))
    with session_scope() as s:
        c = recent.activity_card(s, "today", early)
    assert c["cells"][0]["display"] == "50" and c["verdict"] is None


def test_no_meal_verdict_before_the_usual_first_meal(db):
    seed_meals(days=10, per_day=[(8, 500), (13, 700)], today=[(6, 200)])
    with session_scope() as s:
        c = recent.meals_card(s, "today", datetime(2026, 12, 21, 6, 30))
    assert c["cells"][0]["display"] == "200 kcal" and c["verdict"] is None


def test_unestimated_meals_do_not_lower_the_usual(db):
    seed_meals(days=10, per_day=[(8, 500), (13, 700)], today=[(8, 500), (12, 700)])
    with session_scope() as s:
        for back in range(11, 21):  # earlier days with a meal but no estimate
            s.add(HealthEvent(ts=datetime.combine(NOW.date() - timedelta(days=back), time(13)), kind="meal",
                              source="app", est_kcal=None, detail="food"))
    with session_scope() as s:
        c = recent.meals_card(s, "today", NOW)
    assert c["verdict"] == "usual"


# ---------------------------------------------------------------- recent_view


def connect(*sources: str):
    """Save made-up credentials, so the sources count as connected."""
    from healthsync import tenancy

    store = tenancy.user_token_store()
    for source in sources:
        if source == "oura":
            store.save("oura", {"access_token": "made-up"})
        elif source == "garmin":
            store.save("garmin_api_key", {"key": "made-up"})


def seed_sync_state(source: str, last_success: datetime):
    with session_scope() as s:
        row = s.query(SyncState).filter_by(source=source).one_or_none()
        if row is None:
            s.add(SyncState(source=source, last_success=last_success))
        else:
            row.last_success = last_success


def test_summary_today_speaks_of_each_card(db):
    seed_glucose(days=31, today_until=NOW)
    seed_oura_nights(last_night=6.67, earlier=7.33, nights=31)
    with session_scope() as s:
        v = recent.recent_view(s, "today", NOW)
    assert v["window"] == "today" and v["as_of"] == "2026-12-21T13:40"
    assert [c["key"] for c in v["cards"]] == ["glucose", "sleep", "activity", "meals"]
    assert v["summary"].startswith("Slept 6 h 40 m")
    assert "glucose" in v["summary"].lower() and ":" not in v["summary"] and "--" not in v["summary"]


def test_summary_week_speaks_of_the_week(db):
    seed_glucose(days=31, today_until=NOW)
    seed_oura_nights(last_night=6.67, earlier=7.33, nights=31)
    with session_scope() as s:
        v = recent.recent_view(s, "7d", NOW)
    assert v["summary"].startswith("This week")
    with session_scope() as s:
        assert recent.recent_view(s, "3d", NOW)["summary"].startswith("Over the last 3 days")


def test_summary_without_data(db):
    with session_scope() as s:
        v = recent.recent_view(s, "today", NOW)
    assert v["summary"] == "Not enough recent data yet. Connect your devices and check back tomorrow."
    assert v["warning"] is None


def test_summary_while_sleep_is_waiting(db):
    seed_glucose(days=31, today_until=datetime(2026, 12, 21, 7, 30))
    seed_oura_nights(last_night=None, earlier=7.33, nights=31)
    with session_scope() as s:
        v = recent.recent_view(s, "today", datetime(2026, 12, 21, 7, 30))
    assert not v["summary"].startswith("Slept") and "Glucose" in v["summary"]


def test_warning_only_when_a_source_is_failing(db):
    connect("oura")
    seed_sync_state("oura", datetime(2026, 12, 19, 12))  # midday, so no zone moves it to another day
    with session_scope() as s:
        w = recent.recent_view(s, "today", NOW)["warning"]
    assert w == {"source": "oura", "text": "Oura has not synced since Dec 19. Open Connections to check it."}
    seed_sync_state("oura", NOW - timedelta(hours=5))
    with session_scope() as s:
        assert recent.recent_view(s, "today", NOW)["warning"] is None


def test_warning_when_the_last_sync_failed(db):
    connect("garmin")
    with session_scope() as s:
        s.add(SyncState(source="garmin", last_success=NOW - timedelta(hours=1), last_error="token expired"))
    with session_scope() as s:
        w = recent.recent_view(s, "today", NOW)["warning"]
    assert w == {"source": "garmin", "text": "Garmin needs fixing. Open Connections to check it."}


def test_no_warning_for_a_disconnected_source(db):
    seed_sync_state("oura", datetime(2026, 12, 1, 12))
    with session_scope() as s:
        s.add(SyncState(source="garmin_bp", last_success=NOW - timedelta(hours=1), last_error="signed out"))
    with session_scope() as s:
        assert recent.recent_view(s, "today", NOW)["warning"] is None


def test_no_warning_when_credentials_cannot_be_read(db, monkeypatch):
    from healthsync import connections

    def broken(*_args, **_kwargs):
        raise RuntimeError("parameter store unavailable")

    monkeypatch.setattr(connections, "user_token_store", lambda: type("S", (), {"load": broken})())
    seed_sync_state("oura", datetime(2026, 12, 19, 12))
    with session_scope() as s:
        assert recent.recent_view(s, "today", NOW)["warning"] is None


def test_no_warning_while_a_sync_is_busy(db):
    connect("oura")
    with session_scope() as s:
        s.add(SyncState(source="oura", last_success=NOW - timedelta(days=2), last_error="busy: another sync is running"))
    with session_scope() as s:
        assert recent.recent_view(s, "today", NOW)["warning"] is None


def test_unknown_window(db):
    import pytest

    with session_scope() as s, pytest.raises(ValueError):
        recent.recent_view(s, "month", NOW)


# ---------------------------------------------------------------- timeline


def seed_oura_night(day: date, start: str, end: str, hours: float):
    with session_scope() as s:
        upsert_raw(s, [{"source": "oura", "kind": "sleep", "record_id": f"n{day}", "day": day,
                        "payload": {"type": "long_sleep", "bedtime_start": start, "bedtime_end": end,
                                    "total_sleep_duration": round(hours * 3600)}}])


def seed_garmin_sleep(day: date, start_local_ms: int, end_local_ms: int):
    with session_scope() as s:
        upsert_raw(s, [{"source": "garmin", "kind": "sleep_daily", "record_id": f"g{day}", "day": day,
                        "payload": {"sleepStartTimestampLocal": start_local_ms, "sleepEndTimestampLocal": end_local_ms,
                                    "sleepTimeSeconds": 6 * 3600}}])


def _ms(t: datetime) -> int:
    return int(t.replace(tzinfo=timezone.utc).timestamp() * 1000)


def test_timeline_raw_up_to_three_days(db):
    seed_glucose(days=4, today_until=NOW)
    with session_scope() as s:
        t = recent.timeline(s, NOW - timedelta(hours=6), NOW)
    assert t["resolution"] == "raw" and len(t["glucose"]) == 72 and t["glucose"][0]["lo"] is None
    assert t["start"] == "2026-12-21T07:40" and t["end"] == "2026-12-21T13:40"


def test_timeline_hourly_beyond_three_days(db):
    seed_glucose(days=8, today_until=NOW)
    seed_garmin_steps(days=8, steps=5000)
    with session_scope() as s:
        t = recent.timeline(s, NOW - timedelta(days=7), NOW)
    assert t["resolution"] == "hour" and all(p["lo"] <= p["v"] <= p["hi"] for p in t["glucose"])
    assert {x["end"][11:] for x in t["steps"]} == {"00:00"}  # steps per day, Garmin days count
    assert {x["steps"] for x in t["steps"]} == {5000}


def test_timeline_exactly_three_days_is_raw(db):
    with session_scope() as s:
        assert recent.timeline(s, NOW - timedelta(days=3), NOW)["resolution"] == "raw"
        assert recent.timeline(s, NOW - timedelta(days=3, minutes=1), NOW)["resolution"] == "hour"


def test_timeline_rejects_long_and_backwards_spans(db):
    for start, end in ((NOW, NOW), (NOW, NOW - timedelta(hours=1)), (NOW - timedelta(days=32), NOW)):
        with session_scope() as s, pytest.raises(ValueError):
            recent.timeline(s, start, end)
    with session_scope() as s:
        recent.timeline(s, datetime(2026, 11, 21, 8), NOW)  # 31 calendar days, allowed


def test_timeline_sleep_bands_from_the_winning_source(db):
    seed_oura_night(day=date(2026, 12, 21), start="2026-12-20T23:56:30.000-05:00", end="2026-12-21T06:40:00.000-05:00", hours=6.67)
    set_profile(timezone="America/New_York")
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"]
    assert n == [{"day": "2026-12-21", "start": "2026-12-20T23:56", "end": "2026-12-21T06:40", "hours": 6.67, "deep_hours": None, "rem_hours": None, "source": "oura"}]


def test_timeline_sleep_offsets_become_the_users_zone(db):
    seed_oura_night(day=date(2026, 12, 21), start="2026-12-21T04:56:00.000+00:00", end="2026-12-21T11:40:00.000+00:00", hours=6.5)
    set_profile(timezone="America/New_York")
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]
    assert (n["start"], n["end"]) == ("2026-12-20T23:56", "2026-12-21T06:40")


def test_timeline_garmin_sleep_times(db):
    seed_garmin_sleep(date(2026, 12, 21), _ms(datetime(2026, 12, 20, 23, 30)), _ms(datetime(2026, 12, 21, 6, 30)))
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"]
    assert n == [{"day": "2026-12-21", "start": "2026-12-20T23:30", "end": "2026-12-21T06:30", "hours": 6.0, "deep_hours": None, "rem_hours": None, "source": "garmin"}]


def test_timeline_oura_beats_garmin(db):
    seed_oura_night(day=date(2026, 12, 21), start="2026-12-20T23:56:30.000-05:00", end="2026-12-21T06:40:00.000-05:00", hours=6.67)
    seed_garmin_sleep(date(2026, 12, 21), _ms(datetime(2026, 12, 20, 23, 30)), _ms(datetime(2026, 12, 21, 6, 30)))
    set_profile(timezone="America/New_York")
    with session_scope() as s:
        assert [n["source"] for n in recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"]] == ["oura"]


def test_timeline_phone_sleep_session(db):
    with session_scope() as s:
        s.add(PhoneSample(platform="health_connect", external_id="sl1", type="sleep", start_ts=datetime(2026, 12, 21, 0, 10),
                          end_ts=datetime(2026, 12, 21, 7, 10), day=date(2026, 12, 21), value=400, source_app="a", device="d"))
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"]
    assert n == [{"day": "2026-12-21", "start": "2026-12-21T00:10", "end": "2026-12-21T07:10", "hours": 6.67, "deep_hours": None, "rem_hours": None, "source": "health_connect"}]


def test_timeline_sleep_stages_from_oura(db):
    with session_scope() as s:
        upsert_raw(s, [{"source": "oura", "kind": "sleep", "record_id": "st", "day": date(2026, 12, 21),
                        "payload": {"type": "long_sleep", "total_sleep_duration": 7 * 3600,
                                    "deep_sleep_duration": 5400, "rem_sleep_duration": 6300}}])
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]
    assert (n["hours"], n["deep_hours"], n["rem_hours"]) == (7.0, 1.5, 1.75)


def test_timeline_sleep_stages_from_garmin(db):
    with session_scope() as s:
        upsert_raw(s, [{"source": "garmin", "kind": "sleep_daily", "record_id": "gst", "day": date(2026, 12, 21),
                        "payload": {"sleepTimeSeconds": 6 * 3600, "deepSleepSeconds": 3600, "remSleepSeconds": 4500}}])
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]
    assert (n["source"], n["deep_hours"], n["rem_hours"]) == ("garmin", 1.0, 1.25)


def test_timeline_sleep_stages_from_the_phone(db):
    with session_scope() as s:
        s.add(PhoneSample(platform="health_connect", external_id="sl2", type="sleep", start_ts=datetime(2026, 12, 21, 0, 10),
                          end_ts=datetime(2026, 12, 21, 7, 10), day=date(2026, 12, 21), value=400, source_app="a", device="d",
                          detail={"deep_min": 60, "rem_min": 90, "light_min": 250}))
    with session_scope() as s:
        n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]
    assert (n["deep_hours"], n["rem_hours"]) == (1.0, 1.5)


def test_timeline_layers_clip_to_the_span(db):
    seed_meals(days=2, per_day=[(8, 500)], today=[(12, 600)])
    seed_phone_workout(datetime(2026, 12, 21, 9), 30, "running")
    seed_phone_workout(datetime(2026, 12, 20, 9), 30, "walking")
    with session_scope() as s:
        t = recent.timeline(s, datetime(2026, 12, 21, 10), NOW)
    assert [m["t"] for m in t["meals"]] == ["2026-12-21T12:00"]
    assert t["meals"][0]["kcal"] == 600 and t["meals"][0]["pre_mg_dl"] is None
    assert t["workouts"] == []  # the 9 am run ended at 9:30
    with session_scope() as s:
        t = recent.timeline(s, datetime(2026, 12, 21, 9, 10), NOW)
    assert t["workouts"] == [{"start": "2026-12-21T09:00", "end": "2026-12-21T09:30", "activity": "running", "source": "health_connect"}]


def test_timeline_steps_per_hour_and_heart_rate(db):
    seed_phone_steps(days=1, per_hour=100, today_per_hour=300, until=NOW)
    with session_scope() as s:
        for i in range(3):
            s.add(PhoneSample(platform="health_connect", external_id=f"hr{i}", type="heart_rate",
                              start_ts=datetime(2026, 12, 21, 12, i), end_ts=datetime(2026, 12, 21, 12, i), day=NOW.date(),
                              value=60 + i, source_app="a", device="d"))
    with session_scope() as s:
        t = recent.timeline(s, datetime(2026, 12, 21, 11), NOW)
    assert t["steps"] == [{"start": f"2026-12-21T{h}:00", "end": f"2026-12-21T{h + 1}:00", "steps": 300} for h in (11, 12, 13)]
    assert [p["v"] for p in t["heart_rate"]] == [60, 61, 62] and t["heart_rate"][0]["lo"] is None
    with session_scope() as s:
        t = recent.timeline(s, datetime(2026, 12, 16, 11), NOW)
    assert t["heart_rate"] == [{"t": "2026-12-21T12:00", "v": 61.0, "lo": 60.0, "hi": 62.0}]
