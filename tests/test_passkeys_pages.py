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


# ---------------------------------------------------------------- the Passkeys page

SWITCH = "Allow sign-in with a password"
MAIL_OFF = "Email is not set up, so no notice is sent when passkeys change."


def _page_csrf(client) -> str:
    client.get("/passkeys")
    with client.session_transaction() as s:
        return s["csrf"]


def _add_on_page(client, name="", ua="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)") -> SoftAuthenticator:
    csrf = _page_csrf(client)
    opts = _post(client, "/passkeys/register/options", csrf=csrf).get_json()
    auth = SoftAuthenticator()
    r = client.post("/passkeys/register/verify", json={"ticket": opts["ticket"], "credential": auth.create(opts), "name": name},
                    headers={"X-CSRF-Token": csrf, "User-Agent": ua})
    assert r.get_json() == {"redirect": "/passkeys?added=1"}, r.get_json()
    return auth


def _action(client, **form):
    return client.post("/passkeys", data={"csrf": _page_csrf(client), **form})


def test_passkeys_page_needs_sign_in(web):
    r = web.get("/passkeys")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_passkeys_page_add_rename_remove(web):
    login(web)
    page = web.get("/passkeys", headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)"}).text
    assert "<h1>Passkeys</h1>" in page and "Add a passkey" in page
    assert 'placeholder="iPhone"' in page
    assert re.search(r"<button[^>]*data-passkey=\"register\"[^>]*>Add a passkey</button>", page)
    assert '<script src="/static/passkeys.js"></script>' in page
    # The script sends the name field's value with the new passkey.
    assert 'data-name-input="pk-name"' in page and "id=pk-name" in page
    assert "data-name-input" in web.get("/static/passkeys.js").get_data(as_text=True)
    _add_on_page(web, name="Work <laptop>")
    page = web.get("/passkeys?added=1").text
    assert "Passkey added." in page
    assert "Work &lt;laptop&gt;" in page and "Work <laptop>" not in page  # names are escaped
    [row] = _passkey_rows()
    assert row.credential_id not in page  # neither the credential id nor the key is shown
    r = _action(web, action="rename", passkey=str(row.id), name="  Home   desktop ")
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys"
    page = web.get("/passkeys").text
    assert "Passkey renamed." in page and "Home desktop" in page
    r = _action(web, action="rename", passkey=str(row.id), name="   ")
    assert "Enter a name for the passkey." in web.get("/passkeys").text
    r = _action(web, action="remove", passkey=str(row.id))
    assert r.status_code == 302
    assert "Passkey removed." in web.get("/passkeys").text
    assert _passkey_rows() == []


def test_passkeys_page_default_name_from_user_agent(web):
    login(web)
    _add_on_page(web, name="", ua="Mozilla/5.0 (Linux; Android 15)")
    [row] = _passkey_rows()
    assert row.name == "Android phone"


def test_passkeys_page_actions_need_csrf(web):
    login(web)
    _key()
    [row] = _passkey_rows()
    for form in ({"action": "rename", "passkey": str(row.id), "name": "x"}, {"action": "remove", "passkey": str(row.id)},
                 {"action": "password_signin", "on": "0"}):
        assert web.post("/passkeys", data=form).status_code == 400
        assert web.post("/passkeys", data={**form, "csrf": "not the token"}).status_code == 400
    [row] = _passkey_rows()
    assert row.name == "Test key" and accounts.get(1).password_signin


def test_another_users_passkey_is_not_found(web):
    other = accounts.create("pat@example.com", "a long made-up password")
    _key(other.id)
    [theirs] = _passkey_rows()
    login(web)
    assert _action(web, action="rename", passkey=str(theirs.id), name="Mine now").status_code == 404
    assert _action(web, action="remove", passkey=str(theirs.id)).status_code == 404
    assert _action(web, action="remove", passkey="not a number").status_code == 404
    [row] = _passkey_rows()
    assert row.id == theirs.id and row.name == "Test key"
    assert "Test key" not in web.get("/passkeys").text  # nor listed


