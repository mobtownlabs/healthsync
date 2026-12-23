"""Group meal descriptions into foods, and foods into broad groups, with the Claude API.

The meal charts compare glucose rises by food ("tortilla chips", "eggs and toast"), which needs
the free-text descriptions typed into the Stelo app sorted into a stable set of groups. Only the
descriptions and the tags already in use are sent: no dates, glucose values or names. Each meal is
tagged once and the tags are stored, so charts never call the API.

Two tiers: each meal gets specific food tags ("eggs and toast"), and each tag is mapped once to a
broad group ("Egg dishes") in the food_groups table. The meal chart shows both.

Each meal also gets estimated calories, carbs, protein, fat and fiber (estimate_nutrition), food by
food and as a total, so a day adds up and trends in intake can be charted. These are estimates from a short description, labelled as such
everywhere they appear. A carb count the user logged is sent as a hint and always wins on charts.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor

import anthropic
from sqlalchemy import String, cast, null, or_, select, update

from healthsync.db.models import FoodGroup, HealthEvent

log = logging.getLogger(__name__)

BATCH = 60
NOT_SET_UP = "Meal help is not set up on this server."
LIMITED = "Today's limit for meal help is reached. The rest is worked out tomorrow."

SYSTEM = """You sort short meal descriptions, typed by one person into a glucose-monitor app, into food groups for charts that compare blood-glucose rises by food.

For each meal, return 1 to 3 tags naming its main carbohydrate-relevant foods or dish types, the parts most likely to recur and to move glucose. Tags are lowercase, 1 to 4 words, and specific enough to act on ("blue tortilla chips", "eggs and rye toast", "chicken caesar wrap", "salad", "protein shake", "omelet or frittata", "pizza", "oat milk coffee drink").

Use one name for all variants of the same food, so repeats add up: any protein, seed or fruit shake is "protein shake"; any egg dish without bread is "omelet or frittata"; eggs with any bread or toast are "eggs and toast"; any green or grain salad is "salad". Name the food, not its ingredients or brand. Reuse a tag from the existing list whenever it fits, spelled exactly as listed. Make a new tag only when no existing tag is the same food. Leave out minor toppings and condiments."""

GROUP_SYSTEM = """You sort food tags from one person's meal log into broad groups, so a chart can compare blood-glucose rises for each group and for each food within it.

Assign every tag to exactly one group. Use 6 to 12 groups in total, named in sentence case with 1 to 4 words, for example "Egg dishes", "Breads and toast", "Chips and tortillas", "Wraps and sandwiches", "Salads", "Shakes and smoothies", "Coffee and milk drinks", "Yogurt and cereal", "Pizza and pasta", "Mexican dishes", "Desserts and sweets", "Meat and protein plates". Group by what drives the glucose response (the main carbohydrate or the dish type). Reuse a group from the existing list whenever it fits, spelled exactly as listed."""

GROUP_SCHEMA = {
    "type": "object",
    "properties": {
        "tags": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"tag": {"type": "string"}, "group": {"type": "string"}},
                "required": ["tag", "group"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["tags"],
    "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {
        "meals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "tags"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["meals"],
    "additionalProperties": False,
}


def existing_tags(session) -> list[str]:
    tags: set[str] = set()
    for row in session.scalars(select(HealthEvent.food_tags).where(~_untagged())):
        tags.update(t for t in row or [] if isinstance(t, str))
    return sorted(tags)


def _structured(client: anthropic.Anthropic, model: str, system: str, schema: dict, prompt: str | list, effort: str = "low",
                usage: list | None = None) -> dict:
    """One call for a JSON answer. With a usage list, the response's token counts are appended to it,
    for the caller to record (ai.record) where it owns the database session."""
    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": prompt}],
    )
    if usage is not None:
        usage.append(getattr(response, "usage", None))
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined to group these meals.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("The meal grouping response was cut off.")
    return json.loads(next(b.text for b in response.content if b.type == "text"))


def _ask(client: anthropic.Anthropic, model: str, vocabulary: list[str], meals: list[HealthEvent],
         usage: list | None = None) -> dict[int, list[str]]:
    listing = "\n".join(f"{m.id}: {' '.join(m.detail.split())}" for m in meals)
    prompt = (
        "Existing tags (reuse these when they fit):\n"
        + ("\n".join(vocabulary) if vocabulary else "(none yet)")
        + "\n\nMeals, one per line as id: description:\n"
        + listing
    )
    data = _structured(client, model, SYSTEM, SCHEMA, prompt, usage=usage)
    wanted = {m.id for m in meals}
    out: dict[int, list[str]] = {}
    for item in data["meals"]:
        if item["id"] in wanted:
            tags = [" ".join(t.lower().split()) for t in item["tags"] if t.strip()][:3]
            out[item["id"]] = tags
    return out


def group_tags(session, client: anthropic.Anthropic, model: str) -> int:
    """Map food tags that have no group yet to a broad group. Returns how many were mapped. Raises
    ai.Limited when today's limit is reached."""
    from healthsync import ai

    mapped = {g.tag for g in session.scalars(select(FoodGroup))}
    unmapped = [t for t in existing_tags(session) if t not in mapped]
    if not unmapped:
        return 0
    groups = sorted({g.group_name for g in session.scalars(select(FoodGroup))})
    prompt = (
        "Existing groups (reuse these when they fit):\n"
        + ("\n".join(groups) if groups else "(none yet)")
        + "\n\nFood tags to assign, one per line:\n"
        + "\n".join(unmapped)
    )
    session.commit()  # the count below is its own transaction, so nothing of ours may hold a write lock
    ai.allow("tags")
    usage: list = []
    try:
        data = _structured(client, model, GROUP_SYSTEM, GROUP_SCHEMA, prompt, usage=usage)
    finally:
        for u in usage:
            ai.record("tags", u)
    wanted = set(unmapped)
    count = 0
    for item in data["tags"]:
        tag, group = item["tag"].strip().lower(), " ".join(item["group"].split())
        if tag in wanted and group:
            name = group[:1].upper() + group[1:]
            row = session.scalar(select(FoodGroup).where(FoodGroup.tag == tag))
            if row:
                row.group_name = name
            else:
                session.add(FoodGroup(tag=tag, group_name=name))
            wanted.discard(tag)
            count += 1
    session.flush()
    return count


