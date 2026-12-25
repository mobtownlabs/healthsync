"""First sign-in setup: which of the four steps a person has done, from what is already stored.

Nothing here blocks anything. The walkthrough and the Home card only read this and show progress."""

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from healthsync import connections, queries
from healthsync.db.models import SyncState, Upload, User, session_scope

log = logging.getLogger(__name__)

ITEMS = (
    ("profile", "About you"),
    ("source", "Connect a data source"),
    ("phone", "Phone health data"),
    ("claude", "Use it in Claude"),
)
CLARITY_KINDS = ("clarity_csv", "clarity_pdf")


def _profile_done(user: User) -> bool:
    return bool(user.sex and user.birth_date and user.height_cm)


def _source_done(session: Session) -> bool:
    try:
        connected = connections.connected_sources({})
    except Exception:  # the token store can fail (throttled, offline); read as not connected
        log.warning("setup: could not read connections, counting none as connected")
        connected = {}
    if any(connected.get(k) for k in ("oura", "garmin", "strava", "libre")):
        return True
    return session.scalar(select(Upload.id).where(Upload.kind.in_(CLARITY_KINDS), Upload.status == "ok").limit(1)) is not None


def _phone_done(session: Session) -> bool:
    return session.scalar(select(SyncState.id).where(SyncState.source.in_(queries.PHONE)).limit(1)) is not None


def status(session: Session, user_id: int) -> dict:
    user = session.get(User, user_id)
    done = {
        "profile": _profile_done(user),
        "source": _source_done(session),
        "phone": _phone_done(session),
        "claude": queries.claude_connection(session, user_id)["connected"],
    }
    return {
        "done": user.setup_done_at is not None,
        "card_hidden": user.setup_card_hidden_at is not None,
        "items": [{"key": k, "title": t, "done": done[k], "link": f"setup/{k}"} for k, t in ITEMS],
    }


def mark(user_id: int, done: bool = False, card_hidden: bool = False) -> None:
    """Record that the walkthrough is finished or skipped, or that the Home card is dismissed. One way:
    a timestamp is set only when it is still empty."""
    now = datetime.now(timezone.utc)
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None:  # deleted while signed in; nothing to mark
            return
        if done and user.setup_done_at is None:
            user.setup_done_at = now
        if card_hidden and user.setup_card_hidden_at is None:
            user.setup_card_hidden_at = now
