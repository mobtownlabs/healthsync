"""Database schema.

Raw provider payloads are kept whole in `raw_records` so history can be re-parsed later
without calling the APIs again. Typed tables hold the values that get queried often.
"""

from contextlib import contextmanager
from datetime import date, datetime
from typing import Iterator

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from healthsync.config import get_settings


class Base(DeclarativeBase):
    pass


class RawRecord(Base):
    """One provider document (an Oura daily_sleep row, a Garmin daily summary, ...)."""

    __tablename__ = "raw_records"
    __table_args__ = (UniqueConstraint("source", "kind", "record_id", name="uq_raw_record"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(64))
    record_id: Mapped[str] = mapped_column(String(128))
    day: Mapped[date | None] = mapped_column(Date, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GlucoseReading(Base):
    """One CGM reading. `ts` is local wall-clock time as the device reports it."""

    __tablename__ = "glucose_readings"
    __table_args__ = (UniqueConstraint("device", "ts", name="uq_glucose_device_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    mg_dl: Mapped[float] = mapped_column(Float)
    device: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))
    flag: Mapped[str | None] = mapped_column(String(16))  # "low" or "high" when out of sensor range


class HealthEvent(Base):
    """Meals, activities and notes logged against the CGM.

    Imports treat two events of the same kind within two minutes as one (see db/dedupe.py).
    The unique (kind, ts) constraint is the backstop for exact repeats.
    """

    __tablename__ = "health_events"
    __table_args__ = (UniqueConstraint("kind", "ts", name="uq_event_kind_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    kind: Mapped[str] = mapped_column(String(32))
    subtype: Mapped[str | None] = mapped_column(String(64))
    carbs_g: Mapped[float | None] = mapped_column(Float)
    duration_min: Mapped[float | None] = mapped_column(Float)
    detail: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32))
    # Food groups for a meal ("tortilla chips", "eggs and toast"), set by meal_tags.py.
    # none_as_null: assigning None stores SQL NULL, not a JSON null, so "untagged" queries find it.
    food_tags: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class BloodPressure(Base):
    """One blood pressure reading (a cuff such as Garmin Index BPM, or a clinic visit)."""

    __tablename__ = "blood_pressure"
    __table_args__ = (UniqueConstraint("ts", name="uq_blood_pressure_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    systolic: Mapped[int] = mapped_column(Integer)
    diastolic: Mapped[int] = mapped_column(Integer)
    pulse: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    note: Mapped[str] = mapped_column(Text, default="")


class FoodGroup(Base):
    """Which broad group a specific food tag belongs to ("eggs and toast" -> "Egg dishes")."""

    __tablename__ = "food_groups"

    tag: Mapped[str] = mapped_column(String(100), primary_key=True)
    group_name: Mapped[str] = mapped_column(String(100))


class MedicationDose(Base):
    """`drug` holds the normalized name (queries.normalize_drug)."""

    __tablename__ = "medication_doses"
    __table_args__ = (UniqueConstraint("drug", "ts", name="uq_dose"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    drug: Mapped[str] = mapped_column(String(64))
    dose_mg: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32), default="manual")


class LabResult(Base):
    __tablename__ = "lab_results"
    __table_args__ = (UniqueConstraint("collected", "test", "analyte", name="uq_lab"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collected: Mapped[date] = mapped_column(Date, index=True)
    test: Mapped[str] = mapped_column(String(128))
    analyte: Mapped[str] = mapped_column(String(128))
    value: Mapped[str] = mapped_column(String(32))
    value_num: Mapped[float | None] = mapped_column(Float)
    units: Mapped[str] = mapped_column(String(32), default="")
    ref_range: Mapped[str] = mapped_column(String(64), default="")
    flag: Mapped[str | None] = mapped_column(String(8))
    ordering_doctor: Mapped[str] = mapped_column(String(128), default="")
    source: Mapped[str] = mapped_column(String(32), default="portal")


class OAuthClient(Base):
    """A client registered with the MCP server's OAuth endpoints (claude.ai, Claude Code)."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    info: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OAuthGrant(Base):
    """Pending authorizations, codes, access and refresh tokens. Secrets are stored hashed."""

    __tablename__ = "oauth_grants"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # pending, code, access, refresh
    client_id: Mapped[str] = mapped_column(String(128), index=True)
    data: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[float] = mapped_column(Float)


class Upload(Base):
    """Every upload attempt from the web page, successful or not."""

    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # clarity_csv, clarity_pdf, labs_csv or unknown
    filename: Mapped[str] = mapped_column(String(255), default="")
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16))  # ok or failed
    summary: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    s3_key: Mapped[str | None] = mapped_column(String(512))


class SyncState(Base):
    __tablename__ = "sync_state"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    cursor: Mapped[str | None] = mapped_column(String(64))


_engine: Engine | None = None


def get_engine(url: str | None = None) -> Engine:
    global _engine
    if url is not None:
        return create_engine(url, future=True)
    if _engine is None:
        _engine = create_engine(get_settings().database_url, future=True)
    return _engine


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    maker = sessionmaker(bind=engine or get_engine(), future=True)
    session = maker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
