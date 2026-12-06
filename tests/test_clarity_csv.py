import csv
import io

from sqlalchemy import func, select

from healthsync.collectors import clarity_csv
from healthsync.db.models import Base, GlucoseReading, HealthEvent, get_engine, session_scope

HEADER = [
    "Index",
    "Timestamp (YYYY-MM-DDThh:mm:ss)",
    "Event Type",
    "Event Subtype",
    "Patient Info",
    "Device Info",
    "Source Device ID",
    "Glucose Value (mg/dL)",
    "Insulin Value (u)",
    "Carb Value (grams)",
    "Duration (hh:mm:ss)",
    "Glucose Rate of Change (mg/dL/min)",
    "Transmitter Time (Long Integer)",
]


def _sample() -> str:
    rows = [
        ["1", "", "FirstName", "", "Test", "", "", "", "", "", "", "", ""],
        ["2", "", "Device", "", "", "Stelo", "android Stelo", "", "", "", "", "", ""],
        ["3", "2026-09-07T00:04:46", "EGV", "", "", "", "android Stelo", "104", "", "", "", "", ""],
        ["4", "2026-09-07T00:09:46", "EGV", "", "", "", "android Stelo", "Low", "", "", "", "", ""],
        ["5", "2026-09-07T09:30:00", "Meal", "", "", "", "", "", "", "26", "", "", ""],
        ["6", "2026-09-07T11:43:00", "Activity", "", "", "", "", "", "", "", "00:19:00", "", ""],
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADER)
    writer.writerows(rows)
    return buf.getvalue()


def test_parse_rows():
    parsed = clarity_csv.parse_rows(csv.DictReader(io.StringIO(_sample())))
    assert len(parsed.readings) == 2
    assert parsed.readings[0]["mg_dl"] == 104
    assert parsed.readings[1]["flag"] == "low"
    kinds = {e["kind"] for e in parsed.events}
    assert kinds == {"meal", "activity"}
    activity = next(e for e in parsed.events if e["kind"] == "activity")
    assert activity["duration_min"] == 19


def test_load_is_idempotent(tmp_path):
    path = tmp_path / "export.csv"
    path.write_text(_sample())
    from healthsync.db.models import User
    from healthsync.tenancy import as_user

    engine = get_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(engine)
    with session_scope(engine) as session:
        session.add(User(id=1, email="a@example.com", password_hash="!", name="", is_admin=False))
    with as_user(1):
        for _ in range(2):
            with session_scope(engine) as session:
                clarity_csv.load(path, session)
        with session_scope(engine) as session:
            assert session.scalar(select(func.count()).select_from(GlucoseReading)) == 2
            assert session.scalar(select(func.count()).select_from(HealthEvent)) == 2
