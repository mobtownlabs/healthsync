"""Passkeys on /mcp-login, the sign-in page of the healthsync app and of Claude's connector: sign in
with a passkey, and the offer to add one after a password sign-in. End to end through the Starlette
app, from /authorize to the token endpoint, with answers from a software authenticator so the real
`webauthn` library checks every one. All data is made up."""

import base64
import hashlib
import html
import re
import secrets
import urllib.parse
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from healthsync import accounts, passkeys, tenancy
from healthsync.db.models import Passkey, User, session_scope
from healthsync.mcp_server.oauth import APP_CLIENT_ID, SCOPE
from healthsync.security import throttle
from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.passkey_authenticator import SoftAuthenticator
from tests.test_mcp_oauth import REDIRECT, _register

APP_REDIRECT = "healthsync://auth/callback"
EXPIRED = "This sign-in expired. Start again."
DID_NOT_WORK = "That passkey did not work. Try again, or sign in another way."
NO_MATCH = "That email and password do not match."
HINT = "If you turned off password sign-in, use your passkey or the reset link."
TOO_MANY = "Too many attempts. Try again in 15 minutes."


@pytest.fixture
def mcp(db):
    from healthsync.mcp_server.app import build_server

    throttle.failures.clear()
    app = build_server().streamable_http_app(host="0.0.0.0")
    with TestClient(app, base_url="https://health.test") as c:
        yield c
    throttle.failures.clear()


class Flow:
    """One authorization in progress, stopped at the sign-in page."""

    def __init__(self, c, kind: str = "claude"):
        self.c = c
        self.verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        if kind == "claude":
            self.client_id, self.redirect, self.resource = _register(c), REDIRECT, "https://health.test/mcp"
        else:
            self.client_id, self.redirect, self.resource = APP_CLIENT_ID, APP_REDIRECT, "https://health.test/api/v1"
        params = {"response_type": "code", "client_id": self.client_id, "redirect_uri": self.redirect,
                  "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz", "scope": SCOPE}
        if kind == "claude":
            params["resource"] = self.resource
        r = c.get("/authorize", params=params, follow_redirects=False)
        assert r.status_code == 302, r.text
        login = urllib.parse.urlparse(r.headers["location"])
        assert login.path == "/mcp-login"
        self.request_id = urllib.parse.parse_qs(login.query)["request"][0]
        self.url = f"/mcp-login?request={self.request_id}"

    def page(self):
        return self.c.get(self.url)

    def options(self, ip="10.0.0.1"):
        return self.c.post(f"{self.url}&passkey=options", json={}, headers={"X-Forwarded-For": ip})

    def verify(self, ticket, credential, ip="10.0.0.1"):
        return self.c.post(f"{self.url}&passkey=verify", json={"ticket": ticket, "credential": credential},
                           headers={"X-Forwarded-For": ip})

    def password(self, password=TEST_PASSWORD, email=TEST_EMAIL, ip="10.0.0.1"):
        return self.c.post(self.url, data={"email": email, "password": password},
                           headers={"X-Forwarded-For": ip}, follow_redirects=False)

    def pending(self) -> bool:
        from healthsync.mcp_server.oauth import OwnerOAuthProvider

        return OwnerOAuthProvider().pending_client(self.request_id) is not None

    def exchange(self, location: str) -> dict:
        """The code in a redirect, swapped for tokens as the client would."""
        assert location.startswith(self.redirect + "?"), location
        q = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
        assert q["state"] == ["xyz"]
        data = {"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": self.redirect,
                "client_id": self.client_id, "code_verifier": self.verifier}
        if self.client_id != APP_CLIENT_ID:
            data["resource"] = self.resource
        tok = self.c.post("/token", data=data)
        assert tok.status_code == 200, tok.text
        return tok.json()


def _key(user_id: int = 1) -> SoftAuthenticator:
    auth = SoftAuthenticator()
    opts = passkeys.registration_options(user_id, "setup")
    passkeys.register(user_id, "setup", opts["ticket"], auth.create(opts), name="Test key")
    return auth


def _whose(access: str) -> str | None:
    from healthsync.mcp_server.oauth import access_token_info

    return access_token_info(access).subject


def _offer_token(page: str) -> str:
    return html.unescape(re.search(r'name=offer value="([^"]*)"', page).group(1))


def _passkey_rows() -> list[Passkey]:
    with tenancy.unscoped(), session_scope() as s:
        rows = list(s.scalars(select(Passkey)))
        for r in rows:
            s.expunge(r)
        return rows