def test_switch_offered_only_with_a_passkey(web):
    login(web)
    assert SWITCH not in web.get("/passkeys").text
    _action(web, action="password_signin", on="0")
    assert accounts.get(1).password_signin  # refused without a passkey
    assert "Add a passkey before turning off password sign-in." in web.get("/passkeys").text
    _key()
    page = web.get("/passkeys").text
    assert SWITCH in page
    # Before switching off, the page says what else it ends.
    assert "the healthsync app and Claude" in page


def test_switch_off_signs_out_other_browsers(web):
    import time

    from healthsync.db.models import OAuthGrant

    _key()
    login(web)
    other = web.application.test_client()
    login(other)
    assert _signed_in(other)
    with session_scope() as s:
        s.add(OAuthGrant(token_hash="y" * 64, kind="refresh", client_id="c", data={"user_id": 1}, expires_at=time.time() + 999))
    r = _action(web, action="password_signin", on="0")
    assert r.status_code == 302
    assert not accounts.get(1).password_signin
    r = other.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    page = web.get("/passkeys").text  # this browser stays signed in
    assert "Password sign-in turned off. Your other browsers are signed out." in page
    assert _signed_in(web)
    with session_scope() as s:
        assert s.query(OAuthGrant).count() == 0  # app and Claude sign-ins end too
    login(other)
    _action(web, action="password_signin", on="1")
    assert accounts.get(1).password_signin
    assert "Password sign-in turned on. Your other browsers are signed out." in web.get("/passkeys").text
    assert not _signed_in(other)  # turning it on signs other browsers out too, and says so
    assert _signed_in(web)


def test_removing_last_passkey_turns_password_back_on(web):
    _key()
    login(web)
    _add_on_page(web, name="Second")
    _action(web, action="password_signin", on="0")
    first, second = _passkey_rows()
    _action(web, action="remove", passkey=str(first.id))
    assert not accounts.get(1).password_signin  # one is left, so still off
    assert "Passkey removed." in web.get("/passkeys").text
    _action(web, action="remove", passkey=str(second.id))
    assert accounts.get(1).password_signin
    page = web.get("/passkeys").text
    assert "That was your last passkey, so password sign-in is on again." in page
    assert SWITCH not in page
    assert _signed_in(web)  # this browser stays signed in


def test_page_says_when_mail_is_off(web, monkeypatch):
    from healthsync import mailer

    login(web)
    assert MAIL_OFF in web.get("/passkeys").text
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    assert MAIL_OFF not in web.get("/passkeys").text


ADMIN_RECOVERY = "Email is not set up, so if you lose your passkeys, an admin has to help you back in."
EMAILED = "an emailed reset link"


def test_switch_wording_when_mail_is_off(web, monkeypatch):
    from healthsync import mailer

    _key()
    login(web)
    for on in ("0", "1"):  # both sides of the switch
        page = web.get("/passkeys").text
        assert ADMIN_RECOVERY in page and EMAILED not in page
        _action(web, action="password_signin", on=on)
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    for on in ("0", "1"):
        page = web.get("/passkeys").text
        assert EMAILED in page and ADMIN_RECOVERY not in page
        _action(web, action="password_signin", on=on)


def test_page_says_removing_does_not_sign_out(web):
    _key()
    login(web)
    page = web.get("/passkeys").text
    assert ("Removing a passkey does not sign out the browsers, the app or Claude already signed in with it. "
            "Change password on your Profile signs out your other browsers and the app. "
            "Turning off password sign-in signs out all three.") in page


def test_back_to_the_app_only_from_the_app(web):
    login(web)
    assert "healthsync://passkeys/done" not in web.get("/passkeys").text
    with web.session_transaction() as s:
        s["from_app"] = True
    page = web.get("/passkeys").text
    assert '<a href="healthsync://passkeys/done">Back to the app</a>' in page


# ---------------------------------------------------------------- the app's link to the Passkeys page

LINK_EXPIRED = "This link has expired. Go back to the app and open Passkeys again."


