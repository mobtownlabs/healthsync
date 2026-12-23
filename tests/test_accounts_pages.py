"""Invites, sign-up, profile, password resets, admin, export and account deletion."""

import io
import re
import zipfile
from datetime import datetime

import pytest

from healthsync import accounts, meal_tags, tenancy
from healthsync.db import models
from healthsync.db.models import GlucoseReading, OAuthGrant
from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.test_web import login

NEW_PASSWORD = "another long passphrase"


@pytest.fixture
def keys_ok(monkeypatch):
    """Any key that starts with sk-ant- is accepted, without calling Anthropic."""
    monkeypatch.setattr(meal_tags, "check_api_key", lambda k: None if k.startswith("sk-ant-") else "Not a key.")


def _form(client, path):
    page = client.get(path)
    token = re.search(r'name=csrf value="([^"]*)"', page.text)
    return page, token.group(1) if token else ""


def _signup(client, token, **fields):
    _, csrf = _form(client, f"/invite/{token}")
    data = {"csrf": csrf, "email": "pat@example.com", "name": "Pat", "password": NEW_PASSWORD,
            "password2": NEW_PASSWORD, "api_key": "sk-ant-test", "accept": "yes", **fields}
    return client.post(f"/invite/{token}", data=data)


def test_invite_sign_up(web, keys_ok):
    token = accounts.create_invite(1)
    assert b"Anthropic API key" in web.get(f"/invite/{token}").data
    r = _signup(web, token, password2="something else entirely")
    assert r.status_code == 200 and b"do not match" in r.data
    r = _signup(web, token, api_key="nope")
    assert b"Not a key" in r.data and accounts.find("pat@example.com") is None
    r = _signup(web, token)
    assert r.status_code == 302 and "/profile" in r.headers["Location"]
    user = accounts.find("pat@example.com")
    assert user and not user.is_admin
    assert tenancy.user_token_store(user.id).load(meal_tags.API_KEY_NAME)["key"] == "sk-ant-test"
    assert b"Welcome to healthsync" in web.get("/profile?welcome=1").data
    # The link works once.
    assert web.get(f"/invite/{token}").status_code == 410


def test_invite_locked_to_email(web, keys_ok):
    token = accounts.create_invite(1, "Invited@Example.com")
    _signup(web, token, email="someone.else@example.com")
    assert accounts.find("someone.else@example.com") is None
    _signup(web, token, email="invited@example.com")
    assert accounts.find("invited@example.com") is not None


def test_new_user_sees_only_their_data(web, keys_ok):
    with models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=111, device="d", source="t"))
    _signup(web, accounts.create_invite(1))
    assert b"No glucose readings yet" in web.get("/").data


def test_admin_page(web):
    login(web)
    _, csrf = _form(web, "/admin")
    r = web.post("/admin", data={"csrf": csrf, "action": "invite", "email": ""})
    link = re.search(r'value="(https://health\.test/invite/[^"]+)"', r.text)
    assert link and "only time the link is shown" in r.text
    assert len(accounts.pending_invites()) == 1
    web.post("/admin", data={"csrf": csrf, "action": "revoke", "invite": accounts.pending_invites()[0].token_hash})
    assert accounts.pending_invites() == []
    with pytest.raises(accounts.AccountError):
        accounts.create_invite(1, TEST_EMAIL)  # already has an account


def test_non_admin_cannot_open_admin(web, keys_ok):
    _signup(web, accounts.create_invite(1))
    assert web.get("/admin").status_code == 403


def test_password_reset_ends_other_sessions_and_claude(web):
    import time

    login(web)
    with models.session_scope() as s:
        s.add(OAuthGrant(token_hash="x" * 64, kind="refresh", client_id="c", data={"user_id": 1}, expires_at=time.time() + 999))
    token = accounts.create_reset(1)
    other = web.application.test_client()
    _, csrf = _form(other, f"/reset/{token}")
    r = other.post(f"/reset/{token}", data={"csrf": csrf, "password": NEW_PASSWORD, "password2": NEW_PASSWORD})
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys?after=reset"
    assert web.get("/").status_code == 302  # the first browser is signed out
    with models.session_scope() as s:
        assert s.query(OAuthGrant).count() == 0  # Claude must sign in again
    assert accounts.authenticate(TEST_EMAIL, NEW_PASSWORD)
    assert other.get(f"/reset/{token}").status_code == 410  # used once


