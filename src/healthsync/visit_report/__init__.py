"""The clinician visit report: one builder behind the website, the app and Claude's make_visit_report.

- `reports.py`: the stored inputs (`visit_reports`), their checks and limits. Nothing else is kept.
- `facts.py`: the numbers, all from `healthsync.queries`.
- `document.py`: fixed rules that turn the numbers into a structured document (text, tables, charts).
- `pdf.py` and `charts.py`: the page layout and the chart drawing, with ReportLab.

The text is written by rules, never by an API call. Text a person or Claude supplies is shown as it
was given, marked as added.
"""
