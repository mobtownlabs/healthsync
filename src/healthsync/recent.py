"""The recent view on Home: cards that set today, the last few days and the usual side by side.

Now and today are the person's local time with the zone dropped, as readings are stored."""

import statistics
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from healthsync import queries
from healthsync.db.models import GlucoseReading, HealthEvent

WINDOWS = ("today", "3d", "7d")
HEADLINE = {"today": 0, "3d": 1, "7d": 2}

GLUCOSE_STEADY = 2  # points of time in range
SLEEP_STEADY = 0.25  # hours
GLUCOSE_TODAY_MIN_READINGS = 12
MIN_BASELINE = 3  # days or nights before any verdict
DASH = "–"

VERDICT_TEXT = {"better": "better", "worse": "worse", "usual": "usual",
                "more": "more than usual", "less": "less than usual"}
PHONE_SOURCES = ("apple_health", "health_connect")
SOURCE_NAMES = {"oura": "Oura", "garmin": "Garmin", "apple_health": "your phone", "health_connect": "your phone"}


def clock(t: datetime) -> str:
    """"1:35 pm" style, no leading zero."""
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def _verdict(value, usual, steady, better: str, rel: bool = False, zone: str | None = None) -> str | None:
    """How a value compares with the usual. `better` is "up" (higher is better), "range" (nearer the
    healthy range `zone` is better) or "neutral" (only "more", "less" or "usual")."""
    if value is None or usual is None:
        return None
    limit = steady * abs(usual) if rel else steady
    change = value - usual
    if abs(change) <= limit:
        return "usual"
    if better == "up":
        return "better" if change > 0 else "worse"
    if better == "neutral":
        return "more" if change > 0 else "less"
    near_now, near_usual = queries._distance_to_good(zone, value), queries._distance_to_good(zone, usual)
    if near_now is None or near_usual is None:
        return None
    if near_now < near_usual:
        return "better"
    return "worse" if near_now > near_usual else "usual"


def _card(key: str, title: str, labels: list[str], cells: list[tuple], window: str, verdict: str | None,
          footnote: str, series: list) -> dict:
    """cells are (value, display, note) in ladder order."""
    return {
        "key": key, "title": title,
        "cells": [{"label": lab, "value": v, "display": d if v is not None else DASH, "note": n}
                  for lab, (v, d, n) in zip(labels, cells, strict=True)],
        "headline": HEADLINE[window], "verdict": verdict, "verdict_text": VERDICT_TEXT.get(verdict, ""),
        "footnote": footnote, "series": series,
    }


# ---------------------------------------------------------------- glucose


def _time_in_range(values: list[float]) -> float:
    return queries.glucose_stats_from(values)["time_70_140_pct"]


def glucose_card(session: Session, window: str, now: datetime) -> dict:
    today = datetime.combine(now.date(), time())
    first = today - timedelta(days=30)
    rows = queries._readings(session, first, now)
    by_day: dict[date, list[float]] = {}
    for r in rows:
        by_day.setdefault(r.ts.date(), []).append(r.mg_dl)

    def over(days: int, include_today: bool) -> float | None:
        """Time in range over `days` days, ending now (include_today) or yesterday, if half the days have readings."""
        end = now.date() if include_today else now.date() - timedelta(days=1)
        span = [end - timedelta(days=i) for i in range(days)]
        have = [d for d in span if by_day.get(d)]
        if not have or len(have) * 2 < days:
            return None
        return _time_in_range([v for d in have for v in by_day[d]])

    todays = by_day.get(now.date(), [])
    today_value = _time_in_range(todays) if len(todays) >= GLUCOSE_TODAY_MIN_READINGS else None
    values = [today_value, over(3, True), over(7, True), over(30, False)]
    usual = values[3]
    baseline_days = sum(1 for i in range(1, 31) if by_day.get(now.date() - timedelta(days=i)))
    headline = values[HEADLINE[window]]
    verdict = (_verdict(headline, usual, GLUCOSE_STEADY, "up")
               if baseline_days >= MIN_BASELINE else None)
    cells = [(None if v is None else round(v, 1), f"{v:.0f}%" if v is not None else DASH, n)
             for v, n in zip(values, ("in range", "in range", "in range", "usual"), strict=True)]
    return _card("glucose", "Glucose", ["Today", "3 days", "7 days", "30 days"], cells, window, verdict,
                 _glucose_footnote(session, rows, now), [[r.ts.strftime("%Y-%m-%dT%H:%M"), r.mg_dl] for r in rows if r.ts >= today])


