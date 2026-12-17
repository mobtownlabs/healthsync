"""Extract meal descriptions from a Dexcom Clarity PDF report.

The Clarity CSV export carries meal times and carbs but not the text typed
into the Stelo app. The PDF report's daily pages do include it, so this
module reads those pages and returns one record per logged meal.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DAY_RE = re.compile(r"^\s*(Mon|Tue|Wed|Thu|Fri|Sat|Sun), ([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\s*$")
EVENT_RE = re.compile(r"^\s*(\d{1,2}:\d{2} [AP]M)\s+CGM\s+(Meal|Activity|Health|Note)\b(.*)$")
DETAIL_RE = re.compile(r"^\s*(?:(\d+) g)?\s*•?\s*(.*?)\s*(?:--.*)?$")


@dataclass
class MealNote:
    ts: datetime
    carbs_g: int | None
    description: str


def pdf_text(path: Path) -> str:
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], check=True, capture_output=True, text=True
    ).stdout


def _clean(detail: str) -> tuple[int | None, str]:
    detail = re.split(r"\s{3,}--", detail)[0].strip()
    m = re.match(r"(\d+) g\s*•\s*(.*)", detail)
    if m:
        return int(m.group(1)), m.group(2).strip()
    return None, detail.lstrip("• ").strip()


def _isDetailLine(line: str) -> bool:
    lead = len(line) - len(line.lstrip())
    return bool(line.strip()) and lead >= 50 and not EVENT_RE.match(line) and not re.fullmatch(r"\s*\d+\s*", line)


def _wrapped(lines: list[str], i: int, step: int) -> list[str]:
    out = []
    j = i + step
    while 0 <= j < len(lines) and _isDetailLine(lines[j]):
        out.append(lines[j].strip())
        j += step
    return out


def parse_text(text: str) -> list[MealNote]:
    meals: list[MealNote] = []
    day: datetime | None = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        d = DAY_RE.match(line)
        if d:
            day = datetime.strptime(f"{d.group(2)} {d.group(3)} {d.group(4)}", "%b %d %Y")
            continue
        e = EVENT_RE.match(line)
        if not e or day is None or e.group(2) != "Meal":
            continue
        ts = datetime.combine(day.date(), datetime.strptime(e.group(1), "%I:%M %p").time())
        detail = e.group(3).strip()
        if not detail or detail.startswith("--"):
            # Long descriptions wrap above and below the event line.
            parts = _wrapped(lines, i, -1)[::-1] + _wrapped(lines, i, 1)
            detail = " ".join(parts)
        carbs, desc = _clean(detail)
        meals.append(MealNote(ts=ts, carbs_g=carbs, description=desc))
    return meals


def parse_file(path: str | Path) -> list[MealNote]:
    return parse_text(pdf_text(Path(path)))


def load(path: str | Path, session, toleranceMin: int = 2) -> dict:
    """Attach PDF meal descriptions to meal events already imported from the CSV.

    CSV timestamps carry seconds and the PDF shows minutes, so a meal matches when
    the two are within ``toleranceMin`` minutes. A meal that already has a different note is
    the same meal, so it is left alone. A meal that was also logged in healthsync joins that one
    (healthsync.meals). Meals with no match at all are added.
    """
    from datetime import timedelta

    from sqlalchemy import select

    from healthsync import meals
    from healthsync.db.models import HealthEvent

    notes = parse_file(path)
    matched = added = unchanged = 0
    window = timedelta(minutes=toleranceMin)
    joined = meals.absorb_imported(session, [{"ts": n.ts, "detail": n.description, "carbs_g": n.carbs_g} for n in notes])
    for i, note in enumerate(notes):
        if i in joined:
            matched += joined[i]
            unchanged += not joined[i]
            continue
        candidates = session.scalars(
            select(HealthEvent).where(
                HealthEvent.kind == "meal",
                HealthEvent.ts >= note.ts - window,
                HealthEvent.ts <= note.ts + window,
            )
        ).all()
        if any(c.detail == note.description for c in candidates):
            unchanged += 1
            continue
        blank = [c for c in candidates if not c.detail]
        if candidates and not blank:
            unchanged += 1
            continue
        if blank:
            target = min(blank, key=lambda c: abs((c.ts - note.ts).total_seconds()))
            target.detail = note.description
            if target.carbs_g is None and note.carbs_g is not None:
                target.carbs_g = float(note.carbs_g)
            matched += 1
        else:
            session.add(
                HealthEvent(
                    ts=note.ts,
                    kind="meal",
                    carbs_g=float(note.carbs_g) if note.carbs_g is not None else None,
                    detail=note.description,
                    source="clarity_pdf",
                )
            )
            added += 1
    return {"meals": len(notes), "matched": matched, "added": added, "unchanged": unchanged}
