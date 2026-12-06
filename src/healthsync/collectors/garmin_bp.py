"""Blood pressure from Garmin Connect (Index BPM cuff) through the unofficial garminconnect library.

Garmin's official Personal API has no blood pressure endpoint, so this one source uses the
python-garminconnect library, which signs in the way the Garmin Connect app does. The owner signs
in once with `healthsync garmin-login` (password and MFA typed locally, never stored); only the
library's tokens are kept, in the token store as "garmin_connect". The library refreshes them as
it goes and the new ones are saved back after each run.

Unofficial: Garmin has not authorised it and it has broken after Garmin changes. Failures show in
sync_state, and every other Garmin metric keeps using the official API.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterator

TOKEN_NAME = "garmin_connect"
WINDOW_DAYS = 28


def _windows(start: date, end: date) -> Iterator[tuple[date, date]]:
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=WINDOW_DAYS - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


def _ts(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and value > 1e11:  # epoch milliseconds
        return datetime.fromtimestamp(value / 1000)
    if isinstance(value, str) and len(value) >= 16:
        try:
            return datetime.fromisoformat(value.replace("Z", "")[:19])
        except ValueError:
            return None
    return None


def readings_from(body: Any) -> list[dict]:
    """Readings from a get_blood_pressure response: measurementSummaries[].measurements[]."""
    if isinstance(body, dict):
        summaries = body.get("measurementSummaries") or []
    elif isinstance(body, list):
        summaries = body
    else:
        return []
    out = []
    for summary in summaries:
        measurements = summary.get("measurements") if isinstance(summary, dict) and "measurements" in summary else [summary]
        for m in measurements or []:
            if not isinstance(m, dict):
                continue
            when = _ts(m.get("measurementTimestampLocal")) or _ts(m.get("measurementTimestampGMT"))
            if when is None or m.get("systolic") is None or m.get("diastolic") is None:
                continue
            source = str(m.get("sourceType") or "").lower()
            out.append(
                {
                    "when": when.isoformat(timespec="minutes"),
                    "systolic": m["systolic"],
                    "diastolic": m["diastolic"],
                    "pulse": m.get("pulse"),
                    "source": "garmin_manual" if source == "manual" else "garmin_bpm",
                    "note": str(m.get("notes") or ""),
                }
            )
    return out


def _client(tokens: str, factory: Callable[[], Any] | None = None):
    if factory is None:
        from garminconnect import Garmin

        factory = Garmin
    g = factory()
    g.login(tokens)
    return g


def sync(session, store, start: date, end: date, factory: Callable[[], Any] | None = None) -> dict:
    """Pull readings for [start, end] and store new ones. Saves refreshed tokens back."""
    from healthsync.vitals import add_readings

    saved = store.load(TOKEN_NAME) or {}
    tokens = saved.get("tokens")
    if not tokens:
        raise RuntimeError("Not signed in to Garmin Connect; run `healthsync garmin-login`.")
    g = _client(tokens, factory)
    readings: list[dict] = []
    try:
        for w_start, w_end in _windows(start, end):
            readings.extend(readings_from(g.get_blood_pressure(w_start.isoformat(), w_end.isoformat())))
    finally:
        fresh = g.client.dumps()
        if fresh and fresh != tokens:
            store.save(TOKEN_NAME, {"tokens": fresh})
    result = add_readings(session, readings)
    bad = {"rejected": len(result["rejected"])} if result["rejected"] else {}
    return {"blood_pressure": result["added"], "already_stored": result["already_stored"], **bad}
