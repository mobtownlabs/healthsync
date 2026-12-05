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