def _app_link(web, user_id: int = 1) -> str:
    """A link from POST /api/v1/passkeys/session with the app's token for the user, as a path."""
    from urllib.parse import urlsplit

    from tests.test_api import _h, _token

    r = web.post("/api/v1/passkeys/session", headers=_h(_token(user_id)["access"]))
    assert r.status_code == 200, r.text
    return urlsplit(r.json["url"]).path


def _open(client, path):
    r = client.get(path)
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys", (r.status_code, r.headers.get("Location"))
    return r


def _session(client) -> dict:
    with client.session_transaction() as s:
        return dict(s)


def _goes_to_login(r) -> bool:
    return r.status_code == 302 and "/login" in r.headers["Location"]


def test_app_link_opens_passkeys_page_once(web):
    path = _app_link(web)
    assert re.fullmatch(r"/passkeys/open/[A-Za-z0-9_-]{32,}", path), path
    r = _open(web, path)
    assert r.headers.get("Referrer-Policy") == "no-referrer"
    page = web.get("/passkeys")
    assert page.status_code == 200 and "<h1>Passkeys</h1>" in page.text
    s = _session(web)
    assert s["user_id"] == 1 and s["scope"] == "passkeys" and s["from_app"] is True
    other = web.application.test_client()
    again = other.get(path)
    assert again.status_code == 410 and LINK_EXPIRED in again.text
    assert "user_id" not in _session(other)


def test_app_link_replaces_whatever_session_was_there(web):
    login(web)  # someone else's full session in this browser, say
    with web.session_transaction() as s:
        s["oura_state"] = "left over"
    _open(web, _app_link(web))
    s = _session(web)
    assert "oura_state" not in s and s["scope"] == "passkeys"
    assert _goes_to_login(web.get("/"))


def test_app_link_signs_in_only_its_own_user(web):
    other = accounts.create("sam@example.com", "sam's long test password", name="Sam Example")
    _open(web, _app_link(web, other.id))
    assert _session(web)["user_id"] == other.id
    page = web.get("/passkeys").text
    assert "sam@example.com" in page and TEST_EMAIL not in page


def test_app_link_expires_after_two_minutes(web, monkeypatch):
    import time

    path = _app_link(web)
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 121)
    r = web.get(path)
    assert r.status_code == 410 and LINK_EXPIRED in r.text
    assert "user_id" not in _session(web)


def test_app_link_works_just_inside_two_minutes(web, monkeypatch):
    import time

    path = _app_link(web)
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 115)
    _open(web, path)


def test_app_link_bad_token(web):
    for path in ("/passkeys/open/nope", "/passkeys/open/" + "A" * 43):
        r = web.get(path)
        assert r.status_code == 410 and LINK_EXPIRED in r.text


def test_app_link_session_opens_only_the_passkeys_page(web):
    for path in ("/", "/profile", "/profile/export", "/admin", "/upload", "/readout", "/connections", "/passkeys/offer"):
        _open(web, _app_link(web))
        assert web.get("/passkeys").status_code == 200
        assert _goes_to_login(web.get(path)), path
        # Treated as signed out, so the short session is gone, not upgraded.
        assert "user_id" not in _session(web)
        assert _goes_to_login(web.get("/passkeys"))


def test_app_link_session_is_not_a_full_sign_in(web):
    _open(web, _app_link(web))
    page = web.get("/passkeys").text
    assert 'href="/profile"' not in page and "<nav>" not in page  # no site navigation
    # A POST elsewhere is refused too, CSRF token or not.
    csrf = _session(web)["csrf"]
    r = web.post("/upload", data={"csrf": csrf})
    assert _goes_to_login(r)
    assert web.get("/api/v1/me").status_code == 401  # the API never reads the cookie


def test_app_link_session_can_use_the_passkeys_page(web):
    _open(web, _app_link(web))
    _confirm_password(web)
    _add_on_page(web, name="From the app")
    assert [p.name for p in _passkey_rows()] == ["From the app"]
    r = _action(web, action="rename", passkey=str(_passkey_rows()[0].id), name="Phone")
    assert r.status_code == 302 and _passkey_rows()[0].name == "Phone"
    assert web.get("/passkeys").status_code == 200


