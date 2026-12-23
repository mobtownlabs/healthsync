"""Passkey registration and sign-in (healthsync.passkeys), answered by a software authenticator so the
real `webauthn` library checks every response."""

import time

import pytest
from sqlalchemy import select

from healthsync import passkeys, tenancy
from healthsync.db.models import Passkey, User, session_scope
from healthsync.passkeys import PasskeyError
from healthsync.security import LoginThrottle, hash_passphrase
from tests.passkey_authenticator import SoftAuthenticator

DID_NOT_WORK = "That passkey did not work. Try again, or sign in another way."
EXPIRED = "This sign-in expired. Start again."


def _add_user(uid: int, email: str, **extra) -> None:
    with session_scope() as s:
        s.add(User(id=uid, email=email, password_hash=hash_passphrase("another long passphrase"), name="",
                   role="member", timezone="UTC", **extra))


def _register(auth: SoftAuthenticator, user_id: int = 1, bind: str = "b") -> Passkey:
    opts = passkeys.registration_options(user_id, bind)
    return passkeys.register(user_id, bind, opts["ticket"], auth.create(opts), name="Test key")


def _sign_in(auth: SoftAuthenticator, bind: str = "b", **get_kwargs) -> User:
    opts = passkeys.authentication_options(bind)
    return passkeys.authenticate(bind, opts["ticket"], auth.get(opts, **get_kwargs))


def _rows() -> list[Passkey]:
    with tenancy.unscoped(), session_scope() as s:
        rows = list(s.scalars(select(Passkey).order_by(Passkey.id)))
        for r in rows:
            s.expunge(r)
        return rows


def _refused(fn, message: str = DID_NOT_WORK) -> None:
    with pytest.raises(PasskeyError) as err:
        fn()
    assert str(err.value) == message


def test_register_then_sign_in(db):
    auth = SoftAuthenticator()
    _register(auth)
    [row] = _rows()
    assert row.user_id == 1 and row.name == "Test key" and row.last_used_at is None
    assert row.transports == ["internal"]
    user = _sign_in(auth)
    assert user.id == 1
    [row] = _rows()
    assert row.sign_count == 1 and row.last_used_at is not None


def test_options_require_user_verification_and_discoverable(db):
    opts = passkeys.registration_options(1, "b")
    sel = opts["authenticatorSelection"]
    assert sel["userVerification"] == "required" and sel["residentKey"] == "required"
    assert "authenticatorAttachment" not in sel
    assert opts["attestation"] == "none" and opts["rp"] == {"id": "health.test", "name": "healthsync"}
    assert opts["timeout"] == 60000 and opts["user"]["name"] == "owner@example.com"
    assert opts["user"]["displayName"] == "Test Owner" and opts["ticket"]
    signin = passkeys.authentication_options("b")
    assert signin["userVerification"] == "required" and signin["allowCredentials"] == []
    assert signin["rpId"] == "health.test" and signin["ticket"]
    assert passkeys.rp() == ("health.test", "https://health.test")


def test_user_handle_is_made_once_and_kept(db):
    first = passkeys.registration_options(1, "b")["user"]["id"]
    assert passkeys.registration_options(1, "b")["user"]["id"] == first
    with session_scope() as s:
        assert s.get(User, 1).passkey_handle == first


def test_registration_excludes_the_users_own_passkeys(db):
    auth = SoftAuthenticator()
    _register(auth)
    opts = passkeys.registration_options(1, "b")
    assert [c["id"] for c in opts["excludeCredentials"]] == [auth.create(opts)["id"]]


def test_challenge_is_single_use(db):
    auth = SoftAuthenticator()
    _register(auth)
    opts = passkeys.authentication_options("b")
    assert passkeys.authenticate("b", opts["ticket"], auth.get(opts)).id == 1
    _refused(lambda: passkeys.authenticate("b", opts["ticket"], auth.get(opts)), EXPIRED)
    reg = passkeys.registration_options(1, "b")
    passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg))
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg)), EXPIRED)


def test_ticket_is_taken_once_even_when_read_twice(db, monkeypatch):
    """Two requests that both read the ticket before either removes it: only one gets it."""
    from healthsync.mcp_server import oauth

    oauth.stash("pk_challenge", "t1", {"x": 1}, 60)
    stale = oauth._get("pk_challenge", "t1")
    monkeypatch.setattr(oauth, "_get", lambda kind, secret: stale)
    assert oauth.take("pk_challenge", "t1") == {"x": 1}
    assert oauth.take("pk_challenge", "t1") is None


def test_challenge_expires_after_five_minutes(db, monkeypatch):
    auth = SoftAuthenticator()
    _register(auth)
    opts = passkeys.authentication_options("b")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + passkeys.CHALLENGE_SECONDS + 1)
    _refused(lambda: passkeys.authenticate("b", opts["ticket"], auth.get(opts)), EXPIRED)
    reg = passkeys.registration_options(1, "b")
    monkeypatch.setattr(time, "time", lambda: real() + 2 * passkeys.CHALLENGE_SECONDS + 2)
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg)), EXPIRED)