# ---------------------------------------------------------------- the page


@pytest.mark.parametrize("kind, heading", [("claude", "Connect Claude"), ("app", "Sign in to the healthsync app")])
def test_mcp_login_offers_passkey(mcp, kind, heading):
    flow = Flow(mcp, kind)
    page = flow.page().text
    assert heading in page
    assert page.index("Sign in with a passkey") < page.index("name=password")
    assert '<script src="/static/passkeys.js"></script>' in page
    assert 'id="pk-error"' in page and 'id="pk-support"' in page
    button = re.search(r"<button[^>]*data-passkey=\"signin\"[^>]*>", page).group(0)
    assert " hidden" in button  # shown by the script only where WebAuthn works
    assert f'data-options-url="/mcp-login?request={flow.request_id}&amp;passkey=options"' in button
    assert f'data-verify-url="/mcp-login?request={flow.request_id}&amp;passkey=verify"' in button
    # No inline script anywhere, so nothing a person typed can run.
    assert "<script>" not in page and "onclick" not in page


@pytest.mark.parametrize("kind", ["claude", "app"])
def test_mcp_login_links_to_forgot_password(mcp, kind):
    page = Flow(mcp, kind).page().text
    assert '<a href="/forgot">Forgot your password?</a>' in page
    assert page.index("name=password") < page.index('href="/forgot"')


def test_mcp_login_page_escapes_the_request(mcp):
    page = mcp.get('/mcp-login?request="><script>x</script>').text
    assert "<script>x" not in page and "%22%3E%3Cscript%3E" in page


# ---------------------------------------------------------------- passkey sign-in


@pytest.mark.parametrize("kind", ["claude", "app"])
def test_mcp_passkey_sign_in_completes_authorization(mcp, kind):
    auth = _key()
    flow = Flow(mcp, kind)
    r = flow.options()
    assert r.status_code == 200, r.text
    opts = r.json()
    assert opts["rpId"] == "health.test" and opts["userVerification"] == "required" and opts["ticket"]
    r = flow.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 200, r.text
    tokens = flow.exchange(r.json()["redirect"])
    assert _whose(tokens["access_token"]) == "1"
    assert not flow.pending()
    [row] = _passkey_rows()
    assert row.last_used_at is not None and row.sign_count == 1


def test_mcp_passkey_replay_refused(mcp):
    auth = _key()
    flow = Flow(mcp)
    opts = flow.options().json()
    answer = auth.get(opts)
    assert flow.verify(opts["ticket"], answer).status_code == 200
    # The same answer again, on a fresh request that is still waiting: the challenge was used up.
    second = Flow(mcp)
    r = second.verify(opts["ticket"], answer)
    assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    assert second.pending()


def test_mcp_passkey_expired_request(mcp):
    auth = _key()
    flow = Flow(mcp)
    opts = flow.options().json()
    from healthsync.mcp_server.oauth import _drop

    _drop(flow.request_id)
    r = flow.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    r = flow.options()
    assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    assert mcp.post("/mcp-login?passkey=options", json={}).json() == {"error": EXPIRED}


def test_mcp_challenge_bound_to_request(mcp):
    auth = _key()
    a, b = Flow(mcp), Flow(mcp)
    opts = a.options().json()
    r = b.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    assert b.pending() and a.pending()
    # The ticket is used up by the refused try, so request A cannot use it now either.
    assert a.verify(opts["ticket"], auth.get(opts)).json() == {"error": EXPIRED}
    assert a.pending()


def test_mcp_passkey_wrong_origin_refused(mcp):
    auth = _key()
    flow = Flow(mcp)
    opts = flow.options().json()
    r = flow.verify(opts["ticket"], auth.get(opts, origin="https://evil.test"))
    assert r.status_code == 400 and r.json() == {"error": DID_NOT_WORK}
    assert flow.pending()


