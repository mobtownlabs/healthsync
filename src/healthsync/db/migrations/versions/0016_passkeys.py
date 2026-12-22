"""Passkeys. Adds four columns to users and the passkeys table. Existing accounts keep password
sign-in on (password_signin true) and session_version 0, so no one is signed out. Deletes nothing.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("password_signin", sa.Boolean, nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("passkey_offer_hidden_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("passkey_handle", sa.String(64), nullable=True))
        batch.add_column(sa.Column("session_version", sa.Integer, nullable=False, server_default="0"))
    op.create_table(
        "passkeys",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer,
                  sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_passkeys_user_id"), nullable=False),
        sa.Column("credential_id", sa.String(1400), nullable=False),
        sa.Column("public_key", sa.LargeBinary, nullable=False),
        sa.Column("sign_count", sa.Integer, nullable=False),
        sa.Column("transports", sa.JSON, nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "credential_id", name="uq_passkey_credential"),
    )
    op.create_index("ix_passkeys_user_id", "passkeys", ["user_id"])
    op.create_index("ix_passkeys_credential_id", "passkeys", ["credential_id"])


def downgrade() -> None:
    op.drop_index("ix_passkeys_credential_id", "passkeys")
    op.drop_index("ix_passkeys_user_id", "passkeys")
    op.drop_table("passkeys")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("session_version")
        batch.drop_column("passkey_handle")
        batch.drop_column("passkey_offer_hidden_at")
        batch.drop_column("password_signin")
