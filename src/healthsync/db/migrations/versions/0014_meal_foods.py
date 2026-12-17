"""The estimated nutrition of each food in a meal. Adds a column and changes no existing rows.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        batch.add_column(sa.Column("est_foods", sa.JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        batch.drop_column("est_foods")
