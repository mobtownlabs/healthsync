"""Read-only SQL for the run_sql MCP tool, limited to the signed-in user's rows.

On Postgres each user gets a schema `hs_u<id>` of views over the personal tables, filtered to
their user_id, and a NOLOGIN role `hs_read_u<id>` that may read only those views. A query runs in
a read-only transaction as that role with the schema first on the search path, so even a query
that names `public.users` or another user's schema is refused by the database itself.

On SQLite (local development and tests) temporary views stand in for the tables; schema-qualified
names are refused because SQLite has no roles.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

TABLES = [
    "glucose_readings",
    "health_events",
    "medication_doses",
    "medication_schedules",
    "lab_results",
    "blood_pressure",
    "raw_records",
    "sync_state",
    "uploads",
    "food_groups",
    "phone_samples",
    "visit_reports",
]
_PRIVATE = re.compile(r"\b(users|oauth_\w+|invites|password_resets|passkeys|pg_authid|pg_shadow)\b", re.I)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|vacuum|attach|pragma|set|reset|call|do)\b", re.I)


def _names(uid: int) -> tuple[str, str]:
    uid = int(uid)
    return f"hs_u{uid}", f"hs_read_u{uid}"


def ensure_user_views(conn, uid: int) -> None:
    """Create or refresh the user's view schema and reader role (Postgres only; idempotent)."""
    if conn.dialect.name != "postgresql":
        return
    schema, role = _names(uid)
    conn.execute(text(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                      f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"))
    conn.execute(text(f"GRANT {role} TO CURRENT_USER"))
    conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
    conn.execute(text(f"REVOKE ALL ON SCHEMA {schema} FROM PUBLIC"))
    for table in TABLES:
        conn.execute(text(f"DROP VIEW IF EXISTS {schema}.{table}"))
        conn.execute(text(f"CREATE VIEW {schema}.{table} AS SELECT * FROM public.{table} WHERE user_id = {int(uid)}"))
    conn.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {role}"))
    conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {role}"))


def drop_user_views(conn, uid: int) -> None:
    if conn.dialect.name != "postgresql":
        return
    schema, role = _names(uid)
    conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    conn.execute(text(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                      f"THEN DROP ROLE {role}; END IF; END $$"))


def check(query: str) -> str | None:
    """The cleaned query, or None if it is not a single read-only SELECT/WITH."""
    q = query.strip().rstrip(";")
    if ";" in q or not re.match(r"^(select|with)\b", q, re.I) or _FORBIDDEN.search(q):
        return None
    return q


def run(engine, uid: int, query: str, limit: int = 200) -> dict:
    q = check(query)
    if q is None:
        return {"error": "Only a single read-only SELECT or WITH statement is allowed."}
    if _PRIVATE.search(q):
        return {"error": "Accounts and sign-in tables are off limits."}
    limit = max(1, min(int(limit), 500))
    schema, role = _names(uid)
    with engine.connect() as conn:
        if conn.dialect.name == "postgresql":
            have_views = conn.execute(text("SELECT 1 FROM pg_namespace WHERE nspname = :s"), {"s": schema}).first()
            conn.rollback()  # end the implicit transaction the check opened
            if not have_views:
                with conn.begin():
                    ensure_user_views(conn, uid)
            trans = conn.begin()
            try:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SET LOCAL statement_timeout = '10s'"))
                conn.execute(text(f"SET LOCAL search_path = {schema}"))
                conn.execute(text(f"SET LOCAL ROLE {role}"))
                result = conn.execute(text(q))
                cols = list(result.keys())
                rows = [dict(zip(cols, _jsonable(r), strict=True)) for r in result.fetchmany(limit)]
            except Exception as exc:
                return {"error": str(getattr(exc, "orig", exc)).split("\n")[0][:300]}
            finally:
                trans.rollback()
        else:
            if re.search(r"\b(main|temp|sqlite_\w*)\s*\.", q, re.I) or re.search(r"\bsqlite_", q, re.I):
                return {"error": "Schema-qualified names are not allowed."}
            trans = conn.begin()
            try:
                for table in TABLES:
                    conn.execute(text(f"CREATE TEMP VIEW {table} AS SELECT * FROM main.{table} WHERE user_id = {int(uid)}"))
                result = conn.execute(text(q))
                cols = list(result.keys())
                rows = [dict(zip(cols, _jsonable(r), strict=True)) for r in result.fetchmany(limit)]
            except Exception as exc:
                return {"error": str(getattr(exc, "orig", exc)).split("\n")[0][:300]}
            finally:
                trans.rollback()
    return {"columns": cols, "rows": rows, "truncated": len(rows) == limit}


def _jsonable(row: Any) -> list:
    return [v.isoformat() if hasattr(v, "isoformat") else v for v in row]
