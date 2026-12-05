"""Insert rows, skipping any that already exist. Works on Postgres and SQLite."""

from typing import Any, Sequence

from sqlalchemy.orm import Session


def insert_ignore(session: Session, model: Any, rows: Sequence[dict], chunk: int = 2000) -> int:
    """Insert `rows` into `model`'s table, ignoring unique-key conflicts. Returns rows sent."""
    if not rows:
        return 0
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

    if not rows:
        return 0
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for start in range(0, len(rows), chunk):
        stmt = insert(RawRecord).values(list(rows[start : start + chunk]))
        stmt = stmt.on_conflict_do_update(
            index_elements=["source", "kind", "record_id"],
            set_={"payload": stmt.excluded.payload, "day": stmt.excluded.day},
        )
        session.execute(stmt)
    return len(rows)
