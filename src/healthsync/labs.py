"""Lab results: standard analyte names, row checks, imports from Claude, and the extraction guide.

Claude reads lab results from a patient portal, PDFs or a tracking sheet and either writes a CSV
for the Upload page or sends rows straight to the `add_lab_results` MCP tool. Both paths use the
same columns and the standard names below, so every result lands on the right chart.
"""

from __future__ import annotations

import re
from datetime import date
from importlib import resources

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from healthsync.words import count


class LabRow(BaseModel):
    """One lab result. Only collected, analyte and value are required."""

    collected: str = Field(description="Collection date, YYYY-MM-DD")
    analyte: str = Field(description="Standard analyte name from lab_import_guide, or the lab's own name")
    value: str = Field(description="Result exactly as reported, e.g. 134, 5.4, <0.5, Negative")
    test: str = Field("", description="Panel or order name, e.g. Lipid panel")
    units: str = Field("", description="Units as reported, e.g. mg/dL")
    ref_range: str = Field("", description="Reference range as printed, e.g. <100 or 65-99")
    flag: str = Field("", description="H, L, A, C, or empty")
    ordering_doctor: str = Field("", description="Ordering clinician, if shown")
    source: str = Field("", description="portal, pdf, screenshot or spreadsheet")


# Standard name -> other names labs use. The guide's table is generated from this.
ANALYTES: dict[str, list[str]] = {
    "Hemoglobin A1c": ["HbA1c", "A1C", "Glycohemoglobin", "Hemoglobin A1C"],
    "Glucose": ["Glucose fasting", "Glucose serum", "GLU"],
    "Total cholesterol": ["Cholesterol", "Cholesterol total"],
    "LDL cholesterol": ["LDL", "LDL-C", "LDL calculated", "LDL direct"],
    "HDL cholesterol": ["HDL", "HDL-C"],
    "Triglycerides": ["TRIG", "Triglyceride"],
    "Non-HDL cholesterol": ["Non-HDL", "Non HDL cholesterol"],
    "Apolipoprotein B": ["ApoB", "Apo B"],
    "Lipoprotein(a)": ["Lp(a)", "Lipoprotein a"],
    "Insulin": ["Insulin fasting"],
    "C-peptide": ["C peptide"],
    "ALT": ["SGPT", "Alanine aminotransferase"],
    "AST": ["SGOT", "Aspartate aminotransferase"],
    "Creatinine": ["Creatinine, serum"],
    "eGFR": ["estimated GFR"],
    "TSH": ["Thyroid stimulating hormone"],
    "Vitamin D, 25-OH": ["Vitamin D 25-hydroxy", "25(OH)D"],
    "Vitamin B12": ["B12", "Cobalamin"],
    "Testosterone, total": ["Testosterone", "Testosterone total"],
    "hs-CRP": ["High-sensitivity CRP", "CRP high sensitivity"],
    "Fructosamine": ["Fructosamine, serum"],
    "PSA, total": ["PSA", "Prostate specific antigen"],
    "Ferritin": ["Ferritin, serum"],
    "Folate": ["Folic acid", "Folate, serum"],
    "DHEA-S": ["DHEA sulfate", "Dehydroepiandrosterone sulfate"],
    "ACTH": ["Adrenocorticotropic hormone"],
    "CK": ["Creatine kinase", "CPK"],
}

# Sections of the Labs tab, in order. Analytes not listed go under "Other".
CATEGORIES: list[tuple[str, list[str]]] = [
    ("Glucose and insulin", ["Hemoglobin A1c", "Glucose", "Fructosamine", "Insulin", "C-peptide"]),
    ("Lipids", ["LDL cholesterol", "HDL cholesterol", "Total cholesterol", "Non-HDL cholesterol", "Triglycerides",
                "Apolipoprotein B", "Lipoprotein(a)"]),
    ("Liver and kidney", ["ALT", "AST", "CK", "Creatinine", "eGFR"]),
    ("Hormones", ["Testosterone, total", "TSH", "DHEA-S", "ACTH", "PSA, total"]),
    ("Vitamins and minerals", ["Vitamin D, 25-OH", "Vitamin B12", "Folate", "Ferritin"]),
    ("Inflammation", ["hs-CRP"]),
]


