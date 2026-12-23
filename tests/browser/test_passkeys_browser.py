"""Passkeys in a real browser engine: Chromium with its virtual authenticator, against a whole
healthsync server with made-up data (apps/app/scripts/android-e2e/server.py).

The unit tests answer WebAuthn with a software authenticator in Python. Only this test runs
`web/static/passkeys.js` and the pages in a browser, with the browser's own WebAuthn code making
the credentials, so it proves the script, the pages and the server agree.

    pip install -r tests/browser/requirements.txt
    python -m playwright install chromium
    pytest tests/browser -q

The normal suite skips this file when Playwright is not installed. Each test starts its own server
(fresh SQLite database) on a free port with PUBLIC_URL http://localhost:<port>, so the relying party
ID is localhost, a secure context for WebAuthn. Server state is checked in that database, not only
on the page. A screenshot of the last page and the server's log go to BROWSER_ARTIFACTS (or the
test's temporary folder) after every test, for CI to upload when one fails.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "apps/app/scripts/android-e2e/server.py"
_spec = importlib.util.spec_from_file_location("android_e2e_server", SERVER)
_seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_seed)
EMAIL, PASSWORD = _seed.EMAIL, _seed.PASSWORD  # the made-up account the server seeds

SECRET_KEY = "only-for-this-test"  # server.py's HEALTHSYNC_SECRET_KEY, to age a session cookie
NO_MATCH = "That email and password do not match."
HINT = "If you turned off password sign-in, use your passkey or the reset link."
APP_REDIRECT = "healthsync://auth/callback"
AUTHENTICATOR = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                 "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}
TIMEOUT_MS = 15_000
sync_api.expect.set_options(timeout=TIMEOUT_MS)


# ---------------------------------------------------------------- the server


def _free_ports(count: int = 4) -> int:
    """A port p with p .. p+count-1 all free (server.py uses p, and p+1 to p+3 behind it)."""
    for _ in range(200):
        base = secrets.randbelow(20_000) + 30_000
        try:
            for p in range(base, base + count):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", p))
        except OSError:
            continue
        return base
    raise RuntimeError("no free ports")


class Server:
    def __init__(self, folder: Path, port: int, proc: subprocess.Popen, log: Path):
        self.folder, self.port, self.proc, self.log = folder, port, proc, log
        self.url = f"http://localhost:{port}"

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.folder / "healthsync.sqlite")

    def passkeys(self) -> list[tuple]:
        """(id, last_used_at) of every passkey of the test account."""
        with self.db() as c:
            return c.execute("SELECT p.id, p.last_used_at FROM passkeys p JOIN users u ON u.id = p.user_id "
                             "WHERE u.email = ? ORDER BY p.id", (EMAIL,)).fetchall()

    def password_signin(self) -> bool:
        with self.db() as c:
            return bool(c.execute("SELECT password_signin FROM users WHERE email = ?", (EMAIL,)).fetchone()[0])

    def token(self, code: str, verifier: str) -> dict:
        """Exchange an authorization code at /token, as the app does."""
        data = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": APP_REDIRECT,
                                       "client_id": "healthsync-app", "code_verifier": verifier}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/token", data=data,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return {"status": res.status, **json.loads(res.read())}
        except urllib.error.HTTPError as exc:
            return {"status": exc.code, "body": exc.read().decode(errors="replace")}


def _wait_ready(proc: subprocess.Popen, port: int, log: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server.py stopped at start-up:\n{log.read_text()[-4000:]}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as res:
                if res.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"server.py did not answer /healthz:\n{log.read_text()[-4000:]}")


@pytest.fixture
def artifacts(request, tmp_path) -> Path:
    root = os.environ.get("BROWSER_ARTIFACTS")
    folder = (Path(root) if root else tmp_path / "artifacts") / request.node.name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def server(tmp_path, artifacts):
    port = _free_ports()
    folder, log = tmp_path / "server", tmp_path / "server.log"
    with open(log, "w") as out:
        proc = subprocess.Popen([sys.executable, str(SERVER), "--dir", str(folder), "--port", str(port),
                                 "--show-passkey-offer"], stdout=out, stderr=subprocess.STDOUT, cwd=tmp_path)
    try:
        _wait_ready(proc, port, log)
        yield Server(folder, port, proc, log)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        shutil.copy(log, artifacts / "server.log")


# ---------------------------------------------------------------- the browser


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Authenticator:
    """Chromium's virtual authenticator for one page, through the DevTools WebAuthn domain."""

    def __init__(self, page):
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.send("WebAuthn.enable")
        self.id = self.cdp.send("WebAuthn.addVirtualAuthenticator", {"options": AUTHENTICATOR})["authenticatorId"]

    def credentials(self) -> list[dict]:
        return self.cdp.send("WebAuthn.getCredentials", {"authenticatorId": self.id})["credentials"]

    def set_user_verified(self, verified: bool) -> None:
        self.cdp.send("WebAuthn.setUserVerified", {"authenticatorId": self.id, "isUserVerified": verified})


