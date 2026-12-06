"""Insert rows, skipping any that already exist. Works on Postgres and SQLite."""

import logging
from typing import Any, Sequence

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)


def insert_ignore(session: Session, model: Any, rows: Sequence[dict], chunk: int = 2000) -> int:
    """Insert `rows` into `model`'s table, ignoring unique-key conflicts. Returns rows sent."""
    if not rows:
        return 0
    from healthsync.db.models import UserOwned
    from healthsync.tenancy import owned

    if isinstance(model, type) and issubclass(model, UserOwned):
        rows = owned(list(rows))
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError(f"Unsupported database dialect: {dialect}")
    for start in range(0, len(rows), chunk):
        stmt = insert(model).values(list(rows[start : start + chunk])).on_conflict_do_nothing()
        session.execute(stmt)
    return len(rows)


def upsert_raw(session: Session, rows: Sequence[dict], chunk: int = 500) -> int:
    """Insert or replace raw provider documents, keyed on (source, kind, record_id)."""
    from healthsync.db.models import RawRecord
    from healthsync.tenancy import owned

    if not rows:
        return 0
    rows = owned(list(rows))
    # Postgres refuses an upsert that names the same key twice, so keep the last copy of each.
    unique = {(r["user_id"], r["source"], r["kind"], r["record_id"]): r for r in rows}
    if len(unique) < len(rows):
        log.warning("upsert_raw: dropped %d duplicate keys out of %d rows", len(rows) - len(unique), len(rows))
    rows = list(unique.values())
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for start in range(0, len(rows), chunk):
        stmt = insert(RawRecord).values(list(rows[start : start + chunk]))
        stmt = stmt.on_conflict_do_update(
            index_elements=["user_id", "source", "kind", "record_id"],
            set_={"payload": stmt.excluded.payload, "day": stmt.excluded.day},
        )
        session.execute(stmt)
    return len(rows)
