"""Estimated nutrition for meals (calories, carbs, protein, fat, fiber).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

COLUMNS = ["est_kcal", "est_carbs_g", "est_protein_g", "est_fat_g", "est_fiber_g"]


def upgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        for name in COLUMNS:
            batch.add_column(sa.Column(name, sa.Float, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("health_events") as batch:
        for name in reversed(COLUMNS):
            batch.drop_column(name)
