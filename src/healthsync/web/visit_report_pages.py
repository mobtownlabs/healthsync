"""The website's visit report pages: make a report, the list of earlier ones, and each one's preview,
download, changes and deletion. `register` is called by create_app with the app's own helpers."""

from __future__ import annotations

from flask import Response, abort, flash, redirect, request, url_for
from pydantic import ValidationError

from healthsync import timefmt
from healthsync.db.models import session_scope
from healthsync.visit_report import document, pdf, reports
from healthsync.visit_report.reports import ReportIn

STYLE = """<style>
.report-form label{display:block;margin-top:14px;font-weight:600}.report-form small{display:block}
.report-form textarea{font:inherit;width:100%;box-sizing:border-box;padding:8px;margin:4px 0}
.report-form small,.report-form input,.report-form select,.report-form textarea{font-weight:400}
.report-form .pair{display:flex;gap:16px;flex-wrap:wrap}
.report-frame{width:100%;height:80vh;border:1px solid #ddd;border-radius:6px;background:#fff}
@media (prefers-color-scheme:dark){.report-form textarea{background:#2a2a2a;color:#efefef;border:1px solid #444}}
</style>"""

FORM = """
<form method=post class=report-form action="{{ action }}"><input type=hidden name=csrf value="{{ csrf }}">
<div class=pair>
<label>Kind of visit <input name=visit_kind list=visit-kinds maxlength=60 required value="{{ f.visit_kind }}"></label>
<datalist id=visit-kinds>{% for k in kinds %}<option value="{{ k }}">{% endfor %}</datalist>
<label>Date of the visit <input type=date name=visit_date required value="{{ f.visit_date }}"></label>
<label>Period <select name=days>{% for d in day_choices %}<option value={{ d }}{% if d|string == f.days|string %} selected{% endif %}>Last {{ d }} days</option>{% endfor %}</select></label>
</div>
<label>Questions for the visit <small class=muted>One on each line. To group them, put a topic on its own line ending with a colon, such as Sleep:</small>
<textarea name=questions rows=6>{{ f.questions }}</textarea></label>
<label>Symptoms <small class=muted>What you have noticed, when it began and how often</small>
<textarea name=symptoms rows=4 maxlength=4000>{{ f.symptoms }}</textarea></label>
<label>What you would like from this visit <textarea name=goals rows=3 maxlength=2000>{{ f.goals }}</textarea></label>
<label>Labs to request <small class=muted>One on each line</small>
<textarea name=labs_to_request rows=4>{{ f.labs_to_request }}</textarea></label>
<p><button>{{ button }}</button></p></form>"""

LIST = STYLE + """
<h1>Visit reports</h1>
<p>A report for a clinician, with a summary, charts, tables and your questions, as a PDF. It covers the days up to the visit, or up to
today when the visit is still ahead, and is made from your current data each time you open it. Claude can make one too, with the healthsync connector.</p>
{% if earlier %}<h2>Your reports</h2>
<table><tr><th>Report</th><th>Period</th><th></th></tr>{% for r in earlier %}
<tr><td><a href="{{ url_for('visit_report', report_id=r.id) }}">{{ r.title }}</a></td><td>{{ r.days }} days</td>
<td><a href="{{ url_for('visit_report_pdf', report_id=r.id, download=1) }}">Download</a></td></tr>{% endfor %}</table>{% endif %}
<h2>Make a report</h2>""" + FORM

SHOW = STYLE + """
<h1>{{ r.title }}</h1>
<p><a href="{{ url_for('visit_report_pdf', report_id=r.id, download=1) }}"><button type=button>Download the PDF</button></a>
<a href="{{ url_for('visit_report_pdf', report_id=r.id) }}" target=_blank rel=noopener style="margin-left:12px">Open it in a new tab</a>
<a href="{{ url_for('visit_reports') }}" style="margin-left:12px">All reports</a></p>
<iframe class=report-frame title="Preview of the report" src="{{ url_for('visit_report_pdf', report_id=r.id) }}"></iframe>
<p class=muted>If the preview is empty, your browser does not show PDFs inside a page. Use the links above.</p>
{% if r.summary or r.findings %}<p class=muted>This report also has text {{ 'written with Claude' if r.source == 'mcp' else 'supplied through the app' }}. It is kept when you save changes here.</p>{% endif %}
<h2>Change this report</h2>""" + FORM + """
<form method=post action="{{ url_for('visit_report_delete', report_id=r.id) }}" onsubmit="return confirm('Delete this report?')">
<input type=hidden name=csrf value="{{ csrf }}"><button class=link>Delete this report</button></form>"""

