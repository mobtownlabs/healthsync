"""Database schema.

Raw provider payloads are kept whole in `raw_records` so history can be re-parsed later
without calling the APIs again. Typed tables hold the values that get queried often.
"""

from contextlib import contextmanager
from datetime import date, datetime
from typing import Iterator

import sqlalchemy as sa
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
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


class User(Base):
    """One person. Their health data, tokens and Claude connection are all keyed to this row."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)  # stored lowercase
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(128), default="")
    # owner, admin or member (accounts.ROLES). Owners manage roles; admins manage invites and members.
    role: Mapped[str] = mapped_column(String(16), default="member")
    # Set when an owner or admin makes the account dormant: no sign-in, no sync, no Claude access.
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Profile, used for personal healthy ranges and display.
    sex: Mapped[str] = mapped_column(String(16), default="")
    birth_date: Mapped[str] = mapped_column(String(10), default="")
    height_cm: Mapped[float] = mapped_column(Float, default=0.0)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    medications: Mapped[str] = mapped_column(Text, default="")
    drug_aliases: Mapped[str] = mapped_column(Text, default="")
    # When the person accepted the disclaimer at sign-up (healthsync.legal). Null for accounts made before it.
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the first sign-in setup walkthrough was finished or skipped, and when its Home card was dismissed.
    setup_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    setup_card_hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Passkeys (healthsync.passkeys). When false, the password is refused at sign-in; a passkey or the
    # emailed reset link is the way in. "Not now" on the passkey offer hides it for 30 days.
    password_signin: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa.true())
    passkey_offer_hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The WebAuthn user handle, base64url of 32 random bytes, made on first registration.
    passkey_handle: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Raised to end every other browser session (a reset, the password switch, admin changes).
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    @property
    def is_admin(self) -> bool:
        """Owners and admins can open the Admin page."""
        return self.role in ("owner", "admin")

    @is_admin.setter
    def is_admin(self, value: bool) -> None:
        if value and self.role not in ("owner", "admin"):
            self.role = "admin"
        elif not value:
            self.role = "member"

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def dormant(self) -> bool:
        return self.disabled_at is not None
    terms_version: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AccountEvent(Base):
    """Who did what to which account, from the Admin page: role changes, dormant and
    reactivated, deleted, reset links. The email is copied so the record survives deletion."""

    __tablename__ = "account_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    target_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    target_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(String(255), default="")


class Invite(Base):
    """A one-time sign-up invitation. Only the hash of the token is stored."""

    __tablename__ = "invites"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[float] = mapped_column(Float)
    used_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class PasswordReset(Base):
    """A one-time password reset link. Only the hash of the token is stored."""

    __tablename__ = "password_resets"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[float] = mapped_column(Float)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    # An admin may have seen the link (it was shown to copy), so it must set a new password and is
    # never proof that the person is who they say.
    shown_to_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa.false())


class UserOwned:
    """Mixin for every table of personal data. Queries are filtered to the signed-in user
    automatically (healthsync.tenancy), and new rows are stamped with that user."""

    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)


class RawRecord(UserOwned, Base):
    """One provider document (an Oura daily_sleep row, a Garmin daily summary, ...)."""

    __tablename__ = "raw_records"
    __table_args__ = (UniqueConstraint("user_id", "source", "kind", "record_id", name="uq_raw_record"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(64))
    record_id: Mapped[str] = mapped_column(String(128))
    day: Mapped[date | None] = mapped_column(Date, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GlucoseReading(UserOwned, Base):
    """One CGM reading. `ts` is local wall-clock time as the device reports it."""

    __tablename__ = "glucose_readings"
    __table_args__ = (UniqueConstraint("user_id", "device", "ts", name="uq_glucose_device_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    mg_dl: Mapped[float] = mapped_column(Float)
    device: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))
    flag: Mapped[str | None] = mapped_column(String(16))  # "low" or "high" when out of sensor range


class HealthEvent(UserOwned, Base):
    """Meals, activities and notes logged against the CGM.

    Imports treat two events of the same kind within two minutes as one (see db/dedupe.py).
    The unique (kind, ts) constraint is the backstop for exact repeats.
    """

    __tablename__ = "health_events"
    __table_args__ = (UniqueConstraint("user_id", "kind", "ts", name="uq_event_kind_ts"),)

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
    # Nutrition estimated from the description by meal_tags.estimate_nutrition. Estimates, not
    # measurements; a carb count the user logged (carbs_g) takes precedence over est_carbs_g.
    est_kcal: Mapped[float | None] = mapped_column(Float, nullable=True)
    est_carbs_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    est_protein_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    est_fat_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    est_fiber_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The same estimate food by food: [{"food", "amount", "kcal", "carbs_g", "protein_g", "fat_g",
    # "fiber_g"}]. The est_ columns are its sums. Meals estimated before migration 0014 have none.
    est_foods: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class BloodPressure(UserOwned, Base):
    """One blood pressure reading (a cuff such as Garmin Index BPM, or a clinic visit)."""

    __tablename__ = "blood_pressure"
    __table_args__ = (UniqueConstraint("user_id", "ts", name="uq_blood_pressure_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    systolic: Mapped[int] = mapped_column(Integer)
    diastolic: Mapped[int] = mapped_column(Integer)
    pulse: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    note: Mapped[str] = mapped_column(Text, default="")


class PhoneSample(UserOwned, Base):
    """One sample sent by the healthsync app from Apple Health or Health Connect (healthsync.ingest).

    Values are stored in the app's units (see ingest.TYPES): mg/dL, lb, kcal, metres, ms, bpm, %.
    `start_ts` and `end_ts` are local wall-clock time. `day` is the local day the sample counts
    toward (the day a sleep session ends, otherwise the day it starts). `external_id` is the
    platform's own id (a HealthKit UUID or a Health Connect record id), so a re-send is ignored.
    Glucose and blood pressure are also copied into glucose_readings and blood_pressure."""

    __tablename__ = "phone_samples"
    __table_args__ = (UniqueConstraint("user_id", "platform", "external_id", name="uq_phone_sample"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(16))  # apple_health or health_connect
    external_id: Mapped[str] = mapped_column(String(128))
    type: Mapped[str] = mapped_column(String(32), index=True)
    start_ts: Mapped[datetime] = mapped_column(DateTime)
    end_ts: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="")
    # Several values (blood pressure, workout, nutrition) or sleep stages, already converted.
    detail: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    source_app: Mapped[str] = mapped_column(String(128), default="")
    device: Mapped[str] = mapped_column(String(128), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FoodGroup(UserOwned, Base):
    """Which broad group a specific food tag belongs to ("eggs and toast" -> "Egg dishes")."""

    __tablename__ = "food_groups"
    __table_args__ = (UniqueConstraint("user_id", "tag", name="uq_food_group"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tag: Mapped[str] = mapped_column(String(100))
    group_name: Mapped[str] = mapped_column(String(100))


class HiddenMeal(UserOwned, Base):
    """A meal the person asked not to be suggested again (saved_meals.hide), by its foods' key."""

    __tablename__ = "hidden_meals"
    __table_args__ = (UniqueConstraint("user_id", "meal_key", name="uq_hidden_meal"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meal_key: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiUsage(UserOwned, Base):
    """Calls to Claude (ai.py) per person, day and task, with their tokens. Counts only, never content."""

    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("user_id", "day", "task", name="uq_ai_usage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    task: Mapped[str] = mapped_column(String(16))
    calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)


class MedicationDose(UserOwned, Base):
    """`drug` holds the normalized name (queries.normalize_drug)."""

    __tablename__ = "medication_doses"
    __table_args__ = (UniqueConstraint("user_id", "drug", "ts", name="uq_dose"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    drug: Mapped[str] = mapped_column(String(64))
    dose_mg: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32), default="manual")


class MedicationSchedule(UserOwned, Base):
    """When a drug is taken, for the countdown and reminders (healthsync.schedules).

    `drug` is the normalized name (queries.normalize_drug), one schedule per drug. `pattern` is
    daily, every_n_days (with `every_n_days`) or weekly (with `weekday`, 0 is Monday), each at
    `time_of_day` (HH:MM) in the person's time zone. The next due time counts from the last logged
    dose. Reminders: a heads-up `remind_before` minutes ahead (a list such as [60, 720]), one
    nudge `overdue_after_hours` after the due time (null for none), and the drug's name in the
    notification text only when `show_name` is true."""

    __tablename__ = "medication_schedules"
    __table_args__ = (UniqueConstraint("user_id", "drug", name="uq_medication_schedule"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drug: Mapped[str] = mapped_column(String(64))
    pattern: Mapped[str] = mapped_column(String(16))  # daily, every_n_days or weekly
    every_n_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0 Monday to 6 Sunday
    time_of_day: Mapped[str] = mapped_column(String(5))  # HH:MM, local
    dose_mg: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    remind_before: Mapped[list] = mapped_column(JSON, default=list)  # minutes before the due time
    overdue_after_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    show_name: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LabResult(UserOwned, Base):
    __tablename__ = "lab_results"
    __table_args__ = (UniqueConstraint("user_id", "collected", "test", "analyte", name="uq_lab"),)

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


class VisitReport(UserOwned, Base):
    """What a person asked for in a clinician visit report (healthsync.visit_report): the visit, the
    period and their own words. Only these inputs are kept. The report and its PDF are made from the
    current data each time, and never stored."""

    __tablename__ = "visit_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_kind: Mapped[str] = mapped_column(String(60))
    visit_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    questions: Mapped[list] = mapped_column(JSON, default=list)  # [{"topic", "text"}]
    symptoms: Mapped[str] = mapped_column(Text, default="")
    goals: Mapped[str] = mapped_column(Text, default="")
    labs_to_request: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")  # supplied, usually by Claude
    findings: Mapped[list] = mapped_column(JSON, default=list)  # supplied, [{"section", "text"}]
    source: Mapped[str] = mapped_column(String(16), default="web")  # web, app or mcp
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Passkey(UserOwned, Base):
    """One passkey (WebAuthn credential) of a person. Only the public key is kept."""

    __tablename__ = "passkeys"
    __table_args__ = (UniqueConstraint("user_id", "credential_id", name="uq_passkey_credential"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    credential_id: Mapped[str] = mapped_column(String(1400), index=True)  # base64url, up to 1364 characters
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list] = mapped_column(JSON, default=list)
    name: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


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


class Upload(UserOwned, Base):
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


class SyncState(UserOwned, Base):
    __tablename__ = "sync_state"
    __table_args__ = (UniqueConstraint("user_id", "source", name="uq_sync_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    cursor: Mapped[str | None] = mapped_column(String(64))


_engine: Engine | None = None


def get_engine(url: str | None = None) -> Engine:
    global _engine
    if url is not None:
        from healthsync import tenancy

        tenancy.install()
        return create_engine(url, future=True)
    if _engine is None:
        from healthsync import tenancy

        tenancy.install()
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
