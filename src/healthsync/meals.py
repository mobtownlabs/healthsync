"""Meals logged in healthsync itself: from Claude (the log_meal MCP tool), the website or the app.

A logged meal is a HealthEvent of kind "meal" whose `source` is one of dedupe.LOGGED_MEAL_SOURCES.
After saving, its food tags, groups and nutrition are worked out with Claude (ai.py). The
meal is saved first, so a missing key or a failing Claude API never loses it.

The same meal may also arrive from Clarity, before or after it is logged here. The rules are in
db/dedupe.py; `store` applies them when a meal is logged and `absorb_imported` when Clarity data is
imported. One row stays. It keeps the logged time and carb count and is the person's to change. Its
`subtype` remembers the Clarity meal it stands for (see Join), so importing the same export again
finds it, even after the person has moved or reworded the meal.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from healthsync.db import dedupe
from healthsync.db.dedupe import EVENT_WINDOW, LOGGED_MEAL_SOURCES, MEAL_WINDOW
from healthsync.db.models import HealthEvent, session_scope
from healthsync.words import count

log = logging.getLogger(__name__)

MAX_DESCRIPTION = 500
MAX_CARBS_G = 500
# At most this many meals still without tags are sent when one is logged, newest first, so that
# saving a meal stays quick. A Clarity upload works through all of them.
GROUP_AT_ONCE = 20
# Up to three calls are made, and the web server ends a request after 120 seconds.
CLAUDE_TIMEOUT_S = 25


class MealError(ValueError):
    """A meal that cannot be saved or changed, with a sentence saying why."""


# ---------------------------------------------------------------- the join to a Clarity meal


@dataclass(frozen=True)
class Join:
    """Which Clarity meal a logged meal stands for, kept as text in HealthEvent.subtype."""

    ts: datetime  # the Clarity meal's own time
    carbs: bool = False  # the carb count came from Clarity
    edited: bool = False  # the person changed the meal since, so imports leave it as it is

    def __str__(self) -> str:
        return f"clarity {self.ts.isoformat(timespec='seconds')}{' carbs' if self.carbs else ''}{' edited' if self.edited else ''}"

    @classmethod
    def of(cls, meal: HealthEvent) -> Join | None:
        parts = (meal.subtype or "").split()
        if not is_logged(meal) or len(parts) < 2 or parts[0] != "clarity":
            return None
        return cls(datetime.fromisoformat(parts[1]), "carbs" in parts[2:], "edited" in parts[2:])


def is_logged(meal: HealthEvent) -> bool:
    """Logged in healthsync, rather than imported."""
    return meal.source in LOGGED_MEAL_SOURCES


def _near(a: datetime, b: datetime, window: timedelta = EVENT_WINDOW) -> bool:
    return abs(a - b) <= window


def _forget_estimates(meal: HealthEvent, tags: bool = True) -> None:
    """Have the meal's nutrition, and with `tags` its food tags, worked out again."""
    if tags:
        meal.food_tags = None
    meal.est_foods = None
    meal.est_kcal = meal.est_carbs_g = meal.est_protein_g = meal.est_fat_g = meal.est_fiber_g = None


def _describe_better(meal: HealthEvent, text: str) -> bool:
    better = dedupe.richer(meal.detail, text)
    if better == meal.detail:
        return False
    meal.detail = better
    _forget_estimates(meal)
    return True


# ---------------------------------------------------------------- checks


def _description(value: str | None) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise MealError("Describe the meal in a few words.")
    if len(text) > MAX_DESCRIPTION:
        raise MealError(f"Keep the description to {MAX_DESCRIPTION} characters.")
    return text


CLOCK_SLACK = timedelta(minutes=10)  # for a phone whose clock is a little fast


def _when(value: datetime | None) -> datetime:
    """The meal's time on the profile's clock. A time still to come is refused, because it is nearly always
    PM picked for AM, and charts end now, so the meal would seem lost. The app sends the phone's zone, so
    a phone where it is already tomorrow is not refused."""
    from healthsync import timefmt

    now = timefmt.now_local().replace(tzinfo=None)
    ts = value or now
    if ts.tzinfo is not None:
        ts = ts.astimezone(timefmt.tz()).replace(tzinfo=None)
    if ts > now + CLOCK_SLACK:
        raise MealError(f"{ts:%b %-d at %-I:%M %p} is still to come. Check the day, and AM or PM.")
    if ts.year < 2000:
        raise MealError("Check the year of the meal.")
    return ts.replace(second=0, microsecond=0)


