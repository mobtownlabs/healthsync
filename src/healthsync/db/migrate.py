"""Run Alembic migrations from code: `healthsync migrate` and the deploy script use this.

A database created before Alembic (by `create_all`) has the tables but no alembic_version.
It is stamped at the baseline first, so only the newer migrations run on it.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from healthsync.config import get_settings

BASELINE = "0001"


def alembic_config(url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", (url or get_settings().database_url).replace("%", "%%"))
    return cfg


def upgrade(url: str | None = None, revision: str = "head") -> str:
    cfg = alembic_config(url)
    engine = create_engine(cfg.get_main_option("sqlalchemy.url"))
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    note = ""
    if "alembic_version" not in tables and "raw_records" in tables:
        command.stamp(cfg, BASELINE)
        note = f"Existing schema stamped at {BASELINE}. "
    command.upgrade(cfg, revision)
    return note + f"Database at {revision}."
