"""POST /api/v1/ingest: samples from Apple Health and Health Connect, and how they merge with the
other sources. All data here is made up."""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from healthsync import ingest, queries, tenancy
from healthsync.db.models import BloodPressure, GlucoseReading, PhoneSample, SyncState, Upload, session_scope
from healthsync.db.upsert import upsert_raw
from tests.test_api import _h, _token, two_users  # noqa: F401  (two_users is a fixture)

DAY = date.today() - timedelta(days=5)
D = DAY.isoformat()


def at(hhmm: str, day: date = DAY, offset: str = "-05:00") -> str:
    return f"{day.isoformat()}T{hhmm}:00{offset}"


def sample(kind: str, ext: str, start: str, **fields) -> dict:
    return {"type": kind, "external_id": ext, "start": start, "source_app": "com.example.app", "device": "Example Watch", **fields}


def send(web, samples: list[dict], platform: str = "apple_health", user: int = 1):
    return web.post("/api/v1/ingest", headers=_h(_token(user)["access"]),
                    json={"platform": platform, "app_version": "1.0.0", "samples": samples})


def test_resend_is_idempotent(web):
    batch = [sample("heart_rate", "hr-1", at("08:00"), value=61, unit="count/min"),
             sample("steps", "st-1", at("09:00"), end=at("09:10"), value=800, unit="count")]
    r = send(web, batch)
    assert r.status_code == 200, r.json
    assert (r.json["received"], r.json["stored"], r.json["duplicates"], r.json["rejected"]) == (2, 2, 0, [])
    again = send(web, batch + [batch[0]])
    assert (again.json["stored"], again.json["duplicates"]) == (0, 3)
    with session_scope() as s:
        assert len(s.scalars(select(PhoneSample)).all()) == 2


def test_units_are_converted(web):
    r = send(web, [
        sample("glucose", "g-1", at("07:00"), value=5.5, unit="mmol/L"),
        sample("weight", "w-1", at("07:05"), value=80, unit="kg"),
        sample("active_energy", "e-1", at("10:00"), end=at("11:00"), value=1000, unit="kJ"),
        sample("spo2", "o-1", at("03:00"), value=0.97, unit="fraction"),
        sample("dietary_energy", "n-1", at("12:00"), value=500, unit="Cal"),
        sample("blood_pressure", "bp-1", at("07:30"), values={"systolic": 16, "diastolic": 10.6}, unit="kPa"),
        sample("workout", "wo-1", at("17:00"), end=at("17:30"), activity="Running",
               values={"energy": 1255, "distance": 3.1}, units={"energy": "kJ", "distance": "mi"}),
    ])
    assert r.json["rejected"] == [] and r.json["stored"] == 7
    with session_scope() as s:
        rows = {p.type: p for p in s.scalars(select(PhoneSample))}
        assert rows["glucose"].value == 99.1 and rows["glucose"].unit == "mg/dL"
        assert rows["weight"].value == 176.37 and rows["weight"].unit == "lb"
        assert rows["active_energy"].value == 239.0
        assert rows["spo2"].value == 97.0
        assert rows["dietary_energy"].value == 500
        assert rows["blood_pressure"].detail["systolic"] == 120 and rows["blood_pressure"].detail["diastolic"] == 80
        assert rows["workout"].detail == {"activity": "running", "duration_min": 30.0, "kcal": 300.0, "distance_m": 4989.0}
        # The offset is kept as recorded: local wall-clock time.
        assert rows["weight"].start_ts == datetime.combine(DAY, datetime.min.time()).replace(hour=7, minute=5)
        bp = s.scalars(select(BloodPressure)).one()
        assert (bp.systolic, bp.diastolic, bp.source) == (120, 80, "apple_health")


def test_utc_times_move_to_the_profile_time_zone(db):
    from tests.conftest import set_profile

    set_profile(timezone="America/New_York")
    with session_scope() as s:
        ingest.ingest(s, "health_connect", [sample("heart_rate", "h", "2026-07-01T12:00:00Z", value=60, unit="bpm")])
    with session_scope() as s:
        assert s.scalars(select(PhoneSample.start_ts)).one() == datetime(2026, 7, 1, 8, 0)


