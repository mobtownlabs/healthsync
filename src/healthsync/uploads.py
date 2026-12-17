"""Uploaded files: recognize them by their content (so a PDF chosen as a CSV is caught before
import), import them, and log every attempt. The web Upload page and POST /api/v1/uploads both
call `handle_upload`."""

from __future__ import annotations

import hashlib
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable

from healthsync.words import count

MAX_UPLOAD_MB = 100

# Labels for every kind in the upload log, including imports that did not come from a file.
LOG_KINDS_EXTRA = {
    "labs_mcp": "Lab results from Claude",
    "bp_mcp": "Blood pressure from Claude",
    "labs_app": "Lab results from the app",
    "bp_app": "Blood pressure from the app",
    "apple_health_app": "Apple Health, sent by the app",
    "health_connect_app": "Health Connect, sent by the app",
    "unknown": "Unknown",
}

KINDS = {
    "clarity_csv": "Clarity CSV export",
    "clarity_pdf": "Clarity PDF report",
    "labs_csv": "Lab results CSV",
}


def detect_kind(head: bytes) -> str | None:
    """Guess the upload kind from the first few KB of the file. None when it is not recognized."""
    if head.lstrip().startswith(b"%PDF-"):
        return "clarity_pdf"
    text = head.decode("utf-8-sig", errors="ignore").lstrip()
    first = text.splitlines()[0].casefold() if text else ""
    if "timestamp (yyyy-mm-ddthh:mm:ss)" in first or ("event type" in first and "glucose value" in first):
        return "clarity_csv"
    columns = [c.strip().strip('"') for c in first.split(",")]
    if {"collected", "analyte", "value"} <= set(columns):
        return "labs_csv"
    return None


def file_facts(path: str | Path) -> tuple[int, str, bytes]:
    """Size, sha256 and the first 8 KB of a file."""
    digest = hashlib.sha256()
    size = 0
    head = b""
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            if not head:
                head = chunk[:8192]
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest(), head


def log_kinds() -> dict[str, str]:
    return {**KINDS, **LOG_KINDS_EXTRA}


class UploadRejected(Exception):
    """The upload was refused before import (wrong or unknown type)."""


def handle_upload(filename: str, save: Callable[[str], None], chosen: str = "auto") -> tuple[bool, str]:
    """Import one uploaded file and log the attempt, whatever the outcome.

    `save(path)` writes the uploaded bytes to path. `chosen` is a kind from KINDS or "auto".
    Returns (ok, message to show)."""
    from healthsync import queries
    from healthsync.db.models import session_scope

    name = Path(filename).name[:255]
    record = {"kind": chosen if chosen in KINDS else "unknown", "filename": name, "status": "failed", "summary": "", "error": ""}
    try:
        with tempfile.NamedTemporaryFile(suffix=Path(name).suffix.lower(), delete=True) as tmp:
            save(tmp.name)
            size, sha, head = file_facts(tmp.name)
            record.update(size_bytes=size, sha256=sha)
            detected = detect_kind(head)
            if chosen == "auto":
                if not detected:
                    raise UploadRejected("Could not tell what kind of file this is. Choose the type from the list and try again.")
                kind = detected
            elif chosen not in KINDS:
                raise UploadRejected("Unknown upload type.")
            else:
                kind = chosen
                if detected and detected != chosen:
                    raise UploadRejected(
                        f"This file looks like a {KINDS[detected]}, but {KINDS[chosen]} was selected. Nothing was imported."
                    )
            record["kind"] = kind
            with session_scope() as s:
                earlier = queries.previous_upload(s, kind, sha)
                earlier_day = f"{earlier.uploaded_at:%b %d}" if earlier and earlier.uploaded_at else None
            try:
                record["s3_key"] = archive(tmp.name, kind, name)
            except Exception as exc:  # the import still runs; the log notes the missed archive
                record["error"] = f"Not archived to S3: {exc}"
            summary, new = import_file(kind, tmp.name)
            if kind in ("clarity_csv", "clarity_pdf"):
                summary += group_meals()
            if earlier_day:
                summary = f"Same file as the {earlier_day} upload. Re-imported, " + (
                    "nothing new." if not new else summary[0].lower() + summary[1:]
                )
            record.update(status="ok", summary=summary)
            return True, summary
    except UploadRejected as exc:
        record["error"] = str(exc)
        return False, str(exc)
    except Exception as exc:
        record["error"] = f"Import failed: {exc}"[:2000]
        return False, record["error"]
    finally:
        with session_scope() as s:
            queries.record_upload(s, **record)


