"""What a person asks for in a visit report, checked and stored. The report itself is made on request."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from healthsync.db.models import VisitReport

MAX_REPORTS = 200
MIN_DAYS, MAX_DAYS = 7, 365
DAY_CHOICES = (30, 90, 180, 365)
VISIT_KINDS = ("Primary care", "Endocrinology", "Cardiology", "Sleep medicine", "Annual physical")

FindingSection = Literal["medication", "glucose", "meals", "exercise", "labs", "body", "symptoms"]
Source = Literal["web", "app", "mcp"]

# Left-to-right and right-to-left overrides can make text read differently from what was typed.
_BIDI = set("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


class ReportError(ValueError):
    """A sentence to show the person."""


def clean(value: Any) -> Any:
    """Plain text without control characters, with spaces tidied. Line breaks stay."""
    if not isinstance(value, str):
        return value
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    text = "".join(c for c in text if c == "\n" or (unicodedata.category(c) not in ("Cc", "Cs") and c not in _BIDI))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(" ".join(line.split()) for line in text.split("\n"))).strip()


def _line(value: Any) -> Any:
    return " ".join(clean(value).split()) if isinstance(value, str) else value


Text = Annotated[str, BeforeValidator(clean)]
Line = Annotated[str, BeforeValidator(_line)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(_Strict):
    topic: Line = Field("", max_length=80, description="Questions with the same topic are grouped under it")
    text: Line = Field(min_length=1, max_length=500)


class Finding(_Strict):
    section: FindingSection = Field(description="The section it is shown in")
    text: Text = Field(min_length=1, max_length=1000)


class ReportIn(_Strict):
    """The inputs of a report. Everything is plain text."""

    visit_kind: Line = Field(min_length=1, max_length=60, description="For example Endocrinology or Primary care")
    visit_date: date = Field(description="The day of the visit, YYYY-MM-DD")
    days: int = Field(90, ge=MIN_DAYS, le=MAX_DAYS, description="How many days the report covers, up to the visit or today")
    questions: list[Question] = Field([], max_length=40)
    symptoms: Text = Field("", max_length=4000, description="In the person's own words")
    goals: Text = Field("", max_length=2000, description="What the person wants from the visit")
    labs_to_request: list[Annotated[str, BeforeValidator(_line), Field(max_length=120)]] = Field([], max_length=40)
    summary: Text = Field("", max_length=2000, description="Opening paragraph that replaces the one healthsync writes")
    findings: list[Finding] = Field([], max_length=12, description="Added notes, shown in their sections and marked as added")

    @field_validator("labs_to_request", mode="after")
    @classmethod
    def _no_blank_labs(cls, v: list[str]) -> list[str]:
        return [x for x in v if x]

    @field_validator("visit_date")
    @classmethod
    def _near_today(cls, v: date) -> date:
        if not date.today() - timedelta(days=3650) <= v <= date.today() + timedelta(days=730):
            raise ValueError("must be within the last ten years or the next two")
        return v


FIELDS = tuple(ReportIn.model_fields)


def title_of(kind: str, day: date) -> str:
    kind = re.sub(r"\s+visit$", "", kind, flags=re.I) or kind
    return f"{kind[:1].upper()}{kind[1:]} visit report, {day:%b} {day.day}, {day.year}"


def filename_of(day: date | str) -> str:
    """The download's name. It says nothing about the person or the kind of visit."""
    return f"visit-report-{day}.pdf"


def to_dict(r: VisitReport) -> dict:
    return {
        "id": r.id,
        "title": title_of(r.visit_kind, r.visit_date),
        **{k: getattr(r, k) for k in FIELDS},
        "visit_date": r.visit_date.isoformat(),
        "source": r.source,
        "filename": filename_of(r.visit_date),
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def inputs_of(report: dict) -> ReportIn:
    """The checked inputs of a stored report."""
    return ReportIn.model_construct(**{
        **{k: report[k] for k in FIELDS},
        "visit_date": date.fromisoformat(report["visit_date"]),
        "questions": [Question.model_construct(**q) for q in report["questions"]],
        "findings": [Finding.model_construct(**f) for f in report["findings"]],
    })


def _row(session: Session, report_id: int) -> VisitReport | None:
    if not 0 < int(report_id) < 2**31:
        return None
    return session.scalars(select(VisitReport).where(VisitReport.id == int(report_id))).first()


def listing(session: Session) -> list[dict]:
    """The person's reports, the latest visit first."""
    rows = session.scalars(select(VisitReport).order_by(VisitReport.visit_date.desc(), VisitReport.id.desc()))
    return [to_dict(r) for r in rows]


def get(session: Session, report_id: int) -> dict | None:
    r = _row(session, report_id)
    return to_dict(r) if r else None


def create(session: Session, inputs: ReportIn, source: Source) -> dict:
    if (session.scalar(select(func.count()).select_from(VisitReport)) or 0) >= MAX_REPORTS:
        raise ReportError(f"You have {MAX_REPORTS} reports, the most healthsync keeps. Delete an earlier report first.")
    r = VisitReport(**inputs.model_dump(), source=source)
    session.add(r)
    session.flush()
    session.refresh(r)
    return to_dict(r)


def update(session: Session, report_id: int, changes: dict, source: Source | None = None) -> dict | None:
    """Change the fields given, checked together with the ones kept. None when there is no such report.
    `source` is recorded when it supplied the summary or notes, so the report can say where they came from."""
    r = _row(session, report_id)
    if r is None:
        return None
    checked = ReportIn(**{**{k: getattr(r, k) for k in FIELDS}, **changes}).model_dump()
    for k in changes:
        setattr(r, k, checked[k])
    if source and (changes.get("summary") or changes.get("findings")):
        r.source = source
    session.flush()
    session.refresh(r)
    return to_dict(r)


def delete(session: Session, report_id: int) -> bool:
    r = _row(session, report_id)
    if r is None:
        return False
    session.delete(r)
    session.flush()
    return True


# ---------------------------------------------------------------- questions as lines, for the web form


def questions_from_lines(text: str) -> list[dict]:
    """One question per line. A line ending in a colon is a topic for the lines after it."""
    topic, out = "", []
    for line in clean(text).split("\n"):
        line = re.sub(r"^(?:[-*•]|\d{1,2}[.)])\s+", "", line.strip())
        if line.endswith(":"):
            topic = line[:-1].strip()
        elif line:
            out.append({"topic": topic, "text": line})
    return out


def questions_to_lines(questions: list[dict]) -> str:
    lines, topic = [], ""
    for q in questions:
        if q["topic"] != topic:
            topic = q["topic"]
            lines.append(f"{topic}:")
        lines.append(q["text"])
    return "\n".join(lines)
