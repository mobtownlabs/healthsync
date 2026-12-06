"""Remove duplicates, tighten the event constraint, split Garmin weigh-ins, add the uploads log.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05

Run `healthsync dedupe-report` first to see what this removes. The rules are in db/dedupe.py.
"""

import logging

import sqlalchemy as sa
from alembic import op

from healthsync.config import get_settings
from healthsync.db import dedupe

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")


def _delete(table: str, ids: list[int]) -> None:
    t = sa.table(table, sa.column("id", sa.Integer))
    for i in range(0, len(ids), 500):
        op.execute(t.delete().where(t.c.id.in_(ids[i : i + 500])))


def _update(table: str, columns: dict, updates: dict[int, dict]) -> None:
    t = sa.table(table, sa.column("id", sa.Integer), *(sa.column(name, type_) for name, type_ in columns.items()))
    for row_id, values in updates.items():
        op.execute(t.update().where(t.c.id == row_id).values(**values))


def upgrade() -> None:
    op.create_table(
        "uploads",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("error", sa.Text, nullable=False),
        sa.Column("s3_key", sa.String(512), nullable=True),
    )
    op.create_index("ix_uploads_uploaded_at", "uploads", ["uploaded_at"])
    op.create_index("ix_uploads_sha256", "uploads", ["sha256"])

    conn = op.get_bind()
    plan = dedupe.plan_database(conn, get_settings().drug_alias_map)
    log.info("dedupe: %s", dedupe.summarize(plan))

    event_del, event_upd = plan["events"]
    _delete("health_events", event_del)
    _update("health_events", {"detail": sa.Text, "carbs_g": sa.Float}, event_upd)
    with op.batch_alter_table("health_events") as batch:
        batch.drop_constraint("uq_event", type_="unique")
        batch.create_unique_constraint("uq_event_kind_ts", ["kind", "ts"])

    dose_del, dose_upd = plan["doses"]
    _delete("medication_doses", dose_del)
    _update("medication_doses", {"drug": sa.String, "dose_mg": sa.Float}, dose_upd)

    _delete("glucose_readings", plan["glucose"])

    raw = sa.table(
        "raw_records",
        sa.column("id", sa.Integer),
        sa.column("source", sa.String),
        sa.column("kind", sa.String),
        sa.column("record_id", sa.String),
        sa.column("day", sa.Date),
        sa.column("payload", sa.JSON),
    )
    from datetime import date

    for summary in plan["weight_summaries"]:
        for record_id, day, payload in dedupe.split_weight_summary(summary["payload"]):
            exists = conn.execute(
                sa.select(raw.c.id).where(raw.c.source == "garmin", raw.c.kind == "weight_range", raw.c.record_id == record_id)
            ).first()
            if not exists:
                op.execute(
                    raw.insert().values(
                        source="garmin",
                        kind="weight_range",
                        record_id=record_id,
                        day=date.fromisoformat(day[:10]) if day else None,
                        payload=payload,
                    )
                )
        _delete("raw_records", [summary["id"]])


def downgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        batch.drop_constraint("uq_event_kind_ts", type_="unique")
        batch.create_unique_constraint("uq_event", ["source", "ts", "kind", "detail"])
    op.drop_index("ix_uploads_sha256", "uploads")
    op.drop_index("ix_uploads_uploaded_at", "uploads")
    op.drop_table("uploads")
