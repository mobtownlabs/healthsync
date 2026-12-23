"""Website sign-in with a passkey (/login/passkey/*), the password form beside it, and the offer to
add a passkey after a password sign-in. Answers come from a software authenticator, so the real
`webauthn` library checks every one."""

import re
from datetime import UTC, datetime

from sqlalchemy import select

from healthsync import accounts, passkeys, tenancy
from healthsync.db.models import Passkey, User, session_scope
from healthsync.security import throttle
from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.passkey_authenticator import SoftAuthenticator
from tests.test_web import login

DID_NOT_WORK = "That passkey did not work. Try again, or sign in another way."
EXPIRED = "This sign-in expired. Start again."
NO_MATCH = "That email and password do not match."
HINT = "If you turned off password sign-in, use your passkey or the reset link."
TOO_MANY = "Too many attempts. Try again in 15 minutes."


def _key(user_id: int = 1) -> SoftAuthenticator:
    """A passkey registered for the user straight through healthsync.passkeys."""
    auth = SoftAuthenticator()
    opts = passkeys.registration_options(user_id, "setup")
    passkeys.register(user_id, "setup", opts["ticket"], auth.create(opts), name="Test key")
    return auth


def _csrf(client) -> str:
    client.get("/login")
    with client.session_transaction() as s:
        return s["csrf"]


def _post(client, path, body=None, csrf=None, ip="10.0.0.1"):
    headers = {"X-Forwarded-For": ip}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    return client.post(path, json=body or {}, headers=headers)


def _options(client, csrf, ip="10.0.0.1") -> dict:
    r = _post(client, "/login/passkey/options", csrf=csrf, ip=ip)
    assert r.status_code == 200, r.status_code
    return r.get_json()


def _verify(client, csrf, opts, credential, ip="10.0.0.1", path="/login/passkey/verify"):
    return _post(client, path, {"ticket": opts["ticket"], "credential": credential}, csrf=csrf, ip=ip)


def _signed_in(client) -> bool:
    return client.get("/").status_code == 200


def _passkey_rows() -> list[Passkey]:
    with tenancy.unscoped(), session_scope() as s:
        rows = list(s.scalars(select(Passkey)))
        for r in rows:
            s.expunge(r)
        return rows


def test_login_page_offers_passkey_first(web):
    page = web.get("/login").text
    assert page.index("Sign in with a passkey") < page.index("name=password")
    assert page.index("Sign in with a passkey") < page.index("Or sign in with your email and password")
    assert '<script src="/static/passkeys.js"></script>' in page
    assert 'id="pk-error"' in page and 'id="pk-support"' in page
    # The button stays hidden until the script finds WebAuthn, so the password form is the fallback.
    button = re.search(r"<button[^>]*data-passkey=\"signin\"[^>]*>", page).group(0)
    assert " hidden" in button
    assert "onclick" not in page and "<script>" not in page
    script = web.get("/static/passkeys.js")
    assert script.status_code == 200
    js = script.get_data(as_text=True)
    for needle in ("navigator.credentials.get", "navigator.credentials.create", "parseRequestOptionsFromJSON",
                   "parseCreationOptionsFromJSON", "window.hsPasskeys", "pk-support", "pk-error", "X-CSRF-Token"):
        assert needle in js, needle


def test_passkey_sign_in_on_the_website(web):
    auth = _key()
    csrf = _csrf(web)
    opts = _options(web, csrf)
    assert opts["rpId"] == "health.test" and opts["userVerification"] == "required" and opts["ticket"]
    r = _verify(web, csrf, opts, auth.get(opts))
    assert r.status_code == 200 and r.get_json() == {"redirect": "/"}
    with web.session_transaction() as s:
        assert s["user_id"] == 1 and s["email"] == TEST_EMAIL and s.permanent
        assert s["pwv"] == accounts.password_version(accounts.get(1))
    assert _signed_in(web)
    [row] = _passkey_rows()
    assert row.sign_count == 1 and row.last_used_at is not None


