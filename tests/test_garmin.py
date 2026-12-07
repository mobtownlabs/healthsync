import base64
import json
import time
from datetime import date

import httpx

from healthsync.collectors import garmin


class MemStore:
    def __init__(self):
        self.d = {}

    def load(self, name):
        return self.d.get(name)

    def save(self, name, tokens):
        self.d[name] = tokens


def _jwt(exp):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    return f"h.{body}.s"


def test_windows_cover_range_in_28_day_chunks():
    w = list(garmin.windows(date(2026, 1, 1), date(2026, 3, 1)))
    assert w[0] == (date(2026, 1, 1), date(2026, 1, 28))
    assert w[-1][1] == date(2026, 3, 1)


def test_token_cached_until_expiry():
    calls = []
    token = _jwt(time.time() + 3600)

    def handler(req):
        calls.append(req)
        assert req.headers["Authorization"] == "ApiKey k1"
        return httpx.Response(200, text=token)

    store = MemStore()
    store.save("garmin_api_key", {"key": "k1"})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert garmin.access_token(store, client) == token
    assert garmin.access_token(store, client) == token
    assert len(calls) == 1


def test_record_uses_calendar_date():
    rec = garmin._record("hrv_daily", {"calendarDate": "2026-12-01", "lastNightAvg": 41}, date(2026, 11, 30))
    assert rec["day"] == date(2026, 12, 1) and rec["record_id"] == "hrv_daily:2026-12-01"


def test_sleep_entries_dated_from_sleep_need():
    # Shape seen from the live API: top-level calendarDate is not an ISO string.
    docs = [
        {"id": None, "calendarDate": None, "sleepNeed": {"calendarDate": f"2026-01-0{d}"}, "deepSleepSeconds": 3600}
        for d in (1, 2, 3)
    ]
    recs = [garmin._record("sleep_daily", doc, date(2026, 1, 1)) for doc in docs]
    assert [r["day"] for r in recs] == [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]
    assert len({r["record_id"] for r in recs}) == 3


def test_weight_range_split_into_daily_summaries():
    body = {
        "dailyWeightSummaries": [
            {"summaryDate": "2026-01-02", "latestWeight": {"calendarDate": "2026-01-02", "weight": 80000.0}},
            {"summaryDate": "2026-01-01", "latestWeight": {"calendarDate": "2026-01-01", "weight": 80500.0}},
        ],
        "totalAverage": {},
    }
    items = garmin._items(body)
    assert [garmin._day(i) for i in items] == [date(2026, 1, 2), date(2026, 1, 1)]


def test_weight_query_reads_latest_weight(db):
    from healthsync import queries
    from healthsync.db.models import session_scope
    from healthsync.db.upsert import upsert_raw

    doc = {"summaryDate": "2026-01-02", "latestWeight": {"weight": 80000.0, "bodyFat": 20.0}}
    with session_scope() as s:
        upsert_raw(s, [garmin._record("weight_range", doc, date(2026, 1, 1))])
    with session_scope() as s:
        rows = queries.weight(s, date(2026, 1, 1), date(2026, 1, 3))
    assert rows == [{"day": "2026-01-02", "weight_lb": 176.4, "bmi": None, "body_fat_pct": 20.0, "body_water_pct": None,
                     "muscle_mass_lb": None, "bone_mass_lb": None, "source": "garmin"}]


def test_weigh_ins_from_weight_all_keep_body_composition(db):
    from healthsync import queries
    from healthsync.db.models import session_scope
    from healthsync.db.upsert import upsert_raw

    docs = [  # shape of /weight-service/weight/all: one entry per weigh-in, no samplePk
        {"date": 1, "calendarDate": "2026-12-05", "timestampGMT": 1796500000000, "weight": 71769.0, "bmi": 25.4,
         "bodyFat": 24.8, "bodyWater": 54.9, "boneMass": 3680, "muscleMass": 29309},
        {"date": 2, "calendarDate": "2026-12-05", "timestampGMT": 1796510000000, "weight": 71500.0, "bmi": 25.3,
         "bodyFat": None, "bodyWater": None, "boneMass": None, "muscleMass": None},
    ]
    recs = garmin._weigh_in_records(docs, date(2026, 12, 1))
    assert [r["record_id"] for r in recs] == ["weight_range:t1796500000000", "weight_range:t1796510000000"]
    assert {r["day"] for r in recs} == {date(2026, 12, 5)}
    with session_scope() as s:
        upsert_raw(s, recs)
    with session_scope() as s:
        rows = queries.weight(s, date(2026, 12, 1), date(2026, 12, 6))
    assert rows[0] == {"day": "2026-12-05", "weight_lb": 158.2, "bmi": 25.4, "body_fat_pct": 24.8, "body_water_pct": 54.9,
                       "muscle_mass_lb": 64.6, "bone_mass_lb": 8.1, "source": "garmin"}
    assert rows[1]["weight_lb"] == 157.6 and rows[1]["body_fat_pct"] is None


def test_upsert_raw_tolerates_duplicate_keys(db):
    from healthsync.db.models import RawRecord, session_scope
    from healthsync.db.upsert import upsert_raw

    row = {"source": "garmin", "kind": "k", "record_id": "k:1", "day": date(2026, 1, 1), "payload": {"v": 1}}
    with session_scope() as s:
        assert upsert_raw(s, [row, {**row, "payload": {"v": 2}}]) == 1
    with session_scope() as s:
        assert [r.payload for r in s.query(RawRecord).all()] == [{"v": 2}]


def test_vo2max_and_activities_dated_from_nested_fields():
    vo2 = {"generic": {"calendarDate": "2026-01-05", "vo2MaxPreciseValue": 50.1}, "cycling": None}
    act = {"activityId": 123, "startTimeLocal": "2026-01-06 07:30:00", "activityType": {"typeKey": "running"}}
    assert garmin._record("vo2max_daily", vo2, date(2026, 1, 1))["day"] == date(2026, 1, 5)
    rec = garmin._record("activities", act, date(2026, 1, 1))
    assert rec["day"] == date(2026, 1, 6) and rec["record_id"] == "activities:123"


def test_activity_list_pages_until_short_page(monkeypatch):
    monkeypatch.setattr(garmin, "REQUEST_GAP_S", 0)
    monkeypatch.setattr(garmin, "ACTIVITY_PAGE", 2)
    offsets = []

    def handler(req):
        offset = int(req.url.params["start"])
        offsets.append(offset)
        n = 2 if offset < 4 else 1
        return httpx.Response(200, json=[{"activityId": offset + i} for i in range(n)])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    docs = list(garmin._activity_pages(client, date(2026, 1, 1), date(2026, 1, 28)))
    assert offsets == [0, 2, 4] and len(docs) == 5


def test_get_retries_after_429(monkeypatch):
    monkeypatch.setattr(garmin, "REQUEST_GAP_S", 0)
    monkeypatch.setattr(garmin, "RETRY_WAITS_S", (0, 0))
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429) if len(calls) < 3 else httpx.Response(200, json=[{"a": 1}])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert garmin._get(client, "/x") == [{"a": 1}] and len(calls) == 3