def test_profile_updates(web):
    login(web)
    _, csrf = _form(web, "/profile")
    web.post("/profile", data={"csrf": csrf, "action": "about", "name": "Pat", "sex": "female", "birth_date": "1980-05-01",
                               "height_ft": "5", "height_in": "6", "timezone": "America/Chicago"})
    prof = tenancy.current_profile()
    assert (prof.sex, prof.birth_date, prof.timezone) == ("female", "1980-05-01", "America/Chicago")
    assert abs(prof.height_cm - 167.6) < 0.1
    page = web.get("/profile").text
    assert 'value="5"' in page and 'value="6"' in page
    r = web.post("/profile", data={"csrf": csrf, "action": "about", "timezone": "Mars/Olympus"}, follow_redirects=True)
    assert b"time zone from the list" in r.data
    web.post("/profile", data={"csrf": csrf, "action": "medications", "medications": "ExampleMed", "drug_aliases": "brand=examplemed"})
    assert tenancy.current_profile().drug_alias_map == {"brand": "examplemed"}


def test_change_password(web):
    login(web)
    other = web.application.test_client()
    login(other)
    _, csrf = _form(web, "/profile")
    r = web.post("/profile", data={"csrf": csrf, "action": "password", "current": "wrong", "password": NEW_PASSWORD,
                                   "password2": NEW_PASSWORD}, follow_redirects=True)
    assert b"current password is not right" in r.data
    web.post("/profile", data={"csrf": csrf, "action": "password", "current": TEST_PASSWORD, "password": NEW_PASSWORD,
                               "password2": NEW_PASSWORD})
    assert web.get("/profile").status_code == 200  # this browser stays signed in
    assert other.get("/profile").status_code == 302  # the other one is signed out


def test_export_contains_only_my_data(web, keys_ok):
    with models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=111, device="d", source="t"))
    _signup(web, accounts.create_invite(1))
    uid = accounts.find("pat@example.com").id
    with tenancy.as_user(uid), models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=222, device="d", source="t"))
    r = web.get("/profile/export")
    zf = zipfile.ZipFile(io.BytesIO(r.data))
    glucose = zf.read("glucose_readings.csv").decode()
    assert "222" in glucose and "111" not in glucose and "user_id" not in glucose
    assert "pat@example.com" in zf.read("profile.json").decode()
    assert "sk-ant" not in "".join(zf.read(n).decode() for n in zf.namelist())  # no keys or tokens


def test_delete_account(web, keys_ok, monkeypatch):
    import httpx

    from healthsync.collectors import strava

    monkeypatch.setattr(strava, "_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    with models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=111, device="d", source="t"))
    _signup(web, accounts.create_invite(1))
    uid = accounts.find("pat@example.com").id
    with tenancy.as_user(uid), models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=222, device="d", source="t"))
    tenancy.user_token_store(uid).save("strava", {"access_token": "a", "refresh_token": "r", "expires_at": 9e9})
    _, csrf = _form(web, "/profile")
    web.post("/profile", data={"csrf": csrf, "action": "delete", "confirm_email": "wrong@example.com", "current": NEW_PASSWORD})
    assert accounts.find("pat@example.com") is not None
    r = web.post("/profile", data={"csrf": csrf, "action": "delete", "confirm_email": "pat@example.com", "current": NEW_PASSWORD})
    assert r.status_code == 302
    assert accounts.find("pat@example.com") is None
    assert tenancy.user_token_store(uid).load(meal_tags.API_KEY_NAME) is None
    assert tenancy.user_token_store(uid).load("strava") is None
    with tenancy.unscoped(), models.session_scope() as s:
        assert [g.mg_dl for g in s.query(GlucoseReading)] == [111]  # the other account's data is untouched
    with pytest.raises(accounts.AccountError, match="only owner"):
        accounts.delete_account(1)


def test_throttle_is_per_email(web):
    for _ in range(5):
        login(web, password="wrong password here", email="victim@example.com")
    assert b"Too many attempts" in login(web, password="wrong password here", email="victim@example.com").data
    assert login(web).status_code == 302  # another account still signs in