def test_unknown_types_and_bad_values_are_rejected_one_by_one(web):
    r = send(web, [
        sample("mindfulness", "m-1", at("08:00"), value=10, unit="min"),
        sample("heart_rate", "hr-1", at("08:00"), value=61, unit="bpm"),
        sample("glucose", "g-1", at("08:00"), value=5000, unit="mg/dL"),
        sample("weight", "w-1", at("08:00"), value=80, unit="stone-ish"),
        sample("steps", "st-1", at("08:00"), value=100, unit="count"),
    ])
    assert r.status_code == 200
    assert r.json["stored"] == 1 and r.json["stored_by_type"] == {"heart_rate": 1}
    reasons = {x["external_id"]: x["reason"] for x in r.json["rejected"]}
    assert set(reasons) == {"m-1", "g-1", "w-1", "st-1"}
    assert "not supported" in reasons["m-1"] and "outside" in reasons["g-1"]
    assert "not accepted" in reasons["w-1"] and "end time" in reasons["st-1"]


def test_batch_and_body_limits(web):
    too_many = [sample("heart_rate", f"h{i}", at("08:00"), value=60, unit="bpm") for i in range(ingest.MAX_SAMPLES + 1)]
    r = send(web, too_many)
    assert r.status_code == 400 and r.json["error"]["code"] == "invalid_request"
    from healthsync.web.api import ROUTES

    route = next(x for x in ROUTES if x.path == "/ingest")
    assert route.max_body == ingest.MAX_BYTES == 5 * 1024 * 1024
    big = web.post("/api/v1/ingest", headers={**_h(_token(1)["access"]), "Content-Type": "application/json"},
                   data=b'{"platform": "apple_health", "samples": [' + b" " * (route.max_body + 1) + b"]}")
    assert big.status_code == 413 and big.json["error"]["code"] == "too_large"
    with session_scope() as s:
        assert s.scalars(select(PhoneSample)).all() == []


def test_one_users_token_never_reaches_another(web, two_users):  # noqa: F811
    other = two_users
    same_id = [sample("steps", "shared-id", at("09:00"), end=at("09:30"), value=1234, unit="count")]
    assert send(web, same_id, user=other).json["stored"] == 1
    assert send(web, same_id, user=1).json["stored"] == 1  # the same platform id under another user is not a duplicate
    send(web, [sample("steps", "only-theirs", at("10:00"), end=at("10:30"), value=5000, unit="count")], user=other)
    with tenancy.as_user(1), session_scope() as s:
        assert [r["steps"] for r in queries.steps(s, DAY, DAY)] == [1234]
        assert {p.external_id for p in s.scalars(select(PhoneSample))} == {"shared-id"}
    with tenancy.as_user(other), session_scope() as s:
        assert [r["steps"] for r in queries.steps(s, DAY, DAY)] == [6234]
        assert s.scalars(select(Upload.kind)).all() == ["apple_health_app"]  # two batches, one day, one log row
    mine = web.get("/api/v1/connections", headers=_h(_token(1)["access"])).json
    assert "apple_health" in mine["status"]


def _clarity(readings: list[tuple[datetime, float]]):
    from healthsync.collectors import clarity_csv

    parsed = clarity_csv.ClarityImport(readings=[{"ts": t, "mg_dl": v, "device": "stelo-1", "source": "clarity_csv", "flag": None}
                                                 for t, v in readings])
    with session_scope() as s:
        clarity_csv.store(parsed, s)
    return parsed


def test_phone_glucose_then_a_later_clarity_upload(web):
    t0 = datetime.combine(DAY, datetime.min.time()).replace(hour=8)
    phone = [sample("glucose", f"g{i}", (t0 + timedelta(minutes=5 * i, seconds=40)).isoformat() + "-05:00", value=100 + i,
                    unit="mg/dL", source_app="com.example.cgm", device="Example CGM") for i in range(6)]
    r = send(web, phone)
    assert r.json["glucose_readings_added"] == 6
    # Clarity covers the first four readings, each about 40 seconds off the phone's copy.
    parsed = _clarity([(t0 + timedelta(minutes=5 * i), 100 + i) for i in range(4)])
    assert (parsed.added_readings, parsed.replaced_readings) == (4, 4)
    with session_scope() as s:
        rows = [(r.source, r.device) for r in s.scalars(select(GlucoseReading).order_by(GlucoseReading.ts))]
    assert [r[0] for r in rows] == ["clarity_csv"] * 4 + ["apple_health"] * 2  # Clarity wins, the phone fills the rest
    assert rows[-1][1] == "apple_health/Example CGM"
    # The same Clarity file again changes nothing, and re-sending from the phone adds nothing.
    assert _clarity([(t0 + timedelta(minutes=5 * i), 100 + i) for i in range(4)]).added_readings == 0
    assert send(web, phone).json["glucose_readings_added"] == 0
    with session_scope() as s:
        assert len(s.scalars(select(GlucoseReading)).all()) == 6