@pytest.fixture
def page(browser, artifacts):
    context = browser.new_context()
    context.set_default_timeout(TIMEOUT_MS)
    pg = context.new_page()
    try:
        yield pg
    finally:
        try:
            pg.screenshot(path=str(artifacts / "last-page.png"), full_page=True)
        except Exception:
            pass
        context.close()


@pytest.fixture
def authenticator(page) -> Authenticator:
    return Authenticator(page)


# ---------------------------------------------------------------- steps


def password_sign_in(page, server, password: str = PASSWORD) -> None:
    page.goto(f"{server.url}/login")
    page.fill("input[name=email]", EMAIL)
    page.fill("input[name=password]", password)
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.wait_for_load_state()


def add_passkey_from_the_offer(page, server) -> None:
    """Password sign-in, the offer, Add a passkey, then Home. No confirm step: the sign-in is fresh."""
    password_sign_in(page, server)
    expect = sync_api.expect
    expect(page).to_have_url(f"{server.url}/passkeys/offer?next=/")
    expect(page.get_by_role("heading", name="Add a passkey for next time")).to_be_visible()
    page.get_by_role("button", name="Add a passkey").click()
    expect(page).to_have_url(f"{server.url}/")
    expect(page.get_by_text("Passkey added.")).to_be_visible()


def sign_out(page, server) -> None:
    page.get_by_role("button", name="Sign out").click()
    sync_api.expect(page).to_have_url(f"{server.url}/login")


def passkey_sign_in(page, server) -> None:
    page.goto(f"{server.url}/login")
    page.get_by_role("button", name="Sign in with a passkey").click()
    sync_api.expect(page).to_have_url(f"{server.url}/")
    sync_api.expect(page.get_by_role("button", name="Sign out")).to_be_visible()


def age_session(page, server, seconds: int) -> None:
    """Move the session's last proof of identity (proved_at) back by seconds, as if the person signed
    in that long ago. The cookie is re-signed with the test server's made-up secret key."""
    from flask import Flask
    from flask.sessions import SecureCookieSessionInterface

    flask_app = Flask("age-session")
    flask_app.secret_key = SECRET_KEY
    signer = SecureCookieSessionInterface().get_signing_serializer(flask_app)
    cookie = next(c for c in page.context.cookies(server.url) if c["name"] == "session")
    data = signer.loads(cookie["value"])
    data["proved_at"] = data["proved_at"] - seconds
    page.context.add_cookies([{**cookie, "value": signer.dumps(data)}])


class Authorize:
    """An authorization for the healthsync app (client healthsync-app, PKCE), as the app starts it."""

    def __init__(self, server):
        self.verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        self.state = secrets.token_urlsafe(8)
        params = {"response_type": "code", "client_id": "healthsync-app", "redirect_uri": APP_REDIRECT,
                  "code_challenge": challenge, "code_challenge_method": "S256", "state": self.state}
        self.url = f"{server.url}/authorize?{urllib.parse.urlencode(params)}"


def catch_app_redirects(page) -> list[str]:
    """Every request the page makes to the app's scheme. Chromium cannot open healthsync:// itself,
    but the navigation is still started, and Playwright reports it."""
    seen: list[str] = []
    page.on("request", lambda r: seen.append(r.url) if r.url.startswith("healthsync:") else None)
    return seen


def code_from(page, seen: list[str], flow: Authorize) -> str:
    deadline = time.monotonic() + TIMEOUT_MS / 1000
    while not seen and time.monotonic() < deadline:
        page.wait_for_timeout(100)  # lets Playwright deliver the page's events; time.sleep would not
    assert seen, "the sign-in never went back to the app"
    url = urllib.parse.urlsplit(seen[-1])
    assert f"{url.scheme}://{url.netloc}{url.path}" == APP_REDIRECT
    query = urllib.parse.parse_qs(url.query)
    assert query["state"] == [flow.state]
    assert query["code"][0]
    return query["code"][0]


# ---------------------------------------------------------------- tests


def test_add_a_passkey_then_sign_in_with_it_on_the_website(server, page, authenticator):
    assert server.passkeys() == []

    add_passkey_from_the_offer(page, server)
    rows = server.passkeys()
    assert len(rows) == 1 and rows[0][1] is None  # added, not used yet
    [cred] = authenticator.credentials()
    assert cred["isResidentCredential"] is True

    sign_out(page, server)
    passkey_sign_in(page, server)
    rows = server.passkeys()
    assert len(rows) == 1 and rows[0][1] is not None  # the sign-in used it


