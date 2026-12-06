"""Upload log, type detection, repeat uploads and the PDF loader end to end."""

import io
import shutil

import pytest
from sqlalchemy import select

from healthsync.db.models import HealthEvent, Upload, session_scope
from healthsync.uploads import detect_kind
from tests.test_web import PASS, _csrf, web  # noqa: F401  (fixture)

CLARITY = (
    b'"Index","Timestamp (YYYY-MM-DDThh:mm:ss)","Event Type","Event Subtype","Source Device ID","Glucose Value (mg/dL)","Carb Value (grams)"\n'
    b'"1","2026-09-07T08:00:10","EGV","","devA","100",""\n'
    b'"2","2026-09-07T08:10:30","Meal","","","","25"\n'
)
LABS = b"collected,test,analyte,value,units\n2026-07-09,Lipid panel,LDL,100,mg/dL\n"


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with monospaced text, enough for pdftotext -layout."""
    ops = ["BT", "/F1 7 Tf", "8 TL", "20 800 Td"]
    for line in lines:
        ops.append("(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 900 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


PDF_LINES = [
    "Mon, Sep 7, 2026",
    "  Time                 Device           Event                            Details",
    "",
    "  8:10 AM              CGM              Meal                             25 g \x95 Toast, banana, coffee                    --              120 mg/dL",
]


def _upload(client, data: bytes, name: str, kind: str = "auto"):
    return client.post(
        "/upload",
        data={"csrf": _csrf(client), "kind": kind, "file": (io.BytesIO(data), name)},
        content_type="multipart/form-data",
        follow_redirects=True,
    )


def _signed_in(client):
    client.post("/login", data={"passphrase": PASS})
    client.get("/upload")
    return client


def _log():
    with session_scope() as s:
        return [(u.kind, u.status, u.summary, u.error, u.filename) for u in s.scalars(select(Upload).order_by(Upload.id))]


def test_detect_kind():
    assert detect_kind(b"%PDF-1.7\n...") == "clarity_pdf"
    assert detect_kind(b"\xef\xbb\xbf" + CLARITY) == "clarity_csv"
    assert detect_kind(LABS) == "labs_csv"
    assert detect_kind(b"hello,world\n") is None


def test_upload_logged_and_shown_with_repeat_notice(web):  # noqa: F811
    _signed_in(web)
    r = _upload(web, CLARITY, "export.csv")
    assert b"1 new readings, 1 new events" in r.data
    r = _upload(web, CLARITY, "export.csv")
    assert b"Same file as the" in r.data and b"nothing new" in r.data
    log = _log()
    assert [(k, s) for k, s, *_ in log] == [("clarity_csv", "ok"), ("clarity_csv", "ok")]
    home = web.get("/").data
    assert b"<h2>Recent uploads and imports</h2>" in home and b"export.csv" in home and b"Clarity CSV export" in home


def test_wrong_type_rejected_and_logged(web):  # noqa: F811
    _signed_in(web)
    r = _upload(web, b"%PDF-1.4 fake", "report.pdf", kind="clarity_csv")
    assert b"looks like a Clarity PDF report, but Clarity CSV export was selected" in r.data
    r = _upload(web, LABS, "labs.csv", kind="clarity_csv")
    assert b"looks like a Lab results CSV" in r.data
    r = _upload(web, b"what,is,this\n", "mystery.csv")
    assert b"Could not tell what kind of file" in r.data
    statuses = [(k, s, f) for k, s, _, _, f in _log()]
    assert statuses == [("clarity_csv", "failed", "report.pdf"), ("clarity_csv", "failed", "labs.csv"), ("unknown", "failed", "mystery.csv")]
    assert b"failed" in web.get("/").data


def test_auto_detect_imports_labs(web):  # noqa: F811
    _signed_in(web)
    r = _upload(web, LABS, "labs.csv")
    assert b"Read 1 lab results: 1 new." in r.data
    assert _log()[0][:2] == ("labs_csv", "ok")


def test_broken_pdf_failure_is_logged(web):  # noqa: F811
    _signed_in(web)
    r = _upload(web, b"%PDF-1.4 not really a pdf", "broken.pdf")
    assert b"Import failed" in r.data
    kind, status, _, error, _ = _log()[0]
    assert (kind, status) == ("clarity_pdf", "failed") and error.startswith("Import failed")


def test_too_large_is_logged(web):  # noqa: F811
    _signed_in(web)
    web.application.config["MAX_CONTENT_LENGTH"] = 100
    r = _upload(web, CLARITY * 10, "big.csv")
    assert b"larger than the" in r.data
    assert _log()[0][1:2] == ("failed",)


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext (poppler-utils) not installed")
def test_pdf_upload_end_to_end(web):  # noqa: F811
    _signed_in(web)
    _upload(web, CLARITY, "export.csv")
    r = _upload(web, make_pdf(PDF_LINES), "report.pdf")
    assert b"1 meals in the report: 1 matched" in r.data, r.data
    with session_scope() as s:
        meal = s.scalars(select(HealthEvent).where(HealthEvent.kind == "meal")).one()
        assert meal.detail == "Toast, banana, coffee"