def _untagged():
    # SQL NULL, or a JSON null left by older code.
    return or_(HealthEvent.food_tags.is_(None), cast(HealthEvent.food_tags, String) == "null")


def reset(session) -> None:
    """Forget all tags and groups, so the next tag_meals run starts fresh."""
    session.query(FoodGroup).delete()
    session.execute(update(HealthEvent).where(HealthEvent.kind == "meal").values(food_tags=null()))
    session.flush()


def tag_meals(session, client: anthropic.Anthropic | None = None, limit: int | None = None, newest: int | None = None) -> dict:
    """Tag meals that have a description and no tags yet, then group new tags. With `newest`, only
    that many of the latest ones. Returns counts; never raises for a missing key."""
    from healthsync import ai

    pending = session.scalars(
        select(HealthEvent)
        .where(HealthEvent.kind == "meal", HealthEvent.detail != "", _untagged())
        .order_by(HealthEvent.ts.desc() if newest else HealthEvent.ts)
        .limit(newest or limit)
    ).all()
    if client is None:
        if not ai.available():
            if not pending:
                return {"tagged": 0, "pending": 0}
            return {"tagged": 0, "pending": len(pending), "skipped": NOT_SET_UP}
        client = ai.client()
    model = ai.model("tags")
    tagged = 0
    try:
        for i in range(0, len(pending), BATCH):
            batch = pending[i : i + BATCH]
            vocabulary = existing_tags(session)
            # Each batch's tags are committed before the next call is counted: counts are their own
            # transactions (ai.py) and must not wait on ours, and tags already paid for are kept.
            session.commit()
            ai.allow("tags")
            usage: list = []
            try:
                result = _ask(client, model, vocabulary, batch, usage)
            finally:
                for u in usage:
                    ai.record("tags", u)
            for meal in batch:
                if meal.id in result:
                    meal.food_tags = result[meal.id]
                    tagged += 1
            session.flush()
        grouped = group_tags(session, client, model)
    except ai.Limited:
        return {"tagged": tagged, "pending": len(pending) - tagged, "skipped": LIMITED}
    return {"tagged": tagged, "pending": len(pending) - tagged, "grouped": grouped}


# ---------------------------------------------------------------- estimated nutrition

# Every food gets its own line, so a call covers few meals and several calls run at once. An upload
# with two weeks of meals then still fits in one web request.
NUTRITION_BATCH = 6
NUTRITION_CALLS = 6
NUTRIENTS = ("kcal", "carbs_g", "protein_g", "fat_g", "fiber_g")

NUTRITION_SYSTEM = """You estimate the nutrition of meals from short descriptions one person typed into a glucose-monitor app. The estimates feed charts of intake over time, so consistency from meal to meal matters more than precision.

For each meal, list each food and drink in it, at most 12, with its name, the amount you assumed ("2 large", "1 cup", "12 oz"), and its calories (kcal) and grams of carbohydrate, protein, fat and fiber for that amount. The meal's totals are the sum of its foods, so count nothing twice: list either a dish or its ingredients. Assume one ordinary adult portion of each item unless the description gives an amount, and assume typical restaurant or home preparation. When a meal line includes "logged carbs", the person counted the carbohydrate themselves, so make the carbohydrate of its foods add up to that number and keep the other values consistent with it. Give your best single estimate for every meal, even a vague one; never leave a value out. Round calories to the nearest 10 and grams to whole numbers."""

