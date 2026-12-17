"""Medication schedules: when each drug is next due, the countdown, reminders and suggestions.

A schedule (db.models.MedicationSchedule) repeats daily, every N days or weekly on one weekday,
at a local time in the person's time zone. Doses are stored as local wall-clock times, so all the
arithmetic here is done on the wall clock and only then placed in the zone with zoneinfo. That
keeps "every Sunday at 8:00" at 8:00 across a daylight saving change, while the seconds until or
since are real elapsed time.

The next due time counts from the last logged dose. A dose covers the scheduled time nearest to
it, so an early dose (Saturday for a Sunday schedule) and a late one (Monday) both count for that
Sunday, and the next one is due a period later. With no dose yet, the next scheduled time is due.

The website's Doses page, GET /api/v1/doses/status, the dashboard's next_dose and the MCP tool
dose_schedule all read `status`.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from healthsync.db.models import MedicationDose, MedicationSchedule

PATTERNS = ("daily", "every_n_days", "weekly")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

# The state is "due" from an hour before the due time until two hours after, then "overdue".
DUE_BEFORE = timedelta(hours=1)
DUE_AFTER = timedelta(hours=2)
# Reminders are planned this far ahead, assuming each later dose is taken on time, so a daily
# drug keeps reminding even when the app is not opened for a few days.
PLAN_HORIZON = timedelta(days=7)
MAX_PLAN_PER_SCHEDULE = 24

MAX_EVERY_N_DAYS = 90
MAX_REMIND_BEFORE_MIN = 7 * 24 * 60
MAX_OVERDUE_HOURS = 72

NOTIFICATION_TITLE = "Dose reminder"


class ScheduleError(ValueError):
    """A schedule that cannot be saved, with a sentence saying why."""


# ---------------------------------------------------------------- the calendar


def _tz() -> ZoneInfo:
    from healthsync import timefmt

    return timefmt.tz()


def _parse_time(text: str) -> time:
    try:
        h, m = text.strip().split(":")
        t = time(int(h), int(m))
    except (ValueError, AttributeError):
        raise ScheduleError("time_of_day must be a time such as 08:00.") from None
    return t.replace(second=0, microsecond=0)


def period_days(sched: Any) -> int:
    if sched.pattern == "daily":
        return 1
    if sched.pattern == "weekly":
        return 7
    return int(sched.every_n_days or 1)


def place(wall: datetime, tz: ZoneInfo) -> datetime:
    """A local wall-clock time as an aware datetime. A time skipped by a spring-forward change
    (02:30 on that night) moves forward to the time it reads after the change."""
    aware = wall.replace(tzinfo=tz, fold=0)
    return aware.astimezone(timezone.utc).astimezone(tz)


def _utc(dt: datetime) -> datetime:
    """Aware datetimes in one zone subtract as wall clocks in Python, so elapsed time and
    comparisons are always done in UTC."""
    return dt.astimezone(timezone.utc)


def _slots_near(sched: Any, wall: datetime) -> list[datetime]:
    """The scheduled wall-clock times around `wall`: the days before, of and after (daily and
    every N days line up on the time of day), or the weekday before and after for weekly."""
    t = _parse_time(sched.time_of_day)
    d = wall.date()
    if sched.pattern == "weekly":
        back = (d.weekday() - int(sched.weekday or 0)) % 7
        first = d - timedelta(days=back)
        days = [first - timedelta(days=7), first, first + timedelta(days=7)]
    else:
        days = [d - timedelta(days=1), d, d + timedelta(days=1)]
    return [datetime.combine(x, t) for x in days]


def covered_slot(sched: Any, dose: datetime, tz: ZoneInfo) -> datetime:
    """The scheduled time a dose counts for: the nearest one, the later on a tie."""
    at = _utc(place(dose, tz))
    slots = _slots_near(sched, dose)
    return min(reversed(slots), key=lambda s: abs((_utc(place(s, tz)) - at).total_seconds()))


def next_due(sched: Any, last_dose: datetime | None, now: datetime) -> datetime:
    """The next due time as a local wall-clock datetime. `last_dose` is a wall-clock time and
    `now` is aware, in the person's zone. With no dose yet, the next scheduled time after now."""
    tz = now.tzinfo if isinstance(now.tzinfo, ZoneInfo) else _tz()
    if last_dose is not None:
        return covered_slot(sched, last_dose, tz) + timedelta(days=period_days(sched))
    wall_now = now.astimezone(tz).replace(tzinfo=None)
    t = _parse_time(sched.time_of_day)
    if sched.pattern == "weekly":
        ahead = (int(sched.weekday or 0) - wall_now.weekday()) % 7
        candidate = datetime.combine(wall_now.date() + timedelta(days=ahead), t)
        return candidate if _utc(place(candidate, tz)) > _utc(now) else candidate + timedelta(days=7)
    candidate = datetime.combine(wall_now.date(), t)
    return candidate if _utc(place(candidate, tz)) > _utc(now) else candidate + timedelta(days=1)