def _glucose_footnote(session: Session, rows: list, now: datetime) -> str:
    if not rows:
        return "No glucose readings yet"
    last = rows[-1].ts
    source = session.scalar(select(GlucoseReading.source).where(GlucoseReading.ts == last).limit(1))
    text = f"As of {clock(last)}" if last.date() == now.date() else f"Last reading {last:%b} {last.day}, {clock(last)}"
    return text + (", from your phone" if source in PHONE_SOURCES else "")


# ---------------------------------------------------------------- sleep


def hours_text(hours: float) -> str:
    minutes = round(hours * 60)
    return f"{minutes // 60} h {minutes % 60} m"


def sleep_card(session: Session, window: str, now: datetime) -> dict:
    today = now.date()
    # The same nights the timeline draws, so the card and its chart always agree.
    nights = {date.fromisoformat(n["day"]): n for n in _nights(session, today - timedelta(days=31), today)}
    waiting = today not in nights
    end = today - timedelta(days=1) if waiting else today

    def mean(count: int) -> tuple[float | None, int]:
        got = [nights[d]["hours"] for d in (end - timedelta(days=i) for i in range(count)) if d in nights]
        return (statistics.fmean(got) if got else None), len(got)

    last = None if waiting else nights[today]["hours"]
    three, seven, (usual, usual_n) = mean(3)[0], mean(7)[0], mean(30)
    values = [last, three, seven, usual]
    headline = values[HEADLINE[window]]
    verdict = (_verdict(headline, usual, SLEEP_STEADY, "range", zone="sleep_hours")
               if usual_n >= MIN_BASELINE else None)
    cells = [(None if v is None else round(v, 2), hours_text(v) if v is not None else DASH, n)
             for v, n in zip(values, ("", "average", "average", "usual"), strict=True)]
    series = [[d.isoformat(), nights[d]["hours"]] for d in sorted(nights) if d > end - timedelta(days=7)]
    return _card("sleep", "Sleep", ["Last night", "3 nights", "7 nights", "30 nights"], cells, window, verdict,
                 _sleep_footnote(session, nights, waiting, now), series)


NIGHT_LATE = time(12, 0)  # past noon a missing night is missing, not still on its way


def _sleep_footnote(session: Session, nights: dict, waiting: bool, now: datetime) -> str:
    if waiting:
        if not nights:
            return "No sleep data yet"
        return "No sleep recorded last night" if now.time() >= NIGHT_LATE else "Waiting for last night"
    source = nights[now.date()]["source"]
    return _with_sync_time(session, f"From {SOURCE_NAMES.get(source, source)}", source)


def _with_sync_time(session: Session, text: str, source: str) -> str:
    """text, then ", synced 8:01 am" when the source has a last successful sync."""
    from healthsync.timefmt import to_local

    for s in queries.sync_status(session):
        if s["source"] == source and s["last_success"]:
            return f"{text}, synced {clock(to_local(datetime.fromisoformat(s['last_success'])))}"
    return text


# ---------------------------------------------------------------- activity

STEPS_STEADY = 0.07  # of the usual
MEALS_STEADY = 0.10  # of the usual
MIN_STEPS_BASELINE = 7  # days with phone steps before a by-this-time usual
MIN_MEALS_BASELINE = 5  # days with an estimated meal before a by-this-time usual
MIN_USUAL_STEPS = 500  # a by-this-time usual below this (the day has barely started) gives no verdict
MIN_USUAL_KCAL = 100


def _usual_by_time(totals_by_day: dict[date, list[tuple[datetime, float]]], at: time) -> float | None:
    """The mean over days of the running total up to the clock time `at`."""
    if not totals_by_day:
        return None
    return statistics.fmean(sum(v for ts, v in samples if ts.time() <= at) for samples in totals_by_day.values())


def _phone_step_samples(session: Session, start: date, end: date) -> dict[date, list[tuple[datetime, float]]]:
    """Each day's step samples from the one recording app and device with the largest total, as
    queries._phone_totals picks, with the sample times kept."""
    groups: dict[tuple, list[tuple[datetime, float]]] = {}
    for r in queries._phone(session, ["steps"], start, end):
        groups.setdefault((r.day, r.platform, r.source_app, r.device), []).append((r.start_ts, r.value or 0.0))
    best: dict[date, list[tuple[datetime, float]]] = {}
    for (day, *_), samples in groups.items():
        if day not in best or sum(v for _, v in samples) > sum(v for _, v in best[day]):
            best[day] = samples
    return best