def test_forgot_password(web, monkeypatch):
    from healthsync import mailer

    assert b"Ask the person who invited you" in web.get("/forgot").data
    sent = []
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append((to, text)) or True)
    for email in (TEST_EMAIL, "nobody@example.com"):
        _, csrf = _form(web, "/forgot")
        r = web.post("/forgot", data={"csrf": csrf, "email": email}, follow_redirects=True)
        assert b"If that email has an account" in r.data
    assert len(sent) == 1 and sent[0][0] == TEST_EMAIL
    token = re.search(r"/reset/(\S+)", sent[0][1]).group(1)
    assert accounts.reset_user(token).id == 1


def test_disclaimer_must_be_accepted(web, keys_ok):
    token = accounts.create_invite(1)
    page = web.get(f"/invite/{token}").text
    assert "does not guarantee the security" in page and "HIPAA" in page and 'name=accept' in page
    r = _signup(web, token, accept="")
    assert b"tick the box" in r.data and accounts.find("pat@example.com") is None
    _signup(web, token)
    assert accounts.find("pat@example.com").terms_accepted_at is not None


def test_disclaimer_everywhere(web):
    page = web.get("/disclaimer").text
    assert "HIPAA" in page and "at your own risk" in page and "Green Mountain Systems AI Inc." in page
    assert "HIPAA" in web.get("/login").text
    login(web)
    assert 'href="/disclaimer"' in web.get("/profile").text  # footer link on every page


def _member(email="member@example.com", role="member"):
    user = accounts.create(email, NEW_PASSWORD, name=email.split("@")[0], role=role)
    return user


def test_roles(web):
    admin, member = _member("admin@example.com", "admin"), _member()
    login(web)
    _, csrf = _form(web, "/admin")
    page = web.get("/admin").text
    assert "Role for member@example.com" in page and "Account log" in page
    web.post("/admin", data={"csrf": csrf, "action": "role", "user": member.id, "role": "admin"})
    assert accounts.get(member.id).role == "admin"
    with pytest.raises(accounts.AccountError, match="Only an owner"):
        accounts.set_role(admin.id, member.id, "member")
    with pytest.raises(accounts.AccountError, match="Only an owner"):
        accounts.set_role(admin.id, 1, "member")
    with pytest.raises(accounts.AccountError, match="at least one owner"):
        accounts.set_role(1, 1, "member")  # the last owner cannot step down
    accounts.set_role(1, admin.id, "owner")
    accounts.set_role(admin.id, 1, "member")  # with another owner, the first owner can be changed
    assert accounts.get(1).role == "member"
    assert [e.action for e in accounts.recent_events()][:2] == ["role", "role"]


def test_admins_manage_members_only(web):
    admin, other_admin, member = _member("admin@example.com", "admin"), _member("a2@example.com", "admin"), _member()
    assert accounts.can_manage(admin, member) and not accounts.can_manage(admin, other_admin)
    assert not accounts.can_manage(admin, accounts.get(1)) and not accounts.can_manage(admin, admin)
    with pytest.raises(accounts.AccountError):
        accounts.set_dormant(admin.id, other_admin.id, True)
    member_client = web.application.test_client()
    login(member_client, password=NEW_PASSWORD, email=member.email)
    assert member_client.get("/admin").status_code == 403
    assert 'href="/admin"' not in member_client.get("/profile").text  # no Admin tab for members


def test_dormant_account(web):
    import time

    member = _member()
    member_client = web.application.test_client()
    assert login(member_client, password=NEW_PASSWORD, email=member.email).status_code == 302
    with models.session_scope() as s:
        s.add(OAuthGrant(token_hash="y" * 64, kind="refresh", client_id="c", data={"user_id": member.id}, expires_at=time.time() + 999))
    login(web)
    _, csrf = _form(web, "/admin")
    web.post("/admin", data={"csrf": csrf, "action": "dormant", "user": member.id})
    assert accounts.get(member.id).dormant
    assert member_client.get("/profile").status_code == 302  # signed out at once
    r = login(member_client, password=NEW_PASSWORD, email=member.email)
    assert r.status_code == 200 and b"That email and password do not match." in r.data
    assert accounts.authenticate(member.email, NEW_PASSWORD) is None  # Claude sign-in refused too
    with models.session_scope() as s:
        assert s.query(OAuthGrant).count() == 0
    from healthsync import jobs

    synced = []
    import unittest.mock as mock

    with mock.patch.object(jobs, "sync_user", side_effect=lambda *a, **k: synced.append(tenancy.current_user_id()) or {}):
        jobs.sync_all()
    assert member.id not in synced and 1 in synced
    web.post("/admin", data={"csrf": csrf, "action": "reactivate", "user": member.id})
    assert login(member_client, password=NEW_PASSWORD, email=member.email).status_code == 302
    with pytest.raises(accounts.AccountError, match="cannot change"):
        accounts.set_dormant(1, 1, True)  # nobody makes their own account dormant


