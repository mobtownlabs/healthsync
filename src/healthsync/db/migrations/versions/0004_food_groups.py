"""Food tag to food group mapping, for the tiered meal chart.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "food_groups",
        sa.Column("tag", sa.String(100), primary_key=True),
        sa.Column("group_name", sa.String(100), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("food_groups")
