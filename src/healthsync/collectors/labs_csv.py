"""Lab results from a CSV with columns:
collected (YYYY-MM-DD), test, analyte, value, units, ref_range, flag, ordering_doctor, source.
Only collected, analyte and value are required. Re-importing updates nothing and duplicates nothing.
prompts/lab_extraction.md asks Claude for exactly this format from portal pages and reports.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from healthsync.db.models import LabResult
from healthsync.db.upsert import insert_ignore


def parse_text(text: str) -> list[dict]:
    """Rows that pass healthsync.labs.check_row; analyte names are mapped to the standard ones."""
    from healthsync.labs import check_row

    rows = []
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        row, _reason = check_row({**r, "source": (r.get("source") or "").strip() or "csv"})
        if row:
            rows.append(row)
    return rows


def load_text(text: str, session) -> int:
    rows = parse_text(text)
    insert_ignore(session, LabResult, rows)
    return len(rows)


def load(path: str | Path, session) -> int:
    return load_text(Path(path).read_text(encoding="utf-8-sig"), session)
