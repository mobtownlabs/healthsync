"""Price meals without saving them, for the app's check before a meal is saved.

The same nutrition prompt as meal_tags, with the person's own key and a daily limit. A meal may come
with its foods already chosen, and then Claude only prices them. Nothing is stored, and log lines
name only the kind of error.
"""

from __future__ import annotations

from healthsync import meal_tags
from healthsync.meal_ai import MealHelpError, Task, ask, plain
from healthsync.security import LoginThrottle

__all__ = ["MealHelpError", "estimate", "totals"]

TASK = Task(name="meal estimate", doing="Estimating calories", could_not="Claude could not estimate this meal now.",
            otherwise="save it without an estimate", failed_code="estimate_failed", timeout_s=25)
estimate_throttle = LoginThrottle(per_email=200, window=86400)  # kept in memory by each web process


def _line(i: int, meal: dict) -> str:
    carbs = meal.get("carbs_g")
    hint = f" (logged carbs {carbs:g} g)" if carbs is not None else ""
    given = meal.get("foods") or []
    foods = ""
    if given:
        listed = "; ".join(f"{plain(f['food'], 100)}, {plain(f['amount'], 60)}" for f in given)
        foods = f". Use exactly these foods and amounts, priced as given: {listed}"
    return f"{i}: {' '.join(str(meal['description']).split())}{hint}{foods}"


def estimate(meals: list[dict]) -> list[list[dict] | None]:
    """The checked foods of each meal, in order, or None for a meal Claude gave no valid foods for, or
    not as many as it was given. When foods are given, the answer must list as many foods, or that meal gets
    no estimate. Raises MealHelpError."""
    prompt = "Meals, one per line as id: description:\n" + "\n".join(_line(i, m) for i, m in enumerate(meals))
    data = ask(TASK, estimate_throttle, meal_tags.NUTRITION_SYSTEM, meal_tags.NUTRITION_SCHEMA, prompt)
    found: dict[int, list[dict]] = {}
    for answer in data.get("meals") or []:
        ident = answer.get("id") if isinstance(answer, dict) else None
        if isinstance(ident, int) and not isinstance(ident, bool) and 0 <= ident < len(meals) and ident not in found:
            foods = meal_tags.check_foods(answer.get("foods"))
            given = meals[ident].get("foods")
            # Given foods come back as many, so a food the person removed never returns.
            if foods and (not given or len(foods) == len(given)):
                found[ident] = foods
    return [found.get(i) for i in range(len(meals))]


def totals(foods: list[dict]) -> dict:
    """What the foods add up to, to 0.1."""
    return {n: round(sum(f[n] for f in foods), 1) for n in meal_tags.NUTRIENTS}
