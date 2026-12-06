import pytest

from healthsync import config
from healthsync.db import models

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
                          is_admin=True, timezone="UTC"))
    tenancy._profile_cache.clear()
    with tenancy.as_user(1):
        yield
    models._engine = None
    config.get_settings.cache_clear()


def set_profile(**fields):
    """Change the test user's profile (sex, birth_date, drug_aliases, ...)."""
    from healthsync import tenancy

    with models.session_scope() as s:
        user = s.get(models.User, 1)
        for k, v in fields.items():
            setattr(user, k, v)
    tenancy._profile_cache.clear()