def test_phone_glucose_after_clarity_only_fills_gaps(db):
    t0 = datetime.combine(DAY, datetime.min.time()).replace(hour=8)
    _clarity([(t0, 100), (t0 + timedelta(minutes=5), 104)])
    with session_scope() as s:
        out = ingest.ingest(s, "health_connect", [
            sample("glucose", "a", (t0 + timedelta(seconds=50)).isoformat(), value=101, unit="mg/dL"),
            sample("glucose", "b", (t0 + timedelta(minutes=10)).isoformat(), value=108, unit="mg/dL"),
        ])
    assert out["stored"] == 2 and out["glucose_readings_added"] == 1
    with session_scope() as s:
        assert sorted(r.source for r in s.scalars(select(GlucoseReading))) == ["clarity_csv", "clarity_csv", "health_connect"]


def test_cuff_reading_replaces_the_phone_copy(db):
    from healthsync import vitals

    with session_scope() as s:
        ingest.ingest(s, "apple_health", [sample("blood_pressure", "bp", at("07:31"), values={"systolic": 121, "diastolic": 79},
                                                 unit="mmHg")])
    with session_scope() as s:
        vitals.add_readings(s, [{"when": f"{D}T07:30", "systolic": 122, "diastolic": 80, "source": "garmin_bpm"}])
    with session_scope() as s:
        assert [(r.source, r.systolic) for r in s.scalars(select(BloodPressure))] == [("garmin_bpm", 122)]
        # A phone copy arriving after the cuff reading is skipped.
        out = ingest.ingest(s, "apple_health", [sample("blood_pressure", "bp2", at("07:32"), values={"systolic": 122, "diastolic": 80},
                                                       unit="mmHg")])
        assert out["blood_pressure_added"] == 0


def _garmin_steps(day: date, n: int) -> dict:
    return {"source": "garmin", "kind": "steps_daily", "record_id": f"steps:{day}", "day": day, "payload": {"totalSteps": n}}


def test_steps_prefer_garmin_and_the_phone_fills_missing_days(db):
    other = DAY + timedelta(days=1)
    with session_scope() as s:
        upsert_raw(s, [_garmin_steps(DAY, 9000)])
        ingest.ingest(s, "apple_health", [
            # A phone and a watch both counted the morning walk; the larger device total is used, not the sum.
            sample("steps", "p1", at("09:00"), end=at("09:30"), value=3000, unit="count", device="iPhone"),
            sample("steps", "w1", at("09:00"), end=at("09:30"), value=3200, unit="count", device="Watch"),
            sample("steps", "p2", at("09:00", other), end=at("09:30", other), value=4000, unit="count", device="iPhone"),
            sample("steps", "w2", at("09:00", other), end=at("09:30", other), value=4100, unit="count", device="Watch"),
            sample("steps", "w3", at("18:00", other), end=at("18:30", other), value=1000, unit="count", device="Watch"),
        ])
    with session_scope() as s:
        rows = queries.steps(s, DAY, other)
        daily = queries.activity(s, DAY, other)
        highlights = queries._daily_series(s, "steps", DAY, other)
    assert rows == [{"day": D, "steps": 9000, "source": "garmin"}, {"day": other.isoformat(), "steps": 5100, "source": "apple_health"}]
    assert [d.get("steps_phone") for d in daily] == [3200, 5100]
    assert [v for _, v in highlights] == [9000.0, 5100.0]