def test_challenge_bound_to_its_session(db):
    auth = SoftAuthenticator()
    _register(auth)
    opts = passkeys.authentication_options("a")
    _refused(lambda: passkeys.authenticate("b", opts["ticket"], auth.get(opts)), EXPIRED)
    # A sign-in challenge cannot be used to register, nor one made for another user.
    opts = passkeys.authentication_options("b")
    _refused(lambda: passkeys.register(1, "b", opts["ticket"], SoftAuthenticator().create(opts)), EXPIRED)
    _add_user(2, "two@example.com")
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.register(2, "b", reg["ticket"], SoftAuthenticator().create(reg)), EXPIRED)
    reg = passkeys.registration_options(1, "a")
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg)), EXPIRED)
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.authenticate("b", reg["ticket"], auth.get(reg)), EXPIRED)
    assert len(_rows()) == 1


def test_options_need_a_binding(db):
    with pytest.raises(ValueError):
        passkeys.authentication_options("")
    with pytest.raises(ValueError):
        passkeys.registration_options(1, "")


def test_wrong_origin_or_rp_refused(db):
    auth = SoftAuthenticator()
    _register(auth)
    _refused(lambda: _sign_in(auth, origin="https://other.test"))
    _refused(lambda: _sign_in(auth, rp_id="other.test"))
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg, origin="https://other.test")),
             passkeys.NOT_ADDED)
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg, rp_id="other.test")),
             passkeys.NOT_ADDED)
    assert len(_rows()) == 1 and _rows()[0].last_used_at is None


def test_missing_user_verification_refused(db):
    auth = SoftAuthenticator()
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], auth.create(reg, uv=False)), passkeys.NOT_ADDED)
    assert _rows() == []
    _register(auth)
    _refused(lambda: _sign_in(auth, uv=False))


def test_sign_count_going_backwards_refused(db):
    auth = SoftAuthenticator()
    _register(auth)
    _sign_in(auth, sign_count=5)
    assert _rows()[0].sign_count == 5
    _refused(lambda: _sign_in(auth, sign_count=3))
    _refused(lambda: _sign_in(auth, sign_count=5))
    assert _rows()[0].sign_count == 5
    assert _sign_in(auth, sign_count=6).id == 1
    # Authenticators that keep no count (synced passkeys) always send 0.
    zero = SoftAuthenticator()
    _register(zero)
    assert _sign_in(zero, sign_count=0).id == 1
    assert _sign_in(zero, sign_count=0).id == 1


def test_registration_refuses_a_credential_id_used_anywhere(db):
    _add_user(2, "two@example.com")
    auth = SoftAuthenticator()
    _register(auth, user_id=1)
    with tenancy.as_user(2):
        reg = passkeys.registration_options(2, "b")
        _refused(lambda: passkeys.register(2, "b", reg["ticket"], auth.create(reg)), passkeys.NOT_ADDED)
    assert [r.user_id for r in _rows()] == [1]


def test_other_users_credential_cannot_sign_in_as_them(db):
    _add_user(2, "two@example.com")
    mine = SoftAuthenticator()
    _register(mine, user_id=1)
    theirs = SoftAuthenticator()
    with tenancy.as_user(2):
        _register(theirs, user_id=2)
    assert _sign_in(theirs).id == 2
    theirs.user_handle = mine.user_handle
    _refused(lambda: _sign_in(theirs))


def test_user_handle_must_be_sent_and_match(db):
    auth = SoftAuthenticator()
    _register(auth)
    handle = auth.user_handle
    auth.user_handle = None
    _refused(lambda: _sign_in(auth))
    auth.user_handle = b"x" * 32
    _refused(lambda: _sign_in(auth))
    # A fresh client of the same credential (a synced device) sends the handle it was given.
    auth.user_handle = handle
    assert _sign_in(auth).id == 1


def test_unknown_credential_refused(db):
    auth = SoftAuthenticator()
    _register(auth)
    stranger = SoftAuthenticator(user_handle=auth.user_handle)
    _refused(lambda: _sign_in(stranger))
    opts = passkeys.authentication_options("b")
    broken = auth.get(opts)
    broken["id"] = broken["rawId"] = 42
    _refused(lambda: passkeys.authenticate("b", opts["ticket"], broken))
    opts = passkeys.authentication_options("b")
    _refused(lambda: passkeys.authenticate("b", opts["ticket"], {"id": auth.get(opts)["id"]}))
    assert _rows()[0].last_used_at is None


def test_dormant_account_refused(db):
    from datetime import UTC, datetime

    auth = SoftAuthenticator()
    _register(auth)
    with session_scope() as s:
        s.get(User, 1).disabled_at = datetime.now(UTC)
    _refused(lambda: _sign_in(auth))
    assert _rows()[0].last_used_at is None


