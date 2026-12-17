"""The make_visit_report tool: Claude makes or revises the clinician visit report."""

from __future__ import annotations

from typing import Any

from mcp.types import ToolAnnotations
from pydantic import ValidationError

from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.visit_report import document, reports
from healthsync.visit_report.reports import Finding, Question, ReportIn


def _problem(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])


def register(server) -> None:
    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    def make_visit_report(
        visit_kind: str | None = None,
        visit_date: str | None = None,
        days: int | None = None,
        questions: list[Question] | None = None,
        symptoms: str | None = None,
        goals: str | None = None,
        labs_to_request: list[str] | None = None,
        summary: str | None = None,
        findings: list[Finding] | None = None,
        report_id: int | None = None,
    ) -> dict:
        """Make a report for a doctor's visit that the user can download as a PDF, with a summary, charts,
        tables, their questions and a list of labs to request. Use it when they want something to bring or
        send to a clinician; use visit_readout when they only want the numbers here.

        Ask first, in one short message: what kind of visit it is and its date, what they want from it, the
        questions they want answered, any symptoms (what, since when, how often) and labs they would like to
        request. Use their answers in their own words, and do not invent symptoms, questions or goals. Leave a
        field out when they have nothing for it.

        visit_kind (such as 'Endocrinology') and visit_date (YYYY-MM-DD) are needed for a new report. days is
        the period, 7 to 365, default 90, ending at the visit or today. Questions with the same topic are grouped.
        healthsync writes the figures, chart titles and bullets itself from the data. You may add `summary`, which
        replaces the opening paragraph, and `findings`, notes shown in a section (medication, glucose, meals,
        exercise, labs, body or symptoms) marked as added with Claude. Write them only from numbers the healthsync
        tools returned. Describe what the data shows. Do not diagnose, name a cause, or suggest a treatment or
        dose change. Say when there is too little data. All fields are plain text without markup.

        Returns the report's content and pdf_url. Check the content with the user, then give them the link. It opens
        only for someone signed in to their healthsync account, so tell them to sign in, and do not describe it as
        shareable. To revise a report, call again with its id as report_id and only the fields that change.
        Reports stay on the Visit reports page of the website and in the app, where the user can change or delete them."""
        given: dict[str, Any] = {
            "visit_kind": visit_kind, "visit_date": visit_date, "days": days, "questions": questions, "symptoms": symptoms, "goals": goals,
            "labs_to_request": labs_to_request, "summary": summary, "findings": findings}
        fields = {k: [x.model_dump() if hasattr(x, "model_dump") else x for x in v] if isinstance(v, list) else v
                  for k, v in given.items() if v is not None}
        try:
            with session_scope() as s:
                if report_id is None:
                    report = reports.create(s, ReportIn(**fields), source="mcp")
                else:
                    report = reports.update(s, report_id, fields, source="mcp")
                    if report is None:
                        return {"error": "There is no such report. Leave report_id out to make a new one."}
                content = document.build(s, reports.inputs_of(report), report["source"])
        except ValidationError as exc:
            return {"error": f"The report was not saved. {_problem(exc)}"}
        except reports.ReportError as exc:
            return {"error": str(exc)}
        return {
            "id": report["id"],
            "title": report["title"],
            "pdf_url": f"{get_settings().public_url.rstrip('/')}/visit-reports/{report['id']}.pdf",
            "how_to_open": "Sign in to healthsync in the browser to open the link. It works only for this account.",
            "content": document.without_chart_data(content),
        }