def test_sleep_hrv_and_weight_from_the_phone_fill_gaps(db):
    from tests.conftest import set_profile

    set_profile(height_cm=180)
    night2 = DAY + timedelta(days=1)
    with session_scope() as s:
        upsert_raw(s, [{"source": "oura", "kind": "sleep", "record_id": "s1", "day": DAY,
                        "payload": {"type": "long_sleep", "total_sleep_duration": 7 * 3600, "average_hrv": 40, "lowest_heart_rate": 50}}])
        stages = [{"stage": "core", "start": at("23:00", DAY), "end": at("02:00", night2)},
                  {"stage": "deep", "start": at("02:00", night2), "end": at("03:30", night2)},
                  {"stage": "rem", "start": at("03:30", night2), "end": at("05:00", night2)},
                  {"stage": "awake", "start": at("05:00", night2), "end": at("05:30", night2)}]
        out = ingest.ingest(s, "apple_health", [
            sample("sleep", "sl-1", at("23:00", DAY), end=at("05:30", night2), stages=stages),
            # A shorter copy of the same night sent earlier, while it was still growing.
            sample("sleep", "sl-0", at("23:00", DAY), end=at("02:00", night2), stages=stages[:1]),
            sample("sleep", "sl-oura-night", at("23:00", DAY - timedelta(days=1)), end=at("06:00", DAY)),
            sample("heart_rate", "hr-a", at("01:00", night2), value=48, unit="bpm"),
            sample("heart_rate", "hr-b", at("12:00", night2), value=90, unit="bpm"),
            sample("hrv_sdnn", "sd-1", at("02:00", night2), value=55, unit="ms"),
            sample("weight", "wt-1", at("07:00", night2), value=81, unit="kg"),
            sample("body_fat", "bf-1", at("07:00", night2), value=0.2, unit="fraction"),
        ])
        assert out["rejected"] == []
    with session_scope() as s:
        nights = queries.sleep_recovery(s, DAY, night2)
        stages_rows = queries.sleep_stages(s, DAY, night2)
        weights = queries.weight(s, DAY, night2)
    oura, phone = nights
    assert oura["source"] == "oura" and oura["sleep_hours"] == 7.0  # Oura wins the night it has
    assert phone["source"] == "apple_health" and phone["sleep_hours"] == 6.0 and phone["lowest_hr_bpm"] == 48
    assert phone["avg_hrv_ms"] is None and phone["hrv_sdnn_ms"] == 55.0  # SDNN never stands in for RMSSD
    assert stages_rows[-1]["source"] == "apple_health" and stages_rows[-1]["deep_min"] == 90
    assert weights == [{"day": night2.isoformat(), "weight_lb": 178.6, "bmi": 25.0, "body_fat_pct": 20.0, "body_water_pct": None,
                        "muscle_mass_lb": None, "bone_mass_lb": None, "lean_mass_lb": None, "source": "apple_health"}]


def test_upload_log_and_status_light(web):
    r = send(web, [sample("heart_rate", "h1", at("08:00"), value=60, unit="bpm"), sample("bogus", "x", at("08:00"))],
             platform="health_connect")
    assert r.status_code == 200
    with session_scope() as s:
        up = s.scalars(select(Upload)).one()
        assert (up.kind, up.status) == ("health_connect_app", "ok")
        assert "1 samples stored" in up.summary and "App 1.0.0" in up.summary and "bogus" in up.error
    conn = web.get("/api/v1/connections", headers=_h(_token(1)["access"])).json
    assert conn["connected"]["health_connect"] is True and conn["health"]["health_connect"]["level"] == "ok"
    assert conn["status"]["health_connect"]["data_through"] == D
    assert "apple_health" not in conn["connected"]  # never sent anything
    dash = web.get("/api/v1/dashboard", headers=_h(_token(1)["access"])).json
    assert [x["source"] for x in dash["sync"]] == ["health_connect"]
    # Nothing for over two days turns the light amber.
    with session_scope() as s:
        s.execute(update(SyncState).values(last_success=datetime.now(timezone.utc) - timedelta(days=3)))
    conn = web.get("/api/v1/connections", headers=_h(_token(1)["access"])).json
    assert conn["health"]["health_connect"] == {"level": "stale", "label": "Nothing received in 2 days"}
    page = web.get("/api/v1/uploads", headers=_h(_token(1)["access"])).json
    assert page["log_kinds"]["health_connect_app"].startswith("Health Connect")