MESSAGES = {
    "visit_kind": "Say what kind of visit it is, in at most 60 characters.",
    "visit_date": "Choose the date of the visit, within the last ten years or the next two.",
    "days": f"Choose a period from {reports.MIN_DAYS} to {reports.MAX_DAYS} days.",
    "questions": "Use at most 40 questions of 500 characters each, with topics of at most 80.",
    "symptoms": "Keep symptoms to 4,000 characters.",
    "goals": "Keep what you would like from the visit to 2,000 characters.",
    "labs_to_request": "List at most 40 labs of 120 characters each.",
}


def _typed() -> dict:
    """The form as it was typed, for showing again."""
    return {k: request.form.get(k, "") for k in MESSAGES}


def _fields(typed: dict) -> dict:
    return {**typed, "questions": reports.questions_from_lines(typed["questions"]), "labs_to_request": reports.clean(typed["labs_to_request"]).split("\n")}


def _as_typed(r: dict) -> dict:
    return {**{k: r[k] for k in MESSAGES}, "questions": reports.questions_to_lines(r["questions"]), "labs_to_request": "\n".join(r["labs_to_request"])}


def _problems(exc: ValidationError) -> str:
    return " ".join(MESSAGES[k] for k in dict.fromkeys(str(e["loc"][0]) for e in exc.errors()) if k in MESSAGES)


def register(app, render, login_required) -> None:
    form = {"kinds": reports.VISIT_KINDS, "day_choices": reports.DAY_CHOICES}

    def listing(typed: dict, status: int = 200):
        with session_scope() as s:
            earlier = reports.listing(s)
        return render(LIST, f=typed, earlier=earlier, action=url_for("visit_reports"), button="Make the report", **form), status

    def show(report_id: int, typed: dict | None = None, status: int = 200):
        with session_scope() as s:
            r = reports.get(s, report_id) or abort(404)
        f = typed or _as_typed(r)
        days = sorted({*reports.DAY_CHOICES, r["days"]})
        return render(SHOW, r=r, f=f, action=url_for("visit_report", report_id=report_id), button="Save changes", **{**form, "day_choices": days}), status

    @app.route("/visit-reports", methods=["GET", "POST"])
    @login_required
    def visit_reports():
        if request.method == "GET":
            return listing({**dict.fromkeys(MESSAGES, ""), "visit_date": timefmt.now_local().date().isoformat(), "days": 90})
        typed = _typed()
        try:
            with session_scope() as s:
                r = reports.create(s, ReportIn(**_fields(typed)), source="web")
        except ValidationError as exc:
            flash(_problems(exc), "err")
            return listing(typed, 400)
        except reports.ReportError as exc:
            flash(str(exc), "err")
            return listing(typed, 400)
        return redirect(url_for("visit_report", report_id=r["id"]))

    @app.route("/visit-reports/<int:report_id>", methods=["GET", "POST"])
    @login_required
    def visit_report(report_id: int):
        if request.method == "GET":
            return show(report_id)
        typed = _typed()
        try:
            with session_scope() as s:
                if reports.get(s, report_id) is None:
                    abort(404)
                reports.update(s, report_id, _fields(typed))
        except ValidationError as exc:
            flash(_problems(exc), "err")
            return show(report_id, typed, 400)
        flash("Report saved.")
        return redirect(url_for("visit_report", report_id=report_id))

    @app.post("/visit-reports/<int:report_id>/delete")
    @login_required
    def visit_report_delete(report_id: int):
        with session_scope() as s:
            if not reports.delete(s, report_id):
                abort(404)
        flash("Report deleted.")
        return redirect(url_for("visit_reports"))

    @app.get("/visit-reports/<int:report_id>.pdf")
    @login_required
    def visit_report_pdf(report_id: int):
        with session_scope() as s:
            r = reports.get(s, report_id) or abort(404)
            content = document.build(s, reports.inputs_of(r), r["source"])
        kind = "attachment" if request.args.get("download") else "inline"
        # Same origin only, so the report's own page can show it in a frame. Every other page stays DENY.
        return Response(pdf.render(content), mimetype="application/pdf",
                        headers={"Content-Disposition": f"{kind}; filename={r['filename']}", "X-Frame-Options": "SAMEORIGIN"})