def test_admin_deletes_account(web):
    member = _member()
    with tenancy.as_user(member.id), models.session_scope() as s:
        s.add(GlucoseReading(ts=datetime(2026, 11, 1, 8), mg_dl=150, device="d", source="t"))
    login(web)
    _, csrf = _form(web, "/admin")
    r = web.post("/admin", data={"csrf": csrf, "action": "delete", "user": member.id, "confirm_email": "wrong@example.com"}, follow_redirects=True)
    assert b"to confirm" in r.data and accounts.get(member.id) is not None
    web.post("/admin", data={"csrf": csrf, "action": "delete", "user": member.id, "confirm_email": member.email})
    assert accounts.get(member.id) is None
    with tenancy.unscoped(), models.session_scope() as s:
        assert s.query(GlucoseReading).count() == 0
    assert accounts.recent_events()[0].action == "deleted"


def test_reset_signs_in_and_offers_passkey(web):
    token = accounts.create_reset(1)
    page, csrf = _form(web, f"/reset/{token}")
    assert "This signs you out everywhere else, including Claude. Your passkeys are kept." in page.text
    assert "action value=continue" not in page.text  # password sign-in is on, so only the form
    assert f"Resetting the password for <strong>{TEST_EMAIL}</strong>" in page.text
    r = web.post(f"/reset/{token}", data={"csrf": csrf, "password": NEW_PASSWORD, "password2": NEW_PASSWORD})
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys?after=reset"
    assert web.get("/").status_code == 200
    page = web.get("/passkeys?after=reset").text
    assert "You are signed in. Add a passkey on this device so you can sign in next time." in page
    assert "You are signed in." not in web.get("/passkeys").text


def test_reset_continue_when_password_switched_off(web, monkeypatch):
    from healthsync import mailer, passkeys
    from tests.passkey_authenticator import SoftAuthenticator

    sent = []
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append(subject) or True)
    auth = SoftAuthenticator()
    opts = passkeys.registration_options(1, "setup")
    passkeys.register(1, "setup", opts["ticket"], auth.create(opts), name="Test key")
    accounts.set_password_signin(1, False)
    old_hash = accounts.get(1).password_hash
    sent.clear()
    token = accounts.create_reset(1)
    page, csrf = _form(web, f"/reset/{token}")
    assert "<button name=action value=continue>Continue</button>" in page.text
    # Without its CSRF field the Continue form would always fail, locking the person out.
    continue_form = re.search(r"<form method=post>(.*?)</form>", page.text, re.S).group(1)
    assert f'<input type=hidden name=csrf value="{csrf}">' in continue_form and "value=continue" in continue_form
    assert f"Resetting the password for <strong>{TEST_EMAIL}</strong>" in page.text
    assert "Or choose a password, which turns password sign-in back on" in page.text
    assert page.text.index("value=continue") < page.text.index("Or choose a password")
    r = web.post(f"/reset/{token}", data={"csrf": csrf, "action": "continue"})
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys?after=reset"
    assert web.get("/").status_code == 200
    user = accounts.get(1)
    assert user.password_hash == old_hash and not user.password_signin  # password unchanged, still off
    with tenancy.unscoped():
        assert passkeys.count(1) == 1  # passkeys kept
    assert sent == ["Your healthsync reset link was used"]
    assert web.get(f"/reset/{token}").status_code == 410  # used once