def test_empty_batch_marks_sync_without_a_log_entry(db):
    with session_scope() as s:
        out = ingest.ingest(s, "apple_health", [])
    assert out["received"] == 0
    with session_scope() as s:
        assert s.scalars(select(Upload)).all() == []
        assert s.scalars(select(SyncState.source)).all() == ["apple_health"]


@pytest.mark.parametrize("measure,source,expected", [("steps", "garmin", 0), ("steps", "health_connect", 2),
                                                     ("glucose", "clarity_csv", 0), ("glucose", "test", 1),
                                                     ("glucose", "apple_health", 2), ("blood_pressure", "clinic", 2)])
def test_source_rank(measure, source, expected):
    assert queries.source_rank(measure, source) == expected


def test_website_shows_the_phone_connection(web):
    from tests.test_web import login

    send(web, [sample("heart_rate", "h1", at("08:00"), value=60, unit="bpm")], platform="health_connect")
    login(web)
    page = web.get("/connections").data.decode()
    assert "Health Connect" in page and "Apple Health" not in page
    home = web.get("/").data.decode()
    assert "Health Connect" in home


def test_one_upload_log_row_per_platform_and_day(db):
    day1 = datetime.combine(DAY, datetime.min.time()).replace(hour=9)
    with session_scope() as s:
        ingest.ingest(s, "apple_health", [sample("heart_rate", "a", at("08:00"), value=60, unit="bpm"),
                                          sample("bogus", "x", at("08:00"))], now=day1)
    with session_scope() as s:
        ingest.ingest(s, "apple_health", [sample("heart_rate", "a", at("08:00"), value=60, unit="bpm"),
                                          sample("steps", "b", at("09:00"), end=at("09:10"), value=50, unit="count")],
                      app_version="1.0.1", now=day1 + timedelta(hours=3))
        ingest.ingest(s, "health_connect", [sample("heart_rate", "c", at("08:00"), value=61, unit="bpm")], now=day1)
    with session_scope() as s:
        rows = s.scalars(select(Upload).where(Upload.kind == "apple_health_app")).all()
        assert len(rows) == 1
        t = ingest.day_totals(rows[0].summary)
        assert t == {"batches": 2, "stored": 2, "by_type": {"heart_rate": 1, "steps": 1}, "duplicates": 1, "rejected": 1,
                     "glucose": 0, "bp": 0}
        assert rows[0].summary.endswith("App 1.0.1.") and rows[0].status == "ok"
        assert len(s.scalars(select(Upload)).all()) == 2  # Health Connect keeps its own row
    with session_scope() as s:  # the next local day starts a new row
        ingest.ingest(s, "apple_health", [sample("heart_rate", "d", at("08:00", DAY + timedelta(days=1)), value=62, unit="bpm")],
                      now=day1 + timedelta(days=1))
    with session_scope() as s:
        rows = s.scalars(select(Upload).where(Upload.kind == "apple_health_app").order_by(Upload.id)).all()
        assert [ingest.day_totals(r.summary)["stored"] for r in rows] == [2, 1]
        assert s.scalars(select(SyncState.source).order_by(SyncState.source)).all() == ["apple_health", "health_connect"]


def test_readout_keeps_hrv_sources_apart(db):
    night2 = DAY + timedelta(days=1)
    with session_scope() as s:
        upsert_raw(s, [{"source": "oura", "kind": "sleep", "record_id": "s1", "day": DAY,
                        "payload": {"type": "long_sleep", "total_sleep_duration": 7 * 3600, "average_hrv": 40}}])
        ingest.ingest(s, "health_connect", [
            sample("sleep", "sl", at("23:00", DAY), end=at("06:00", night2)),
            sample("hrv_rmssd", "hv", at("02:00", night2), value=60, unit="ms"),
        ])
    with session_scope() as s:
        sl = queries.visit_readout(s, DAY, night2)["sleep"]["current"]
    assert (sl["hrv_ms_oura"], sl["hrv_ms_phone"]) == (40.0, 60.0)
    assert sl["sources"] == ["health_connect", "oura"] and sl["nights"] == 2
