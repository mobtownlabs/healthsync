"""Open sign-up: anyone may create an account on the website, in the apps (through the sign-in tab)
or from Claude's sign-in page. An emailed 6-digit code confirms the address before the account exists."""

import re
import urllib.parse

import pytest

from healthsync import accounts, legal, mailer
from healthsync.config import get_settings
from healthsync.mcp_server.oauth import APP_CLIENT_ID
from tests.test_api import APP_REDIRECT, _authorize, mcp  # noqa: F401  (mcp is a fixture)

PASSWORD = "a brand new passphrase"


@pytest.fixture
def mail(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append((to, subject, text)) or True)
    accounts.signup_throttle.failures.clear()
    return sent


def _csrf(page) -> str:
    found = re.search(r'name=csrf value="([^"]*)"', page.text)
    return found.group(1) if found else ""


def start(web, query="", **fields):
    page = web.get("/signup" + query)
    data = {"csrf": _csrf(page), "email": "new.person@example.com", "name": "New Person", "password": PASSWORD,
            "password2": PASSWORD, "accept": "yes", **fields}
    return web.post("/signup" + query, data=data)


def code_in(sent) -> str:
    return re.search(r"\b(\d{6})\b", sent[-1][2]).group(1)


def confirm(web, location, code):
    page = web.get(location)
    return web.post(location, data={"csrf": _csrf(page), "code": code})


def test_anyone_can_create_an_account_on_the_website(web, mail):
    page = web.get("/login")
    assert 'href="/signup"' in page.text and "Create an account" in page.text
    form = web.get("/signup")
    assert form.status_code == 200 and "Anthropic" not in form.text and "invite" not in form.text.lower()
    r = start(web)
    assert r.status_code == 302 and "/signup/" in r.headers["Location"]
    assert accounts.find("new.person@example.com") is None  # nothing exists until the code is entered
    (to, subject, text), = mail
    assert to == "new.person@example.com" and "code" in subject.lower() and "15 minutes" in text
    r = confirm(web, r.headers["Location"], code_in(mail))
    assert r.status_code == 302 and r.headers["Location"].endswith("/profile?welcome=1")  # as after an invite
    user = accounts.find("new.person@example.com")
    assert user and user.role == "member" and user.name == "New Person" and user.terms_version == legal.TERMS_VERSION
    assert user.setup_done_at is None  # a new account starts with the walkthrough
    assert web.get("/").status_code == 200 and "Sign in" not in web.get("/").text  # signed in


def test_form_problems_come_back_before_any_email(web, mail):
    assert "do not match" in start(web, password2="something else entirely").text
    assert "at least 12" in start(web, password="short", password2="short").text
    assert "tick the box" in start(web, accept="").text
    assert "valid email" in start(web, email="not an email").text
    assert mail == []


def test_a_wrong_code_five_times_ends_the_sign_up(web, mail):
    where = start(web).headers["Location"]
    right = code_in(mail)
    wrong = "000000" if right != "000000" else "111111"
    for tries_left in (4, 3, 2, 1):
        r = confirm(web, where, wrong)
        assert r.status_code == 400 and f"{tries_left}" in r.text
    r = confirm(web, where, wrong)
    assert "Start again" in r.text
    assert confirm(web, where, right).status_code in (400, 410)
    assert accounts.find("new.person@example.com") is None


def test_an_address_with_an_account_gets_an_email_not_a_page_that_says_so(web, mail):
    r = start(web, email="Owner@Example.com")
    assert r.status_code == 302 and "/signup/" in r.headers["Location"]  # the same as for a new address
    (to, subject, text), = mail
    assert to == "owner@example.com" and "already have" in text and "/forgot" in text
    assert not re.search(r"\b\d{6}\b", text)
    r = confirm(web, r.headers["Location"], "123456")
    assert r.status_code == 400 and accounts.find("owner@example.com").id == 1


def test_no_mail_means_no_sign_up_unless_the_code_may_be_shown(web, monkeypatch):
    accounts.signup_throttle.failures.clear()
    monkeypatch.setattr(mailer, "enabled", lambda: False)
    page = web.get("/signup")
    assert "not available" in page.text and "<form" not in page.text
    assert start(web).status_code == 403
    monkeypatch.setattr(get_settings(), "signup_code_on_page", True)
    where = start(web).headers["Location"]
    shown = re.search(r"the code: <strong>(\d{6})<", web.get(where).text).group(1)
    assert confirm(web, where, shown).status_code == 302 and accounts.find("new.person@example.com")


def test_sign_ups_are_limited_per_address_and_per_network(web, mail):
    for _ in range(accounts.SIGNUPS_PER_EMAIL):
        assert start(web).status_code == 302
    assert start(web).status_code == 429
    for i in range(accounts.SIGNUPS_PER_IP - accounts.SIGNUPS_PER_EMAIL):
        assert start(web, email=f"person{i}@example.com").status_code == 302
    assert start(web, email="one.more@example.com").status_code == 429


