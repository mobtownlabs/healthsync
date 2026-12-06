"""Who the current user is, and the rules that keep each user's data separate.

Every table of personal data uses the `UserOwned` mixin. Once `install()` has run, any ORM
query that touches those tables is filtered to the current user, new rows are stamped with
that user, and a query with no current user raises instead of returning everyone's data.

The current user comes from, in order: an explicit `as_user()` scope (jobs, CLI, the web
request), or the access token of an MCP request (its `subject` holds the user id). Admin
code that must see every user (migrations, account deletion) uses `unscoped()`.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from typing import Iterator

from sqlalchemy import event, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

_current: ContextVar[int | None] = ContextVar("healthsync_user", default=None)
_unscoped: ContextVar[bool] = ContextVar("healthsync_unscoped", default=False)


class NoUser(RuntimeError):
    """Personal data was queried with no signed-in user."""


def _from_mcp_token() -> int | None:
    try:
        from mcp.server.auth.middleware.auth_context import get_access_token
    except ImportError:  # pragma: no cover
        return None
    token = get_access_token()
    if token is not None and token.subject and str(token.subject).isdigit():
        return int(token.subject)
    return None


_default_resolver = None


def set_default_resolver(fn) -> None:
    """For the CLI: who to act as when nothing else says (resolved lazily, after migrations)."""
    global _default_resolver
    _default_resolver = fn


def current_user_id() -> int | None:
    uid = _current.get() or _from_mcp_token()
    if uid is None and _default_resolver is not None and not _unscoped.get():
        uid = _default_resolver()
    return uid


def require_user_id() -> int:
    uid = current_user_id()
    if uid is None:
        raise NoUser("No signed-in user for this request.")
    return uid


@contextmanager
def as_user(user_id: int) -> Iterator[None]:
    token = _current.set(int(user_id))
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def unscoped() -> Iterator[None]:
    token = _unscoped.set(True)
    try:
        yield
    finally:
        _unscoped.reset(token)


def is_unscoped() -> bool:
    return _unscoped.get()


def owned(rows: list[dict]) -> list[dict]:
    """Stamp dict rows for a Core/bulk insert into a UserOwned table with the current user."""
    if is_unscoped():
        return rows
    uid = require_user_id()
    return [{**r, "user_id": uid} for r in rows]


_installed = False
_owned_tables: frozenset[str] | None = None


def _touches_owned(state: ORMExecuteState) -> bool:
    """True if any table in the statement (selected, in FROM, joined or in a subquery) holds
    personal data. Looking only at the selected entities misses `select(func.count()).select_from(T)`."""
    global _owned_tables
    from sqlalchemy import Table
    from sqlalchemy.sql import visitors

    from healthsync.db.models import Base, UserOwned

    if _owned_tables is None:
        _owned_tables = frozenset(
            m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, UserOwned)
        )
    if any(issubclass(m.class_, UserOwned) for m in state.all_mappers):
        return True
    return any(isinstance(el, Table) and el.name in _owned_tables for el in visitors.iterate(state.statement))


def install() -> None:
    """Register the session hooks once per process."""
    global _installed
    if _installed:
        return
    from healthsync.db.models import UserOwned

    @event.listens_for(Session, "do_orm_execute")
    def _scope(state: ORMExecuteState) -> None:
        if _unscoped.get() or not (state.is_select or state.is_update or state.is_delete):
            return
        if not _touches_owned(state):
            return
        uid = current_user_id()
        if uid is None:
            raise NoUser("Personal data was queried with no signed-in user.")
        state.statement = state.statement.options(
            with_loader_criteria(UserOwned, lambda cls: cls.user_id == uid, include_aliases=True)
        )

    @event.listens_for(Session, "before_flush")
    def _stamp(session: Session, flush_context, instances) -> None:
        for obj in session.new:
            if isinstance(obj, UserOwned) and getattr(obj, "user_id", None) is None:
                if _unscoped.get():
                    raise NoUser("Unscoped code must set user_id on new rows itself.")
                obj.user_id = require_user_id()

    _installed = True


# ---------------------------------------------------------------- the current user's profile


@dataclass
class Profile:
    """The personal settings that used to live in deployment settings, now per user."""

    user_id: int | None = None
    email: str = ""
    owner_name: str = ""
    is_admin: bool = False
    sex: str = ""
    birth_date: str = ""
    height_cm: float = 0.0
    timezone: str = "UTC"
    medications: str = ""
    drug_aliases: str = ""

    @property
    def age(self) -> int | None:
        try:
            b = date.fromisoformat(self.birth_date)
        except ValueError:
            return None
        t = date.today()
        return t.year - b.year - ((t.month, t.day) < (b.month, b.day))

    @property
    def medication_list(self) -> list[str]:
        return [m.strip() for m in self.medications.split(",") if m.strip()]

    @property
    def drug_alias_map(self) -> dict[str, str]:
        pairs = (p.split("=", 1) for p in self.drug_aliases.split(",") if "=" in p)
        return {" ".join(a.split()).casefold(): " ".join(c.split()).casefold() for a, c in pairs if a.strip() and c.strip()}


def profile_of(user) -> Profile:
    return Profile(
        user_id=user.id,
        email=user.email,
        owner_name=user.name or "",
        is_admin=bool(user.is_admin),
        sex=user.sex or "",
        birth_date=user.birth_date or "",
        height_cm=user.height_cm or 0.0,
        timezone=user.timezone or "UTC",
        medications=user.medications or "",
        drug_aliases=user.drug_aliases or "",
    )


_profile_cache: dict[int, tuple[float, Profile]] = {}


def current_profile() -> Profile:
    """The signed-in user's profile, or an empty one (UTC, no ranges) when nobody is signed in.
    Cached for a few seconds so one page view does not re-read it per chart."""
    import time

    uid = current_user_id()
    if uid is None:
        return Profile()
    hit = _profile_cache.get(uid)
    if hit and time.monotonic() - hit[0] < 5:
        return hit[1]
    from healthsync.db.models import User, session_scope

    with session_scope() as s:
        user = s.scalar(select(User).where(User.id == uid))
        prof = profile_of(user) if user else Profile()
    _profile_cache[uid] = (time.monotonic(), prof)
    return prof


def forget_profile(user_id: int) -> None:
    _profile_cache.pop(int(user_id), None)


# ---------------------------------------------------------------- per-user tokens


class UserTokenStore:
    """The deployment's token store, with every name kept under the user ("u7/oura")."""

    def __init__(self, store, user_id: int):
        self.store = store
        self.prefix = f"u{int(user_id)}/"

    def load(self, name: str) -> dict | None:
        return self.store.load(self.prefix + name)

    def save(self, name: str, tokens: dict) -> None:
        self.store.save(self.prefix + name, tokens)

    def delete(self, name: str) -> None:
        if hasattr(self.store, "delete"):
            self.store.delete(self.prefix + name)


def user_token_store(user_id: int | None = None):
    from healthsync.store.tokens import get_token_store

    return UserTokenStore(get_token_store(), user_id if user_id is not None else require_user_id())