# ---------------------------------------------------------------- reference zones
# Filled from published guidelines in lab_references.py. Each entry:
# {"unit": str, "sex": "male" | "female" | None, "zones": [{"label", "min", "max", "level"}],
#  "source": str, "url": str, "note": str}. "min" is inclusive, "max" exclusive; level is
# good, warning, serious or critical.

_UNIT_KEY = re.compile(r"[^a-z0-9/.%µ]+")
UNIT_SAME = {"uiu/ml": "miu/l", "µiu/ml": "miu/l", "ml/min/1.73m2": "ml/min/1.73m2", "ml/min/1.73": "ml/min/1.73m2",
             "mcg/dl": "ug/dl", "µg/dl": "ug/dl", "u/l": "u/l", "iu/l": "u/l", "umol/l": "umol/l", "µmol/l": "umol/l"}


def unit_key(unit: str) -> str:
    k = _UNIT_KEY.sub("", (unit or "").casefold().replace("μ", "µ"))
    return UNIT_SAME.get(k, k)


def reference_for(analyte: str, units: str, sex: str = "") -> dict | None:
    """The guideline zones for an analyte in these units, preferring the matching sex. None when
    nothing applies, including when the units differ (no silent conversion)."""
    from healthsync.lab_references import REFERENCES

    entries = [e for e in REFERENCES.get(analyte, []) if unit_key(e["unit"]) == unit_key(units)]
    sex = (sex or "").lower()
    return next((e for e in entries if e.get("sex") == sex), None) or next((e for e in entries if not e.get("sex")), None)


def category_of(analyte: str) -> tuple[int, int, str]:
    """(section index, position in section, section name) for sorting; unknown analytes go last."""
    for i, (name, members) in enumerate(CATEGORIES):
        if analyte in members:
            return i, members.index(analyte), name
    return len(CATEGORIES), 0, "Other"

_KEY = re.compile(r"[^a-z0-9()]+")


def _key(name: str) -> str:
    return _KEY.sub(" ", name.casefold()).strip()


ALIASES = {_key(alias): std for std, others in ANALYTES.items() for alias in [std, *others]}

LIMITS = {"test": 128, "analyte": 128, "value": 32, "units": 32, "ref_range": 64, "flag": 8, "ordering_doctor": 128, "source": 32}
FLAGS = {"H", "L", "A", "C", "HH", "LL"}


def standard_analyte(name: str) -> str:
    """The standard name for an analyte, or the name as given when it is not in the table."""
    clean = " ".join((name or "").split())
    return ALIASES.get(_key(clean), clean)


def _num(value: str) -> float | None:
    m = re.search(r"-?\d+(\.\d+)?", value or "")
    return float(m.group()) if m else None


def check_row(raw: dict) -> tuple[dict | None, str | None]:
    """Validate and normalize one row. Returns (row for lab_results, None) or (None, reason)."""
    get = lambda k: str(raw.get(k) or "").strip()  # noqa: E731
    try:
        collected = date.fromisoformat(get("collected"))
    except ValueError:
        return None, f"collected must be YYYY-MM-DD, got {get('collected')!r}"
    if collected > date.today():
        return None, "collected is in the future"
    analyte, value = standard_analyte(get("analyte")), get("value")
    if not analyte:
        return None, "analyte is empty"
    if not value:
        return None, "value is empty"
    row = {
        "collected": collected,
        "test": get("test") or analyte,
        "analyte": analyte,
        "value": value,
        "value_num": _num(value),
        "units": get("units"),
        "ref_range": get("ref_range"),
        "flag": get("flag").upper() or None,
        "ordering_doctor": get("ordering_doctor"),
        "source": get("source") or "claude",
    }
    for field, limit in LIMITS.items():
        if row[field] and len(row[field]) > limit:
            return None, f"{field} is longer than {limit} characters"
    if row["flag"] and row["flag"] not in FLAGS:
        return None, f"flag must be one of H, L, A, C or blank, got {row['flag']!r}"
    return row, None