def _count(n: float) -> str:
    return f"{round(n):,}"


def activity_card(session: Session, window: str, now: datetime) -> dict:
    today = now.date()
    yesterday = today - timedelta(days=1)
    samples = _phone_step_samples(session, today - timedelta(days=30), today)
    todays = [(ts, v) for ts, v in samples.get(today, []) if ts <= now]
    baseline = {d: s for d, s in samples.items() if d != today}
    usual_by_time = _usual_by_time(baseline, now.time()) if len(baseline) >= MIN_STEPS_BASELINE else None

    rows = queries.steps(session, today - timedelta(days=30), today)
    daily = {date.fromisoformat(r["day"]): r["steps"] for r in rows}
    today_source = next((r["source"] for r in rows if r["day"] == today.isoformat()), None)

    def mean(count: int) -> tuple[float | None, int]:
        got = [daily[d] for d in (yesterday - timedelta(days=i) for i in range(count)) if d in daily]
        return (statistics.fmean(got) if got else None), len(got)

    three, seven, (usual, usual_n) = mean(3)[0], mean(7)[0], mean(30)
    if todays:
        today_value: float | None = sum(v for _, v in todays)
        today_note = f"usual {_count(usual_by_time)} by {clock(now)}" if usual_by_time is not None else "steps"
    else:
        today_value = daily.get(today)  # Garmin's total, no time of day to compare with
        today_note = "steps"
    values = [today_value, three, seven, usual]
    cells = [(None if v is None else round(v), _count(v) if v is not None else DASH, n)
             for v, n in zip(values, (today_note, "a day", "a day", "usual"), strict=True)]
    if window == "today":
        started = usual_by_time is not None and usual_by_time >= MIN_USUAL_STEPS
        verdict = _verdict(today_value, usual_by_time, STEPS_STEADY, "up", rel=True) if todays and started else None
    else:
        verdict = (_verdict(values[HEADLINE[window]], usual, STEPS_STEADY, "up", rel=True)
                   if usual_n >= MIN_BASELINE else None)
    series = [[r["day"], r["steps"]] for r in rows if date.fromisoformat(r["day"]) > today - timedelta(days=7)]
    return _card("activity", "Activity", ["Today", "3 days", "7 days", "30 days"], cells, window, verdict,
                 _activity_footnote(session, todays, now, None if todays else today_source), series)


def _activity_footnote(session: Session, todays: list, now: datetime, daily_source: str | None = None) -> str:
    """daily_source names where today's total came from when there are no phone samples to time it."""
    today = now.date()
    workouts = [w for w in queries.workouts(session, today, today) if w["day"] == today.isoformat()]
    parts = []
    if workouts:
        names = ", ".join(f"{(w['activity'] or 'workout').replace('_', ' ').capitalize()}"
                          + (f" {round(w['duration_min'])} min" if w["duration_min"] else "") for w in workouts)
        parts.append(f"{len(workouts)} workout{'s' if len(workouts) != 1 else ''} today, {names}")
    if todays:
        parts.append(f"Steps as of {clock(max(ts for ts, _ in todays))}")
    elif daily_source:
        parts.append(_with_sync_time(session, f"Steps from {SOURCE_NAMES.get(daily_source, daily_source)}", daily_source))
    return ". ".join(parts)


# ---------------------------------------------------------------- meals


