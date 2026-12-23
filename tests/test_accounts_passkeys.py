"""Accounts around passkeys: the password switch, session_version, reset links, notice emails,
export and deletion."""

import csv
import hashlib
import io
import time
import zipfile

import pytest
from sqlalchemy import select

from healthsync import accounts, mailer, passkeys, tenancy
from healthsync.db.models import OAuthGrant, Passkey, PasswordReset, User, session_scope
from tests.conftest import TEST_EMAIL, TEST_PASSWORD
from tests.passkey_authenticator import SoftAuthenticator


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: out.append((to, subject, text)) or True)
    return out


def _add_key(user_id: int = 1, name: str = "Laptop") -> Passkey:
    auth = SoftAuthenticator()
    opts = passkeys.registration_options(user_id, "b")
    return passkeys.register(user_id, "b", opts["ticket"], auth.create(opts), name=name)


def _user(user_id: int = 1) -> User:
    return accounts.get(user_id)


def test_password_version_unchanged_for_existing_accounts(db):
    user = _user()
    assert user.session_version == 0
    assert accounts.password_version(user) == hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]
    assert accounts.password_version(None) == hashlib.sha256(b"").hexdigest()[:16]


def test_end_web_sessions_changes_password_version(db):
    before = accounts.password_version(_user())
    accounts.end_web_sessions(1)
    after = accounts.password_version(_user())
    assert _user().session_version == 1 and after != before
    accounts.end_web_sessions(1)
    assert accounts.password_version(_user()) not in (before, after)


def test_password_refused_when_switched_off(db):
    assert accounts.password_sign_in(TEST_EMAIL, TEST_PASSWORD).id == 1
    _add_key()
    accounts.set_password_signin(1, False)
    # The right password looks exactly like a wrong one, so a guesser learns nothing.
    assert accounts.password_sign_in(TEST_EMAIL, TEST_PASSWORD) is None
    assert accounts.password_sign_in(TEST_EMAIL, "not the password at all") is None
    # authenticate is unchanged (account deletion checks the password with it).
    assert accounts.authenticate(TEST_EMAIL, TEST_PASSWORD).id == 1


def test_switch_off_needs_a_passkey(db):
    with pytest.raises(accounts.AccountError) as err:
        accounts.set_password_signin(1, False)
    assert str(err.value) == "Add a passkey before turning off password sign-in."
    assert _user().password_signin is True
    assert _user().session_version == 0


def test_switch_changes_end_other_browsers(db):
    _add_key()
    accounts.set_password_signin(1, False)
    assert _user().password_signin is False and _user().session_version == 1
    accounts.set_password_signin(1, True)
    assert _user().password_signin is True and _user().session_version == 2


def test_removing_last_passkey_turns_password_back_on(db):
    first = _add_key(name="One")
    accounts.set_password_signin(1, False)
    version = _user().session_version
    accounts.remove_passkey(1, first.id)
    assert passkeys.count(1) == 0
    assert _user().password_signin is True
    assert _user().session_version == version + 1


def test_removing_one_of_two_passkeys_keeps_switch_off(db):
    first, _second = _add_key(name="One"), _add_key(name="Two")
    accounts.set_password_signin(1, False)
    accounts.remove_passkey(1, first.id)
    assert passkeys.count(1) == 1 and _user().password_signin is False


def test_remove_passkey_of_someone_else_is_refused(db):
    with session_scope() as s:
        s.add(User(id=2, email="two@example.com", password_hash="x", name="", role="member", timezone="UTC"))
    key = _add_key()
    with tenancy.as_user(2), pytest.raises(accounts.AccountError):
        accounts.remove_passkey(2, key.id)
    assert passkeys.count(1) == 1


def test_reset_keeps_passkeys_and_sends_notice(db, sent):
    _add_key()
    sent.clear()
    accounts.set_password_signin(1, False)
    token = accounts.create_reset(1)
    accounts.redeem_reset(token, "a brand new passphrase")
    assert passkeys.count(1) == 1
    assert _user().password_signin is True and _user().session_version == 2  # the switch, then the reset
    assert [s[1] for s in sent] == ["Your healthsync reset link was used"]
    assert sent[0][0] == TEST_EMAIL


