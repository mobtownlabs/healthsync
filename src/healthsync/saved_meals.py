"""Saved meals: meals the person logged here with approved foods, offered again so that logging one
takes a tap. Computed from health_events on every read; only hidden meals are stored (hidden_meals).

Two logs are the same meal when their foods and amounts match after trimming and lower-casing
(`meal_key`). Each meal is a breakfast, lunch, snack or dinner by when it is usually eaten.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, time, timedelta
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from healthsync.db.dedupe import LOGGED_MEAL_SOURCES
from healthsync.db.models import HealthEvent, HiddenMeal

MealTime = Literal["breakfast", "lunch", "snack", "dinner"]
GROUPS: tuple[MealTime, ...] = ("breakfast", "lunch", "snack", "dinner")
WINDOW_DAYS = 90
PER_GROUP = 20


def meal_key(foods: list[dict]) -> str:
    """The same for the same foods and amounts, whatever their order, case or spaces."""
    norm = sorted([str(f.get("food") or "").strip().lower(), str(f.get("amount") or "").strip().lower()] for f in foods)
    return hashlib.sha256(json.dumps(norm, ensure_ascii=False).encode()).hexdigest()


def meal_time(ts: datetime) -> MealTime:
    """Breakfast before 10:30, lunch until 14:30, dinner 17:00 to 21:30, a snack otherwise."""
    t = ts.time()
    if t < time(10, 30):
        return "breakfast"
    if t < time(14, 30):
        return "lunch"
    if time(17, 0) <= t < time(21, 30):
        return "dinner"
    return "snack"


def _entries(session: Session, now: datetime) -> list[dict]:
    """Every saved meal in the window, latest log first within each, unsorted overall."""
    logs = session.scalars(
        select(HealthEvent)
        .where(HealthEvent.kind == "meal", HealthEvent.source.in_(LOGGED_MEAL_SOURCES),
               HealthEvent.ts >= now - timedelta(days=WINDOW_DAYS), HealthEvent.est_foods.is_not(None))
        .order_by(HealthEvent.ts.desc())
    ).all()
    by_key: dict[str, list[HealthEvent]] = {}
    for m in logs:
        if isinstance(m.est_foods, list) and m.est_foods:
            by_key.setdefault(meal_key(m.est_foods), []).append(m)
    out = []
    for key, group in by_key.items():
        latest = group[0]  # newest first
        times = Counter(meal_time(m.ts) for m in group)
        top = max(times.values())
        tied = {g for g, n in times.items() if n == top}
        when = meal_time(latest.ts) if meal_time(latest.ts) in tied else next(g for g in GROUPS if g in tied)
        out.append({"key": key, "meal_id": latest.id, "description": latest.detail, "foods": latest.est_foods,
                    "kcal": latest.est_kcal, "count": len(group), "last_logged": latest.ts.strftime("%Y-%m-%dT%H:%M"),
                    "group": when})
    return out


def saved(session: Session, now: datetime) -> dict:
    """The current user's saved meals, most logged first, at most PER_GROUP in each meal time, and the hidden ones."""
    hidden_keys = set(session.scalars(select(HiddenMeal.meal_key)))
    entries = _entries(session, now)
    shown = sorted((e for e in entries if e["key"] not in hidden_keys), key=lambda e: (-e["count"], _desc(e["last_logged"])))
    per: Counter = Counter()
    meals = []
    for e in shown:
        if per[e["group"]] < PER_GROUP:
            per[e["group"]] += 1
            meals.append(e)
    hidden = sorted((e for e in entries if e["key"] in hidden_keys), key=lambda e: _desc(e["last_logged"]))
    return {"group_now": meal_time(now), "meals": meals, "hidden": hidden}


def _desc(stamp: str) -> tuple:
    """Sort key putting later times first."""
    return tuple(-ord(c) for c in stamp)


def hide(session: Session, key: str) -> None:
    if session.scalar(select(HiddenMeal.id).where(HiddenMeal.meal_key == key)) is None:
        session.add(HiddenMeal(meal_key=key))
        session.flush()


def unhide(session: Session, key: str) -> None:
    session.execute(delete(HiddenMeal).where(HiddenMeal.meal_key == key))


def log_again(meal_id: int, when: datetime | None, source: str) -> dict | None:
    """Log one of the current user's meals again with its approved foods, as the website's Log again does.
    None when there is no such meal with foods. Counted carbs are not carried over; they belong to one sitting."""
    from healthsync import meals
    from healthsync.db.models import session_scope

    with session_scope() as s:
        earlier = meals._logged_meal(s, meal_id)
        if earlier is None or not earlier.est_foods:
            return None
        description, foods = earlier.detail, list(earlier.est_foods)
    return meals.log_and_group(description, when, None, source, foods=foods, from_meal=meal_id)
