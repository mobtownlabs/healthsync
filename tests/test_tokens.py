import time

from healthsync.collectors import oura
from healthsync.store.tokens import FileTokenStore


def test_file_token_store_roundtrip(tmp_path):
    store = FileTokenStore(tmp_path / "tokens")
    assert store.load("oura") is None
    store.save("oura", {"access_token": "a", "refresh_token": "r"})
    assert store.load("oura")["refresh_token"] == "r"


def test_refresh_saves_new_refresh_token(tmp_path, monkeypatch):
    store = FileTokenStore(tmp_path / "tokens")
    store.save("oura", {"access_token": "old", "refresh_token": "r1", "expires_at": 0})

    def fake_token_request(data):
        assert data["refresh_token"] == "r1"
        return {"access_token": "new", "refresh_token": "r2", "expires_at": time.time() + 3600}

    monkeypatch.setattr(oura, "_token_request", fake_token_request)
    assert oura.access_token(store) == "new"
    assert store.load("oura")["refresh_token"] == "r2"
    # A second call uses the cached token without refreshing.
    monkeypatch.setattr(oura, "_token_request", lambda data: (_ for _ in ()).throw(AssertionError))
    assert oura.access_token(store) == "new"