def _checked_foods(foods: list[dict] | None) -> list[dict] | None:
    """The foods a client approved, checked with the rules the estimates follow, or None when none were sent."""
    if foods is None:
        return None
    from healthsync import meal_tags

    checked = meal_tags.check_foods(foods)
    if checked is None:
        raise MealError(f"Check the foods. A meal has 1 to {meal_tags.MAX_FOODS} foods, with numbers that are not negative and add up to a believable meal.")
    return checked


def set_foods(meal: HealthEvent, foods: list[dict]) -> None:
    """Keep the foods the person approved as the meal's estimate, and their sums in the est_ columns."""
    from healthsync import meal_tags

    checked = _checked_foods(foods)
    meal.est_foods = checked
    for n in meal_tags.NUTRIENTS:
        setattr(meal, f"est_{n}", round(sum(f[n] for f in checked), 1))


def _carbs(value: float | None) -> float | None:
    if value is not None and not 0 <= value <= MAX_CARBS_G:
        raise MealError(f"Carbs must be 0 to {MAX_CARBS_G} grams.")
    return value


# ---------------------------------------------------------------- log, change, delete


def _meals_around(session: Session, ts: datetime, window: timedelta) -> list[HealthEvent]:
    """The current user's meals within `window`, nearest first."""
    found = session.scalars(select(HealthEvent).where(HealthEvent.kind == "meal", HealthEvent.ts.between(ts - window, ts + window)))
    return sorted(found, key=lambda m: abs(m.ts - ts))


def _clock(ts: datetime) -> str:
    return f"{ts:%b %d %H:%M}"


def _food_names(foods: list[dict] | None) -> set[str]:
    return {str(f.get("food") or "").strip().lower() for f in foods or []}


def _copy_tags(session: Session, meal: HealthEvent, foods: list[dict] | None, from_meal: int | None) -> None:
    """Give a meal logged again the food tags of the earlier meal it repeats, when it has the same foods
    (amounts may differ), so grouping it needs no Claude call. Anything else is left to be grouped."""
    if from_meal is None or foods is None:
        return
    source = _logged_meal(session, from_meal)  # the current user's only
    if source is None or not source.food_tags or _food_names(foods) != _food_names(source.est_foods):
        return
    meal.food_tags = list(source.food_tags)


def store(session: Session, description: str, when: datetime | None, carbs_g: float | None, source: str,
          foods: list[dict] | None = None, from_meal: int | None = None) -> tuple[HealthEvent, str]:
    """Save a meal, with the foods the person approved when there are any. Returns its row and "logged",
    "joined" (it was already imported from Clarity) or "duplicate" (a meal was logged here within 2
    minutes, and nothing is added). With `from_meal`, an earlier meal this one repeats, its food tags
    are reused when the foods are the same (see `_copy_tags`)."""
    text, ts, carbs = _description(description), _when(when), _carbs(carbs_g)
    _checked_foods(foods)  # before anything is written
    around = _meals_around(session, ts, MEAL_WINDOW)
    same_moment = [m for m in around if _near(m.ts, ts)]
    for m in same_moment:
        if is_logged(m):
            return m, "duplicate"
    imported = same_moment or sorted(
        (m for m in around if not is_logged(m) and dedupe.same_meal(m.detail, text)),
        key=lambda m: (not m.detail, abs(m.ts - ts)),  # one that says the same beats one that says nothing
    )
    if not imported:
        meal = HealthEvent(ts=ts, kind="meal", detail=text, carbs_g=carbs, source=source)
        if foods is not None:
            set_foods(meal, foods)
        _copy_tags(session, meal, foods, from_meal)
        session.add(meal)
        session.flush()
        return meal, "logged"
    meal = imported[0]
    meal.subtype = str(Join(meal.ts, carbs=carbs is None and meal.carbs_g is not None))
    if dedupe.richer(text, meal.detail) == text and text != meal.detail:
        meal.detail = text
        _forget_estimates(meal)
    if carbs is not None:
        meal.carbs_g = carbs
    meal.ts, meal.source = ts, source
    if foods is not None:
        set_foods(meal, foods)
        _copy_tags(session, meal, foods, from_meal)
    session.flush()
    return meal, "joined"


