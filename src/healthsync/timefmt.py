"""Local-time formatting and the sync schedule, for the web pages.

The server clock is UTC; pages show times in the owner's TIMEZONE setting, and the sync times
(SYNC_TIMES, local) drive both the systemd timer (written by deploy/remote-deploy.sh) and the
"next sync" shown on the home page.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from healthsync.config import get_settings


def tz() -> ZoneInfo:
    """The signed-in user's time zone, else the deployment's TIMEZONE setting."""
    from healthsync.tenancy import current_profile, current_user_id

    name = current_profile().timezone if current_user_id() is not None else get_settings().timezone
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def schedule_tz() -> ZoneInfo:
    try:
        return ZoneInfo(get_settings().timezone or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def now_local() -> datetime:
    return datetime.now(tz())


def to_local(dt: datetime | None) -> datetime | None:
    """Aware datetimes convert to local time; naive ones are taken as UTC (how the server stores them)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz())


def fmt(dt: datetime | None, with_ago: bool = True) -> str:
    local = to_local(dt)
    if local is None:
        return "never"
    text = f"{local:%b} {local.day}, {local:%-I:%M} {local:%p}".replace("AM", "am").replace("PM", "pm")
    return f"{text} ({ago(local)})" if with_ago else text


def fmt_wall(dt: datetime | None, with_ago: bool = True) -> str:
    """Format a naive local wall-clock time (CGM readings, logged doses) without shifting it."""
    if dt is None:
        return "never"
    return fmt(dt.replace(tzinfo=tz()) if dt.tzinfo is None else dt, with_ago)


def ago(dt: datetime) -> str:
    seconds = (now_local() - dt).total_seconds()
    future, seconds = seconds < 0, abs(seconds)
    if seconds < 90:
        return "just now"
    for limit, unit, size in ((5400, "minute", 60), (129600, "hour", 3600), (float("inf"), "day", 86400)):
        if seconds < limit:
            n = round(seconds / size)
            words = f"{n} {unit}{'' if n == 1 else 's'}"
            return f"in {words}" if future else f"{words} ago"
    return ""


def day_text(d: date | None) -> str:
    return f"{d:%b} {d.day}, {d.year}" if d else "none yet"


def sync_times() -> list[time]:
    out = []
    for part in (get_settings().sync_times or "").split(","):
        try:
            out.append(time.fromisoformat(part.strip()))
        except ValueError:
            continue
    return sorted(out) or [time(8), time(20)]


def schedule_text() -> str:
    times = ", ".join(f"{t:%-I:%M} {t:%p}".replace("AM", "am").replace("PM", "pm") for t in sync_times())
    return f"{times} ({get_settings().timezone or 'UTC'})"


def next_sync() -> datetime:
    """Next scheduled sync, in the schedule's time zone (the deployment's TIMEZONE)."""
    now = datetime.now(schedule_tz())
    for offset in (0, 1):
        day = now.date() + timedelta(days=offset)
        for t in sync_times():
            candidate = datetime.combine(day, t, tzinfo=schedule_tz())
            if candidate > now:
                return candidate
    return datetime.combine(now.date() + timedelta(days=1), sync_times()[0], tzinfo=schedule_tz())
