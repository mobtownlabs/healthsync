import pytest

from healthsync import config
from healthsync.db import models
from healthsync.security import hash_passphrase

TEST_EMAIL = "owner@example.com"
TEST_PASSWORD = "a long test passphrase"


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh SQLite database and settings for each test."""
    monkeypatch.setenv("HEALTHSYNC_DATABASE_URL", f"sqlite:///{tmp_path}/t.sqlite")
    monkeypatch.setenv("HEALTHSYNC_PUBLIC_URL", "https://health.test")
    monkeypatch.setenv("HEALTHSYNC_TOKEN_DIR", str(tmp_path / "tokens"))
    config.get_settings.cache_clear()
    models._engine = None
    models.Base.metadata.create_all(models.get_engine())
    from healthsync import tenancy
    from healthsync.security import hash_passphrase

    with models.session_scope() as s:
        s.add(models.User(id=1, email="owner@example.com", password_hash=hash_passphrase(TEST_PASSWORD), name="Test Owner",
                          role="owner", timezone="UTC"))
    tenancy._profile_cache.clear()
    with tenancy.as_user(1):
        yield
    models._engine = None
    config.get_settings.cache_clear()


@pytest.fixture
def web(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_OWNER_PASSPHRASE_HASH", hash_passphrase(TEST_PASSWORD))
    monkeypatch.setenv("HEALTHSYNC_SECRET_KEY", "test")
    config.get_settings.cache_clear()
    from healthsync.security import throttle
    from healthsync.web.app import create_app

    throttle.failures.clear()
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def set_profile(**fields):
    """Change the test user's profile (sex, birth_date, drug_aliases, ...)."""
    from healthsync import tenancy

    with models.session_scope() as s:
        user = s.get(models.User, 1)
        for k, v in fields.items():
            setattr(user, k, v)
    tenancy._profile_cache.clear()


@pytest.fixture(autouse=True)
def _no_background_sync(monkeypatch):
    """Connecting a source starts its first sync on a thread (jobs.start_first_sync). Tests never
    reach Oura or Garmin that way; tests of it replace jobs._background themselves."""
    from healthsync import jobs

    monkeypatch.setattr(jobs, "_background", lambda fn: None)