def meals_card(session: Session, window: str, now: datetime) -> dict:
    today = now.date()
    yesterday = today - timedelta(days=1)
    first = today - timedelta(days=30)
    days = {date.fromisoformat(d["day"]): d for d in queries.meal_days(session, first, today)}
    kcal = {d: row["kcal"] for d, row in days.items() if row["kcal"] is not None and d != today}

    def mean(count: int) -> tuple[float | None, int]:
        got = [kcal[d] for d in (yesterday - timedelta(days=i) for i in range(count)) if d in kcal]
        return (statistics.fmean(got) if got else None), len(got)

    three, seven, (usual, usual_n) = mean(3)[0], mean(7)[0], mean(30)
    now_day = days.get(today)
    today_value = now_day["kcal"] if now_day else None
    meals_today = now_day["meals"] if now_day else 0

    by_day: dict[date, list[tuple[datetime, float]]] = {}
    for m in session.scalars(select(HealthEvent).where(
            HealthEvent.kind == "meal", HealthEvent.ts >= datetime.combine(first, time()),
            HealthEvent.ts < datetime.combine(today, time()))):
        if m.est_kcal is not None:
            by_day.setdefault(m.ts.date(), []).append((m.ts, m.est_kcal))
    usual_by_time = _usual_by_time(by_day, now.time()) if len(by_day) >= MIN_MEALS_BASELINE else None

    values = [today_value, three, seven, usual]
    cells = [(None if v is None else round(v), f"{_count(v)} kcal" if v is not None else DASH, n)
             for v, n in zip(values, ("", "a day", "a day", "usual"), strict=True)]
    if not meals_today:
        cells[0] = (None, "No meals yet", "")
    else:
        note = f"{meals_today} meal{'s' if meals_today != 1 else ''}"
        cells[0] = (cells[0][0], cells[0][1] if today_value is not None else "No estimate", note)
    if window == "today":
        started = usual_by_time is not None and usual_by_time >= MIN_USUAL_KCAL
        verdict = _verdict(today_value, usual_by_time, MEALS_STEADY, "neutral", rel=True) if started else None
    else:
        verdict = (_verdict(values[HEADLINE[window]], usual, MEALS_STEADY, "neutral", rel=True)
                   if usual_n >= MIN_BASELINE else None)
    card = _card("meals", "Meals", ["Today", "3 days", "7 days", "30 days"], cells, window, verdict,
                 _meals_footnote(session, today), [[d.isoformat(), k] for d, k in sorted(kcal.items())
                                                   if d > today - timedelta(days=7)])
    for cell, (_, display, _) in zip(card["cells"], cells, strict=True):
        cell["display"] = display  # a missing value reads as a sentence here, not a dash
    return card


def _meals_footnote(session: Session, today: date) -> str:
    rises = [m for m in queries.largest_rise_first(queries.meal_responses(session, today, today))
             if m["rise_mg_dl"] is not None and m["rise_mg_dl"] > 0]
    if not rises:
        return ""
    top = rises[0]
    name = (top["description"] or "Meal").strip()
    if len(name) > 40:
        name = name[:39].rstrip() + "…"
    return f"Biggest rise today, {name}, +{round(top['rise_mg_dl'])} mg/dL"


# ---------------------------------------------------------------- the whole view

CARDS = (glucose_card, sleep_card, activity_card, meals_card)
COMPARED = {"better": "better than usual", "worse": "worse than usual", "usual": "about usual",
            "more": "more than usual", "less": "less than usual"}
LEAD = {"3d": "Over the last 3 days, ", "7d": "This week, "}
SUBJECT = {"glucose": "glucose", "sleep": "sleep", "activity": "activity", "meals": "eating"}
NO_DATA = "Not enough recent data yet. Connect your devices and check back tomorrow."


def _summary(cards: list[dict], window: str) -> str:
    by_key = {c["key"]: c for c in cards}
    clauses = [f"{SUBJECT[c['key']]} is {COMPARED[c['verdict']]}" for c in cards if c["verdict"]]
    if window == "today":
        sleep = by_key["sleep"]
        slept = sleep["cells"][0]["display"] if sleep["cells"][0]["value"] is not None else None
        sentences = []
        if slept:
            said = f"Slept {slept}"
            sentences.append(f"{said}, {COMPARED[sleep['verdict']]}." if sleep["verdict"] else f"{said}.")
            clauses = [c for c in clauses if not c.startswith("sleep ")]
        if clauses:
            sentences.append(_sentence(clauses, " so far today"))
        return " ".join(sentences) or NO_DATA
    return _sentence(clauses, "", LEAD[window]) if clauses else NO_DATA


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _sentence(clauses: list[str], tail: str, lead: str = "") -> str:
    text = f"{lead}{_join(clauses)}{tail}."
    return text[0].upper() + text[1:]


