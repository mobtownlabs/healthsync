"""Scheduled work: pull every source, record the outcome in sync_state, back up the database.

`healthsync sync-all` is what the systemd timer runs every few hours.
"""

from __future__ import annotations

import logging
import subprocess
from datetime import date, datetime, timedelta, timezone

from healthsync.config import get_settings
from healthsync.db.models import SyncState, session_scope
from healthsync.store.tokens import get_token_store

log = logging.getLogger(__name__)


def _record(source: str, error: str | None) -> None:
    with session_scope() as s:
        state = s.get(SyncState, source) or SyncState(source=source)
        if error:
            state.last_error = error[:2000]
        else:
            state.last_success = datetime.now(timezone.utc)
            state.last_error = None
        s.merge(state)


def sync_source(source: str, days: int = 3) -> dict:
    """Pull the last `days` days for one source. Overlap is harmless: rows upsert."""
    end = date.today()
    start = end - timedelta(days=days - 1)
    store = get_token_store()
    try:
        with session_scope() as s:
            if source == "oura":
                from healthsync.collectors import oura

                result = oura.sync(s, store, start, end)
            elif source == "garmin":
                from healthsync.collectors import garmin

                result = garmin.sync(s, store, start, end)
            else:
                raise ValueError(f"Unknown source {source}")
        errors = {k: v for k, v in result.items() if isinstance(v, str)}
        _record(source, f"partial: {errors}" if errors else None)
        return result
    except Exception as exc:  # recorded, then the next source still runs
        log.exception("sync %s failed", source)
        _record(source, f"{type(exc).__name__}: {exc}")
        return {"error": str(exc)}


def sync_all(days: int = 3) -> dict:
    results = {}
    store = get_token_store()
    if store.load("oura"):
        results["oura"] = sync_source("oura", days)
    if store.load("garmin_api_key"):
        results["garmin"] = sync_source("garmin", days)
    from healthsync.mcp_server.oauth import purge_expired

    purge_expired()
    return results


def backup_to_s3() -> str:
    """pg_dump the database, gzip it and upload to s3://<bucket>/backups/."""
    import boto3

    settings = get_settings()
    if not settings.s3_bucket:
        raise RuntimeError("HEALTHSYNC_S3_BUCKET is not set.")
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
    key = f"backups/healthsync-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.sql.gz"
    dump = subprocess.run(f"pg_dump --no-owner '{url}' | gzip", shell=True, check=True, capture_output=True).stdout
    boto3.client("s3", region_name=settings.aws_region).put_object(
        Bucket=settings.s3_bucket, Key=key, Body=dump, ServerSideEncryption="aws:kms"
    )
    return key