def test_reset_password_form_when_switched_off_turns_it_on(web):
    from healthsync import passkeys
    from tests.passkey_authenticator import SoftAuthenticator

    opts = passkeys.registration_options(1, "setup")
    passkeys.register(1, "setup", opts["ticket"], SoftAuthenticator().create(opts), name="Test key")
    accounts.set_password_signin(1, False)
    token = accounts.create_reset(1)
    _, csrf = _form(web, f"/reset/{token}")
    r = web.post(f"/reset/{token}", data={"csrf": csrf, "password": NEW_PASSWORD, "password2": NEW_PASSWORD})
    assert r.headers["Location"] == "/passkeys?after=reset"
    assert web.get("/").status_code == 200
    assert accounts.get(1).password_signin and accounts.password_sign_in(TEST_EMAIL, NEW_PASSWORD)


def _register_options(client):
    page = client.get("/passkeys").text
    csrf = re.search(r'name=csrf value="([^"]*)"', page).group(1)
    return client.post("/passkeys/register/options", headers={"X-CSRF-Token": csrf})


def _locked_member():
    """A member who signs in only with a passkey (made-up rows), password sign-in off."""
    member = _member()
    _give_passkeys(member.id, 1, password_signin=False)
    return member


def test_admin_copied_reset_link_must_set_a_password(web):
    from healthsync import mailer

    assert not mailer.enabled()  # email off, so the admin gets the link to copy
    member = _locked_member()
    old_hash = accounts.get(member.id).password_hash
    sent = accounts.issue_reset_link(1, member.id, lambda t: f"https://example.test/reset/{t}")
    token = sent["link"].rsplit("/", 1)[1]
    client = web.application.test_client()
    page, csrf = _form(client, f"/reset/{token}")
    assert "value=continue" not in page.text and "<h1>Choose a new password</h1>" in page.text
    r = client.post(f"/reset/{token}", data={"csrf": csrf, "action": "continue"})
    assert r.status_code == 200 and "Choose a new password with this link." in r.text
    assert client.get("/").status_code == 302  # not signed in
    user = accounts.get(member.id)
    assert user.password_hash == old_hash and not user.password_signin and accounts.reset_user(token) is not None
    _, csrf = _form(client, f"/reset/{token}")
    r = client.post(f"/reset/{token}", data={"csrf": csrf, "password": NEW_PASSWORD, "password2": NEW_PASSWORD})
    assert r.status_code == 302 and r.headers["Location"] == "/passkeys?after=reset"
    assert accounts.get(member.id).password_signin  # a new password turns password sign-in on
    assert client.get("/").status_code == 200
    with client.session_transaction() as s:
        assert "proved_at" not in s  # an admin saw this link, so it is not proof
    assert "Confirm it is you" in client.get("/passkeys").text
    r = _register_options(client)
    assert r.status_code == 403 and r.get_json() == {"error": "Confirm it is you first."}


def test_admin_link_that_was_emailed_keeps_continue(web, monkeypatch):
    from healthsync import mailer

    sent = []
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append(text) or True)
    member = _locked_member()
    assert accounts.issue_reset_link(1, member.id, lambda t: f"https://example.test/reset/{t}")["link"] is None
    token = re.search(r"https://example.test/reset/(\S+)", sent[0]).group(1)
    client = web.application.test_client()
    page, csrf = _form(client, f"/reset/{token}")
    assert "<button name=action value=continue>Continue</button>" in page.text
    r = client.post(f"/reset/{token}", data={"csrf": csrf, "action": "continue"})
    assert r.headers["Location"] == "/passkeys?after=reset"
    assert _register_options(client).status_code == 200  # an emailed link is still proof


def test_admin_link_shown_when_email_fails_must_set_a_password(web, monkeypatch):
    from healthsync import mailer

    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: False)
    member = _locked_member()
    token = accounts.issue_reset_link(1, member.id, lambda t: t)["link"]
    with pytest.raises(accounts.AccountError, match="Choose a new password"):
        accounts.redeem_reset_without_password(token)


def test_reset_page_escapes_the_email(web):
    with models.session_scope() as s:  # a made-up address that would be markup if not escaped
        s.get(models.User, 1).email = "<b>x</b>@example.com"
    page = web.get(f"/reset/{accounts.create_reset(1)}").text
    assert "Resetting the password for <strong>&lt;b&gt;x&lt;/b&gt;@example.com</strong>" in page


