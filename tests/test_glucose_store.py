from datetime import datetime

from sqlalchemy import select

from healthsync.db.models import GlucoseReading, session_scope


def _r(hour, minute, source, device, mg=110.0):
    return {"ts": datetime(2026, 12, 1, hour, minute), "mg_dl": mg, "device": device, "source": source, "flag": None}


def _rows():
    with session_scope() as s:
        return [(g.source, g.ts.minute) for g in s.scalars(select(GlucoseReading).order_by(GlucoseReading.ts))]


def test_libre_replaces_phone_reading(db):
    from healthsync.db.glucose import store_readings

    with session_scope() as s:
        assert store_readings(s, [_r(8, 0, "apple_health", "iPhone")]) == (1, 0)
    with session_scope() as s:
        assert store_readings(s, [_r(8, 1, "libre", "FreeStyle Libre")]) == (1, 1)
    assert _rows() == [("libre", 1)]


def test_libre_gives_way_to_clarity(db):
    from healthsync.db.glucose import store_readings

    with session_scope() as s:
        store_readings(s, [_r(8, 0, "clarity_csv", "Stelo")])
    with session_scope() as s:
        assert store_readings(s, [_r(8, 1, "libre", "FreeStyle Libre")]) == (0, 0)
    assert _rows() == [("clarity_csv", 0)]


def test_same_device_repeat_skipped(db):
    from healthsync.db.glucose import store_readings

    for expected in ((1, 0), (0, 0)):
        with session_scope() as s:
            assert store_readings(s, [_r(8, 0, "libre", "FreeStyle Libre")]) == expected