def test_app_link_session_ends_after_15_minutes(web, monkeypatch):
    import time

    _open(web, _app_link(web))
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 890)
    assert web.get("/passkeys").status_code == 200
    monkeypatch.setattr(time, "time", lambda: real + 901)
    assert _goes_to_login(web.get("/passkeys"))
    csrf = _session(web).get("csrf", "")
    assert _goes_to_login(_post(web, "/passkeys/register/options", csrf=csrf))


def test_app_link_session_is_not_kept_after_the_browser_closes(web):
    r = _open(web, _app_link(web))
    cookie = r.headers["Set-Cookie"]
    assert "Expires=" not in cookie and "Max-Age" not in cookie


def test_app_link_session_ends_with_other_sessions(web):
    _open(web, _app_link(web))
    assert web.get("/passkeys").status_code == 200
    accounts.end_web_sessions(1)
    assert _goes_to_login(web.get("/passkeys"))


def test_app_link_refused_for_a_dormant_user(web):
    other = accounts.create("sam@example.com", "sam's long test password", name="Sam Example")
    path = _app_link(web, other.id)
    with tenancy.unscoped(), session_scope() as s:
        s.get(User, other.id).disabled_at = datetime.now(UTC)
    r = web.get(path)
    assert r.status_code == 410 and LINK_EXPIRED in r.text
    assert "user_id" not in _session(web)


def test_app_link_session_refused_once_dormant(web):
    other = accounts.create("sam@example.com", "sam's long test password", name="Sam Example")
    _open(web, _app_link(web, other.id))
    with tenancy.unscoped(), session_scope() as s:
        s.get(User, other.id).disabled_at = datetime.now(UTC)
    assert _goes_to_login(web.get("/passkeys"))


def test_app_link_session_with_an_unknown_scope_is_refused(web):
    login(web)
    with web.session_transaction() as s:
        s["scope"] = "something else"
        s["until"] = 9e12
    assert _goes_to_login(web.get("/passkeys"))


def test_app_link_shows_back_to_the_app(web):
    _open(web, _app_link(web))
    page = web.get("/passkeys").text
    assert '<a href="healthsync://passkeys/done">Back to the app</a>' in page
    assert TEST_EMAIL in page  # names the account, so a link sent by someone else is noticed


def test_app_link_token_is_stored_hashed(web):
    from healthsync.db.models import OAuthGrant

    token = _app_link(web).rsplit("/", 1)[1]
    with session_scope() as s:
        rows = [g for g in s.query(OAuthGrant) if g.kind == "pk_link"]
        assert len(rows) == 1 and rows[0].token_hash != token and rows[0].data == {"user_id": 1}


def test_caddy_keeps_the_app_link_out_of_the_access_log():
    from pathlib import Path

    caddyfile = (Path(__file__).parent.parent / "deploy" / "Caddyfile").read_text()
    # Once in Caddy's own log (failed requests are written there with their URI) and once in the access log.
    rule = r"request>uri regexp \^/passkeys/open/\S+ /passkeys/open/REDACTED"
    assert len(re.findall(rule, caddyfile)) == 2, caddyfile


# ---------------------------------------------------------------- step-up before sensitive changes

STEP_UP = "Confirm it is you first."
CONFIRM = "Confirm it is you"
CONFIRMED = "Thanks. You can change your passkeys for the next 10 minutes."


def _confirm_password(client, password=TEST_PASSWORD, ip="10.0.0.1"):
    r = client.post("/passkeys/confirm", data={"csrf": _page_csrf(client), "password": password},
                    headers={"X-Forwarded-For": ip})
    return r