def test_the_app_signs_up_in_its_sign_in_tab_and_comes_back_signed_in(web, mcp, mail):  # noqa: F811
    r, verifier = _authorize(mcp)
    login = urllib.parse.urlparse(r.headers["location"])
    page = mcp.get(f"/mcp-login?{login.query}")
    request_id = urllib.parse.parse_qs(login.query)["request"][0]
    assert f'href="/signup?request={request_id}"' in page.text and "Create an account" in page.text
    r = start(web, f"?request={request_id}")
    r = confirm(web, r.headers["Location"], code_in(mail))
    assert r.status_code == 302 and r.headers["Location"].startswith(APP_REDIRECT + "?")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["Location"]).query)
    tok = mcp.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": APP_REDIRECT,
                                   "client_id": APP_CLIENT_ID, "code_verifier": verifier})
    assert tok.status_code == 200, tok.text
    assert tok.json()["access_token"] and accounts.find("new.person@example.com")


def test_create_in_the_app_opens_the_sign_up_form_directly(mcp):  # noqa: F811
    r, _ = _authorize(mcp, extra={"prompt": "create"})
    login = urllib.parse.urlparse(r.headers["location"])
    assert login.path == "/mcp-login" and "create=1" in login.query
    r = mcp.get(f"/mcp-login?{login.query}", follow_redirects=False)
    request_id = urllib.parse.parse_qs(login.query)["request"][0]
    assert r.status_code == 302 and r.headers["location"] == f"/signup?request={request_id}"
    plain, _ = _authorize(mcp)
    assert "create" not in plain.headers["location"]


def test_an_unknown_request_on_the_form_is_ignored(web, mail):
    r = start(web, "?request=made-up")
    r = confirm(web, r.headers["Location"], code_in(mail))
    assert r.status_code == 302 and "/signup" not in r.headers["Location"] and APP_REDIRECT not in r.headers["Location"]


def test_the_apps_sign_in_page_has_a_dark_mode(mcp):  # noqa: F811
    r, _ = _authorize(mcp)
    page = mcp.get(r.headers["location"]).text
    dark = re.search(r"@media \(prefers-color-scheme:dark\)\{([^@]*)\}", page)
    assert dark and "background:#191919" in dark.group(1) and "input" in dark.group(1)
    assert "background:#fbeaea" not in page.split("<body>")[1]  # the notice's colour comes from the styles


def test_a_claude_connector_still_asks_for_allow_after_sign_up(web, mail):
    """Only the healthsync app's own request is finished by sign-up. A Claude client goes back to its
    sign-in page, where the person reads what it may do and presses Allow."""
    from healthsync.mcp_server import oauth

    oauth._put("pending", "claude-request", "some-claude-client", {"redirect_uri": "https://claude.test/cb"}, 600)
    page = web.get("/signup?request=claude-request")
    assert "/mcp-login?request=claude-request" in page.text  # "Already have an account? Sign in" goes back there
    r = start(web, "?request=claude-request")
    r = confirm(web, r.headers["Location"], code_in(mail))
    assert r.status_code == 302 and r.headers["Location"] == "/mcp-login?request=claude-request"
    assert oauth.OwnerOAuthProvider().pending_client("claude-request") == "some-claude-client"  # not used up


def test_the_apps_request_waits_for_a_slow_sign_up(web, mcp, mail, monkeypatch):  # noqa: F811
    import time

    r, verifier = _authorize(mcp)
    request_id = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["request"][0]
    where = start(web, f"?request={request_id}").headers["Location"]
    later = time.time() + 14 * 60  # past the sign-in request's own 10 minutes, inside the code's 15
    monkeypatch.setattr(time, "time", lambda: later)
    r = confirm(web, where, code_in(mail))
    assert r.status_code == 302 and r.headers["Location"].startswith(APP_REDIRECT + "?code=")


def test_an_existing_address_costs_the_same_work(web, mail, monkeypatch):
    from healthsync import security

    hashed = []
    real = security.hash_passphrase
    monkeypatch.setattr(security, "hash_passphrase", lambda p: hashed.append(1) or real(p))
    start(web)
    start(web, email="owner@example.com")
    assert len(hashed) == 2  # the password is hashed for both, so the time taken says nothing


def test_open_sign_up_never_makes_an_owner(web, mail):
    from healthsync.db.models import User, session_scope

    with session_scope() as s:
        s.query(User).delete()
    r = start(web)
    confirm(web, r.headers["Location"], code_in(mail))
    assert accounts.find("new.person@example.com").role == "member"


def test_two_sign_ups_for_one_address_at_once(web, mail, monkeypatch):
    first = start(web).headers["Location"]
    first_code = code_in(mail)
    second = start(web).headers["Location"]
    second_code = code_in(mail)
    assert confirm(web, first, first_code).status_code == 302
    monkeypatch.setattr(accounts, "find", lambda email: None)  # as if both passed the check at once
    r = confirm(web, second, second_code)
    assert r.status_code in (400, 410) and "already exists" in r.text
