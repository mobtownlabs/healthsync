"""Alembic: a fresh database matches the models, and a pre-Alembic database is cleaned up."""

from datetime import date, datetime

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from healthsync import config
from healthsync.db.migrate import upgrade
from healthsync.db.models import Base


def _url(tmp_path, monkeypatch, name="m.sqlite"):
    url = f"sqlite:///{tmp_path}/{name}"
    monkeypatch.setenv("HEALTHSYNC_DATABASE_URL", url)
    config.get_settings.cache_clear()
    return url


def test_fresh_database_matches_models(tmp_path, monkeypatch):
    url = _url(tmp_path, monkeypatch)
    upgrade(url)
    engine = sa.create_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diffs == []


def test_legacy_database_is_stamped_and_deduplicated(tmp_path, monkeypatch):
    url = _url(tmp_path, monkeypatch, "legacy.sqlite")
    monkeypatch.setenv("HEALTHSYNC_DRUG_ALIASES", "brandmed=examplemed")
    monkeypatch.setenv("HEALTHSYNC_ADMIN_EMAIL", "Owner@Example.com")
    config.get_settings.cache_clear()
    upgrade(url, "0001")
    engine = sa.create_engine(url)
    t = datetime(2026, 9, 7, 8, 10, 30)
    with engine.begin() as conn:
        conn.execute(sa.text("DROP TABLE alembic_version"))  # as create_all would have left it
        conn.execute(
            sa.text("INSERT INTO health_events (ts, kind, detail, source, carbs_g) VALUES (:ts, 'meal', :d, 'clarity_csv', :c)"),
            [
                {"ts": t, "d": "Toast, banana, coffee", "c": 25},
                {"ts": t, "d": "", "c": None},  # the CSV re-upload duplicate
                {"ts": datetime(2026, 9, 7, 13, 0), "d": "", "c": 40},
            ],
        )
        conn.execute(
            sa.text("INSERT INTO medication_doses (ts, drug, dose_mg, note, source) VALUES (:ts, :drug, 5, '', 'web')"),
            [{"ts": datetime(2026, 12, 1, 8, 0), "drug": "ExampleMed"}, {"ts": datetime(2026, 12, 1, 9, 0), "drug": "brandmed"}],
        )
        conn.execute(
            sa.text("INSERT INTO glucose_readings (ts, mg_dl, device, source) VALUES (:ts, 100, :dev, :src)"),
            [
                {"ts": datetime(2026, 9, 7, 8, 0), "dev": "devA", "src": "clarity_csv"},
                {"ts": datetime(2026, 9, 7, 8, 1), "dev": "phone", "src": "health_connect"},
                {"ts": datetime(2026, 9, 7, 8, 5), "dev": "devA", "src": "clarity_csv"},
            ],
        )
        conn.execute(
            sa.text("INSERT INTO raw_records (source, kind, record_id, day, payload) VALUES ('garmin', 'weight_range', 'weight_range:2026-01-02', :day, :p)"),
            {
                "day": date(2026, 1, 2),
                "p": '{"summaryDate": "2026-01-02", "numOfWeightEntries": 2, "latestWeight": {"samplePk": 2, "calendarDate": "2026-01-02", "weight": 80000.0},'
                ' "allWeightMetrics": [{"samplePk": 1, "calendarDate": "2026-01-02", "weight": 80400.0}, {"samplePk": 2, "calendarDate": "2026-01-02", "weight": 80000.0}]}',
            },
        )

    from healthsync.db import dedupe

    with engine.connect() as conn:
        report = dedupe.summarize(dedupe.plan_database(conn, {"brandmed": "examplemed"}))
    assert report["health_events_removed"] == 1
    assert report["medication_doses_removed"] == 1
    assert report["glucose_readings_removed"] == 1
    assert report["garmin_weigh_ins_after_split"] == 2

    assert "stamped" in upgrade(url)
    with engine.connect() as conn:
        meals = conn.execute(sa.text("SELECT detail, carbs_g FROM health_events ORDER BY ts")).all()
        doses = conn.execute(sa.text("SELECT drug FROM medication_doses")).all()
        glucose = conn.execute(sa.text("SELECT source FROM glucose_readings")).all()
        weights = conn.execute(sa.text("SELECT record_id FROM raw_records ORDER BY record_id")).all()
        tables = sa.inspect(conn).get_table_names()
        owners = conn.execute(sa.text("SELECT email, role FROM users")).all()
    engine.dispose()
    assert owners == [("owner@example.com", "owner")]  # the first admin becomes the owner (0010)
    assert meals == [("Toast, banana, coffee", 25.0), ("", 40.0)]
    assert doses == [("examplemed",)]
    assert sorted(g[0] for g in glucose) == ["clarity_csv", "clarity_csv"]
    assert weights == [("weight_range:1",), ("weight_range:2",)]
    assert "uploads" in tables
    assert "Database at head" in upgrade(url)  # running again is a no-op