def _warning(session: Session, now: datetime) -> dict | None:
    """The first connected source that failed its last sync or has gone quiet, in sync_status order.
    A disconnected source keeps its old sync row and says nothing. Credentials are read only when
    some source looks wrong, since in production each one is a parameter store call."""
    from healthsync import connections
    from healthsync.timefmt import to_local

    rows = queries.sync_status(session)
    connected: dict[str, bool] | None = None
    for s in rows:
        if (s["last_error"] or "").startswith("busy: "):
            continue  # a sync is running, the next one continues
        last = to_local(datetime.fromisoformat(s["last_success"])) if s["last_success"] else None
        local = {**s, "last_success": last.replace(tzinfo=None).isoformat() if last else None}
        level = queries.connection_health(local, True, now)["level"]
        if level == "ok" or (level == "stale" and last is None):
            continue
        if connected is None:
            try:
                connected = connections.connected_sources({r["source"]: r for r in rows})
            except Exception:  # the token store can fail (throttled, offline); Home still loads, unwarned
                return None
        if not connected.get(s["source"]):
            continue
        name = SOURCE_NAMES.get(s["source"], s["label"])
        name = name[0].upper() + name[1:]
        if level == "error":
            return {"source": s["source"], "text": f"{name} needs fixing. Open Connections to check it."}
        return {"source": s["source"],
                "text": f"{name} has not synced since {last:%b} {last.day}. Open Connections to check it."}
    return None


def recent_view(session: Session, window: str = "today", now: datetime | None = None) -> dict:
    """What Home shows: a sentence, a sync warning if one is needed, and the four cards."""
    if window not in WINDOWS:
        raise ValueError(f"window must be one of {', '.join(WINDOWS)}")
    if now is None:
        from healthsync.timefmt import now_local

        now = now_local().replace(tzinfo=None)
    cards = [card(session, window, now) for card in CARDS]
    return {"window": window, "as_of": now.strftime("%Y-%m-%dT%H:%M"), "summary": _summary(cards, window),
            "warning": _warning(session, now), "cards": cards}


# ---------------------------------------------------------------- timeline

MAX_SPAN_DAYS = 31
RAW_SPAN = timedelta(days=3)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="minutes")


