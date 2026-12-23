"""One user's data must never reach another user, and nothing personal is readable with no user."""

from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from healthsync import accounts, sql_sandbox, tenancy
from healthsync.db import models
from healthsync.db.models import GlucoseReading, LabResult, SyncState


@pytest.fixture
def two_users(db):
    """User 1 (from the db fixture) and user 2, each with one glucose reading and one lab."""
    with tenancy.unscoped():
        with models.session_scope() as s:
            s.add(models.User(id=2, email="other@example.com", password_hash="!", name="Other"))
    for uid, mg in ((1, 101.0), (2, 202.0)):
        with tenancy.as_user(uid), models.session_scope() as s:
            s.add(GlucoseReading(ts=datetime(2026, 1, 1, 8), mg_dl=mg, device="d", source="test"))
            s.add(LabResult(collected=date(2026, 1, 1), test="Panel", analyte="Glucose", value=str(mg), value_num=mg))
            s.add(SyncState(source="oura"))


def test_queries_see_only_the_current_user(two_users):
    for uid, mg in ((1, 101.0), (2, 202.0)):
        with tenancy.as_user(uid), models.session_scope() as s:
            assert [r.mg_dl for r in s.scalars(select(GlucoseReading))] == [mg]
            assert s.scalar(select(func.count()).select_from(LabResult)) == 1
            assert s.scalar(select(func.count()).select_from(SyncState)) == 1


def test_rows_are_stamped_with_the_current_user(two_users):
    with tenancy.unscoped(), models.session_scope() as s:
        owners = sorted((r.user_id, r.mg_dl) for r in s.scalars(select(GlucoseReading)))
    assert owners == [(1, 101.0), (2, 202.0)]


def test_same_key_for_two_users_does_not_collide(two_users):
    # Both users hold a reading at the same device and time, which the unique key allows.
    with tenancy.unscoped(), models.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GlucoseReading)) == 2


def test_no_user_means_no_data(two_users):
    token = tenancy._current.set(None)
    try:
        with pytest.raises(tenancy.NoUser), models.session_scope() as s:
            s.scalars(select(GlucoseReading)).all()
        with pytest.raises(tenancy.NoUser):
            tenancy.owned([{"a": 1}])
    finally:
        tenancy._current.reset(token)


def test_updates_and_deletes_are_scoped(two_users):
    from sqlalchemy import delete

    with tenancy.as_user(2), models.session_scope() as s:
        s.execute(delete(GlucoseReading))
    with tenancy.unscoped(), models.session_scope() as s:
        assert [r.user_id for r in s.scalars(select(GlucoseReading))] == [1]


def test_run_sql_is_limited_to_the_user(two_users):
    engine = models.get_engine()
    out = sql_sandbox.run(engine, 2, "select mg_dl from glucose_readings")
    assert out["rows"] == [{"mg_dl": 202.0}]
    for q in ("select * from users", "select * from oauth_grants", "select * from main.glucose_readings",
              "select * from sqlite_master", "select * from invites", "select * from passkeys", "delete from glucose_readings"):
        assert "error" in sql_sandbox.run(engine, 2, q), q
    assert "off limits" in sql_sandbox.run(engine, 2, "select * from passkeys")["error"]


def test_token_store_is_per_user(two_users):
    tenancy.user_token_store(1).save("oura", {"access_token": "one"})
    assert tenancy.user_token_store(2).load("oura") is None
    assert tenancy.user_token_store(1).load("oura") == {"access_token": "one"}


def test_authenticate(two_users):
    from tests.conftest import TEST_EMAIL, TEST_PASSWORD

    assert accounts.authenticate(TEST_EMAIL.upper(), TEST_PASSWORD).id == 1
    assert accounts.authenticate(TEST_EMAIL, "wrong password here") is None
    assert accounts.authenticate("nobody@example.com", TEST_PASSWORD) is None
    # A disabled password hash ("!") never signs in.
    assert accounts.authenticate("other@example.com", "!") is None


def test_create_user_rules(two_users):
    with pytest.raises(accounts.AccountError):
        accounts.create("short@example.com", "too short")
    with pytest.raises(accounts.AccountError):
        accounts.create("Other@Example.com", "a perfectly long password")
    user = accounts.create("New@Example.com", "a perfectly long password", name="New")
    assert user.email == "new@example.com" and not user.is_admin


def test_other_query_shapes_are_scoped(two_users):
    from sqlalchemy import exists

    with tenancy.as_user(1), models.session_scope() as s:
        assert s.scalar(select(func.max(GlucoseReading.mg_dl))) == 101.0
        sub = select(GlucoseReading.mg_dl).subquery()
        assert s.scalar(select(func.sum(sub.c.mg_dl))) == 101.0
        assert s.scalar(select(exists().where(GlucoseReading.mg_dl == 202.0))) is False
        joined = s.execute(select(LabResult.value_num, GlucoseReading.mg_dl).join(
            GlucoseReading, GlucoseReading.mg_dl == LabResult.value_num, isouter=True)).all()
        assert joined == [(101.0, 101.0)]
