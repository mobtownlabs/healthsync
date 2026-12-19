"""The Play uploader signs in with a key file when there is one, without gcloud."""

import importlib.util
import io
import json
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

spec = importlib.util.spec_from_file_location("play_upload", Path(__file__).parents[1] / "apps/app/store/play_upload.py")
play_upload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(play_upload)


@pytest.fixture
def key_file(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    path = tmp_path / "key.json"
    path.write_text(json.dumps({"type": "service_account", "client_email": "uploads@example.iam.gserviceaccount.com",
                                "private_key": pem, "token_uri": "https://oauth2.example.com/token"}))
    path.chmod(0o600)
    return path, key.public_key()


def test_a_key_file_is_exchanged_for_a_token(key_file, monkeypatch):
    path, public = key_file
    sent = {}

    def urlopen(req, timeout=None):
        sent["url"], sent["form"] = req.full_url, dict(x.split("=", 1) for x in req.data.decode().split("&"))
        return io.BytesIO(json.dumps({"access_token": "tok"}).encode())

    monkeypatch.setattr(play_upload.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(play_upload.subprocess, "run", lambda *a, **k: pytest.fail("gcloud must not be used"))
    monkeypatch.setenv("PLAY_KEY_FILE", str(path))
    assert play_upload.Play().token == "tok"
    assert sent["url"] == "https://oauth2.example.com/token"
    claims = jwt.decode(sent["form"]["assertion"], public, algorithms=["RS256"], audience="https://oauth2.example.com/token")
    assert claims["iss"] == "uploads@example.iam.gserviceaccount.com" and claims["scope"] == play_upload.SCOPE
    assert 0 < claims["exp"] - time.time() <= 3600


def test_a_key_others_can_read_is_refused(key_file, monkeypatch):
    path, _ = key_file
    path.chmod(0o644)
    monkeypatch.setenv("PLAY_KEY_FILE", str(path))
    with pytest.raises(SystemExit, match="chmod 600"):
        play_upload.Play()
