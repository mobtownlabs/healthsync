"""Roles (owner, admin, member), dormant accounts and the account event log.

The first admin becomes the owner, any other admins stay admins, everyone else is a member.
The is_admin column is replaced by role.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role", sa.String(16), nullable=False, server_default="member"))
        batch.add_column(sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))
    conn = op.get_bind()
    admins = [r[0] for r in conn.execute(sa.text("SELECT id FROM users WHERE is_admin ORDER BY id"))]
    for i, uid in enumerate(admins):
        conn.execute(sa.text("UPDATE users SET role = :r WHERE id = :id"), {"r": "owner" if i == 0 else "admin", "id": uid})
    with op.batch_alter_table("users") as batch:
        batch.drop_column("is_admin")

    op.create_table(
        "account_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_email", sa.String(255), nullable=False),
        sa.Column("target_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_email", sa.String(255), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("detail", sa.String(255), nullable=False),
    )
    op.create_index("ix_account_events_at", "account_events", ["at"])


def downgrade() -> None:
    op.drop_index("ix_account_events_at", "account_events")
    op.drop_table("account_events")
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("is_admin", sa.Boolean, nullable=False, server_default=sa.false()))
    op.execute("UPDATE users SET is_admin = (role IN ('owner', 'admin'))")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("disabled_at")
        batch.drop_column("role")