def test_reset_without_password_recovers(db, sent):
    import time as _t

    _add_key()
    accounts.set_password_signin(1, False)
    version = _user().session_version
    with session_scope() as s:
        s.add(OAuthGrant(token_hash="x" * 64, kind="refresh", client_id="c", data={"user_id": 1}, expires_at=_t.time() + 999))
    before_hash = _user().password_hash
    token = accounts.create_reset(1)
    sent.clear()
    user = accounts.redeem_reset_without_password(token)
    assert user.id == 1
    assert accounts.reset_user(token) is None  # used once
    with pytest.raises(accounts.AccountError):
        accounts.redeem_reset_without_password(token)
    assert _user().session_version == version + 1
    assert _user().password_hash == before_hash and _user().password_signin is False
    assert passkeys.count(1) == 1
    with session_scope() as s:
        assert s.query(OAuthGrant).count() == 0
    assert [s[1] for s in sent] == ["Your healthsync reset link was used"]


def test_reset_without_password_refused_while_password_sign_in_is_on(db):
    token = accounts.create_reset(1)
    with pytest.raises(accounts.AccountError):
        accounts.redeem_reset_without_password(token)
    assert accounts.reset_user(token) is not None  # still usable the normal way


def test_reset_link_lasts_one_hour(db, monkeypatch):
    assert accounts.RESET_HOURS == 1 and accounts.reset_life() == "1 hour"
    assert accounts.reset_life(24) == "24 hours"
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    token = accounts.create_reset(1)
    monkeypatch.setattr(time, "time", lambda: now + 3599)
    assert accounts.reset_user(token) is not None
    monkeypatch.setattr(time, "time", lambda: now + 3601)
    assert accounts.reset_user(token) is None


def _expiry_hours(token: str) -> float:
    from healthsync.security import token_hash

    with session_scope() as s:
        return (s.get(PasswordReset, token_hash(token)).expires_at - time.time()) / 3600


def test_admin_reset_link_life_follows_how_it_is_delivered(db, sent, monkeypatch):
    with session_scope() as s:
        s.add(User(id=2, email="two@example.com", password_hash="x", name="", role="member", timezone="UTC"))
    emailed = accounts.issue_reset_link(1, 2, lambda t: f"https://health.test/reset/{t}")
    assert emailed["sent_to"] == "two@example.com" and emailed["life"] == "1 hour"
    token = sent[-1][2].split("/reset/")[1].split()[0]
    assert 0.9 < _expiry_hours(token) <= 1
    assert "for 1 hour" in sent[-1][2]

    monkeypatch.setattr(mailer, "enabled", lambda: False)
    monkeypatch.setattr(mailer, "send", lambda *a: False)
    copied = accounts.issue_reset_link(1, 2, lambda t: f"https://health.test/reset/{t}")
    assert copied["link"] and copied["sent_to"] is None and copied["life"] == "24 hours"
    assert 23 < _expiry_hours(copied["link"].rsplit("/", 1)[1]) <= 24


def test_admin_reset_link_falls_back_when_mail_fails(db, monkeypatch):
    with session_scope() as s:
        s.add(User(id=2, email="two@example.com", password_hash="x", name="", role="member", timezone="UTC"))
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda *a: False)
    out = accounts.issue_reset_link(1, 2, lambda t: f"https://health.test/reset/{t}")
    # Mail looked on but failed: the link is shown, and its life is the one it really has.
    assert out["link"] and out["life"] == "1 hour"
    assert _expiry_hours(out["link"].rsplit("/", 1)[1]) <= 1


def test_offer_due_and_hidden_for_30_days(db):
    from datetime import UTC, datetime, timedelta

    assert accounts.passkey_offer_due(_user()) is True
    accounts.hide_passkey_offer(1)
    assert accounts.passkey_offer_due(_user()) is False
    with session_scope() as s:
        s.get(User, 1).passkey_offer_hidden_at = datetime.now(UTC) - timedelta(days=29)
    assert accounts.passkey_offer_due(_user()) is False
    with session_scope() as s:
        s.get(User, 1).passkey_offer_hidden_at = datetime.now(UTC) - timedelta(days=31)
    assert accounts.passkey_offer_due(_user()) is True
    accounts.hide_passkey_offer(1)
    _add_key()
    with session_scope() as s:
        s.get(User, 1).passkey_offer_hidden_at = None
    assert accounts.passkey_offer_due(_user()) is False  # someone with a passkey is never offered one


def test_export_lists_passkey_names_not_keys(db, tmp_path):
    _add_key(name="Laptop")
    path = tmp_path / "export.zip"
    accounts.export_zip(1, str(path))
    with zipfile.ZipFile(path) as zf:
        rows = list(csv.reader(io.StringIO(zf.read("passkeys.csv").decode())))
    header = rows[0]
    assert {"name", "created_at", "last_used_at"} <= set(header)
    for left_out in ("credential_id", "public_key", "sign_count", "transports"):
        assert left_out not in header
    assert rows[1][header.index("name")] == "Laptop"
    assert accounts.EXPORT_LEFT_OUT == {"passkeys": ("credential_id", "public_key", "sign_count", "transports")}


