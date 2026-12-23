"""One call to Claude to help fill in the meal form, on the operator's key (ai.py) and within the
person's daily limit for the task.

Used for a photo (meal_photo.py), text (meal_text.py) and the estimate before saving
(meal_estimate.py). Nothing is stored, and log lines name only the kind of error, because a message
could quote the meal.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)


class MealHelpError(Exception):
    """Help that could not be given, with the HTTP status, a code and a sentence to show."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Task:
    """The words for one kind of help, for its messages and its log line."""

    name: str  # "meal photo description"
    task: str  # its ai.TASKS name, "photo"
    doing: str  # "Describing a photo"
    could_not: str  # "Claude could not describe this photo now."
    otherwise: str  # "type the meal"
    failed_code: str
    timeout_s: int

    def failed(self, why: str | None = None) -> MealHelpError:
        return MealHelpError(502, self.failed_code, f"{why or self.could_not} Try again, or {self.otherwise}.")


def ask(task: Task, system: str, schema: dict, content: str | list) -> dict:
    """Claude's answer for the current user, or MealHelpError."""
    import anthropic

    from healthsync import ai, meal_tags

    if not ai.available():  # before counting, so a server without a key uses up no one's limit
        log.error("%s: meal help is not set up (no operator key)", task.name)
        raise MealHelpError(503, "unavailable", f"{task.doing} is not available right now. You can still {task.otherwise}.")
    try:
        ai.allow(task.task)  # counted before the call, because a call that fails may still be billed
    except ai.Limited as exc:
        if exc.per_person:
            raise MealHelpError(429, "too_many", f"You have reached today's limit for this. You can still {task.otherwise}.") from None
        log.error("%s: the server's daily limit for meal help is reached", task.name)
        raise MealHelpError(503, "unavailable", f"{task.doing} is not available for the rest of today. You can still {task.otherwise}.") from None
    try:
        client = ai.client(timeout=task.timeout_s, max_retries=0)
        usage: list = []
        try:
            return meal_tags._structured(client, ai.model(task.task), system, schema, content, usage=usage)
        finally:
            for u in usage:
                ai.record(task.task, u)
    except ai.Unavailable:
        log.error("%s: meal help is not set up (no operator key)", task.name)
        raise MealHelpError(503, "unavailable", f"{task.doing} is not available right now. You can still {task.otherwise}.") from None
    except Exception as exc:
        if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            log.error("%s: Anthropic refused the operator key: %s", task.name, type(exc).__name__)
            raise MealHelpError(503, "unavailable", f"{task.doing} is not available right now. You can still {task.otherwise}.") from None
        log.warning("%s failed: %s", task.name, type(exc).__name__)
        if isinstance(exc, anthropic.APITimeoutError):
            raise MealHelpError(504, "timeout", f"{task.doing} took too long. Try again, or {task.otherwise}.") from None
        raise task.failed() from None


def plain(text: object, limit: int) -> str:
    """One line of printable text, cut at a word."""
    words = "".join(c if c.isprintable() else " " for c in str(text or "")).split()
    line = " ".join(words)
    return line if len(line) <= limit else line[:limit + 1].rsplit(" ", 1)[0][:limit]
