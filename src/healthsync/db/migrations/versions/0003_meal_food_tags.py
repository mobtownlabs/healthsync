"""Food tags on meal events, for the meal charts.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        batch.add_column(sa.Column("food_tags", sa.JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        batch.drop_column("food_tags")