def test_delete_account_removes_passkeys(db):
    with session_scope() as s:
        s.add(User(id=2, email="two@example.com", password_hash="x", name="", role="member", timezone="UTC"))
    _add_key()  # the owner's passkey must survive the member's deletion
    with tenancy.as_user(2):
        key_auth = SoftAuthenticator()
        opts = passkeys.registration_options(2, "c")
        passkeys.register(2, "c", opts["ticket"], key_auth.create(opts), name="Phone")
    out = accounts.delete_account(2)
    assert out["rows"]["passkeys"] == 1
    with tenancy.unscoped(), session_scope() as s:
        assert [p.user_id for p in s.scalars(select(Passkey))] == [1]


def test_emails_sent_on_add_and_remove(db, sent):
    key = _add_key(name="Laptop")
    assert [s[1] for s in sent] == ["A passkey was added to your healthsync account"]
    assert "Laptop" in sent[0][2] and sent[0][0] == TEST_EMAIL
    accounts.remove_passkey(1, key.id)
    assert sent[-1][1] == "A passkey was removed from your healthsync account"
    assert "Laptop" in sent[-1][2]


def test_notify_without_mail_is_false_and_unknown_event_raises(db, monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_EMAIL_SENDER", "")
    from healthsync import config

    config.get_settings.cache_clear()
    assert accounts.notify(_user(), "reset used") is False
    with pytest.raises(ValueError):
        accounts.notify(_user(), "nonsense")


def test_notify_admin_changed(db, sent):
    assert accounts.notify(_user(), "admin changed", "removed your passkeys", admin="An Admin") is True
    assert sent[0][1] == "An admin changed how you sign in to healthsync"
    assert "removed your passkeys" in sent[0][2] and "An Admin" in sent[0][2]


def test_reset_without_password_refused_for_dormant_account(db):
    from datetime import UTC, datetime

    _add_key()
    accounts.set_password_signin(1, False)
    token = accounts.create_reset(1)
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    with pytest.raises(accounts.AccountError) as err:
        accounts.redeem_reset_without_password(token)
    assert str(err.value) == "This reset link has expired or was already used. Ask for a new one."
    from healthsync.security import token_hash

    with session_scope() as s:
        assert s.get(PasswordReset, token_hash(token)).used is False


def test_second_redeem_of_one_reset_fails_and_sends_one_notice(db, sent):
    token = accounts.create_reset(1)
    accounts.redeem_reset(token, "a brand new passphrase")
    with pytest.raises(accounts.AccountError):
        accounts.redeem_reset(token, "another new passphrase")
    assert accounts.authenticate(TEST_EMAIL, "a brand new passphrase")
    assert len(sent) == 1


def test_redeem_reset_loses_the_race_cleanly(db, sent, monkeypatch):
    """Both requests pass the check; only the one that marks the token used may set a password."""
    token = accounts.create_reset(1)
    first = accounts.reset_user(token)
    monkeypatch.setattr(accounts, "reset_user", lambda t: first)  # a second request that checked before the first finished
    accounts.redeem_reset(token, "a brand new passphrase")
    with pytest.raises(accounts.AccountError):
        accounts.redeem_reset(token, "another new passphrase")
    assert accounts.authenticate(TEST_EMAIL, "a brand new passphrase") and not accounts.authenticate(TEST_EMAIL, "another new passphrase")
    assert len(sent) == 1


def test_switching_off_ends_app_and_claude_sign_ins_but_switching_on_does_not(db):
    _add_key()

    def grant():
        with session_scope() as s:
            s.add(OAuthGrant(token_hash="y" * 64, kind="refresh", client_id="c", data={"user_id": 1}, expires_at=time.time() + 999))

    def grants():
        with session_scope() as s:
            return s.query(OAuthGrant).count()

    grant()
    accounts.set_password_signin(1, False)
    assert grants() == 0
    grant()
    accounts.set_password_signin(1, True)
    assert grants() == 1


def test_short_password_does_not_use_up_the_reset_link(db):
    token = accounts.create_reset(1)
    with pytest.raises(accounts.AccountError):
        accounts.redeem_reset(token, "short")
    assert accounts.reset_user(token) is not None