def _logged_meal(session: Session, meal_id: int) -> HealthEvent | None:
    meal = session.scalar(select(HealthEvent).where(HealthEvent.id == meal_id, HealthEvent.kind == "meal"))
    if meal is not None and not is_logged(meal):
        raise MealError("This meal came from a Clarity upload. Only meals logged in healthsync can be changed or deleted.")
    return meal


def change(session: Session, meal_id: int, **fields) -> HealthEvent | None:
    """Change description, when, carbs_g (None clears the carbs) or foods (the approved estimate) of a meal
    logged here. None when the current user has no such meal."""
    meal = _logged_meal(session, meal_id)
    if meal is None:
        return None
    foods = fields.get("foods")
    _checked_foods(foods)  # before anything changes
    text = _description(fields["description"]) if "description" in fields else meal.detail
    ts = _when(fields["when"]) if fields.get("when") else meal.ts
    carbs = _carbs(fields["carbs_g"]) if "carbs_g" in fields else meal.carbs_g
    if foods is None and (text, ts, carbs) == (meal.detail, meal.ts, meal.carbs_g):
        return meal
    if ts != meal.ts and any(m is not meal for m in _meals_around(session, ts, EVENT_WINDOW)):
        raise MealError(f"Another meal is already logged within 2 minutes of {_clock(ts)}.")
    if text != meal.detail:
        _forget_estimates(meal)
    elif carbs != meal.carbs_g:
        _forget_estimates(meal, tags=False)  # the carb count is a hint for the other estimates
    join = Join.of(meal)
    if join:
        meal.subtype = str(replace(join, carbs=join.carbs and carbs == meal.carbs_g, edited=True))
    meal.detail, meal.ts, meal.carbs_g = text, ts, carbs
    if foods is not None:
        set_foods(meal, foods)
    session.flush()
    return meal


def delete(session: Session, meal_id: int) -> str | None:
    """Delete a meal logged here. Returns the message to show, or None when there is no such meal."""
    meal = _logged_meal(session, meal_id)
    if meal is None:
        return None
    joined = Join.of(meal) is not None
    session.delete(meal)
    session.flush()
    return "Meal deleted." + (" It is also in your Clarity data, so uploading that export again brings it back." if joined else "")


# ---------------------------------------------------------------- Clarity imports