def test_profile_links_to_passkeys(web):
    login(web)
    page = web.get("/profile").text
    assert 'id=passkeys' in page and 'href="/passkeys"' in page


# ---------------------------------------------------------------- admin help for someone locked out


def _give_passkeys(user_id, n=2, password_signin=True):
    """Made-up passkey rows for an account (no real credential), and password sign-in off if asked."""
    from healthsync.db.models import Passkey, User

    with tenancy.unscoped(), models.session_scope() as s:
        for i in range(n):
            s.add(Passkey(user_id=user_id, credential_id=f"cred-{user_id}-{i}", public_key=b"secret-key-bytes",
                          name=f"Key {i}", transports=[]))
        s.get(User, user_id).password_signin = password_signin


def _passkey_rows(user_id):
    from healthsync.db.models import Passkey

    with tenancy.unscoped(), models.session_scope() as s:
        return s.query(Passkey).filter(Passkey.user_id == user_id).count()


@pytest.fixture
def outbox(monkeypatch):
    from healthsync import mailer

    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append((to, subject, text)) or True)
    return sent


def test_admin_remove_passkeys(web, outbox):
    member = _member()
    member_client = web.application.test_client()
    assert login(member_client, password=NEW_PASSWORD, email=member.email).status_code == 302
    _give_passkeys(member.id, 2, password_signin=False)  # then they switch password sign-in off
    _give_passkeys(1, 1)  # the owner's own passkey must stay
    with models.session_scope() as s:  # app and Claude sign-ins for the member and for the admin
        for uid in (member.id, 1):
            s.add(OAuthGrant(token_hash=f"g{uid}".ljust(64, "0"), kind="refresh", client_id="c", data={"user_id": uid}, expires_at=9e12))
    assert member_client.get("/profile").status_code == 200
    login(web)
    page, csrf = _form(web, "/admin")
    assert "2 passkeys" in page.text and "Password sign-in off" in page.text
    assert "Remove passkeys" in page.text and "Turn on password sign-in" in page.text
    assert "secret-key-bytes" not in page.text and "cred-" not in page.text
    r = web.post("/admin", data={"csrf": csrf, "action": "remove_passkeys", "user": member.id}, follow_redirects=True)
    assert r.status_code == 200 and "Removed 2 passkeys" in r.text
    assert _passkey_rows(member.id) == 0 and _passkey_rows(1) == 1
    assert accounts.get(member.id).password_signin is True
    event = accounts.recent_events()[0]
    assert (event.action, event.actor_id, event.target_id, event.detail) == ("passkeys removed", 1, member.id, "2 passkeys")
    assert "Passkeys removed" in web.get("/admin").text
    assert [m[0] for m in outbox] == [member.email]
    assert "removed your passkeys" in outbox[0][2]
    assert member_client.get("/profile").status_code == 302  # their other browsers are signed out
    with models.session_scope() as s:  # their app and Claude sign-ins ended, the admin's did not
        assert [g.data["user_id"] for g in s.query(OAuthGrant)] == [1]
    assert web.get("/profile").status_code == 200  # the admin's own session is untouched
    assert accounts.get(1).session_version == 0


def test_admin_turns_password_signin_on(web, outbox):
    member = _member()
    member_client = web.application.test_client()
    assert login(member_client, password=NEW_PASSWORD, email=member.email).status_code == 302
    _give_passkeys(member.id, 1, password_signin=False)
    assert member_client.get("/profile").status_code == 200
    login(web)
    _, csrf = _form(web, "/admin")
    web.post("/admin", data={"csrf": csrf, "action": "password_signin_on", "user": member.id})
    assert accounts.get(member.id).password_signin is True
    assert _passkey_rows(member.id) == 1  # passkeys stay
    event = accounts.recent_events()[0]
    assert (event.action, event.actor_id, event.target_id) == ("password sign-in on", 1, member.id)
    assert "Password sign-in turned on" in web.get("/admin").text
    assert len(outbox) == 1 and "turned password sign-in back on" in outbox[0][2]
    assert member_client.get("/profile").status_code == 302
    assert web.get("/profile").status_code == 200


