"""Baseline: the schema as create_all built it before Alembic.

Revision ID: 0001
Revises:
Create Date: 2026-12-05

Databases that already have these tables are stamped at this revision instead of running it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "raw_records",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("record_id", sa.String(128), nullable=False),
        sa.Column("day", sa.Date, nullable=True),
        sa.Column("payload", sa.JSON, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", "kind", "record_id", name="uq_raw_record"),
    )
    op.create_index("ix_raw_records_day", "raw_records", ["day"])

    op.create_table(
        "glucose_readings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("mg_dl", sa.Float, nullable=False),
        sa.Column("device", sa.String(64), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("flag", sa.String(16), nullable=True),
        sa.UniqueConstraint("device", "ts", name="uq_glucose_device_ts"),
    )
    op.create_index("ix_glucose_readings_ts", "glucose_readings", ["ts"])

    op.create_table(
        "health_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("subtype", sa.String(64), nullable=True),
        sa.Column("carbs_g", sa.Float, nullable=True),
        sa.Column("duration_min", sa.Float, nullable=True),
        sa.Column("detail", sa.Text, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.UniqueConstraint("source", "ts", "kind", "detail", name="uq_event"),
    )
    op.create_index("ix_health_events_ts", "health_events", ["ts"])

    op.create_table(
        "medication_doses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("drug", sa.String(64), nullable=False),
        sa.Column("dose_mg", sa.Float, nullable=True),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.UniqueConstraint("drug", "ts", name="uq_dose"),
    )
    op.create_index("ix_medication_doses_ts", "medication_doses", ["ts"])

    op.create_table(
        "lab_results",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("collected", sa.Date, nullable=False),
        sa.Column("test", sa.String(128), nullable=False),
        sa.Column("analyte", sa.String(128), nullable=False),
        sa.Column("value", sa.String(32), nullable=False),
        sa.Column("value_num", sa.Float, nullable=True),
        sa.Column("units", sa.String(32), nullable=False),
        sa.Column("ref_range", sa.String(64), nullable=False),
        sa.Column("flag", sa.String(8), nullable=True),
        sa.Column("ordering_doctor", sa.String(128), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.UniqueConstraint("collected", "test", "analyte", name="uq_lab"),
    )
    op.create_index("ix_lab_results_collected", "lab_results", ["collected"])

    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.String(128), primary_key=True),
        sa.Column("info", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "oauth_grants",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("client_id", sa.String(128), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("expires_at", sa.Float, nullable=False),
    )
    op.create_index("ix_oauth_grants_kind", "oauth_grants", ["kind"])
    op.create_index("ix_oauth_grants_client_id", "oauth_grants", ["client_id"])

    op.create_table(
        "sync_state",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("last_success", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("cursor", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    for table in [
        "sync_state",
        "oauth_grants",
        "oauth_clients",
        "lab_results",
        "medication_doses",
        "health_events",
        "glucose_readings",
        "raw_records",
    ]:
        op.drop_table(table)