def test_passkeys_are_scoped_to_their_user(db):
    _add_user(2, "two@example.com")
    _register(SoftAuthenticator(), user_id=1)
    [mine] = passkeys.list_for(1)
    assert mine["name"] == "Test key" and mine["last_used_at"] is None and mine["created_at"]
    assert set(mine) == {"id", "name", "created_at", "last_used_at"}
    assert passkeys.count(1) == 1
    with tenancy.as_user(2):
        assert passkeys.list_for(1) == [] and passkeys.list_for(2) == []
        assert passkeys.count(1) == 0
        _refused(lambda: passkeys.rename(1, mine["id"], "Mine now"), passkeys.NOT_FOUND)
        _refused(lambda: passkeys.rename(2, mine["id"], "Mine now"), passkeys.NOT_FOUND)
    assert passkeys.list_for(1)[0]["name"] == "Test key"
    passkeys.rename(1, mine["id"], "  Work   laptop  ")
    assert passkeys.list_for(1)[0]["name"] == "Work laptop"
    _refused(lambda: passkeys.rename(1, mine["id"], "   "), passkeys.NO_NAME)
    passkeys.rename(1, mine["id"], "x" * 100)
    assert passkeys.list_for(1)[0]["name"] == "x" * 64


def test_name_is_trimmed_or_defaulted(db):
    reg = passkeys.registration_options(1, "b")
    row = passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg), name="y" * 80)
    assert row.name == "y" * 64
    reg = passkeys.registration_options(1, "b")
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
    row = passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg), name=" ", user_agent=iphone)
    assert row.name == "iPhone"


def test_default_names():
    assert passkeys.default_name(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148") == "iPhone"
    assert passkeys.default_name(
        "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148") == "iPad"
    assert passkeys.default_name(
        "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36") == "Android phone"
    assert passkeys.default_name(
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15") == "Mac"
    assert passkeys.default_name(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36") == "Windows computer"
    assert passkeys.default_name("curl/8.0") == "Passkey"
    assert passkeys.default_name("") == "Passkey"


def test_throttle_counts_per_credential():
    t = LoginThrottle()
    for _ in range(5):
        assert not t.blocked(credential="AbC")
        t.fail(credential="AbC")
    assert t.blocked(credential="AbC")
    assert not t.blocked(credential="abc")
    assert not t.blocked(email="AbC") and not t.blocked(ip="AbC")
    t.fail(ip="10.0.0.1", credential="Other")
    assert not t.blocked(credential="Other") and not t.blocked(ip="10.0.0.1")


def test_first_registrations_together_share_one_handle(db, monkeypatch):
    """Two first-time option calls at once (a double click, two tabs): the second one's handle is
    made while the first is still running. Both must end up with the one stored handle."""
    real = passkeys.secrets.token_bytes
    inner: list[dict] = []

    def racing_token_bytes(n):
        if not inner:
            inner.append({})
            inner[0] = passkeys.registration_options(1, "b")
        return real(n)

    monkeypatch.setattr(passkeys.secrets, "token_bytes", racing_token_bytes)
    outer = passkeys.registration_options(1, "b")
    first = inner[0]
    assert outer["user"]["id"] == first["user"]["id"]
    a, b = SoftAuthenticator(), SoftAuthenticator()
    passkeys.register(1, "b", first["ticket"], a.create(first))
    passkeys.register(1, "b", outer["ticket"], b.create(outer))
    assert _sign_in(a).id == 1 and _sign_in(b).id == 1


def test_registration_refused_when_the_handle_changed(db):
    reg = passkeys.registration_options(1, "b")
    with session_scope() as s:
        s.get(User, 1).passkey_handle = "A" * 43
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], SoftAuthenticator().create(reg)), passkeys.NOT_ADDED)
    assert _rows() == []


def test_long_credential_ids(db):
    assert Passkey.__table__.c.credential_id.type.length >= 1364
    longest = SoftAuthenticator()
    longest.credential_id = b"\x01" * 1023
    _register(longest)
    assert len(_rows()[0].credential_id) == 1364
    assert _sign_in(longest).id == 1
    too_long = SoftAuthenticator()
    too_long.credential_id = b"\x02" * 1024
    reg = passkeys.registration_options(1, "b")
    _refused(lambda: passkeys.register(1, "b", reg["ticket"], too_long.create(reg)), passkeys.NOT_ADDED)
    assert len(_rows()) == 1


@pytest.mark.parametrize("url, expected", [
    ("https://health.test", ("health.test", "https://health.test")),
    ("https://Health.TEST/", ("health.test", "https://health.test")),
    ("HTTPS://health.test:443", ("health.test", "https://health.test")),
    ("https://health.test/some/path/", ("health.test", "https://health.test")),
    ("http://health.test:80/", ("health.test", "http://health.test")),
    ("https://health.test:8443", ("health.test", "https://health.test:8443")),
    ("http://localhost:8099", ("localhost", "http://localhost:8099")),
])
def test_rp_is_normalised(db, monkeypatch, url, expected):
    from healthsync import config

    monkeypatch.setenv("HEALTHSYNC_PUBLIC_URL", url)
    config.get_settings.cache_clear()
    assert passkeys.rp() == expected