def test_members_cannot_help(web, outbox):
    member, other = _member(), _member("other@example.com")
    _give_passkeys(other.id, 1, password_signin=False)
    member_client = web.application.test_client()
    login(member_client, password=NEW_PASSWORD, email=member.email)
    # The page refuses before it reads the form (CSRF too: they have no Admin page token).
    r = member_client.post("/admin", data={"csrf": "x", "action": "remove_passkeys", "user": other.id})
    assert r.status_code in (400, 403)
    with pytest.raises(accounts.PermissionDenied):
        accounts.admin_remove_passkeys(member.id, other.id)
    with pytest.raises(accounts.PermissionDenied):
        accounts.admin_password_signin_on(member.id, other.id)
    assert _passkey_rows(other.id) == 1 and accounts.get(other.id).password_signin is False
    assert outbox == [] and accounts.recent_events() == []


def test_admin_cannot_help_an_owner(web, outbox):
    admin = _member("admin@example.com", "admin")
    other_admin = _member("a2@example.com", "admin")
    _give_passkeys(1, 1, password_signin=False)
    _give_passkeys(other_admin.id, 1, password_signin=False)
    for target in (1, other_admin.id, admin.id):
        with pytest.raises(accounts.PermissionDenied):
            accounts.admin_remove_passkeys(admin.id, target)
        with pytest.raises(accounts.PermissionDenied):
            accounts.admin_password_signin_on(admin.id, target)
    with pytest.raises(accounts.PermissionDenied):  # nor can an owner on themselves
        accounts.admin_remove_passkeys(1, 1)
    assert _passkey_rows(1) == 1 and _passkey_rows(other_admin.id) == 1
    assert outbox == [] and accounts.recent_events() == []
    # An admin does reach members.
    member = _member()
    _give_passkeys(member.id, 1)
    assert accounts.admin_remove_passkeys(admin.id, member.id) == 1


def test_admin_passkey_actions_need_csrf(web, outbox):
    member = _member()
    _give_passkeys(member.id, 1)
    login(web)
    r = web.post("/admin", data={"action": "remove_passkeys", "user": member.id})
    assert r.status_code == 400 and _passkey_rows(member.id) == 1
    r = web.post("/admin", data={"csrf": "wrong", "action": "remove_passkeys", "user": member.id})
    assert r.status_code == 400 and _passkey_rows(member.id) == 1 and outbox == []


def test_admin_actions_on_nothing_to_do(web):
    member = _member()
    with pytest.raises(accounts.AccountError, match="no passkeys"):
        accounts.admin_remove_passkeys(1, member.id)
    with pytest.raises(accounts.AccountError, match="already on"):
        accounts.admin_password_signin_on(1, member.id)


def test_admin_buttons_hidden_when_nothing_to_do(web):
    _member()
    login(web)
    page = web.get("/admin").text
    assert "Remove passkeys" not in page and "Turn on password sign-in" not in page


def test_admin_page_escapes_hostile_email(web):
    """A hostile address must never reach inline script. The confirm text sits in a data attribute."""
    from healthsync.db.models import User

    hostile = "x');alert(1);('@a.b"
    with models.session_scope() as s:  # create() refuses it now, so plant it as an old account would be
        s.add(User(email=hostile, password_hash="!", name="x", role="member"))
    login(web)
    page = web.get("/admin").text
    assert "');alert(1)" not in page
    for attr in re.findall(r' on\w+="([^"]*)"', page):
        assert "alert" not in attr and "x&#39;" not in attr
    assert "data-confirm=" in page and "x&#39;);alert(1);(&#39;@a.b" in page


@pytest.mark.parametrize("bad", ["x');alert(1);('@a.b", "a<b@c.de", 'a"b@c.de', "a b@c.de", "a(b)@c.de", "a;b@c.de",
                                 "a\x01b@c.de", "a`b@c.de", "a@b", "@c.de", "a@@c.de", "a\\b@c.de"])
def test_hostile_email_refused(db, bad):
    with pytest.raises(accounts.AccountError, match="valid email"):
        accounts.create(bad, NEW_PASSWORD)
    with pytest.raises(accounts.AccountError, match="valid email"):
        accounts.create_invite(1, bad)


def test_normal_emails_still_work(db):
    for good in ("a+b@mail.example.co.uk", "Pat_1-2@Example.com"):
        assert accounts.create(good, NEW_PASSWORD).email == good.lower()
    assert accounts.create_invite(1, "new.person@example.com")
