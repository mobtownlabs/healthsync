"""Medication schedules, for the dose countdown and reminders.

Adds one table and changes no existing rows, so there is nothing to count first.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "medication_schedules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer,
                  sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_medication_schedules_user_id"), nullable=False),
        sa.Column("drug", sa.String(64), nullable=False),
        sa.Column("pattern", sa.String(16), nullable=False),
        sa.Column("every_n_days", sa.Integer, nullable=True),
        sa.Column("weekday", sa.Integer, nullable=True),
        sa.Column("time_of_day", sa.String(5), nullable=False),
        sa.Column("dose_mg", sa.Float, nullable=True),
        sa.Column("notes", sa.Text, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.Column("remind_before", sa.JSON, nullable=False),
        sa.Column("overdue_after_hours", sa.Float, nullable=True),
        sa.Column("show_name", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "drug", name="uq_medication_schedule"),
    )
    op.create_index("ix_medication_schedules_user_id", "medication_schedules", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_medication_schedules_user_id", "medication_schedules")
    op.drop_table("medication_schedules")