def absorb_imported(session: Session, imported: list[dict]) -> dict[int, bool]:
    """Join imported Clarity meals (ts, detail, carbs_g) to the meals logged here that they repeat.

    Returns the positions in `imported` that need no row of their own, each with whether the logged
    meal changed. The importers store the others as before. Each logged meal stands for one Clarity
    meal, so two meals in Clarity are never folded into one beyond the 2 minute rule."""
    if not imported:
        return {}
    lo = min(i["ts"] for i in imported) - MEAL_WINDOW
    hi = max(i["ts"] for i in imported) + MEAL_WINDOW
    ours: list[HealthEvent] = []
    theirs = dedupe.TimeIndex()
    for m in session.scalars(select(HealthEvent).where(HealthEvent.kind == "meal", or_(
            HealthEvent.ts.between(lo, hi),
            and_(HealthEvent.source.in_(LOGGED_MEAL_SOURCES), HealthEvent.subtype.like("clarity %"))))):
        if is_logged(m):
            ours.append(m)
        else:
            theirs.add("meal", m.ts, {})
    if not ours:
        return {}

    done: dict[int, bool] = {}
    taken: set[int] = set()  # logged meals that already stand for a Clarity meal in this import
    # A Clarity meal with a row of its own keeps it.
    waiting = [i for i, new in enumerate(imported) if not theirs.near("meal", new["ts"], EVENT_WINDOW)]

    def pairs(match) -> list[tuple[int, HealthEvent]]:
        found = [(not imported[i]["detail"], abs(imported[i]["ts"] - m.ts), i, n)
                 for i in waiting for n, m in enumerate(ours) if match(imported[i], m)]
        return [(i, ours[n]) for _, _, i, n in sorted(found)]

    def standing_for(new: dict) -> HealthEvent | None:
        return next((m for m in ours if (j := Join.of(m)) and _near(j.ts, new["ts"])), None)

    # 1. Logged within 2 minutes is the same event, whatever the descriptions say.
    for i, meal in sorted(pairs(lambda new, m: _near(new["ts"], m.ts)), key=lambda p: abs(imported[p[0]]["ts"] - p[1].ts)):
        if i in done:
            continue
        done[i] = False
        if meal.id not in taken:
            before = standing_for(imported[i])
            if before is not None and before is not meal:
                _part(before)
            done[i] = _join(meal, imported[i])
            taken.add(meal.id)

    # 2. Joined by an earlier import. A description that has since arrived may show that a meal
    #    Clarity's CSV listed without one was a different meal after all.
    for i in [i for i in waiting if i not in done]:
        meal = standing_for(imported[i])
        if meal is None:
            continue
        if not Join.of(meal).edited and not dedupe.same_meal(meal.detail, imported[i]["detail"]):
            _part(meal)
            continue
        done[i] = meal.id not in taken and _join(meal, imported[i])
        taken.add(meal.id)

    # 3. Within 30 minutes with descriptions that agree. The best pairs go first.
    for i, meal in pairs(lambda new, m: _near(new["ts"], m.ts, MEAL_WINDOW) and dedupe.same_meal(m.detail, new["detail"])):
        if i in done or meal.id in taken or Join.of(meal):
            continue
        if standing_for(imported[i]):  # repeats, within 2 minutes, a Clarity meal joined just now
            done[i] = False
            continue
        done[i] = _join(meal, imported[i])
        taken.add(meal.id)
    for i in waiting:
        if i not in done and standing_for(imported[i]):
            done[i] = False
    session.flush()
    return done


def _join(meal: HealthEvent, new: dict) -> bool:
    """Let a logged meal stand for a Clarity meal. Returns whether the meal itself changed."""
    join = Join.of(meal)
    if join and not _near(join.ts, new["ts"]):
        edited = join.edited
        _part(meal)
        join = Join(new["ts"], edited=edited)
    join = join or Join(new["ts"])
    changed = False
    if not join.edited:
        if meal.carbs_g is None and new["carbs_g"] is not None:
            meal.carbs_g = float(new["carbs_g"])
            join, changed = replace(join, carbs=True), True
        changed = _describe_better(meal, new["detail"]) or changed
    meal.subtype = str(join)
    return changed


def _part(meal: HealthEvent) -> None:
    """Undo a join: the logged meal no longer stands for a Clarity meal, and gives its carbs back."""
    if Join.of(meal).carbs:
        meal.carbs_g = None
    meal.subtype = None


# ---------------------------------------------------------------- food tags and nutrition


def _group() -> str:
    """Work out food tags and nutrition for new meals. Returns a sentence when it could not."""
    from healthsync import ai, meal_tags

    try:
        if not ai.available():
            return " Its foods and nutrition will be worked out when meal help is available."
        client = ai.client(timeout=CLAUDE_TIMEOUT_S, max_retries=0)
        with session_scope() as s:
            meal_tags.process_meals(s, client=client, newest=GROUP_AT_ONCE)
    except Exception as exc:
        log.warning("meal grouping failed: %s", type(exc).__name__)  # the message could quote the meal
        return " Its foods and nutrition could not be worked out now. healthsync will try again with your next meal or upload."
    return ""


def row(meal: HealthEvent) -> dict:
    from healthsync.queries import meal_nutrition

    return {"id": meal.id, "ts": meal.ts.isoformat(timespec="minutes"), "description": meal.detail, "carbs_g": meal.carbs_g,
            "food_tags": meal.food_tags or [], **meal_nutrition(meal), "source": meal.source}


def _read(meal_id: int) -> dict:
    with session_scope() as s:
        return row(s.scalar(select(HealthEvent).where(HealthEvent.id == meal_id)))