def test_mcp_login_passkey_for_the_app(server, page, authenticator):
    expect = sync_api.expect
    seen = catch_app_redirects(page)

    # A password sign-in to the app, the offer on /mcp-login, Add a passkey, and back to the app with a code.
    first = Authorize(server)
    page.goto(first.url)
    expect(page.get_by_role("heading", name="Sign in to the healthsync app")).to_be_visible()
    page.fill("input[name=email]", EMAIL)
    page.fill("input[name=password]", PASSWORD)
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_role("heading", name="Add a passkey for next time")).to_be_visible()
    expect(page.get_by_text(EMAIL)).to_be_visible()
    page.get_by_role("button", name="Add a passkey").click()
    code = code_from(page, seen, first)
    # Chrome may not open the app from a script, so the page also offers a link to tap.
    back = page.get_by_role("link", name="Return to the app")
    expect(back).to_be_visible()
    assert back.get_attribute("href") == seen[-1]
    assert server.token(code, first.verifier)["access_token"]
    rows = server.passkeys()
    assert len(rows) == 1 and rows[0][1] is None

    # A second sign-in, with the passkey only.
    seen.clear()
    second = Authorize(server)
    page.goto(second.url)
    page.get_by_role("button", name="Sign in with a passkey").click()
    code = code_from(page, seen, second)
    assert server.token(code, second.verifier)["access_token"]
    rows = server.passkeys()
    assert len(rows) == 1 and rows[0][1] is not None


def test_switch_off_then_password_is_refused(server, page, authenticator):
    expect = sync_api.expect
    add_passkey_from_the_offer(page, server)

    # The sign-in is under 10 minutes old, so turning password sign-in off asks for nothing more.
    page.goto(f"{server.url}/passkeys")
    page.get_by_role("button", name="Turn off password sign-in").click()
    expect(page.get_by_text("Password sign-in turned off.")).to_be_visible()
    assert server.password_signin() is False

    sign_out(page, server)
    password_sign_in(page, server)
    expect(page).to_have_url(f"{server.url}/login")
    expect(page.get_by_text(NO_MATCH)).to_be_visible()
    expect(page.get_by_text(HINT)).to_be_visible()
    right_password = page.locator("p.flash").all_inner_texts()

    # The right password reads exactly like a wrong one, so it tells a guesser nothing.
    password_sign_in(page, server, password="a wrong made up passphrase")
    assert page.locator("p.flash").all_inner_texts() == right_password

    passkey_sign_in(page, server)
    assert server.passkeys()[0][1] is not None


def test_removing_the_last_passkey_turns_password_sign_in_back_on(server, page, authenticator):
    expect = sync_api.expect
    add_passkey_from_the_offer(page, server)
    page.goto(f"{server.url}/passkeys")
    page.get_by_role("button", name="Turn off password sign-in").click()
    assert server.password_signin() is False

    sign_out(page, server)
    passkey_sign_in(page, server)  # a fresh passkey sign-in, so removing asks for nothing more
    page.goto(f"{server.url}/passkeys")
    page.get_by_text("Remove", exact=True).click()
    expect(page.get_by_text("This is your last passkey, so password sign-in turns back on.")).to_be_visible()
    page.get_by_role("button", name="Remove this passkey").click()
    expect(page.get_by_text("That was your last passkey, so password sign-in is on again.")).to_be_visible()
    assert server.passkeys() == []
    assert server.password_signin() is True

    sign_out(page, server)
    password_sign_in(page, server)
    expect(page).to_have_url(f"{server.url}/passkeys/offer?next=/")  # signed in, and offered a passkey again


def test_an_older_session_confirms_before_adding_a_passkey(server, page, authenticator):
    expect = sync_api.expect
    password_sign_in(page, server)
    age_session(page, server, 11 * 60)

    page.goto(f"{server.url}/passkeys")
    expect(page.get_by_role("heading", name="Confirm it is you")).to_be_visible()
    expect(page.get_by_role("button", name="Add a passkey")).to_have_count(0)
    # The offer page's button is there, but the server refuses it the same way.
    page.goto(f"{server.url}/passkeys/offer?next=/")
    page.get_by_role("button", name="Add a passkey").click()
    expect(page.locator("#pk-error")).to_have_text("Confirm it is you first.")
    assert server.passkeys() == []

    page.goto(f"{server.url}/passkeys")
    page.fill("#confirm input[name=password]", PASSWORD)
    page.get_by_role("button", name="Confirm with your password").click()
    expect(page.get_by_text("Thanks. You can change your passkeys for the next 10 minutes.")).to_be_visible()
    page.get_by_role("button", name="Add a passkey").click()
    expect(page).to_have_url(f"{server.url}/passkeys?added=1")
    assert len(server.passkeys()) == 1


def test_failed_verification_shows_an_error_not_a_hang(server, page, authenticator):
    add_passkey_from_the_offer(page, server)
    sign_out(page, server)

    authenticator.set_user_verified(False)
    page.goto(f"{server.url}/login")
    page.get_by_role("button", name="Sign in with a passkey").click()
    error = page.locator("#pk-error")
    sync_api.expect(error).to_be_visible()
    assert error.inner_text() in ("The passkey request was cancelled or timed out. Try again.",
                                  "That passkey did not work. Try again, or sign in another way.")
    sync_api.expect(page).to_have_url(f"{server.url}/login")
    assert server.passkeys()[0][1] is None
