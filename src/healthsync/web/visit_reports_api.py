"""API endpoints for visit reports (healthsync.visit_report), declared on the API's blueprint.
api.py imports this module, which is all it takes to add them."""

from __future__ import annotations

from datetime import date
from typing import Literal

from flask import Response
from pydantic import BaseModel, Field

from healthsync.db.models import session_scope
from healthsync.visit_report import document, pdf, reports
from healthsync.visit_report.reports import Finding, Question, ReportIn
from healthsync.web.api import ApiError, Message, Strict, endpoint


class VisitReportIn(ReportIn):
    """The inputs of a report. Everything is plain text."""


class VisitReportPatch(Strict):
    """Send only the fields to change. The same limits apply as when making a report."""

    visit_kind: str | None = None
    visit_date: date | None = None
    days: int | None = Field(None, description=f"{reports.MIN_DAYS} to {reports.MAX_DAYS}")
    questions: list[Question] | None = None
    symptoms: str | None = None
    goals: str | None = None
    labs_to_request: list[str] | None = None
    summary: str | None = None
    findings: list[Finding] | None = None


class VisitReport(BaseModel):
    id: int
    title: str = Field(description="For example 'Endocrinology visit report, Oct 1, 2026'")
    visit_kind: str
    visit_date: date
    days: int
    questions: list[Question]
    symptoms: str
    goals: str
    labs_to_request: list[str]
    summary: str = Field(description="A supplied opening paragraph, or empty")
    findings: list[Finding] = Field(description="Supplied notes, shown in their sections")
    source: Literal["web", "app", "mcp"] = Field(description="Where it was made. mcp is Claude")
    filename: str = Field(description="The PDF's file name")
    created_at: str
    updated_at: str


class LabeledText(BaseModel):
    label: str
    text: str


class QuestionGroup(BaseModel):
    topic: str
    items: list[str]


class ReportBlock(BaseModel):
    """One part of a section. Which fields are set depends on kind."""

    kind: Literal["text", "subheading", "bullets", "table", "chart", "questions", "checklist"]
    text: str | None = Field(None, description="For text and subheading")
    items: list[LabeledText] | list[str] | None = Field(None, description="Labelled lines for bullets, plain ones for checklist")
    columns: list[str] | None = None
    rows: list[list[str]] | None = None
    title: str | None = Field(None, description="For chart, what it shows in a sentence. The drawing is in the PDF")
    subtitle: str | None = None
    note: str | None = None
    groups: list[QuestionGroup] | None = None


class ReportSection(BaseModel):
    key: str
    title: str
    blocks: list[ReportBlock]


class ReportSummary(BaseModel):
    paragraph: str
    bullets: list[LabeledText]
    wants: LabeledText | None


class ReportPeriod(BaseModel):
    start: date
    end: date
    days: int
    prior_start: date
    prior_end: date


class ReportContent(BaseModel):
    title: str
    name: str
    prepared: str
    period: ReportPeriod
    summary: ReportSummary
    sections: list[ReportSection]
    footer: str


class VisitReportFull(VisitReport):
    content: ReportContent


def _id(value: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise ApiError(404, "not_found", "No such report.")
    return int(value)


def _found(report: dict | bool | None):
    if not report:
        raise ApiError(404, "not_found", "No such report.")
    return report


@endpoint("GET", "/visit-reports", summary="Visit reports, the latest visit first", tag="Visit reports", response=list[VisitReport])
def list_visit_reports(uid, session):
    with session_scope() as s:
        return reports.listing(s)


@endpoint("POST", "/visit-reports", summary="Make a visit report", tag="Visit reports", body=VisitReportIn, response=VisitReport, status=201)
def create_visit_report(uid, session, body: VisitReportIn):
    """Stores what the report is for. The report itself is made from the current data each time it is read or downloaded."""
    try:
        with session_scope() as s:
            return reports.create(s, body, source="app")
    except reports.ReportError as exc:
        raise ApiError(400, "invalid", str(exc)) from None


@endpoint("GET", "/visit-reports/{report_id}", summary="One visit report with its content", tag="Visit reports", response=VisitReportFull,
          errors=[404])
def get_visit_report(report_id: str, uid, session):
    """The same text and tables as the PDF. Charts come as the sentence they show, without the drawing."""
    with session_scope() as s:
        report = _found(reports.get(s, _id(report_id)))
        content = document.build(s, reports.inputs_of(report), report["source"])
    return {**report, "content": document.without_chart_data(content)}


@endpoint("PATCH", "/visit-reports/{report_id}", summary="Change a visit report", tag="Visit reports", body=VisitReportPatch,
          response=VisitReport, errors=[404])
def update_visit_report(report_id: str, uid, session, body: VisitReportPatch):
    with session_scope() as s:
        return _found(reports.update(s, _id(report_id), body.model_dump(exclude_unset=True)))


@endpoint("DELETE", "/visit-reports/{report_id}", summary="Delete a visit report", tag="Visit reports", response=Message, errors=[404])
def delete_visit_report(report_id: str, uid, session):
    """Health data is kept. Only the report's inputs are deleted."""
    with session_scope() as s:
        _found(reports.delete(s, _id(report_id)))
    return {"message": "Report deleted."}


@endpoint("GET", "/visit-reports/{report_id}/pdf", summary="Download a visit report as a PDF", tag="Visit reports",
          produces="application/pdf", errors=[404])
def download_visit_report(report_id: str, uid, session):
    """Made on request and never stored."""
    with session_scope() as s:
        report = _found(reports.get(s, _id(report_id)))
        content = document.build(s, reports.inputs_of(report), report["source"])
    return Response(pdf.render(content), mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={report['filename']}"})