def log_and_group(description: str, when: datetime | None, carbs_g: float | None, source: str, more_to_come: bool = False,
                  foods: list[dict] | None = None, from_meal: int | None = None) -> dict:
    """Log a meal for the current user, then work out its foods and nutrition. The one way in for
    Claude ("mcp"), the website ("web") and the app ("app"). With more_to_come the foods and
    nutrition wait for the next meal, so that saving several takes one round of calls. With `foods`, the
    estimate is the one the person approved and only the food tags are worked out."""
    with session_scope() as s:
        meal, outcome = store(s, description, when, carbs_g, source, foods, from_meal)
        meal_id, ts, detail = meal.id, meal.ts, meal.detail
    if outcome == "duplicate":
        message = (f"A meal was already logged at {_clock(ts)}, within 2 minutes ({detail}). Nothing was added. "
                   "Change that meal, or pick another time.")
        if not more_to_come:
            _group()  # for the meals saved just before this one; with none waiting it makes no call
    else:
        message = f"Meal logged for {_clock(ts)}."
        if outcome == "joined":
            message += " It was already imported from Clarity, so the two are kept as one meal."
        message += "" if more_to_come else _group()
    saved, day = _read(meal_id), _day(ts)
    if outcome != "duplicate":
        message += _estimate_words(saved, day)
    return {"logged": outcome != "duplicate", "duplicate": outcome == "duplicate", "message": message, "meal": saved, "day": day}


def _day(ts: datetime) -> dict:
    from healthsync.queries import meal_days

    with session_scope() as s:
        return meal_days(s, ts.date(), ts.date())[0]


def _estimate_words(meal: dict, day: dict) -> str:
    """The meal's estimate and its day's totals as sentences, or nothing before there is an estimate."""

    def words(kcal, carbs, protein, fat, fiber) -> str:
        return f"{kcal:,.0f} calories, {carbs:.0f} g carbs, {protein:.0f} g protein, {fat:.0f} g fat, {fiber:.0f} g fiber"

    if meal["est_kcal"] is None:
        return ""
    one = words(meal["est_kcal"], meal["carbs_used_g"], meal["est_protein_g"], meal["est_fat_g"], meal["est_fiber_g"])
    total = words(day["kcal"], day["carbs_g"], day["protein_g"], day["fat_g"], day["fiber_g"])
    missing = day["without_estimate"]
    return (f" Estimate: {one}. Total for {date.fromisoformat(day['day']):%b %d}, {count(day['meals'], 'meal')}: {total}."
            + (f" The total leaves out {count(missing, 'meal')} with no estimate." if missing else ""))


def _change_and_group(meal_id: int, **fields) -> tuple[dict, str] | None:
    """The changed meal, and a sentence when its foods and nutrition could not be worked out."""
    with session_scope() as s:
        meal = change(s, meal_id, **fields)
        if meal is None:
            return None
        stale = meal.est_kcal is None or meal.food_tags is None
    problem = _group() if stale else ""
    return _read(meal_id), problem


def change_and_group(meal_id: int, **fields) -> dict | None:
    """change, then new food tags and nutrition when the description or carbs changed. Approved `foods`
    are kept as they are, so only tags are worked out."""
    done = _change_and_group(meal_id, **fields)
    return done and done[0]


def change_and_tell(meal_id: int, **fields) -> dict | None:
    """change_and_group for an AI assistant, answered as log_and_group is: a message with the new estimate
    and the totals of the meal's day."""
    done = _change_and_group(meal_id, **fields)
    if done is None:
        return None
    meal, problem = done
    ts = datetime.fromisoformat(meal["ts"])
    day = _day(ts)
    message = f"Meal changed. It is saved as {meal['description'] or 'a meal without a description'}, {_clock(ts)}."
    return {"changed": True, "message": message + problem + _estimate_words(meal, day), "meal": meal, "day": day}


def recent(session: Session, days: int = 30, limit: int = 20) -> list[dict]:
    """Meals logged here, newest first, for the website's list."""
    from healthsync import timefmt

    since = timefmt.now_local().replace(tzinfo=None) - timedelta(days=days)
    return [row(m) for m in session.scalars(
        select(HealthEvent)
        .where(HealthEvent.kind == "meal", HealthEvent.source.in_(LOGGED_MEAL_SOURCES), HealthEvent.ts >= since)
        .order_by(HealthEvent.ts.desc())
        .limit(limit)
    )]