def record_too_large(size_bytes: int | None) -> str:
    """Log an upload refused for size and return the message to show."""
    from healthsync import queries
    from healthsync.db.models import session_scope

    message = f"File is larger than the {MAX_UPLOAD_MB} MB limit. Nothing was imported."
    with session_scope() as s:
        queries.record_upload(s, kind="unknown", filename="", size_bytes=size_bytes, status="failed", summary="", error=message)
    return message


def group_meals() -> str:
    """Group new meal descriptions into foods for the charts. Never fails the upload."""
    from healthsync import meal_tags
    from healthsync.db.models import session_scope

    try:
        with session_scope() as s:
            r = meal_tags.process_meals(s)
    except Exception as exc:
        return f" Meal grouping failed, the upload is kept: {exc}"[:300]
    if r.get("skipped"):
        return f" {count(r['pending'], 'meal')} not grouped into foods: {r['skipped']}" if r["pending"] else ""
    done = []
    if r.get("tagged"):
        done.append(f"Grouped {count(r['tagged'], 'meal')} into foods.")
    if r.get("estimated"):
        done.append(f"Estimated nutrition for {count(r['estimated'], 'meal')}.")
    return (" " + " ".join(done)) if done else ""


def import_file(kind: str, path: str) -> tuple[str, int]:
    """Run the importer. Returns the message to show and how many things changed."""
    from healthsync.db.models import session_scope

    with session_scope() as s:
        if kind == "clarity_csv":
            from healthsync.collectors import clarity_csv

            p = clarity_csv.load(path, s)
            new = p.added_readings + p.added_events
            return (
                f"Read {count(len(p.readings), 'reading')} and {count(len(p.events), 'event')}: "
                f"{count(p.added_readings, 'new reading')}, {count(p.added_events, 'new event')}.",
                new,
            )
        if kind == "clarity_pdf":
            from healthsync.collectors import clarity_pdf

            r = clarity_pdf.load(path, s)
            if not r["meals"]:
                raise ValueError("No meals found in this PDF. Is it the Clarity daily report?")
            return (
                f"{count(r['meals'], 'meal')} in the report: {r['matched']} matched, {r['added']} added, "
                f"{r['unchanged']} already had notes.",
                r["matched"] + r["added"],
            )
        if kind == "labs_csv":
            from sqlalchemy import func, select

            from healthsync.collectors import labs_csv
            from healthsync.db.models import LabResult

            before = s.scalar(select(func.count()).select_from(LabResult))
            read = labs_csv.load(path, s)
            s.flush()
            new = s.scalar(select(func.count()).select_from(LabResult)) - before
            return f"Read {count(read, 'lab result')}: {new} new.", new
    raise ValueError("Unknown upload type.")


def archive(path: str, kind: str, name: str) -> str | None:
    """Copy the upload to S3 (when a bucket is set), under the user's own prefix."""
    from healthsync import tenancy
    from healthsync.config import get_settings

    settings = get_settings()
    if not settings.s3_bucket:
        return None
    import boto3

    key = f"uploads/u{tenancy.require_user_id()}/{kind}/{datetime.now():%Y%m%dT%H%M%S}-{Path(name).name}"
    boto3.client("s3", region_name=settings.aws_region).upload_file(
        path, settings.s3_bucket, key, ExtraArgs={"ServerSideEncryption": "aws:kms"}
    )
    return key