def add_results(session, rows: list[dict], dry_run: bool = False) -> dict:
    """Check rows and store the valid new ones. Repeats of stored results are skipped."""
    from healthsync.db.models import LabResult
    from healthsync.db.upsert import insert_ignore

    good, rejected, seen = [], [], set()
    for i, raw in enumerate(rows):
        row, reason = check_row(raw)
        if reason:
            rejected.append({"row": i, "reason": reason})
            continue
        key = (row["collected"], row["test"], row["analyte"])
        if key in seen:
            rejected.append({"row": i, "reason": "repeats an earlier row in this batch (same collected, test, analyte)"})
            continue
        seen.add(key)
        good.append(row)
    stored = 0
    if good:
        existing = set(
            session.execute(
                select(LabResult.collected, LabResult.test, LabResult.analyte).where(
                    LabResult.collected.in_({r["collected"] for r in good})
                )
            ).all()
        )
        stored = sum(1 for r in good if (r["collected"], r["test"], r["analyte"]) in existing)
    added = len(good) - stored
    if good and not dry_run:
        before = session.scalar(select(func.count()).select_from(LabResult))
        insert_ignore(session, LabResult, good)
        session.flush()
        added = session.scalar(select(func.count()).select_from(LabResult)) - before
    dates = sorted({r["collected"] for r in good})
    return {
        "dry_run": dry_run,
        "received": len(rows),
        "added": added,
        "already_stored": len(good) - added if not dry_run else stored,
        "rejected": rejected,
        "renamed_to_standard": sorted({r["analyte"] for r in good if r["analyte"] in ANALYTES}),
        "dates": [dates[0].isoformat(), dates[-1].isoformat()] if dates else [],
    }


def _analyte_table() -> str:
    lines = ["| Use this name | Labs may call it |", "|---|---|"]
    lines += [f"| {std} | {', '.join(others)} |" for std, others in ANALYTES.items()]
    return "\n".join(lines)


def guide(delivery: str = "csv") -> str:
    """The extraction instructions, for a CSV file ("csv") or the add_lab_results tool ("mcp")."""
    text = resources.files("healthsync.prompts").joinpath("lab_extraction.md").read_text(encoding="utf-8")
    text = text.replace("{{ANALYTE_TABLE}}", _analyte_table())
    other = "mcp" if delivery == "csv" else "csv"
    text = re.sub(rf"<!-- delivery:{other} -->.*?<!-- /delivery -->\n?", "", text, flags=re.S)
    return re.sub(r"<!-- /?delivery(:\w+)? -->\n?", "", text)


MAX_ROWS = 200


def add_and_log(session, rows: list[dict], dry_run: bool = False, kind: str = "labs_mcp") -> dict:
    """add_results, then record the import in the upload log (unless it is a dry run). Used by the
    add_lab_results MCP tool ("labs_mcp") and the app's POST /api/v1/labs ("labs_app")."""
    from healthsync import queries

    result = add_results(session, rows, dry_run=dry_run)
    if not dry_run:
        span = " to ".join(result["dates"]) if result["dates"] else "no dates"
        queries.record_upload(
            session,
            kind=kind,
            filename="",
            status="ok" if result["added"] or not result["rejected"] else "failed",
            summary=f"{count(result['added'], 'lab result')} added, {result['already_stored']} already stored, "
            f"{len(result['rejected'])} rejected; {span}.",
            error="; ".join(f"row {r['row']}: {r['reason']}" for r in result["rejected"][:10]),
        )
    return result
