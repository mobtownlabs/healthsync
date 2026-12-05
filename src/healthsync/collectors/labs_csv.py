"""Lab results from a CSV with columns:
collected (YYYY-MM-DD), test, analyte, value, units, ref_range, flag, ordering_doctor.
Only collected, analyte and value are required. Re-importing updates nothing and duplicates nothing.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

from healthsync.db.models import LabResult
from healthsync.db.upsert import insert_ignore


def _num(value: str) -> float | None:
    m = re.search(r"-?\d+(\.\d+)?", value or "")
    return float(m.group()) if m else None


def parse_text(text: str) -> list[dict]:
    rows = []
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        if not (r.get("collected") and r.get("analyte") and r.get("value")):
            continue
        rows.append(
            {
                "collected": date.fromisoformat(r["collected"].strip()),
                "test": (r.get("test") or "").strip() or r["analyte"].strip(),
                "analyte": r["analyte"].strip(),
                "value": r["value"].strip(),
                "value_num": _num(r["value"]),
                "units": (r.get("units") or "").strip(),
                "ref_range": (r.get("ref_range") or "").strip(),
                "flag": (r.get("flag") or "").strip() or None,
                "ordering_doctor": (r.get("ordering_doctor") or "").strip(),
                "source": "csv",
            }
        )
    return rows


def load_text(text: str, session) -> int:
    rows = parse_text(text)
    insert_ignore(session, LabResult, rows)
    return len(rows)


def load(path: str | Path, session) -> int:
    return load_text(Path(path).read_text(encoding="utf-8-sig"), session)
