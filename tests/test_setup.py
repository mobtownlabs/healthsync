"""The first sign-in checklist reads real state, and the migration spares existing accounts."""

import time

import sqlalchemy as sa

from healthsync import config, connections, setup, tenancy
from healthsync.db.migrate import upgrade
from healthsync.db.models import OAuthGrant, SyncState, Upload, User, session_scope


def _done(uid=1):
    with session_scope() as s:
        return {i["key"]: i["done"] for i in setup.status(s, uid)["items"]}


def test_items_follow_real_state(db):
    with session_scope() as s:
        st = setup.status(s, 1)
    assert [i["key"] for i in st["items"]] == ["profile", "source", "phone", "claude"]
    assert [i["title"] for i in st["items"]] == ["About you", "Connect a data source", "Phone health data", "Use it in Claude"]
    assert [i["link"] for i in st["items"]] == ["setup/profile", "setup/source", "setup/phone", "setup/claude"]
    assert not any(i["done"] for i in st["items"]) and st["done"] is False and st["card_hidden"] is False


def test_profile_done_needs_sex_birth_date_and_height(db):
    def put(**f):
        with session_scope() as s:
            u = s.get(User, 1)
            u.sex, u.birth_date, u.height_cm = f.get("sex", ""), f.get("birth", ""), f.get("height", 0.0)

    put(sex="female", birth="1990-01-02")
    assert _done()["profile"] is False
    put(sex="female", height=170.0)
    assert _done()["profile"] is False
    put(sex="female", birth="1990-01-02", height=170.0)
    assert _done()["profile"] is True


def test_source_done_by_connection_or_clarity_upload(db):
    assert _done()["source"] is False
    tenancy.user_token_store(1).save("garmin_connect", {"tokens": "x"})
    assert _done()["source"] is False  # blood pressure alone is not a data source
    tenancy.user_token_store(1).save("oura", {"access_token": "made-up"})
    assert _done()["source"] is True


def test_source_done_by_libre(db):
    assert _done()["source"] is False
    tenancy.user_token_store(1).save("libre", {"token": "made-up"})
    assert _done()["source"] is True


def test_source_done_by_clarity_upload(db):
    with session_scope() as s:
        s.add(Upload(kind="clarity_csv", status="failed"))
    assert _done()["source"] is False
    with session_scope() as s:
        s.add(Upload(kind="clarity_pdf", status="ok"))
    assert _done()["source"] is True


def test_phone_done_after_a_batch(db):
    assert _done()["phone"] is False
    with session_scope() as s:
        s.add(SyncState(source="oura"))
    assert _done()["phone"] is False
    with session_scope() as s:
        s.add(SyncState(source="health_connect"))
    assert _done()["phone"] is True


def test_claude_done_with_a_live_sign_in(db):
    def grant(h, client, expires):
        with session_scope() as s:
            s.add(OAuthGrant(token_hash=h * 64, kind="refresh", client_id=client, data={"user_id": 1}, expires_at=expires))

    grant("a", "healthsync-app", time.time() + 999)
    grant("b", "claude", time.time() - 5)
    assert _done()["claude"] is False
    grant("c", "claude", time.time() + 999)
    assert _done()["claude"] is True


def test_mark_is_one_way(db):
    setup.mark(1, done=True)
    with session_scope() as s:
        first = s.get(User, 1).setup_done_at
    assert first is not None
    setup.mark(1, done=True)
    setup.mark(1, card_hidden=True)
    with session_scope() as s:
        u = s.get(User, 1)
        assert u.setup_done_at == first and u.setup_card_hidden_at is not None
        assert setup.status(s, 1)["done"] and setup.status(s, 1)["card_hidden"]


def test_setup_survives_a_token_store_failure(db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(connections, "connected_sources", boom)
    assert _done()["source"] is False


def test_token_store_failure_is_logged_without_details(db, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("secret-ish detail")

    monkeypatch.setattr(connections, "connected_sources", boom)
    with caplog.at_level("WARNING", logger="healthsync.setup"):
        _done()
    warned = [r for r in caplog.records if r.name == "healthsync.setup" and r.levelname == "WARNING"]
    assert warned and "secret-ish detail" not in caplog.text and not any(r.exc_info for r in warned)


def test_mark_ignores_a_missing_user(db):
    setup.mark(999, done=True, card_hidden=True)  # no error, nothing to mark
    with session_scope() as s:
        assert s.get(User, 999) is None


def test_migration_marks_existing_users_done(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/m.sqlite"
    monkeypatch.setenv("HEALTHSYNC_DATABASE_URL", url)
    config.get_settings.cache_clear()
    upgrade(url, "0014")
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        cols = [c["name"] for c in sa.inspect(conn).get_columns("users") if not c["nullable"] and c["default"] is None]
        values = {"id": 1, "email": "old@example.com", "password_hash": "x", "created_at": "2026-01-01 00:00:00"}
        values = {c: values.get(c, "" if c != "height_cm" else 0) for c in cols}
        conn.execute(sa.text(f"INSERT INTO users ({', '.join(values)}) VALUES ({', '.join(':' + c for c in values)})"), values)
    upgrade(url)
    with engine.connect() as conn:
        row = conn.execute(sa.text("SELECT setup_done_at, setup_card_hidden_at FROM users WHERE id = 1")).one()
    engine.dispose()
    assert row[0] is not None and row[1] is None