def test_passkey_sign_in_keeps_next(web):
    auth = _key()
    csrf = _csrf(web)
    for nxt, expected in (("/dose", "/dose"), ("//evil.example", "/"), ("https://evil.example", "/")):
        opts = _options(web, csrf)
        r = _verify(web, csrf, opts, auth.get(opts), path=f"/login/passkey/verify?next={nxt}")
        assert r.get_json() == {"redirect": expected}
        csrf = _csrf(web)


def test_passkey_endpoints_need_csrf(web):
    auth = _key()
    csrf = _csrf(web)
    assert _post(web, "/login/passkey/options").status_code == 400
    assert _post(web, "/login/passkey/options", csrf="not the token").status_code == 400
    opts = _options(web, csrf)
    r = _post(web, "/login/passkey/verify", {"ticket": opts["ticket"], "credential": auth.get(opts)})
    assert r.status_code == 400 and not _signed_in(web)


def test_wrong_origin_refused(web):
    auth = _key()
    csrf = _csrf(web)
    opts = _options(web, csrf)
    r = _verify(web, csrf, opts, auth.get(opts, origin="https://evil.example"))
    assert r.status_code == 400 and r.get_json() == {"error": DID_NOT_WORK}
    assert not _signed_in(web)


def test_replayed_assertion_refused(web):
    auth = _key()
    csrf = _csrf(web)
    opts = _options(web, csrf)
    answer = auth.get(opts)
    assert _verify(web, csrf, opts, answer).status_code == 200
    # The same answer again, in this browser or another, finds its challenge used up.
    csrf = _csrf(web)
    r = _verify(web, csrf, opts, answer)
    assert r.status_code == 400 and r.get_json() == {"error": EXPIRED}
    other = web.application.test_client()
    other_csrf = _csrf(other)
    r = _verify(other, other_csrf, opts, answer)
    assert r.status_code == 400 and not _signed_in(other)
    # An old answer with a fresh challenge does not match it.
    other_csrf = _csrf(other)  # the check above signed the visitor out, which clears the session
    fresh = _options(other, other_csrf)
    r = _verify(other, other_csrf, fresh, answer)
    assert r.status_code == 400 and r.get_json() == {"error": DID_NOT_WORK} and not _signed_in(other)


def test_challenge_bound_to_this_browser(web):
    auth = _key()
    csrf = _csrf(web)
    opts = _options(web, csrf)
    other = web.application.test_client()
    r = _verify(other, _csrf(other), opts, auth.get(opts))
    assert r.status_code == 400 and r.get_json() == {"error": EXPIRED} and not _signed_in(other)


def test_dormant_user_refused(web):
    auth = _key()
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    csrf = _csrf(web)
    opts = _options(web, csrf)
    r = _verify(web, csrf, opts, auth.get(opts))
    assert r.status_code == 400 and r.get_json() == {"error": DID_NOT_WORK}
    with web.session_transaction() as s:
        assert "user_id" not in s
    assert not _signed_in(web)


def test_failed_passkey_counts_for_throttle(web):
    _key()
    csrf = _csrf(web)
    # 20 failures from one IP, each with a different made-up credential id (one id alone allows 5).
    for _ in range(20):
        opts = _options(web, csrf, ip="10.0.0.1")
        stranger = SoftAuthenticator()
        r = _verify(web, csrf, opts, stranger.get(opts), ip="10.0.0.1")
        assert r.status_code == 400 and r.get_json() == {"error": DID_NOT_WORK}
    opts = _options(web, csrf, ip="10.0.0.1")
    r = _verify(web, csrf, opts, SoftAuthenticator().get(opts), ip="10.0.0.1")
    assert r.status_code == 429 and r.get_json() == {"error": TOO_MANY}
    # Once the IP is blocked, new unknown ids are not recorded, so the table cannot grow.
    size = len(throttle.failures)
    for _ in range(5):
        opts = _options(web, csrf, ip="10.0.0.1")
        assert _verify(web, csrf, opts, SoftAuthenticator().get(opts), ip="10.0.0.1").status_code == 429
    assert len(throttle.failures) == size
    # Someone else, from another IP, still signs in.
    other = web.application.test_client()
    other_csrf = _csrf(other)
    auth2 = SoftAuthenticator()
    opts2 = passkeys.registration_options(1, "setup")
    passkeys.register(1, "setup", opts2["ticket"], auth2.create(opts2), name="Second key")
    opts = _options(other, other_csrf, ip="10.0.0.2")
    assert _verify(other, other_csrf, opts, auth2.get(opts), ip="10.0.0.2").status_code == 200


