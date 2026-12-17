"""Counts as people write them, for messages."""

from __future__ import annotations


def noun(n: float, one: str, many: str | None = None) -> str:
    """The word that goes with the number, "event" for 1 and "events" otherwise."""
    return one if n == 1 else many or one + "s"


def count(n: float, one: str, many: str | None = None) -> str:
    """'1 event', '2 events', '0 events'."""
    return f"{n} {noun(n, one, many)}"