NUTRITION_SCHEMA = {
    "type": "object",
    "properties": {
        "meals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "foods": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"food": {"type": "string"}, "amount": {"type": "string"}, **{n: {"type": "number"} for n in NUTRIENTS}},
                            "required": ["food", "amount", *NUTRIENTS],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["id", "foods"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["meals"],
    "additionalProperties": False,
}

# Bounds that reject an obviously broken estimate rather than chart it.
_LIMITS = {"kcal": 4000, "carbs_g": 500, "protein_g": 300, "fat_g": 300, "fiber_g": 100}


MAX_FOODS = 12


def check_foods(listed: object) -> list[dict] | None:
    """The foods of one meal, checked, or None when any value is missing, there are more than 12 or the sum cannot be right."""
    from healthsync.meal_ai import plain

    if isinstance(listed, list) and len(listed) > MAX_FOODS:
        return None
    out = []
    for item in listed if isinstance(listed, list) else []:
        values = {n: item.get(n) for n in NUTRIENTS}
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in values.values()):
            return None
        out.append({"food": plain(item.get("food"), 100) or "Food", "amount": plain(item.get("amount"), 60),
                    **{n: round(v, 1) for n, v in values.items()}})
    return out if out and all(sum(f[n] for f in out) <= _LIMITS[n] for n in NUTRIENTS) else None


_foods = check_foods  # the name older callers use


def _ask_nutrition(client: anthropic.Anthropic, model: str, lines: dict[int, str], usage: list | None = None) -> dict[int, list[dict]]:
    """The foods of each meal, for prompt lines by meal id. Touches no database, so it can run in a thread."""
    prompt = "Meals, one per line as id: description:\n" + "\n".join(lines.values())
    data = _structured(client, model, NUTRITION_SYSTEM, NUTRITION_SCHEMA, prompt, effort="medium", usage=usage)
    return {m["id"]: foods for m in data["meals"] if m.get("id") in lines and (foods := _foods(m.get("foods")))}


def _nutrition_line(m: HealthEvent) -> str:
    hint = f" (logged carbs {m.carbs_g:g} g)" if m.carbs_g is not None else ""
    return f"{m.id}: {' '.join(m.detail.split())}{hint}"


def estimate_nutrition(session, client: anthropic.Anthropic | None = None, redo: bool = False, newest: int | None = None) -> dict:
    """Estimate nutrition for described meals that have none yet (all of them with redo, only that
    many of the latest with newest).
    Returns counts; never raises for a missing key or a reached limit."""
    from healthsync import ai

    query = select(HealthEvent).where(HealthEvent.kind == "meal", HealthEvent.detail != "")
    if not redo:
        query = query.where(HealthEvent.est_kcal.is_(None))
    pending = session.scalars(query.order_by(HealthEvent.ts.desc() if newest else HealthEvent.ts).limit(newest)).all()
    if not pending:
        return {"estimated": 0}
    if client is None:
        if not ai.available():
            return {"estimated": 0, "skipped": NOT_SET_UP}
        client = ai.client()
    model = ai.model("nutrition")
    by_id = {m.id: m for m in pending}
    batches = [{m.id: _nutrition_line(m) for m in pending[i : i + NUTRITION_BATCH]} for i in range(0, len(pending), NUTRITION_BATCH)]
    session.commit()  # counts are their own transactions (ai.py), so ours must hold no write lock
    allowed = []
    for lines in batches:  # counted here, before the threads, which touch no database
        try:
            ai.allow("nutrition")
        except ai.Limited:
            break
        allowed.append(lines)
    if not allowed:
        return {"estimated": 0, "skipped": LIMITED}
    batches = allowed
    usage: list = []
    found: dict[int, list[dict]] = {}
    failed: Exception | None = None
    with ThreadPoolExecutor(max_workers=min(NUTRITION_CALLS, len(batches))) as pool:
        for call in [pool.submit(_ask_nutrition, client, model, lines, usage) for lines in batches]:
            try:
                found.update(call.result())
            except Exception as exc:
                failed = exc
                log.warning("nutrition estimate failed: %s", type(exc).__name__)  # the message could quote a meal
    for u in usage:  # recorded here: the threads touch no database
        ai.record("nutrition", u)
    if failed is not None and not found:
        raise failed
    for meal_id, foods in found.items():
        meal = by_id[meal_id]
        meal.est_foods = foods
        for n in NUTRIENTS:
            setattr(meal, f"est_{n}", round(sum(f[n] for f in foods), 1))
    session.flush()
    missing = len(pending) - len(found)
    return {"estimated": len(found), **({"not_estimated": missing} if missing else {})}


def process_meals(
    session, client: anthropic.Anthropic | None = None, limit: int | None = None, newest: int | None = None
) -> dict:
    """Everything that runs after new meals arrive: food tags and groups, then nutrition. Logging one
    meal passes `newest`, so a backlog cannot hold it up."""
    result = tag_meals(session, client=client, limit=limit, newest=newest)
    nutrition = estimate_nutrition(session, client=client, newest=newest)
    if "skipped" in nutrition and "skipped" in result:
        nutrition.pop("skipped")
    return {**result, **nutrition}
