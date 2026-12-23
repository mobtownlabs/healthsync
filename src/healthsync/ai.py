"""Claude for healthsync's meal help, in one place: which provider and key, which model for each task,
and how many calls each person and the whole server may make in a day.

Every account uses the operator's key (the ANTHROPIC_API_KEY setting); people no longer bring their
own. Calls are counted in ai_usage, per person, day and task, with their token counts, so limits
survive restarts and hold across web processes. Nothing about a meal is stored here or logged.

Only the "anthropic" provider exists. Another one (Bedrock, say) goes in client(), and its callers
stay as they are.
"""

from __future__ import annotations

from datetime import date

import anthropic
from sqlalchemy import func, select

from healthsync.config import get_settings
from healthsync.db.models import AiUsage, session_scope

TASKS = ("photo", "text", "estimate", "tags", "nutrition")
# Calls per person per day. A failed call counts, because it may still be billed.
LIMITS = {"photo": 30, "text": 60, "estimate": 200, "tags": 200, "nutrition": 200}
# The name people's own keys were saved under, before the operator's key was used for everyone.
OLD_KEY_NAME = "anthropic_api_key"


class Unavailable(Exception):
    """No way to call Claude: no operator key, or a provider this code does not know."""


class Limited(Exception):
    """Today's limit is reached, the person's own (per_person) or the server's."""

    def __init__(self, per_person: bool):
        super().__init__("daily limit reached")
        self.per_person = per_person


def model(task: str) -> str:
    """The model for a task: its own setting (AI_MODEL_<TASK>) or MEAL_TAG_MODEL."""
    if task not in TASKS:
        raise ValueError(f"Unknown task {task!r}")
    settings = get_settings()
    return getattr(settings, f"ai_model_{task}") or settings.meal_tag_model


def client(**options) -> anthropic.Anthropic:
    """A client on the operator's key. Options (timeout, max_retries) go to the client."""
    settings = get_settings()
    if settings.ai_provider != "anthropic" or not settings.anthropic_api_key:
        raise Unavailable()
    return anthropic.Anthropic(api_key=settings.anthropic_api_key, **options)


def available() -> bool:
    settings = get_settings()
    return settings.ai_provider == "anthropic" and bool(settings.anthropic_api_key)


def _today_row(s, uid: int, task: str) -> AiUsage:
    """Today's row for the person and task, made when missing. Raises IntegrityError when another
    request made it at the same moment; allow and record then try once more."""
    row = s.scalar(select(AiUsage).where(AiUsage.user_id == uid, AiUsage.day == date.today(), AiUsage.task == task)
                   .with_for_update())
    if row is None:
        row = AiUsage(user_id=uid, day=date.today(), task=task, calls=0, input_tokens=0, output_tokens=0)
        s.add(row)
        s.flush()
    return row


def _counted(change) -> None:
    """Run change(session, uid) in its own short transaction, committed at once, so a count survives
    whatever the caller's transaction does and no lock is held while Claude answers. A race for the
    day's first row is tried again once."""
    from sqlalchemy.exc import IntegrityError

    from healthsync.tenancy import require_user_id, unscoped

    uid = require_user_id()
    for attempt in (1, 2):
        try:
            with unscoped(), session_scope() as s:
                change(s, uid)
            return
        except IntegrityError:
            if attempt == 2:
                raise


def allow(task: str) -> None:
    """Count a call for the current user, or raise Limited when today's limit is reached. Counted
    before the call is made, and committed at once. Callers holding a database session commit their
    own writes first (meal_tags does), so this never waits on them."""
    if task not in TASKS:
        raise ValueError(f"Unknown task {task!r}")

    def count(s, uid):
        everyone = s.scalar(select(func.coalesce(func.sum(AiUsage.calls), 0)).where(AiUsage.day == date.today()))
        if everyone >= get_settings().ai_daily_limit:
            raise Limited(per_person=False)
        row = _today_row(s, uid, task)
        if row.calls >= LIMITS[task]:
            raise Limited(per_person=True)
        row.calls += 1

    _counted(count)


def record(task: str, usage) -> None:
    """Add a response's token counts (cache reads and writes included) to today's row. Called in the
    thread that owns the request, never from worker threads."""
    if usage is None:
        return
    count_in = sum(getattr(usage, f, 0) or 0 for f in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    count_out = getattr(usage, "output_tokens", 0) or 0
    if not isinstance(count_in, int) or not isinstance(count_out, int):
        return  # a test double without real counts

    def add(s, uid):
        row = _today_row(s, uid, task)
        row.input_tokens += count_in
        row.output_tokens += count_out

    _counted(add)


def forget_api_keys(delete: bool) -> int:
    """How many accounts still have their own saved Anthropic key; with delete, delete them."""
    from healthsync import accounts
    from healthsync.tenancy import user_token_store

    found = 0
    for user in accounts.all_users():
        store = user_token_store(user.id)
        if store.load(OLD_KEY_NAME):
            found += 1
            if delete:
                store.delete(OLD_KEY_NAME)
    return found