def _confirm_passkey(client, auth, ip="10.0.0.1"):
    csrf = _page_csrf(client)
    opts = _post(client, "/passkeys/confirm/options", csrf=csrf, ip=ip)
    assert opts.status_code == 200, opts.text
    opts = opts.get_json()
    return _post(client, "/passkeys/confirm/verify", {"ticket": opts["ticket"], "credential": auth.get(opts)}, csrf=csrf, ip=ip)


def _can_add(client) -> bool:
    r = _post(client, "/passkeys/register/options", csrf=_page_csrf(client))
    if r.status_code == 200:
        return True
    assert r.status_code == 403 and r.get_json() == {"error": STEP_UP}, (r.status_code, r.text)
    return False


def test_app_link_session_must_confirm_before_changes(web):
    _key()
    _open(web, _app_link(web))
    page = web.get("/passkeys").text
    assert CONFIRM in page and 'action="/passkeys/confirm"' in page and "Confirm with a passkey" in page
    assert 'data-passkey="register"' not in page  # no Add button until confirmed
    assert not _can_add(web)
    r = web.post("/passkeys/register/verify", json={"ticket": "x", "credential": {}},
                 headers={"X-CSRF-Token": _page_csrf(web)})
    assert r.status_code == 403 and r.get_json() == {"error": STEP_UP}
    _action(web, action="password_signin", on="0")
    assert accounts.get(1).password_signin
    assert STEP_UP in web.get("/passkeys").text
    _action(web, action="remove", passkey=str(_passkey_rows()[0].id))
    assert len(_passkey_rows()) == 1
    # Renaming changes nothing that matters, so it needs no confirming.
    _action(web, action="rename", passkey=str(_passkey_rows()[0].id), name="Renamed")
    assert _passkey_rows()[0].name == "Renamed"


def test_confirm_with_password(web):
    _open(web, _app_link(web))
    r = _confirm_password(web)
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys"
    page = web.get("/passkeys").text
    assert CONFIRMED in page and 'data-passkey="register"' in page and 'action="/passkeys/confirm"' not in page
    assert _can_add(web)
    assert _session(web)["scope"] == "passkeys"  # still the short session, only confirmed
    assert _goes_to_login(web.get("/profile"))


def test_confirm_with_a_passkey(web):
    auth = _key()
    _open(web, _app_link(web))
    r = _confirm_passkey(web, auth)
    assert r.get_json() == {"redirect": "/passkeys"}, r.get_json()
    _action(web, action="password_signin", on="0")
    assert not accounts.get(1).password_signin


def test_confirm_with_another_accounts_passkey_refused(web):
    other = accounts.create("sam@example.com", "sam's long test password", name="Sam Example")
    theirs = _key(other.id)
    _open(web, _app_link(web))
    r = _confirm_passkey(web, theirs)
    assert r.status_code == 400 and r.get_json() == {"error": DID_NOT_WORK}
    assert not _can_add(web)


def test_confirm_with_wrong_password_fails_and_is_throttled(web):
    _open(web, _app_link(web))
    r = _confirm_password(web, "not the password at all")
    assert r.status_code == 302
    page = web.get("/passkeys").text
    assert NO_MATCH in page and HINT in page
    assert not _can_add(web)
    for _ in range(5):
        _confirm_password(web, "not the password at all")
    _confirm_password(web)  # the right password, but blocked now
    assert TOO_MANY in web.get("/passkeys").text
    assert not _can_add(web)


def test_confirm_with_password_refused_when_password_sign_in_is_off(web):
    _key()
    accounts.set_password_signin(1, False)
    _open(web, _app_link(web))
    assert 'action="/passkeys/confirm"' not in web.get("/passkeys").text  # only the passkey is offered
    _confirm_password(web)
    assert NO_MATCH in web.get("/passkeys").text
    assert not _can_add(web)


def test_fresh_sign_in_can_add_at_once(web):
    login(web)
    assert CONFIRM not in web.get("/passkeys").text
    _add_on_page(web, name="Laptop")


def test_fresh_passkey_sign_in_can_add_at_once(web):
    auth = _key()
    csrf = _csrf(web)
    opts = _options(web, csrf)
    assert _verify(web, csrf, opts, auth.get(opts)).status_code == 200
    assert _can_add(web)