def state_of(due_at: datetime, now: datetime) -> str:
    due_at, now = _utc(due_at), _utc(now)
    if now < due_at - DUE_BEFORE:
        return "ok"
    if now < due_at + DUE_AFTER:
        return "due"
    return "overdue"


# ---------------------------------------------------------------- words


def duration_text(seconds: float) -> str:
    """'3 days 4 hours', '2 hours 5 minutes', '5 minutes', 'less than a minute'. Two units at most."""
    seconds = abs(int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60

    def unit(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    if days:
        return unit(days, "day") + (f" {unit(hours, 'hour')}" if hours else "")
    if hours:
        return unit(hours, "hour") + (f" {unit(minutes, 'minute')}" if minutes else "")
    if minutes:
        return unit(minutes, "minute")
    return "less than a minute"


def when_text(wall: datetime, now: datetime) -> str:
    """'Sunday 8:00 am', or 'today 8:00 am' and 'tomorrow 8:00 am' when that is clearer."""
    clock = f"{wall:%-I:%M} {wall:%p}".replace("AM", "am").replace("PM", "pm")
    today = now.replace(tzinfo=None).date()
    if wall.date() == today:
        day = "today"
    elif wall.date() == today + timedelta(days=1):
        day = "tomorrow"
    elif wall.date() == today - timedelta(days=1):
        day = "yesterday"
    elif abs((wall.date() - today).days) < 7:
        day = WEEKDAYS[wall.weekday()]
    else:
        day = f"{WEEKDAYS[wall.weekday()]} {wall:%b} {wall.day}"
    return f"{day} {clock}"


def pattern_text(sched: Any) -> str:
    t = _parse_time(sched.time_of_day)
    clock = f"{t:%-I:%M} {t:%p}".replace("AM", "am").replace("PM", "pm")
    if sched.pattern == "daily" or (sched.pattern == "every_n_days" and int(sched.every_n_days or 1) == 1):
        return f"Every day at {clock}"
    if sched.pattern == "weekly":
        return f"Every {WEEKDAYS[int(sched.weekday or 0)]} at {clock}"
    return f"Every {int(sched.every_n_days)} days at {clock}"


def _offset_text(minutes: int) -> str:
    return duration_text(minutes * 60)


# ---------------------------------------------------------------- reading and writing


def to_dict(sched: MedicationSchedule) -> dict:
    return {
        "id": sched.id,
        "drug": sched.drug,
        "pattern": sched.pattern,
        "every_n_days": sched.every_n_days,
        "weekday": sched.weekday,
        "time_of_day": sched.time_of_day,
        "dose_mg": sched.dose_mg,
        "notes": sched.notes or "",
        "active": bool(sched.active),
        "remind_before": sorted({int(m) for m in (sched.remind_before or [])}, reverse=True),
        "overdue_after_hours": sched.overdue_after_hours,
        "show_name": bool(sched.show_name),
        "description": pattern_text(sched),
    }


def list_schedules(session: Session) -> list[dict]:
    return [to_dict(s) for s in session.scalars(select(MedicationSchedule).order_by(MedicationSchedule.drug))]


def _clean(fields: dict) -> dict:
    """Check and tidy schedule fields; raises ScheduleError with a sentence for the person."""
    from healthsync import queries

    out = dict(fields)
    if "drug" in out:
        out["drug"] = queries.normalize_drug(out["drug"] or "")
        if not out["drug"]:
            raise ScheduleError("Enter the medication name.")
        if len(out["drug"]) > 64:
            raise ScheduleError("The medication name is too long.")
    if "pattern" in out and out["pattern"] not in PATTERNS:
        raise ScheduleError("pattern must be daily, every_n_days or weekly.")
    if "time_of_day" in out:
        out["time_of_day"] = f"{_parse_time(out['time_of_day']):%H:%M}"
    if out.get("every_n_days") is not None and not 1 <= int(out["every_n_days"]) <= MAX_EVERY_N_DAYS:
        raise ScheduleError(f"Every N days must be between 1 and {MAX_EVERY_N_DAYS}.")
    if out.get("weekday") is not None and not 0 <= int(out["weekday"]) <= 6:
        raise ScheduleError("weekday must be 0 (Monday) to 6 (Sunday).")
    if out.get("dose_mg") is not None and float(out["dose_mg"]) < 0:
        raise ScheduleError("The dose must be zero or more.")
    if "remind_before" in out:
        mins = sorted({int(m) for m in (out["remind_before"] or [])}, reverse=True)
        if any(not 1 <= m <= MAX_REMIND_BEFORE_MIN for m in mins):
            raise ScheduleError("Heads-up reminders must be between 1 minute and 7 days before.")
        if len(mins) > 4:
            raise ScheduleError("Choose at most 4 heads-up reminders.")
        out["remind_before"] = mins
    if out.get("overdue_after_hours") is not None and not 0 < float(out["overdue_after_hours"]) <= MAX_OVERDUE_HOURS:
        raise ScheduleError(f"The overdue reminder must be between 0 and {MAX_OVERDUE_HOURS} hours after.")
    if "notes" in out:
        out["notes"] = (out["notes"] or "").strip()[:500]
    return out


def _check_pattern(sched: MedicationSchedule) -> None:
    if sched.pattern == "every_n_days" and not sched.every_n_days:
        raise ScheduleError("Say how many days apart, for every N days.")
    if sched.pattern == "weekly" and sched.weekday is None:
        raise ScheduleError("Choose the weekday, for weekly.")
    if sched.pattern != "every_n_days":
        sched.every_n_days = None
    if sched.pattern != "weekly":
        sched.weekday = None


def create(session: Session, **fields: Any) -> dict:
    fields = _clean({"remind_before": [60], "overdue_after_hours": 4, **fields})
    for key in ("drug", "pattern", "time_of_day"):
        if not fields.get(key):
            raise ScheduleError(f"{key} is required.")
    if session.scalars(select(MedicationSchedule).where(MedicationSchedule.drug == fields["drug"])).first():
        raise ScheduleError(f"{fields['drug']} already has a schedule. Change that one instead.")
    sched = MedicationSchedule(**{"notes": "", "active": True, "show_name": False, **fields})
    _check_pattern(sched)
    session.add(sched)
    session.flush()
    return to_dict(sched)


def get(session: Session, schedule_id: int) -> MedicationSchedule | None:
    return session.scalars(select(MedicationSchedule).where(MedicationSchedule.id == int(schedule_id))).first()


def update(session: Session, schedule_id: int, **fields: Any) -> dict | None:
    sched = get(session, schedule_id)
    if sched is None:
        return None
    fields = _clean(fields)
    if "drug" in fields and fields["drug"] != sched.drug and session.scalars(
        select(MedicationSchedule).where(MedicationSchedule.drug == fields["drug"])
    ).first():
        raise ScheduleError(f"{fields['drug']} already has a schedule.")
    for k, v in fields.items():
        setattr(sched, k, v)
    _check_pattern(sched)
    session.flush()
    return to_dict(sched)


def delete(session: Session, schedule_id: int) -> bool:
    sched = get(session, schedule_id)
    if sched is None:
        return False
    session.delete(sched)
    session.flush()
    return True


# ---------------------------------------------------------------- status


def last_doses(session: Session, now_wall: datetime | None = None) -> dict[str, MedicationDose]:
    """The latest dose of each drug, ignoring any logged in the future."""
    stmt = select(MedicationDose).order_by(MedicationDose.ts)
    if now_wall is not None:
        stmt = stmt.where(MedicationDose.ts <= now_wall)
    return {d.drug: d for d in session.scalars(stmt)}


def _reminder_text(sched: Any, kind: str, offset_min: int = 0) -> str:
    subject = f"Your {sched.drug} dose" if sched.show_name else "Your dose"
    if kind == "heads_up":
        return f"{subject} is due in {_offset_text(offset_min)}."
    if kind == "due":
        return f"{subject} is due."
    return f"{subject} is overdue."


def reminder_plan(sched: Any, due_wall: datetime, now: datetime) -> list[dict]:
    """The notifications to schedule: heads-ups, the due time and one overdue nudge for this due
    time, then heads-ups and due times for later doses (assumed on time) within PLAN_HORIZON.
    Only times still ahead are included. `at` carries its UTC offset, so the phone fires it at
    the right moment whatever zone the phone is in."""
    tz = now.tzinfo
    out: list[dict] = []
    wall = due_wall
    first = True
    while len(out) < MAX_PLAN_PER_SCHEDULE:
        due_at = _utc(place(wall, tz))
        if not first and due_at - _utc(now) > PLAN_HORIZON:
            break
        events = [("heads_up", due_at - timedelta(minutes=m), m) for m in (sched.remind_before or [])]
        events.append(("due", due_at, 0))
        if first and sched.overdue_after_hours:
            events.append(("overdue", due_at + timedelta(hours=float(sched.overdue_after_hours)), 0))
        for kind, at, m in sorted(events, key=lambda e: e[1]):
            if at > _utc(now):
                out.append({"kind": kind, "at": at.astimezone(tz).isoformat(timespec="seconds"), "due": wall.isoformat(timespec="minutes"),
                            "minutes_before": m if kind == "heads_up" else None,
                            "title": NOTIFICATION_TITLE, "body": _reminder_text(sched, kind, m)})
        wall = wall + timedelta(days=period_days(sched))
        first = False
    return out[:MAX_PLAN_PER_SCHEDULE]


def schedule_status(sched: Any, last: MedicationDose | None, now: datetime) -> dict:
    tz = now.tzinfo
    last_wall = last.ts if last is not None else None
    due_wall = next_due(sched, last_wall, now)
    due_at = place(due_wall, tz)
    until = (_utc(due_at) - _utc(now)).total_seconds()
    since = (_utc(now) - _utc(place(last_wall, tz))).total_seconds() if last_wall else None
    state = state_of(due_at, now)
    progress = None
    if last_wall is not None:
        span = (_utc(due_at) - _utc(place(last_wall, tz))).total_seconds()
        progress = 1.0 if span <= 0 else round(min(1.0, max(0.0, since / span)), 3)
    if state == "overdue":
        summary = f"Overdue by {duration_text(-until)}, due {when_text(due_wall, now)}"
    elif until <= 0:
        summary = f"Due now, since {when_text(due_wall, now)}"
    else:
        summary = f"Next dose in {duration_text(until)}, {when_text(due_wall, now)}"
    return {
        **to_dict(sched),
        "last_dose": last_wall.isoformat(timespec="minutes") if last_wall else None,
        "last_dose_mg": last.dose_mg if last is not None else None,
        "next_due": due_wall.isoformat(timespec="minutes"),
        "next_due_at": due_at.isoformat(timespec="seconds"),
        "next_due_text": when_text(due_wall, now),
        "state": state,
        "seconds_since_last": int(since) if since is not None else None,
        "seconds_until_next": int(until),
        "progress": progress,
        "since_text": f"Last dose {duration_text(since)} ago" if since is not None else "No dose logged yet",
        "summary": summary,
        "reminders": reminder_plan(sched, due_wall, now) if sched.active else [],
    }


def status(session: Session, now: datetime | None = None, include_inactive: bool = False) -> dict:
    """Every schedule with its last dose, next due time, state, countdown and reminder plan."""
    tz = _tz()
    now = (now or datetime.now(tz)).astimezone(tz)
    last = last_doses(session, now.replace(tzinfo=None))
    rows = []
    for sched in session.scalars(select(MedicationSchedule).order_by(MedicationSchedule.drug)):
        if not sched.active and not include_inactive:
            continue
        rows.append(schedule_status(sched, last.get(sched.drug), now))
    rows.sort(key=lambda r: (not r["active"], r["seconds_until_next"]))
    return {"now": now.isoformat(timespec="seconds"), "timezone": str(tz.key), "schedules": rows}


def next_dose(session: Session, now: datetime | None = None) -> dict | None:
    """The soonest due (or most overdue) active schedule, in brief, for the home page."""
    rows = status(session, now)["schedules"]
    if not rows:
        return None
    r = rows[0]
    return {key: r[key] for key in ("id", "drug", "next_due", "next_due_at", "next_due_text", "state",
                                    "seconds_until_next", "last_dose", "summary")}


# ---------------------------------------------------------------- suggestions

SUGGEST_MIN_DOSES = 3
SUGGEST_LOOKBACK = 12  # the latest doses considered
SUGGEST_TOLERANCE = 0.25  # each interval within 25% of the median (at least 3 hours)


def _typical_time(times: list[datetime]) -> str:
    """The circular mean time of day (so 23:50 and 00:10 average to midnight), to 15 minutes."""
    angles = [(t.hour * 60 + t.minute) / 1440 * 2 * math.pi for t in times]
    x = sum(math.cos(a) for a in angles)
    y = sum(math.sin(a) for a in angles)
    minutes = (math.atan2(y, x) / (2 * math.pi) * 1440) % 1440
    minutes = int(round(minutes / 15) * 15) % 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def suggest_for(times: list[datetime], doses_mg: list[float | None]) -> dict | None:
    """A schedule matching a run of doses, or None when there are too few or they are irregular."""
    times = sorted(times)[-SUGGEST_LOOKBACK:]
    if len(times) < SUGGEST_MIN_DOSES:
        return None
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(times, times[1:], strict=False)]
    median = statistics.median(gaps)
    tolerance = max(median * SUGGEST_TOLERANCE, 0.125)
    if median < 0.75 or any(abs(g - median) > tolerance for g in gaps):
        return None
    n = round(median)
    if n == 1:
        pattern, every, weekday = "daily", None, None
    elif n == 7:
        pattern, every = "weekly", None
        weekday = Counter(t.weekday() for t in times).most_common(1)[0][0]
    elif 2 <= n <= MAX_EVERY_N_DAYS:
        pattern, every, weekday = "every_n_days", n, None
    else:
        return None
    mg = Counter(m for m in doses_mg[-len(times):] if m is not None).most_common(1)
    return {
        "pattern": pattern,
        "every_n_days": every,
        "weekday": weekday,
        "time_of_day": _typical_time(times),
        "dose_mg": mg[0][0] if mg else None,
        "based_on_doses": len(times),
        "median_interval_days": round(median, 2),
    }


def suggestions(session: Session) -> list[dict]:
    """A suggested schedule per drug whose logged doses are regular enough, with whether the drug
    already has a schedule."""
    by_drug: dict[str, list[MedicationDose]] = {}
    now_wall = datetime.now(_tz()).replace(tzinfo=None)
    for d in session.scalars(select(MedicationDose).where(MedicationDose.ts <= now_wall).order_by(MedicationDose.ts)):
        by_drug.setdefault(d.drug, []).append(d)
    scheduled = {s.drug for s in session.scalars(select(MedicationSchedule))}
    out = []
    for drug, rows in sorted(by_drug.items()):
        found = suggest_for([r.ts for r in rows], [r.dose_mg for r in rows])
        if found:
            probe = type("S", (), {**found, "drug": drug})
            out.append({"drug": drug, **found, "description": pattern_text(probe), "scheduled": drug in scheduled})
    return out