def test_mcp_passkey_unknown_or_malformed_refused(mcp):
    _key()
    flow = Flow(mcp)
    opts = flow.options().json()
    r = flow.verify(opts["ticket"], SoftAuthenticator().get(opts))  # a passkey this server never saw
    assert r.status_code == 400 and r.json() == {"error": DID_NOT_WORK}
    r = mcp.post(f"{flow.url}&passkey=verify", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and "error" in r.json()
    r = flow.verify(flow.options().json()["ticket"], "not a credential")
    assert r.status_code == 400 and r.json() == {"error": DID_NOT_WORK}
    assert flow.pending()


def test_mcp_passkey_dormant_refused(mcp):
    auth = _key()
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    flow = Flow(mcp)
    opts = flow.options().json()
    r = flow.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 400 and r.json() == {"error": DID_NOT_WORK}
    assert flow.pending()


def test_mcp_passkey_failures_throttled(mcp):
    auth = _key()
    flow = Flow(mcp)
    # Per credential id: 5 failures with one passkey (wrong origin), then even a good answer is refused.
    for _ in range(5):
        opts = flow.options().json()
        assert flow.verify(opts["ticket"], auth.get(opts, origin="https://evil.test")).status_code == 400
    opts = flow.options().json()
    r = flow.verify(opts["ticket"], auth.get(opts), ip="10.0.0.2")
    assert r.status_code == 429 and r.json() == {"error": TOO_MANY}
    assert flow.pending()
    # Per IP: 20 failures with different unknown passkeys, then a good one from that IP is refused.
    throttle.failures.clear()
    for _ in range(20):
        opts = flow.options(ip="10.0.0.3").json()
        assert flow.verify(opts["ticket"], SoftAuthenticator().get(opts), ip="10.0.0.3").status_code == 400
    opts = flow.options(ip="10.0.0.3").json()
    assert flow.verify(opts["ticket"], auth.get(opts), ip="10.0.0.3").status_code == 429
    # Once an IP is blocked, unknown ids sent from it are not recorded, so the table cannot grow.
    size = len(throttle.failures)
    for _ in range(3):
        opts = flow.options(ip="10.0.0.3").json()
        assert flow.verify(opts["ticket"], SoftAuthenticator().get(opts), ip="10.0.0.3").status_code == 429
    assert len(throttle.failures) == size
    # Another IP with the good passkey still signs in: nothing is blocked globally.
    opts = flow.options(ip="10.0.0.4").json()
    r = flow.verify(opts["ticket"], auth.get(opts), ip="10.0.0.4")
    assert r.status_code == 200, r.text
    flow.exchange(r.json()["redirect"])


# ---------------------------------------------------------------- password sign-in


def test_mcp_password_wrong_shows_both_lines(mcp):
    r = Flow(mcp).password("not the password at all")
    assert r.status_code == 200 and NO_MATCH in r.text and HINT in r.text


def test_mcp_password_refused_when_switched_off(mcp):
    _key()
    accounts.set_password_signin(1, False)
    flow = Flow(mcp)
    r = flow.password()
    # The right password for a switched-off account reads exactly like a wrong one.
    assert r.status_code == 200 and NO_MATCH in r.text and HINT in r.text
    assert flow.pending()
    assert throttle.failures.get("email:" + TEST_EMAIL) and throttle.failures.get("ip:10.0.0.1")


def test_mcp_password_dormant_refused(mcp):
    accounts.hide_passkey_offer(1)
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    flow = Flow(mcp)
    r = flow.password()
    assert r.status_code == 200 and NO_MATCH in r.text
    assert flow.pending()


def test_mcp_password_throttled(mcp):
    flow = Flow(mcp)
    for _ in range(5):
        flow.password("not the password at all")
    r = flow.password()
    assert r.status_code == 200 and TOO_MANY in r.text and HINT in r.text
    assert flow.pending()


@pytest.mark.parametrize("kind", ["claude", "app"])
def test_mcp_password_without_offer_redirects(mcp, kind):
    accounts.hide_passkey_offer(1)
    flow = Flow(mcp, kind)
    r = flow.password()
    assert r.status_code == 302
    flow.exchange(r.headers["location"])


# ---------------------------------------------------------------- the offer after a password sign-in


def test_mcp_offer_shown_after_password(mcp):
    flow = Flow(mcp, "app")
    r = flow.password()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    page = r.text
    assert "Add a passkey for next time" in page and "Not now" in page and "Continue" in page
    assert re.search(r"<button[^>]*data-passkey=\"register\"[^>]*>Add a passkey</button>", page)
    assert '<script src="/static/passkeys.js"></script>' in page and "<script>" not in page
    # Not now is shown only where the script finds WebAuthn, so it only hides the offer where one can be added.
    assert re.search(r'<div data-passkey="not-now" hidden>.*name=not_now value=1', page, re.S)
    # The register button sends the offer token in the JSON body (never a URL or a header, which logs keep).
    offer = _offer_token(page)
    assert f'data-offer="{offer}"' in page and offer not in page.split("data-offer")[0]
    assert "data-csrf" not in page
    # It names the account, so someone pushed into another person's sign-in sees it is not theirs.
    assert f"This adds a passkey to <strong>{TEST_EMAIL}</strong>" in page
    assert flow.pending()


def test_mcp_offer_then_not_now_completes(mcp):
    flow = Flow(mcp)
    offer = _offer_token(flow.password().text)
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer, "not_now": "1"}, follow_redirects=False)
    assert r.status_code == 302
    flow.exchange(r.headers["location"])
    assert accounts.get(1).passkey_offer_hidden_at is not None
    # The next password sign-in goes straight back to the client.
    again = Flow(mcp)
    r = again.password()
    assert r.status_code == 302
    again.exchange(r.headers["location"])


