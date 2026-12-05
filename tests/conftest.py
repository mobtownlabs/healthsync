import pytest

from healthsync import config
from healthsync.db import models


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh SQLite database and settings for each test."""
    monkeypatch.setenv("HEALTHSYNC_DATABASE_URL", f"sqlite:///{tmp_path}/t.sqlite")
    monkeypatch.setenv("HEALTHSYNC_PUBLIC_URL", "https://health.test")
    monkeypatch.setenv("HEALTHSYNC_TOKEN_DIR", str(tmp_path / "tokens"))
    config.get_settings.cache_clear()
    models._engine = None
    models.Base.metadata.create_all(models.get_engine())
    yield
    models._engine = None
    config.get_settings.cache_clear()
