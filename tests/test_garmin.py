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
    assert rows == [{"day": "2026-01-02", "weight_lb": 176.4, "body_fat_pct": 20.0, "muscle_mass_lb": None}]


def test_upsert_raw_tolerates_duplicate_keys(db):
    from healthsync.db.models import RawRecord, session_scope
    from healthsync.db.upsert import upsert_raw

    row = {"source": "garmin", "kind": "k", "record_id": "k:1", "day": date(2026, 1, 1), "payload": {"v": 1}}
    with session_scope() as s:
        assert upsert_raw(s, [row, {**row, "payload": {"v": 2}}]) == 1
    with session_scope() as s:
        assert [r.payload for r in s.query(RawRecord).all()] == [{"v": 2}]