def test_mcp_offer_continue_hides_nothing(mcp):
    flow = Flow(mcp, "app")
    offer = _offer_token(flow.password().text)
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 302
    flow.exchange(r.headers["location"])
    assert accounts.get(1).passkey_offer_hidden_at is None
    # The offer token is single use: it is gone from the server.
    from healthsync.mcp_server.oauth import peek

    assert peek("pk_signed_in", offer) is None
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 400 and EXPIRED in r.text


@pytest.mark.parametrize("kind", ["claude", "app"])
def test_mcp_offer_add_passkey_then_continue(mcp, kind):
    flow = Flow(mcp, kind)
    offer = _offer_token(flow.password().text)
    head = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"}
    r = mcp.post(f"{flow.url}&passkey=register-options", json={"offer": offer}, headers=head)
    assert r.status_code == 200, r.text
    opts = r.json()
    assert opts["authenticatorSelection"]["residentKey"] == "required"
    auth = SoftAuthenticator()
    r = mcp.post(f"{flow.url}&passkey=register-verify",
                 json={"offer": offer, "ticket": opts["ticket"], "credential": auth.create(opts)}, headers=head)
    assert r.status_code == 200, r.text
    [row] = _passkey_rows()
    assert row.user_id == 1 and row.name == "iPhone"
    # Adding the passkey finishes the sign-in, and the offer is used up.
    flow.exchange(r.json()["redirect"])
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 400
    # The new passkey signs in next time.
    nxt = Flow(mcp, kind)
    opts = nxt.options().json()
    r = nxt.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 200, r.text
    nxt.exchange(r.json()["redirect"])


def test_mcp_offer_needs_its_token(mcp):
    """Someone holding the request URL, but not the page the person signed in on, cannot finish
    the sign-in, start adding a passkey to the account, or use another sign-in's offer."""
    flow = Flow(mcp)
    offer = _offer_token(flow.password().text)
    for data in ({}, {"offer": ""}, {"offer": "guess"}, {"not_now": "1"}):
        r = mcp.post(f"{flow.url}&passkey=continue", data=data, follow_redirects=False)
        assert r.status_code == 400 and EXPIRED in r.text, data
        assert "location" not in r.headers
    for extra in ({}, {"offer": "guess"}, {"offer": ""}, {"offer": 5}):
        r = mcp.post(f"{flow.url}&passkey=register-options", json=extra)
        assert r.status_code == 400 and r.json() == {"error": EXPIRED}
        r = mcp.post(f"{flow.url}&passkey=register-verify", json={**extra, "ticket": "x", "credential": {}})
        assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    # Another sign-in's offer token does not finish this request, nor that one through this URL.
    other = Flow(mcp)
    other_offer = _offer_token(other.password().text)
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": other_offer}, follow_redirects=False)
    assert r.status_code == 400
    r = mcp.post(f"{flow.url}&passkey=register-options", json={"offer": other_offer})
    assert r.status_code == 400
    assert flow.pending() and other.pending()
    assert accounts.get(1).passkey_offer_hidden_at is None and not _passkey_rows()
    # The real page still finishes.
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 302
    flow.exchange(r.headers["location"])


def test_mcp_offer_token_in_a_header_is_refused(mcp):
    """The offer token is read from the JSON body only. Access logs keep request headers, so a
    token sent as a header could be read back from them and used to add a passkey."""
    flow = Flow(mcp)
    offer = _offer_token(flow.password().text)
    for name in ("X-CSRF-Token", "X-Offer"):
        r = mcp.post(f"{flow.url}&passkey=register-options", json={}, headers={name: offer})
        assert r.status_code == 400 and r.json() == {"error": EXPIRED}
    opts = mcp.post(f"{flow.url}&passkey=register-options", json={"offer": offer}).json()
    r = mcp.post(f"{flow.url}&passkey=register-verify",
                 json={"ticket": opts["ticket"], "credential": SoftAuthenticator().create(opts)},
                 headers={"X-CSRF-Token": offer})
    assert r.status_code == 400 and r.json() == {"error": EXPIRED} and not _passkey_rows()
    assert flow.pending()