def _hour(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def _hourly(points: list[tuple[datetime, float]]) -> list[dict]:
    """Mean, lowest and highest of each clock hour."""
    buckets: dict[datetime, list[float]] = {}
    for ts, v in points:
        buckets.setdefault(_hour(ts), []).append(v)
    return [{"t": _iso(h), "v": round(statistics.fmean(vs), 1), "lo": min(vs), "hi": max(vs)}
            for h, vs in sorted(buckets.items())]


def _series(points: list[tuple[datetime, float]], raw: bool) -> list[dict]:
    if raw:
        return [{"t": _iso(ts), "v": v, "lo": None, "hi": None} for ts, v in points]
    return _hourly(points)


def _local_wall(text: str | None) -> datetime | None:
    """Local wall-clock time of an ISO string, an offset converted to the person's time zone."""
    from healthsync import timefmt

    if not text:
        return None
    try:
        t = datetime.fromisoformat(str(text).replace(" ", "T").replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timefmt.tz()).replace(tzinfo=None) if t.tzinfo else t


def _epoch_ms_wall(ms) -> datetime | None:
    """Garmin writes local wall time as epoch milliseconds, as if it were UTC."""
    if not isinstance(ms, (int, float)):
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def _night(day: date, start: datetime | None, end: datetime | None, hours: float | None,
           deep_s: float | None = None, rem_s: float | None = None) -> dict:
    """A night for the chart. Deep and REM hours are null when the source recorded no stages."""
    staged = bool(deep_s or rem_s)
    return {"day": day.isoformat(), "start": _iso(start) if start else None, "end": _iso(end) if end else None,
            "hours": hours, "deep_hours": round((deep_s or 0) / 3600, 2) if staged else None,
            "rem_hours": round((rem_s or 0) / 3600, 2) if staged else None}


def _nights(session: Session, first: date, last: date) -> list[dict]:
    """Each night from the best source that has it (SOURCE_PRIORITY["sleep"]), with its bed and wake times.
    A source's night without hours is left out, so an empty row never wins over another source's night.
    Oura's hours are worked out as queries.sleep_recovery does."""
    by_source: dict[str, dict[str, dict]] = {"oura": {}, "garmin": {}}
    for r in queries._raw(session, "oura", ["sleep"], first, last):
        p = r.payload
        if p.get("type") not in (None, "long_sleep"):
            continue
        hours = round((p.get("total_sleep_duration") or 0) / 3600, 2) or None
        by_source["oura"][r.day.isoformat()] = _night(r.day, _local_wall(p.get("bedtime_start")),
                                                      _local_wall(p.get("bedtime_end")), hours,
                                                      p.get("deep_sleep_duration"), p.get("rem_sleep_duration"))
    for r in queries._raw(session, "garmin", ["sleep_daily"], first, last):
        p = r.payload
        start, end = _epoch_ms_wall(p.get("sleepStartTimestampLocal")), _epoch_ms_wall(p.get("sleepEndTimestampLocal"))
        seconds = p.get("sleepTimeSeconds") or (((end - start).total_seconds()) if start and end else None)
        by_source["garmin"][r.day.isoformat()] = _night(r.day, start, end, round(seconds / 3600, 2) if seconds else None,
                                                        p.get("deepSleepSeconds"), p.get("remSleepSeconds"))
    for platform, nights in queries._phone_nights(session, first, last).items():
        by_source[platform] = {
            day: _night(date.fromisoformat(day), min(a for a, _ in n["sessions"]), max(b for _, b in n["sessions"]),
                        round(n["asleep_min"] / 60, 2), n["deep_min"] * 60, n["rem_min"] * 60)
            for day, n in nights.items() if n["sessions"]}
    return queries._prefer("sleep", {source: {day: n for day, n in nights.items() if n["hours"]}
                                     for source, nights in by_source.items()})


def timeline(session: Session, start: datetime, end: datetime) -> dict:
    """Everything the zoomable chart draws between two local wall-clock times. Spans up to 3 days give
    every reading, longer ones hourly figures. Raises ValueError for a span that is empty or over 31 days."""
    if end <= start:
        raise ValueError("end must be after start.")
    if (end.date() - start.date()).days + 1 > MAX_SPAN_DAYS:
        raise ValueError(f"The span can cover at most {MAX_SPAN_DAYS} days.")
    raw = end - start <= RAW_SPAN
    first, last = start.date(), end.date()

    glucose = _series([(r.ts, r.mg_dl) for r in queries._readings(session, start, end)], raw)
    heart = _series([(r.start_ts, r.value) for r in queries._phone(session, ["heart_rate"], first, last)
                     if r.value is not None and start <= r.start_ts < end], raw)

    if raw:
        hours: dict[datetime, float] = {}
        for samples in _phone_step_samples(session, first, last).values():
            for ts, v in samples:
                if start <= ts < end:
                    hours[_hour(ts)] = hours.get(_hour(ts), 0.0) + v
        steps = [{"start": _iso(h), "end": _iso(h + timedelta(hours=1)), "steps": round(v)} for h, v in sorted(hours.items())]
    else:
        steps = [{"start": f"{r['day']}T00:00", "end": _iso(datetime.combine(date.fromisoformat(r["day"]) + timedelta(days=1), time())),
                  "steps": r["steps"]} for r in queries.steps(session, first, last)]

    meals = [{"id": m["id"], "t": m["ts"], "description": m["description"], "kcal": m["est_kcal"],
              "pre_mg_dl": m["pre_mg_dl"], "peak_mg_dl": m["peak_mg_dl"], "rise_mg_dl": m["rise_mg_dl"]}
             for m in queries.meal_responses(session, first, last, without_glucose=True)
             if start <= datetime.fromisoformat(m["ts"]) <= end]

    workouts = []
    for w in queries.workouts(session, first, last):
        if not w["start"]:
            continue
        began = datetime.fromisoformat(w["start"])
        finished = began + timedelta(minutes=w["duration_min"]) if w["duration_min"] else None
        if began <= end and (finished or began) >= start:
            workouts.append({"start": w["start"], "end": _iso(finished) if finished else None, "activity": w["activity"],
                             "source": w["sources"][0]})

    sleep = [n for n in _nights(session, first, last + timedelta(days=1))
             if first <= date.fromisoformat(n["day"]) <= last
             or (n["start"] and n["end"] and datetime.fromisoformat(n["start"]) < end and datetime.fromisoformat(n["end"]) > start)]
    return {"start": _iso(start), "end": _iso(end), "resolution": "raw" if raw else "hour", "glucose": glucose,
            "heart_rate": heart, "steps": steps, "meals": meals, "workouts": workouts, "sleep": sleep}