def test_failures_per_credential_id(web):
    auth = _key()
    csrf = _csrf(web)
    # Five bad answers for one credential id, from five addresses, block that id (and only it).
    for n in range(5):
        opts = _options(web, csrf, ip=f"10.0.1.{n}")
        assert _verify(web, csrf, opts, auth.get(opts, origin="https://evil.example"), ip=f"10.0.1.{n}").status_code == 400
    opts = _options(web, csrf, ip="10.0.1.9")
    r = _verify(web, csrf, opts, auth.get(opts), ip="10.0.1.9")
    assert r.status_code == 429 and r.get_json() == {"error": TOO_MANY} and not _signed_in(web)


def test_bad_bodies_refused(web):
    _key()
    csrf = _csrf(web)
    for body in ({}, {"ticket": "x"}, {"ticket": "x", "credential": "nope"}, {"ticket": 3, "credential": {"id": 5}},
                 {"ticket": "x", "credential": {"id": "A" * 5000}}):
        r = _post(web, "/login/passkey/verify", body, csrf=csrf)
        assert r.status_code == 400 and "error" in r.get_json()
    assert not any(len(k) > 2000 for k in throttle.failures)
    assert not _signed_in(web)


def test_password_refused_when_switched_off_on_login(web):
    _key()
    accounts.set_password_signin(1, False)
    right = login(web)
    wrong = login(web, password="not the password at all")
    for r in (right, wrong):
        assert r.status_code == 200 and NO_MATCH in r.text and HINT in r.text
    assert not _signed_in(web)
    for _ in range(3):
        login(web)
    assert TOO_MANY in login(web).text  # the right password counted as a failure each time


def test_wrong_password_shows_both_lines(web):
    r = login(web, password="not the password at all")
    assert NO_MATCH in r.text and HINT in r.text and "not active" not in r.text


def test_offer_after_password_sign_in(web):
    r = login(web)
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys/offer?next=/"
    page = web.get("/passkeys/offer?next=/dose").text
    assert "Add a passkey for next time" in page and "Not now" in page
    assert re.search(r"<button[^>]*data-passkey=\"register\"[^>]*>Add a passkey</button>", page)
    token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    r = web.post("/passkeys/offer?next=/dose", data={"csrf": token, "action": "not_now"})
    assert r.status_code == 302 and r.headers["Location"] == "/dose"
    assert accounts.get(1).passkey_offer_hidden_at is not None
    web.post("/logout", data={"csrf": token})
    r = login(web)
    assert r.status_code == 302 and r.headers["Location"] == "/"


def test_offer_not_now_keeps_redirects_on_site(web):
    login(web)
    page = web.get("/passkeys/offer").text
    token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    r = web.post("/passkeys/offer?next=//evil.example", data={"csrf": token, "action": "not_now"})
    assert r.headers["Location"] == "/"
    assert web.post("/passkeys/offer", data={"action": "not_now"}).status_code == 400  # no CSRF


