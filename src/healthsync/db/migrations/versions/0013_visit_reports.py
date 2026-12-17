"""Visit reports: what a person asks for in a report for a clinician. The report itself is not stored.

Adds one table and changes no existing rows, so there is nothing to count first.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "visit_reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer,
                  sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_visit_reports_user_id"), nullable=False),
        sa.Column("visit_kind", sa.String(60), nullable=False),
        sa.Column("visit_date", sa.Date, nullable=False),
        sa.Column("days", sa.Integer, nullable=False),
        sa.Column("questions", sa.JSON, nullable=False),
        sa.Column("symptoms", sa.Text, nullable=False),
        sa.Column("goals", sa.Text, nullable=False),
        sa.Column("labs_to_request", sa.JSON, nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("findings", sa.JSON, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_visit_reports_user_id", "visit_reports", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_visit_reports_user_id", "visit_reports")
    op.drop_table("visit_reports")
