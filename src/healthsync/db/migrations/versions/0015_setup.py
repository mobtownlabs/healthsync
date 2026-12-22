"""First sign-in setup state. Adds two columns and marks every existing account as done, so only
accounts made after this release see the walkthrough. Deletes nothing.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("setup_done_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("setup_card_hidden_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(sa.text("UPDATE users SET setup_done_at = CURRENT_TIMESTAMP"))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("setup_card_hidden_at")
        batch.drop_column("setup_done_at")
