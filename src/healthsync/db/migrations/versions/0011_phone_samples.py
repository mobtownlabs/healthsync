"""Samples from Apple Health and Health Connect, sent by the healthsync app.

Adds one table and changes no existing rows, so there is nothing to count first.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phone_samples",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_phone_samples_user_id"),
                  nullable=False),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("start_ts", sa.DateTime, nullable=False),
        sa.Column("end_ts", sa.DateTime, nullable=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("value", sa.Float, nullable=True),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("detail", sa.JSON, nullable=True),
        sa.Column("source_app", sa.String(128), nullable=False),
        sa.Column("device", sa.String(128), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "platform", "external_id", name="uq_phone_sample"),
    )
    op.create_index("ix_phone_samples_user_id", "phone_samples", ["user_id"])
    op.create_index("ix_phone_samples_type", "phone_samples", ["type"])
    op.create_index("ix_phone_samples_day", "phone_samples", ["day"])


def downgrade() -> None:
    op.drop_index("ix_phone_samples_day", "phone_samples")
    op.drop_index("ix_phone_samples_type", "phone_samples")
    op.drop_index("ix_phone_samples_user_id", "phone_samples")
    op.drop_table("phone_samples")