def test_passkey_script_sends_the_offer_in_the_body():
    from pathlib import Path

    import healthsync.web

    js = (Path(healthsync.web.__file__).parent / "static" / "passkeys.js").read_text()
    assert 'getAttribute("data-offer")' in js and "opts.body = { offer: offer }" in js
    assert "post(opts.optionsUrl, Object.assign({}, opts.body || {})" in js
    assert "Object.assign({}, opts.body || {}, opts.extra || {}" in js


def test_passkey_script_shows_a_return_link_for_an_app_scheme():
    """Chrome on Android may refuse to open healthsync:// from a script with no recent tap, so for a
    redirect that is not http(s) the script also shows a link to it, after trying the redirect."""
    from pathlib import Path

    import healthsync.web

    js = (Path(healthsync.web.__file__).parent / "static" / "passkeys.js").read_text()
    assert "showReturnLink(res.data.redirect)" in js
    assert js.index("window.location.assign(res.data.redirect)") < js.index("showReturnLink(res.data.redirect)")
    assert 'a.textContent = "Return to the app"' in js
    assert '/^https?:$/.test(protocol)' in js  # http and https pages get no link
    assert '/^(javascript|data|vbscript):$/.test(protocol)' in js  # and nothing that runs code


@pytest.mark.parametrize("kind", ["claude", "app"])
def test_mcp_passkey_success_carries_the_redirect(mcp, kind):
    auth = _key()
    flow = Flow(mcp, kind)
    opts = flow.options().json()
    r = flow.verify(opts["ticket"], auth.get(opts))
    assert r.status_code == 200 and set(r.json()) == {"redirect"}
    assert r.json()["redirect"].startswith(flow.redirect + "?")
    assert r.json()["redirect"].startswith("healthsync://") == (kind == "app")


def test_mcp_offer_names_the_account_escaped(mcp):
    with session_scope() as s:
        s.get(User, 1).email = "o&b<i>@example.com"
    r = Flow(mcp).password(email="o&b<i>@example.com")
    assert "This adds a passkey to <strong>o&amp;b&lt;i&gt;@example.com</strong>" in r.text
    assert "o&b<i>" not in r.text


def test_mcp_offer_register_challenge_bound_to_offer(mcp):
    """A registration challenge made on one offer page cannot be answered on another."""
    a, b = Flow(mcp), Flow(mcp)
    offer_a, offer_b = _offer_token(a.password().text), _offer_token(b.password().text)
    opts = mcp.post(f"{a.url}&passkey=register-options", json={"offer": offer_a}).json()
    r = mcp.post(f"{b.url}&passkey=register-verify",
                 json={"offer": offer_b, "ticket": opts["ticket"], "credential": SoftAuthenticator().create(opts)})
    assert r.status_code == 400 and not _passkey_rows()
    assert a.pending() and b.pending()
    # Nor on a second offer page for the same request (the person signed in twice).
    again = _offer_token(a.password().text)
    opts = mcp.post(f"{a.url}&passkey=register-options", json={"offer": offer_a}).json()
    r = mcp.post(f"{a.url}&passkey=register-verify",
                 json={"offer": again, "ticket": opts["ticket"], "credential": SoftAuthenticator().create(opts)})
    assert r.status_code == 400 and r.json() == {"error": EXPIRED} and not _passkey_rows()
    assert a.pending()


def test_mcp_offer_expired_request(mcp):
    flow = Flow(mcp)
    offer = _offer_token(flow.password().text)
    from healthsync.mcp_server.oauth import _drop

    _drop(flow.request_id)
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 400 and EXPIRED in r.text


def test_mcp_no_offer_for_an_expired_request(mcp):
    flow = Flow(mcp)
    from healthsync.mcp_server.oauth import _drop

    _drop(flow.request_id)
    r = flow.password()
    assert r.status_code == 200 and EXPIRED in r.text and "Add a passkey for next time" not in r.text
    assert "name=offer" not in r.text


def test_mcp_offer_dormant_refused(mcp):
    flow = Flow(mcp)
    offer = _offer_token(flow.password().text)
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    r = mcp.post(f"{flow.url}&passkey=continue", data={"offer": offer}, follow_redirects=False)
    assert r.status_code == 400 and "location" not in r.headers
    assert flow.pending()
    r = mcp.post(f"{flow.url}&passkey=register-options", json={"offer": offer})
    assert r.status_code == 400
