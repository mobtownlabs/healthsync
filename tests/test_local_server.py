"""scripts/local_server.py, the website, the API and sign-in on one local address for development."""

import importlib.util
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import httpx
import pytest

from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.test_api import APP_CLIENT_ID, SCOPE, _pkce

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "local_server.py"
WEB_APP = "http://localhost:8090"  # where Expo serves the app in development


@pytest.fixture
def module():
    spec = importlib.util.spec_from_file_location("local_server", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def base(db, tmp_path, monkeypatch):
    """The script, running as a person would start it, on a made-up account."""
    monkeypatch.delenv("HEALTHSYNC_PUBLIC_URL")
    from healthsync import accounts

    accounts.hide_passkey_offer(1)  # so the password sign-in goes straight back to the app
    port = _free_port()
    log = (tmp_path / "log").open("w+")
    proc = subprocess.Popen([sys.executable, str(SCRIPT), "--port", str(port)], cwd=tmp_path, stdout=log, stderr=log)
    url = f"http://localhost:{port}"
    try:
        for _ in range(120):
            assert proc.poll() is None, (tmp_path / "log").read_text()
            if f"Ready on {url}" in (tmp_path / "log").read_text():
                break
            time.sleep(0.25)
        yield url
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(20)
        log.close()


def test_sign_in_and_api_on_one_address(base):
    with httpx.Client(base_url=base, timeout=30, headers={"Origin": WEB_APP}) as c:
        config = c.get("/api/v1/auth/config").json()
        assert config["authorization_endpoint"] == f"{base}/authorize" and config["resource"] == f"{base}/api/v1"
        verifier, challenge = _pkce()
        r = c.get(config["authorization_endpoint"], params={
            "response_type": "code", "client_id": APP_CLIENT_ID, "redirect_uri": f"{WEB_APP}/auth/callback", "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "st8", "scope": SCOPE, "resource": config["resource"]})
        login = r.headers["location"]
        assert login.startswith(f"{base}/mcp-login?")
        r = c.post(login, data={"email": TEST_EMAIL, "password": TEST_PASSWORD})
        assert r.headers["location"].startswith(f"{WEB_APP}/auth/callback?")
        code = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["code"][0]
        r = c.post(config["token_endpoint"], data={"grant_type": "authorization_code", "code": code, "client_id": APP_CLIENT_ID,
                                                   "redirect_uri": f"{WEB_APP}/auth/callback", "code_verifier": verifier})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"], r.text  # the app's page may read it
        me = c.get("/api/v1/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
        assert me.json()["email"] == TEST_EMAIL
        assert c.get("/login").status_code == 200  # the website is there too


def test_paths_are_split_as_caddy_does(module):
    paths = module.mcp_paths()
    for path in ("/authorize", "/mcp-login", "/token", "/revoke", "/mcp", "/mcp/x", "/.well-known/oauth-authorization-server"):
        assert module.is_mcp(path, paths), path
    for path in ("/", "/api/v1/me", "/login", "/mcpx", "/oauth/oura/callback"):
        assert not module.is_mcp(path, paths), path


@pytest.mark.parametrize("name, value", [("HEALTHSYNC_PUBLIC_URL", "https://health.example.com"), ("HEALTHSYNC_TOKEN_STORE", "ssm")])
def test_refuses_a_real_servers_settings(db, monkeypatch, name, value):
    monkeypatch.setenv("HEALTHSYNC_PUBLIC_URL", "http://localhost:8080")
    monkeypatch.setenv(name, value)
    r = subprocess.run([sys.executable, str(SCRIPT), "--port", str(_free_port())], capture_output=True, text=True, timeout=60, env=dict(os.environ))
    assert r.returncode != 0 and name in r.stderr and "Ready" not in r.stdout


def test_is_not_in_the_production_image():
    copied = [line.split()[1:-1] for line in (REPO / "Dockerfile").read_text().splitlines() if line.startswith("COPY")]
    assert sorted(sum(copied, [])) == ["LICENSE.md", "README.md", "pyproject.toml", "src"]
    assert not list((REPO / "src").rglob("local_server*"))
