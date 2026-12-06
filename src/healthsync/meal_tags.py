"""Group meal descriptions into foods with one Claude API call per batch of new meals.

The meal charts compare glucose rises by food ("tortilla chips", "eggs and toast"), which needs
the free-text descriptions typed into the Stelo app sorted into a stable set of groups. Only the
descriptions and the tags already in use are sent: no dates, glucose values or names. Each meal is
tagged once and the tags are stored, so charts never call the API.
"""

from __future__ import annotations

import json
import logging

import anthropic
from sqlalchemy import select

from healthsync.config import get_settings
from healthsync.db.models import HealthEvent

log = logging.getLogger(__name__)

BATCH = 60

SYSTEM = """You sort short meal descriptions, typed by one person into a glucose-monitor app, into food groups for charts that compare blood-glucose rises by food.

For each meal, return 1 to 3 tags naming its main carbohydrate-relevant foods or dish types, the parts most likely to recur and to move glucose. Tags are lowercase, 1 to 4 words, and specific enough to act on ("blue tortilla chips", "eggs and rye toast", "chicken caesar wrap", "salad", "protein shake", "omelet or frittata", "pizza", "oat milk coffee drink"). Reuse a tag from the existing list whenever it fits, spelled exactly as listed, so the same food is grouped the same way every time. Make a new tag only when none fits. Leave out minor toppings and condiments."""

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
    for row in session.scalars(select(HealthEvent.food_tags).where(HealthEvent.food_tags.is_not(None))):
        tags.update(t for t in row or [] if isinstance(t, str))
    return sorted(tags)


def _ask(client: anthropic.Anthropic, model: str, vocabulary: list[str], meals: list[HealthEvent]) -> dict[int, list[str]]:
    listing = "\n".join(f"{m.id}: {' '.join(m.detail.split())}" for m in meals)
    prompt = (
        "Existing tags (reuse these when they fit):\n"
        + ("\n".join(vocabulary) if vocabulary else "(none yet)")
        + "\n\nMeals, one per line as id: description:\n"
        + listing
    )
    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined to group these meals.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("The meal grouping response was cut off.")
    text = next(b.text for b in response.content if b.type == "text")
    wanted = {m.id for m in meals}
    out: dict[int, list[str]] = {}
    for item in json.loads(text)["meals"]:
        if item["id"] in wanted:
            tags = [" ".join(t.lower().split()) for t in item["tags"] if t.strip()][:3]
            out[item["id"]] = tags
    return out


def tag_meals(session, client: anthropic.Anthropic | None = None, limit: int | None = None) -> dict:
    """Tag meals that have a description and no tags yet. Returns counts; never raises for a missing key."""
    settings = get_settings()
    pending = session.scalars(
        select(HealthEvent)
        .where(HealthEvent.kind == "meal", HealthEvent.detail != "", HealthEvent.food_tags.is_(None))
        .order_by(HealthEvent.ts)
        .limit(limit)
    ).all()
    if not pending:
        return {"tagged": 0, "pending": 0}
    if client is None:
        if not settings.anthropic_api_key:
            return {"tagged": 0, "pending": len(pending), "skipped": "No Claude API key is set."}
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    tagged = 0
    for i in range(0, len(pending), BATCH):
        batch = pending[i : i + BATCH]
        result = _ask(client, settings.meal_tag_model, existing_tags(session), batch)
        for meal in batch:
            if meal.id in result:
                meal.food_tags = result[meal.id]
                tagged += 1
        session.flush()
    return {"tagged": tagged, "pending": len(pending) - tagged}