def test_confirm_again_after_10_minutes(web, monkeypatch):
    import time

    _key()
    login(web)
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 590)
    assert _can_add(web)
    monkeypatch.setattr(time, "time", lambda: real + 601)
    assert not _can_add(web)
    assert CONFIRM in web.get("/passkeys").text
    _action(web, action="password_signin", on="0")
    assert accounts.get(1).password_signin
    _confirm_password(web)
    assert _can_add(web)


def test_short_session_confirmation_also_lapses(web, monkeypatch):
    import time

    _open(web, _app_link(web))
    _confirm_password(web)
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 601)
    assert not _can_add(web)


def test_reset_link_counts_as_confirming(web):
    token = accounts.create_reset(1)
    page = web.get(f"/reset/{token}").text
    csrf = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    new = "a brand new long password"
    r = web.post(f"/reset/{token}", data={"csrf": csrf, "password": new, "password2": new})
    assert r.headers["Location"] == "/passkeys?after=reset"
    assert CONFIRM not in web.get("/passkeys?after=reset").text
    assert _can_add(web)


def test_turning_password_sign_in_on_needs_no_confirming(web, monkeypatch):
    import time

    _key()
    login(web)
    _action(web, action="password_signin", on="0")
    real = time.time()
    monkeypatch.setattr(time, "time", lambda: real + 601)
    _action(web, action="password_signin", on="1")
    assert accounts.get(1).password_signin


# ---------------------------------------------------------------- leaving the short session


def test_this_is_not_me_ends_the_short_session(web):
    _open(web, _app_link(web))
    page = web.get("/passkeys").text
    assert 'action="/passkeys/not-me"' in page and "This is not me" in page
    r = web.post("/passkeys/not-me", data={"csrf": "wrong"})
    assert r.status_code == 400 and _session(web).get("user_id") == 1  # needs the form's token
    r = web.post("/passkeys/not-me", data={"csrf": _page_csrf(web)})
    assert r.status_code == 200 and "Go back to the app and sign in with your own account." in r.text
    assert "user_id" not in _session(web)
    assert _goes_to_login(web.get("/passkeys"))


def test_not_me_only_on_the_short_session(web):
    login(web)
    assert "This is not me" not in web.get("/passkeys").text


def test_sign_out_from_the_short_session(web):
    _open(web, _app_link(web))
    page = web.get("/passkeys").text
    assert re.search(r'<form method=post action="/logout">.*?Sign out</button></form>', page, re.S)
    r = web.post("/logout", data={"csrf": "wrong"})
    assert r.status_code == 400 and _session(web).get("user_id") == 1  # a deliberate sign-out, CSRF checked
    r = web.post("/logout", data={"csrf": _page_csrf(web)})
    assert _goes_to_login(r) and "user_id" not in _session(web)


# ---------------------------------------------------------------- opening the link, edge cases


def test_app_link_spent_even_if_opening_fails(web, monkeypatch, caplog):
    import logging

    path = _app_link(web)
    token = path.rsplit("/", 1)[1]

    def broken(_uid):
        raise RuntimeError("database went away")

    monkeypatch.setattr(accounts, "get", broken)
    with caplog.at_level(logging.DEBUG):
        r = web.get(path)
    assert r.status_code == 410 and LINK_EXPIRED in r.text
    assert token not in caplog.text
    monkeypatch.undo()
    assert web.get(path).status_code == 410  # spent, though opening failed


def test_app_link_ignores_next(web):
    path = _app_link(web)
    r = web.get(path + "?next=https://evil.example/")
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys"


def test_short_session_without_until_signs_out(web):
    _open(web, _app_link(web))
    with web.session_transaction() as s:
        del s["until"]
    assert _goes_to_login(web.get("/passkeys"))
    _open(web, _app_link(web))
    with web.session_transaction() as s:
        s["until"] = "later"
    assert _goes_to_login(web.get("/passkeys"))
