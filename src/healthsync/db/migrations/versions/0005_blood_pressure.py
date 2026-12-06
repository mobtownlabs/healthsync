"""Blood pressure readings.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "blood_pressure",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("systolic", sa.Integer, nullable=False),
        sa.Column("diastolic", sa.Integer, nullable=False),
        sa.Column("pulse", sa.Integer, nullable=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.UniqueConstraint("ts", name="uq_blood_pressure_ts"),
    )
    op.create_index("ix_blood_pressure_ts", "blood_pressure", ["ts"])


def downgrade() -> None:
    op.drop_index("ix_blood_pressure_ts", "blood_pressure")
    op.drop_table("blood_pressure")