def test_offer_needs_sign_in(web):
    r = web.get("/passkeys/offer?next=/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_offer_add_a_passkey(web):
    login(web)
    web.get("/passkeys/offer?next=/dose")
    with web.session_transaction() as s:
        csrf = s["csrf"]
    r = _post(web, "/passkeys/register/options", csrf=csrf)
    assert r.status_code == 200
    opts = r.get_json()
    auth = SoftAuthenticator()
    r = _post(web, "/passkeys/register/verify",
              {"ticket": opts["ticket"], "credential": auth.create(opts), "next": "/dose"}, csrf=csrf)
    assert r.status_code == 200 and r.get_json() == {"redirect": "/dose"}
    [row] = _passkey_rows()
    assert row.user_id == 1
    # Without the CSRF header the options are refused.
    assert _post(web, "/passkeys/register/options").status_code == 400
    # And the new passkey signs in.
    web.post("/logout", data={"csrf": csrf})
    csrf = _csrf(web)
    opts = _options(web, csrf)
    assert _verify(web, csrf, opts, auth.get(opts)).status_code == 200


def test_offer_page_skips_when_not_due(web):
    _key()
    login(web)
    r = web.get("/passkeys/offer?next=/dose")
    assert r.status_code == 302 and r.headers["Location"] == "/dose"


def test_no_offer_when_user_has_a_passkey(web):
    _key()
    r = login(web)
    assert r.status_code == 302 and r.headers["Location"] == "/"


def test_password_sign_in_still_works(web):
    r = login(web, password=TEST_PASSWORD)
    assert r.status_code == 302 and _signed_in(web)


# ---------------------------------------------------------------- fix round 1

UNSAFE_NEXT = ("/%09/evil.example", "/%0A/evil.example", "/%0D/evil.example", "/%7F/evil.example",
               "/%5Cevil.example", "/%5C/evil.example", "%5C%5Cevil.example", "//evil.example",
               "https://evil.example", "https:/evil.example", "/%09%09/evil.example")


def test_safe_next_refuses_tricks():
    from healthsync.web.passkeys_pages import safe_next

    for bad in ("/\t/evil.example", "/\n/evil.example", "/\r/evil.example", "/\x7f/x", "/\x00/x", "/\\evil.example",
                "\\\\evil.example", "//evil.example", "https://evil.example", "https:/evil.example", "", None,
                "evil.example", "javascript:alert(1)"):
        assert safe_next(bad) == "/", repr(bad)
    for good in ("/", "/dose", "/charts/glucose?x=1", "/passkeys?added=1"):
        assert safe_next(good) == good


def test_login_next_cannot_leave_the_site(web):
    _key()  # no offer, so the redirect goes straight to next
    for bad in UNSAFE_NEXT:
        client = web.application.test_client()
        page = client.get(f"/login?next={bad}").text
        token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
        r = client.post(f"/login?next={bad}", data={"email": TEST_EMAIL, "password": TEST_PASSWORD, "csrf": token})
        assert r.status_code == 302 and r.headers["Location"] == "/", (bad, r.status_code, r.headers.get("Location"))
        # The passkey button's verify address carries only the safe value.
        assert "evil" not in page


def test_passkey_verify_next_cannot_leave_the_site(web):
    auth = _key()
    for bad in UNSAFE_NEXT:
        csrf = _csrf(web)
        opts = _options(web, csrf)
        r = _verify(web, csrf, opts, auth.get(opts), path=f"/login/passkey/verify?next={bad}")
        assert r.get_json() == {"redirect": "/"}, bad


def test_register_verify_next_cannot_leave_the_site(web):
    from urllib.parse import unquote

    login(web)
    for bad in UNSAFE_NEXT:
        web.get("/passkeys/offer")
        with web.session_transaction() as s:
            csrf = s["csrf"]
        opts = _post(web, "/passkeys/register/options", csrf=csrf).get_json()
        r = _post(web, "/passkeys/register/verify",
                  {"ticket": opts["ticket"], "credential": SoftAuthenticator().create(opts), "next": unquote(bad)}, csrf=csrf)
        assert r.status_code == 200 and r.get_json() == {"redirect": "/"}, bad


def test_offer_next_cannot_leave_the_site(web):
    login(web)
    for bad in UNSAFE_NEXT:
        page = web.get(f"/passkeys/offer?next={bad}").text
        assert "evil" not in page, bad
        token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
        r = web.post(f"/passkeys/offer?next={bad}", data={"csrf": token, "action": "not_now"})
        assert r.headers["Location"] == "/", bad
        with session_scope() as s:
            s.get(User, 1).passkey_offer_hidden_at = None


def test_passkey_sign_in_starts_a_new_session(web):
    auth = _key()
    csrf = _csrf(web)
    with web.session_transaction() as s:
        s["stale"] = "from before"
    opts = _options(web, csrf)
    with web.session_transaction() as s:
        assert s["pk_bind"]
    assert _verify(web, csrf, opts, auth.get(opts)).status_code == 200
    with web.session_transaction() as s:
        assert "pk_bind" not in s and "stale" not in s and s.get("csrf") != csrf


def test_offer_post_without_not_now_hides_nothing(web):
    login(web)
    page = web.get("/passkeys/offer?next=/dose").text
    token = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    for data in ({"csrf": token}, {"csrf": token, "action": "something else"}):
        r = web.post("/passkeys/offer?next=/dose", data=data)
        assert r.status_code == 302 and r.headers["Location"] == "/dose"
        assert accounts.get(1).passkey_offer_hidden_at is None


def test_register_verify_without_next_goes_to_passkeys(web):
    login(web)
    web.get("/passkeys/offer")
    with web.session_transaction() as s:
        csrf = s["csrf"]
    opts = _post(web, "/passkeys/register/options", csrf=csrf).get_json()
    r = _post(web, "/passkeys/register/verify", {"ticket": opts["ticket"], "credential": SoftAuthenticator().create(opts)},
              csrf=csrf)
    assert r.get_json() == {"redirect": "/passkeys?added=1"}


def test_offer_continue_hides_nothing(web):
    login(web)
    page = web.get("/passkeys/offer?next=/dose").text
    # A plain link, shown with or without WebAuthn, that does not touch the account.
    link = re.search(r'<a [^>]*href="/dose"[^>]*>Continue</a>', page)
    assert link and "data-passkey" not in link.group(0)
    # Not now (which hides the offer everywhere for 30 days) shows only where a passkey can be added.
    wrapper = re.search(r"<[a-z]+ [^>]*data-passkey=\"not-now\"[^>]*>", page)
    assert wrapper and " hidden" in wrapper.group(0)
    assert page.index('data-passkey="not-now"') < page.index('value=not_now')
    assert web.get("/dose").status_code == 200
    assert accounts.get(1).passkey_offer_hidden_at is None
    r = login(web)
    assert r.headers["Location"] == "/passkeys/offer?next=/"  # still offered


def test_throttle_drops_keys_after_the_window():
    import time

    from healthsync.security import LoginThrottle

    t = LoginThrottle(window=900)
    t.fail(ip="10.9.9.9", credential="old-id", email="old@example.com")
    for q in t.failures.values():
        q[0] = time.time() - 1000
    t.fail(ip="10.9.9.8")
    assert not t.blocked(ip="10.9.9.9", credential="old-id", email="old@example.com")
    assert set(t.failures) == {"ip:10.9.9.8"}
    # Limits are unchanged: 5 per email and per credential id, 20 per IP.
    for _ in range(5):
        t.fail(email="a@example.com", credential="c")
    assert t.blocked(email="a@example.com") and t.blocked(credential="c")
    for _ in range(19):
        t.fail(ip="10.0.0.1")
    assert not t.blocked(ip="10.0.0.1")
    t.fail(ip="10.0.0.1")
    assert t.blocked(ip="10.0.0.1")
