"""Accounts: every personal table gets a user_id, and existing data goes to the first admin.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06

The admin account comes from the ADMIN_EMAIL setting, the existing OWNER_PASSPHRASE_HASH (so the
passphrase keeps working as the password) and the personal settings (OWNER_NAME, SEX, BIRTH_DATE,
HEIGHT_CM, TIMEZONE, MEDICATIONS, DRUG_ALIASES). A database with data but no ADMIN_EMAIL stops here
rather than leave data with no owner. Uniqueness rules become per user.
"""

import json

import sqlalchemy as sa
from alembic import op

from healthsync.config import get_settings

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# table -> (old unique name, new unique columns) ; None means no unique constraint to rebuild
OWNED = {
    "raw_records": ("uq_raw_record", ["user_id", "source", "kind", "record_id"]),
    "glucose_readings": ("uq_glucose_device_ts", ["user_id", "device", "ts"]),
    "health_events": ("uq_event_kind_ts", ["user_id", "kind", "ts"]),
    "blood_pressure": ("uq_blood_pressure_ts", ["user_id", "ts"]),
    "medication_doses": ("uq_dose", ["user_id", "drug", "ts"]),
    "lab_results": ("uq_lab", ["user_id", "collected", "test", "analyte"]),
    "uploads": (None, None),
}


def _has_rows(conn, table: str) -> bool:
    return conn.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first() is not None


def upgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("is_admin", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sex", sa.String(16), nullable=False),
        sa.Column("birth_date", sa.String(10), nullable=False),
        sa.Column("height_cm", sa.Float, nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("medications", sa.Text, nullable=False),
        sa.Column("drug_aliases", sa.Text, nullable=False),
    )
    op.create_table(
        "invites",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.Float, nullable=False),
        sa.Column("used_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_table(
        "password_resets",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.Float, nullable=False),
        sa.Column("used", sa.Boolean, nullable=False),
    )
    op.create_index("ix_password_resets_user_id", "password_resets", ["user_id"])

    st = get_settings()
    tables_with_data = [t for t in [*OWNED, "food_groups", "sync_state", "oauth_grants"] if _has_rows(conn, t)]
    admin_id = None
    if st.admin_email:
        users = sa.table(
            "users", *(sa.column(c) for c in ("id", "email", "password_hash", "name", "is_admin", "sex", "birth_date",
                                             "height_cm", "timezone", "medications", "drug_aliases"))
        )
        op.execute(
            users.insert().values(
                id=1, email=st.admin_email.strip().lower(), password_hash=st.owner_passphrase_hash or "!",
                name=st.owner_name, is_admin=True, sex=st.sex, birth_date=st.birth_date, height_cm=st.height_cm or 0.0,
                timezone=st.timezone or "UTC", medications=st.medications, drug_aliases=st.drug_aliases,
            )
        )
        admin_id = 1
    elif tables_with_data:
        raise RuntimeError(
            "This database has data from before accounts (" + ", ".join(tables_with_data) + "). Set the ADMIN_EMAIL "
            "setting so migration 0006 can create the first account and give it that data."
        )

    for table, (old_uq, new_cols) in OWNED.items():
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("user_id", sa.Integer, nullable=True))
        if admin_id is not None:
            op.execute(sa.text(f"UPDATE {table} SET user_id = :u").bindparams(u=admin_id))
        with op.batch_alter_table(table) as batch:
            batch.alter_column("user_id", existing_type=sa.Integer, nullable=False)
            batch.create_foreign_key(f"fk_{table}_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE")
            batch.create_index(f"ix_{table}_user_id", ["user_id"])
            if old_uq:
                batch.drop_constraint(old_uq, type_="unique")
                batch.create_unique_constraint(old_uq, new_cols)

    # food_groups and sync_state change primary key, so rebuild them.
    op.create_table(
        "food_groups_new",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_food_groups_user_id"), nullable=False),
        sa.Column("tag", sa.String(100), nullable=False),
        sa.Column("group_name", sa.String(100), nullable=False),
        sa.UniqueConstraint("user_id", "tag", name="uq_food_group"),
    )
    op.create_table(
        "sync_state_new",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_sync_state_user_id"), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("last_success", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("cursor", sa.String(64), nullable=True),
        sa.UniqueConstraint("user_id", "source", name="uq_sync_state"),
    )
    if admin_id is not None:
        op.execute(sa.text("INSERT INTO food_groups_new (user_id, tag, group_name) SELECT :u, tag, group_name FROM food_groups").bindparams(u=admin_id))
        op.execute(sa.text(
            "INSERT INTO sync_state_new (user_id, source, last_success, last_error, cursor) "
            "SELECT :u, source, last_success, last_error, cursor FROM sync_state").bindparams(u=admin_id))
    op.drop_table("food_groups")
    op.drop_table("sync_state")
    op.rename_table("food_groups_new", "food_groups")
    op.rename_table("sync_state_new", "sync_state")
    op.create_index("ix_food_groups_user_id", "food_groups", ["user_id"])
    op.create_index("ix_sync_state_user_id", "sync_state", ["user_id"])

    # Connector tokens issued before accounts belong to the admin.
    if admin_id is not None:
        grants = sa.table("oauth_grants", sa.column("token_hash", sa.String), sa.column("data", sa.JSON))
        for token_hash, data in conn.execute(sa.select(grants.c.token_hash, grants.c.data)).all():
            data = data if isinstance(data, dict) else json.loads(data or "{}")
            data["user_id"] = admin_id
            op.execute(grants.update().where(grants.c.token_hash == token_hash).values(data=data))
    if conn.dialect.name == "postgresql":
        op.execute(sa.text("SELECT setval(pg_get_serial_sequence('users', 'id'), GREATEST((SELECT MAX(id) FROM users), 1))"))


def downgrade() -> None:
    raise NotImplementedError("Accounts cannot be removed automatically; restore a backup taken before 0006.")
