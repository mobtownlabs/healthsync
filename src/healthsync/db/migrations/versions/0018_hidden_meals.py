"""Adds hidden_meals, the meals a person asked not to be suggested again. Deletes nothing.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-23
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hidden_meals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer,
                  sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_hidden_meals_user_id"), nullable=False),
        sa.Column("meal_key", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "meal_key", name="uq_hidden_meal"),
    )
    op.create_index("ix_hidden_meals_user_id", "hidden_meals", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_hidden_meals_user_id", table_name="hidden_meals")
    op.drop_table("hidden_meals")
