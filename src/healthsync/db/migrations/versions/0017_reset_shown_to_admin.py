"""Marks password reset links an admin was shown to copy. Existing links are marked as not shown,
so links already sent work as before. Deletes nothing.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("password_resets") as batch:
        batch.add_column(sa.Column("shown_to_admin", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("password_resets") as batch:
        batch.drop_column("shown_to_admin")
