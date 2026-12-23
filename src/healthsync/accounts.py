"""Accounts: create users, check sign-ins, set passwords.

Passwords use the same scrypt hashing as the original single-owner passphrase, so the first
admin's passphrase keeps working as their password. Emails are stored lowercase.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from healthsync.db.models import User, session_scope
from healthsync.security import LoginThrottle, hash_passphrase, verify_passphrase

MIN_PASSWORD = 12
ROLES = ("owner", "admin", "member")
ROLE_LABELS = {"owner": "Owner", "admin": "Admin", "member": "Member"}


class AccountError(ValueError):
    pass


class PermissionDenied(AccountError):
    """The signed-in account may not do this to that account (the API answers 403)."""


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


_EMAIL_BAD = re.compile(r"[\s\x00-\x1f\x7f'\"`<>();,\\]")


def valid_email(email: str) -> bool:
    """A plain address: one @, a dot in the domain, and none of the characters that can break out of
    HTML or script (quotes, angle brackets, parentheses, semicolons, spaces, control characters)."""
    local, _, domain = (email or "").partition("@")
    return bool(local and "." in domain and "@" not in domain and not _EMAIL_BAD.search(email)
                and not domain.startswith(".") and not domain.endswith("."))


def find(email: str) -> User | None:
    with session_scope() as s:
        user = s.scalar(select(User).where(User.email == normalize_email(email)))
        if user:
            s.expunge(user)
        return user


def get(user_id: int) -> User | None:
    with session_scope() as s:
        user = s.get(User, user_id)
        if user:
            s.expunge(user)
        return user


def authenticate(email: str, password: str) -> User | None:
    """The user if the email and password match. Always runs a hash check, so timing does not
    reveal whether the email exists."""
    user = find(email)
    stored = user.password_hash if user else "scrypt$AAAAAAAAAAAAAAAAAAAAAA==$" + "A" * 86 + "=="
    ok = bool(password) and verify_passphrase(password, stored)
    # A dormant account never signs in, on the web or for Claude.
    return user if (user and ok and user.password_hash != "!" and user.disabled_at is None) else None


def password_sign_in(email: str, password: str) -> User | None:
    """The user if the email and password match and password sign-in is on. A person who turned
    it off gets None for the right password, the same as for a wrong one, so a guesser learns
    nothing. Callers count None as a failed attempt."""
    user = authenticate(email, password)
    return user if user is not None and user.password_signin else None


def password_version(user: User | None) -> str:
    """A short fingerprint of the password hash and session_version, kept in the session: when the
    password changes or end_web_sessions runs, sessions signed in before stop working. While
    session_version is 0 the value is the same as it was before passkeys, so a deploy signs no one out."""
    import hashlib

    base = user.password_hash if user else ""
    if user is not None and user.session_version:
        base += f"|{user.session_version}"
    return hashlib.sha256(base.encode()).hexdigest()[:16]


def end_web_sessions(user_id: int) -> None:
    """Sign every browser out of the website (each session carries password_version)."""
    from sqlalchemy import update

    with session_scope() as s:
        s.execute(update(User).where(User.id == user_id).values(session_version=User.session_version + 1))


def revoke_claude(user_id: int) -> int:
    """End every Claude connector sign-in for a user. Returns how many grants were removed."""
    from healthsync.db.models import OAuthGrant

    with session_scope() as s:
        grants = [g for g in s.scalars(select(OAuthGrant)) if (g.data or {}).get("user_id") == user_id]
        for g in grants:
            s.delete(g)
        return len(grants)


def create(email: str, password: str, name: str = "", is_admin: bool = False, role: str | None = None, **profile) -> User:
    """Create an account. The very first account is the owner; otherwise `role` or, for older
    callers, is_admin (admin) decides, and the default is member."""
    email = normalize_email(email)
    if not valid_email(email):
        raise AccountError("Enter a valid email address.")
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    with session_scope() as s:
        if s.scalar(select(User).where(User.email == email)):
            raise AccountError("An account with that email already exists.")
        first = s.scalar(select(func.count()).select_from(User)) == 0
        role = "owner" if first else (role or ("admin" if is_admin else "member"))
        if role not in ROLES:
            raise AccountError("Choose owner, admin or member.")
        user = User(email=email, password_hash=hash_passphrase(password), name=name.strip(), role=role, **profile)
        s.add(user)
        s.flush()
        s.expunge(user)
        return user


def set_password(user_id: int, password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    with session_scope() as s:
        s.get(User, user_id).password_hash = hash_passphrase(password)


def set_password_signin(user_id: int, on: bool) -> None:
    """Turn password sign-in on or off. Off needs a passkey, so nobody is left with neither.
    Either change signs other browsers out."""
    from healthsync.db.models import Passkey
    from healthsync.tenancy import unscoped

    with unscoped(), session_scope() as s:
        user = s.scalar(select(User).where(User.id == user_id).with_for_update())  # one at a time with remove_passkey
        if user is None:
            raise AccountError("No such account.")
        if not on and not s.scalar(select(func.count()).select_from(Passkey).where(Passkey.user_id == user_id)):
            raise AccountError("Add a passkey before turning off password sign-in.")
        user.password_signin = on
    end_web_sessions(user_id)
    if not on:
        revoke_claude(user_id)  # a leaked password's app and Claude sign-ins end too


def remove_passkey(user_id: int, passkey_id: int) -> bool:
    """Delete one of a person's passkeys and email a notice. When it was the last and password
    sign-in is off, password sign-in goes back on (which signs every browser out) and this
    returns True."""
    from healthsync import passkeys
    from healthsync.db.models import Passkey
    from healthsync.tenancy import unscoped

    turned_on = False
    with unscoped(), session_scope() as s:
        user = s.scalar(select(User).where(User.id == user_id).with_for_update())
        row = s.scalar(select(Passkey).where(Passkey.id == passkey_id, Passkey.user_id == user_id))
        if user is None or row is None:
            raise passkeys.PasskeyError(passkeys.NOT_FOUND)
        name = row.name
        s.delete(row)
        s.flush()
        if not user.password_signin and not s.scalar(select(func.count()).select_from(Passkey).where(Passkey.user_id == user_id)):
            user.password_signin = True
            turned_on = True
    if turned_on:
        end_web_sessions(user_id)
    notify(get(user_id), "passkey removed", name)
    return turned_on


def hide_passkey_offer(user_id: int) -> None:
    """"Not now" on the passkey offer: hide it for PASSKEY_OFFER_DAYS."""
    from datetime import UTC, datetime

    with session_scope() as s:
        s.get(User, user_id).passkey_offer_hidden_at = datetime.now(UTC)


def passkey_offer_due(user: User) -> bool:
    """Whether to offer a passkey: the person has none and has not said "Not now" in the last 30 days."""
    from datetime import UTC, datetime, timedelta

    from healthsync import passkeys
    from healthsync.tenancy import unscoped

    with unscoped():
        if passkeys.count(user.id):
            return False
    hidden = user.passkey_offer_hidden_at
    if hidden is None:
        return True
    if hidden.tzinfo is None:  # SQLite hands back naive times
        hidden = hidden.replace(tzinfo=UTC)
    return datetime.now(UTC) - hidden > timedelta(days=PASSKEY_OFFER_DAYS)


def notify(user: User, event: str, detail: str = "", admin: str = "") -> bool:
    """Email a notice about a change to how the person signs in. False when mail is off or fails.
    Events are "passkey added" and "passkey removed" (detail is the passkey's name), "reset used"
    and "admin changed" (detail is what changed, admin who did it)."""
    from healthsync import mailer

    if event == "passkey added":
        subject, text = "A passkey was added to your healthsync account", mailer.passkey_added_text(detail)
    elif event == "passkey removed":
        subject, text = "A passkey was removed from your healthsync account", mailer.passkey_removed_text(detail)
    elif event == "reset used":
        subject, text = "Your healthsync reset link was used", mailer.reset_used_text()
    elif event == "admin changed":
        subject, text = "An admin changed how you sign in to healthsync", mailer.admin_changed_text(detail, admin)
    else:
        raise ValueError(f"Unknown notice {event!r}")
    return mailer.send(user.email, subject, text)


def count() -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(User)) or 0


def all_users() -> list[User]:
    with session_scope() as s:
        users = list(s.scalars(select(User).order_by(User.id)))
        for u in users:
            s.expunge(u)
        return users


# ---------------------------------------------------------------- profile


SEXES = ("", "female", "male")
COMMON_ZONES = [
    "America/New_York", "America/Chicago", "America/Denver", "America/Phoenix", "America/Los_Angeles",
    "America/Anchorage", "Pacific/Honolulu", "Europe/London", "Europe/Paris", "Asia/Tokyo", "Australia/Sydney", "UTC",
]


def time_zones() -> list[str]:
    """Every time zone the profile offers, sorted (the common ones are in COMMON_ZONES)."""
    from zoneinfo import available_timezones

    return sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/")))
PROFILE_FIELDS = ("name", "sex", "birth_date", "height_cm", "timezone", "medications", "drug_aliases")


def update_profile(user_id: int, **fields) -> None:
    """Change profile fields after checking them. Raises AccountError with a message to show."""
    from datetime import date
    from zoneinfo import available_timezones

    clean: dict = {}
    for key, value in fields.items():
        if key not in PROFILE_FIELDS:
            raise AccountError(f"Unknown profile field {key}.")
        value = value.strip() if isinstance(value, str) else value
        if key == "sex" and value not in SEXES:
            raise AccountError("Choose female, male or not set.")
        if key == "birth_date" and value:
            try:
                born = date.fromisoformat(value)
            except ValueError:
                raise AccountError("Enter the birth date as a date.") from None
            if not date(1900, 1, 1) <= born <= date.today():
                raise AccountError("That birth date is not possible.")
        if key == "height_cm":
            value = float(value or 0)
            if value and not 90 <= value <= 250:
                raise AccountError("Height must be between 3 and 8 feet.")
        if key == "timezone" and value not in available_timezones():
            raise AccountError("Choose a time zone from the list.")
        if key in ("name",) and len(value) > 128:
            raise AccountError("That name is too long.")
        clean[key] = value
    with session_scope() as s:
        user = s.get(User, user_id)
        for key, value in clean.items():
            setattr(user, key, value)
    from healthsync.tenancy import forget_profile

    forget_profile(user_id)


def change_password(user_id: int, current: str, new: str, confirm: str | None = None, keep_session: str | None = None) -> None:
    """Change a password after checking the current one. Other app sign-ins end (as other browsers
    do); keep_session names the app session making the change, which stays signed in."""
    from healthsync.mcp_server.oauth import APP_CLIENT_ID, end_sessions

    if confirm is not None and new != confirm:
        raise AccountError("The two new passwords do not match.")
    user = get(user_id)
    if user is None or not verify_passphrase(current or "", user.password_hash):
        raise AccountError("Your current password is not right.")
    set_password(user_id, new)
    end_sessions(user_id, client_id=APP_CLIENT_ID, keep_family=keep_session)


def delete_confirmed(user_id: int, confirm_email: str, password: str) -> dict:
    """Delete an account once the user has typed their own email and password."""
    user = get(user_id)
    if user is None:
        raise AccountError("No such account.")
    if normalize_email(confirm_email) != user.email:
        raise AccountError("Type your own email to confirm.")
    if authenticate(user.email, password) is None:
        raise AccountError("Your password is not right.")
    return delete_account(user_id)


def _check_new_account(email: str, password: str, password2: str, accepted: bool) -> str:
    """The sign-up form's checks, the same for an invite and for open sign-up. Returns the email,
    normalized, or raises AccountError with a sentence to show."""
    email = normalize_email(email)
    if not valid_email(email):
        raise AccountError("Enter a valid email address.")
    if password != password2:
        raise AccountError("The two passwords do not match.")
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    if not accepted:
        raise AccountError("Please read the Terms of Use, the Privacy Policy and the disclaimer, then tick the box to accept them.")
    return email


def _finish_new_account(user: User) -> User:
    from healthsync import sql_sandbox
    from healthsync.db.models import get_engine

    with get_engine().begin() as conn:
        sql_sandbox.ensure_user_views(conn, user.id)
    return user


def sign_up(token: str, email: str, name: str, password: str, password2: str, accepted: bool) -> User:
    """Create an account from an invite: the checks and steps of the sign-up page. The account
    gets the inviter's time zone, the accepted terms version and its SQL views."""
    from datetime import datetime, timezone

    from healthsync import legal

    inv = open_invite(token)
    if inv is None:
        raise AccountError("This invite link has expired or was already used. Ask for a new one.")
    inviter = get(inv.created_by) if inv.created_by else None
    email = _check_new_account(inv.email or email, password, password2, accepted)
    if find(email):
        raise AccountError("An account with that email already exists. Sign in instead.")
    user = redeem_invite(token, email, password, name=name, timezone=(inviter.timezone if inviter else "UTC"),
                         terms_accepted_at=datetime.now(timezone.utc), terms_version=legal.TERMS_VERSION)
    return _finish_new_account(user)


# ---------------------------------------------------------------- open sign-up

SIGNUP_MINUTES = 15
SIGNUP_TRIES = 5
SIGNUPS_PER_EMAIL = 3  # sign-ups started per address and per network in an hour
SIGNUPS_PER_IP = 10
signup_throttle = LoginThrottle(per_email=SIGNUPS_PER_EMAIL, per_ip=SIGNUPS_PER_IP, window=3600)


class TooMany(AccountError):
    pass


def start_signup(email: str, name: str, password: str, password2: str, accepted: bool, ip: str,
                 request_id: str = "") -> tuple[str, str]:
    """Check the form, then email a 6-digit code. Returns the pending sign-up's token (for its page)
    and the code (to show only when mail is off and the server allows it). Nothing is created yet.

    An address that already has an account gets an email saying so instead, and the result looks
    the same, so the page never tells anyone which addresses have accounts."""
    import secrets
    import time

    from healthsync import mailer, security
    from healthsync.mcp_server.oauth import keep_pending, stash
    from healthsync.security import new_token, token_hash

    email = _check_new_account(email, password, password2, accepted)
    if signup_throttle.blocked(email, ip):
        raise TooMany("Too many sign-ups from here. Try again in an hour.")
    signup_throttle.fail(email, ip)
    code = f"{secrets.randbelow(10**6):06d}"
    existing = find(email) is not None
    password_hash = security.hash_passphrase(password)  # for an existing address too, so the time taken says nothing
    pending = new_token(24)
    if request_id:
        keep_pending(request_id, SIGNUP_MINUTES * 60 + 60)
    stash("signup", pending, {"email": email, "name": " ".join((name or "").split())[:100],
                              "password_hash": "" if existing else password_hash,
                              "code_hash": "" if existing else token_hash(code), "tries": 0,
                              "request": request_id or "", "until": time.time() + SIGNUP_MINUTES * 60},
          SIGNUP_MINUTES * 60)
    if existing:
        mailer.send(email, "You already have a healthsync account", mailer.already_registered_text())
        return pending, ""
    if mailer.enabled():
        mailer.send(email, "Your healthsync code", mailer.signup_code_text(code, SIGNUP_MINUTES))
    return pending, code


def signup_pending(pending: str) -> dict | None:
    """The pending sign-up's email and request, or None when it is gone. Never the code."""
    from healthsync.mcp_server.oauth import peek

    data = peek("signup", pending)
    return {"email": data["email"], "request": data["request"]} if data else None


def confirm_signup(pending: str, code: str) -> tuple[User, str]:
    """Create the account when the code is right. Returns the account and the sign-in request it
    came from (empty for the website). Raises AccountError: a wrong code says how many tries are
    left, and the last wrong try ends the sign-up."""
    import time
    from datetime import datetime, timezone

    from healthsync import legal
    from healthsync.mcp_server.oauth import stash, take
    from healthsync.security import token_hash

    data = take("signup", pending)  # taken, so two tries at once cannot both count as the first
    gone = "This sign-up has expired. Start again."
    if data is None:
        raise AccountError(gone)
    code = "".join((code or "").split())
    if not data["code_hash"] or token_hash(code) != data["code_hash"]:
        data["tries"] += 1
        left = SIGNUP_TRIES - data["tries"]
        if left <= 0:
            raise AccountError("That code is not right, and that was the last try. Start again.")
        stash("signup", pending, data, max(1, int(data["until"] - time.time())))
        raise AccountError(f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")
    taken = AccountError("An account with that email already exists. Sign in instead.")
    if find(data["email"]):
        raise taken
    try:
        # Never the owner, even on a new server: the operator's own account is made with ADMIN_EMAIL.
        with session_scope() as s:
            user = User(email=data["email"], password_hash=data["password_hash"], name=data["name"], role="member",
                        timezone="UTC", terms_accepted_at=datetime.now(timezone.utc), terms_version=legal.TERMS_VERSION)
            s.add(user)
            s.flush()
            s.expunge(user)
    except IntegrityError:  # another sign-up for the address won the race
        raise taken from None
    return _finish_new_account(user), data["request"]


def issue_invite(created_by: int, email: str, link_for) -> dict:
    """Create an invite. With an email and mail set up it is sent; otherwise the link comes back
    to be copied. link_for(token) builds the sign-up URL."""
    from healthsync import mailer

    token = create_invite(created_by, email)  # refuses an address that is not valid
    url = link_for(token)
    email = normalize_email(email)
    me = get(created_by)
    if email and mailer.send(email, "You're invited to healthsync", mailer.invite_text(url, me.name or me.email, INVITE_DAYS)):
        return {"sent_to": email, "link": None}
    return {"sent_to": None, "link": url, "only_for": email or None}


def issue_reset_link(actor_id: int, target_id: int, link_for) -> dict:
    """A password reset link for another account (admin_reset_link checks who may), emailed when
    mail is set up, else returned to copy."""
    from healthsync import mailer

    hours = RESET_HOURS if mailer.enabled() else ADMIN_COPY_RESET_HOURS
    token = admin_reset_link(actor_id, target_id, hours)  # marked as shown to the admin until it is sent
    url = link_for(token)
    target = get(target_id)
    life = reset_life(hours)
    if mailer.send(target.email, "Reset your healthsync password", mailer.reset_text(url, life)):
        _mark_reset_emailed(token)
        return {"sent_to": target.email, "link": None, "email": target.email, "life": life}
    # Mail was on but failed: the link is shown, and it lasts as long as it was made to.
    return {"sent_to": None, "link": url, "email": target.email, "life": life}


# Reset emails per address and per visitor, so the forgot page cannot be used to flood an inbox.
reset_throttle = LoginThrottle(per_email=3, per_ip=10, window=3600)


def request_reset(email: str, ip: str, link_for) -> None:
    """Email a reset link if the address has an account and mail is set up. Says nothing either
    way, so it cannot be used to learn who has an account."""
    from healthsync import mailer

    email = normalize_email(email)
    if not mailer.enabled() or reset_throttle.blocked(email, ip):
        return
    reset_throttle.fail(email, ip)
    user = find(email)
    if user is not None and user.password_hash != "!":
        mailer.send(user.email, "Reset your healthsync password", mailer.reset_text(link_for(create_reset(user.id)), reset_life()))


def redeem_reset_checked(token: str, password: str, password2: str) -> User:
    if password != password2:
        raise AccountError("The two passwords do not match.")
    return redeem_reset(token, password)


def invite_info(token: str) -> dict | None:
    """What the sign-up page shows about an open invite, or None if it expired or was used."""
    inv = open_invite(token)
    if inv is None:
        return None
    inviter = get(inv.created_by) if inv.created_by else None
    return {"email": inv.email or "", "email_locked": bool(inv.email), "inviter": (inviter.name or inviter.email) if inviter else ""}


# ---------------------------------------------------------------- invites and reset links


INVITE_DAYS = 7
RESET_HOURS = 1  # an emailed link
ADMIN_COPY_RESET_HOURS = 24  # a link the admin page shows to copy, which may be read hours later
PASSKEY_OFFER_DAYS = 30


def reset_life(hours: int = RESET_HOURS) -> str:
    """A reset link's life in words, such as "1 hour" or "24 hours"."""
    return f"{hours} hour" if hours == 1 else f"{hours} hours"


def create_invite(created_by: int, email: str = "", days: int = INVITE_DAYS) -> str:
    """A one-time sign-up link token. Only its hash is stored; the token is shown once."""
    import time

    from healthsync.db.models import Invite
    from healthsync.security import new_token, token_hash

    email = normalize_email(email)
    if email and not valid_email(email):
        raise AccountError("Enter a valid email address.")
    if email and find(email):
        raise AccountError("That email already has an account.")
    token = new_token()
    with session_scope() as s:
        s.add(Invite(token_hash=token_hash(token), email=email, created_by=created_by, expires_at=time.time() + days * 86400))
    return token


def open_invite(token: str):
    """The unused, unexpired invite for this token, or None."""
    import time

    from healthsync.db.models import Invite
    from healthsync.security import token_hash

    with session_scope() as s:
        inv = s.get(Invite, token_hash(token or ""))
        if inv is None or inv.used_by is not None or inv.expires_at < time.time():
            return None
        s.expunge(inv)
        return inv


def redeem_invite(token: str, email: str, password: str, name: str = "", **profile) -> User:
    """Create the account an invite allows, and mark the invite used."""
    from healthsync.db.models import Invite
    from healthsync.security import token_hash

    inv = open_invite(token)
    if inv is None:
        raise AccountError("This invite link has expired or was already used. Ask for a new one.")
    if inv.email and normalize_email(email) != inv.email:
        raise AccountError(f"This invite is for {inv.email}.")
    user = create(email, password, name=name, **profile)
    with session_scope() as s:
        s.get(Invite, token_hash(token)).used_by = user.id
    return user


def pending_invites() -> list:
    import time

    from healthsync.db.models import Invite

    with session_scope() as s:
        rows = list(s.scalars(select(Invite).where(Invite.used_by.is_(None), Invite.expires_at > time.time()).order_by(Invite.created_at)))
        for r in rows:
            s.expunge(r)
        return rows


def revoke_invite(token_hash_value: str) -> None:
    from healthsync.db.models import Invite

    with session_scope() as s:
        inv = s.get(Invite, token_hash_value)
        if inv is not None and inv.used_by is None:
            s.delete(inv)


def create_reset(user_id: int, hours: int = RESET_HOURS, shown_to_admin: bool = False) -> str:
    """A one-time password reset link token for a user. Only its hash is stored. A link shown to an
    admin must set a new password and is never proof of who the person is."""
    import time

    from healthsync.db.models import PasswordReset
    from healthsync.security import new_token, token_hash

    token = new_token()
    with session_scope() as s:
        s.add(PasswordReset(token_hash=token_hash(token), user_id=user_id, expires_at=time.time() + hours * 3600,
                            shown_to_admin=shown_to_admin))
    return token


def _mark_reset_emailed(token: str) -> None:
    """The link went only to the person's inbox, so the admin never saw it."""
    from healthsync.db.models import PasswordReset
    from healthsync.security import token_hash

    with session_scope() as s:
        s.get(PasswordReset, token_hash(token)).shown_to_admin = False


def reset_shown_to_admin(token: str) -> bool:
    """Whether an admin may have seen this reset link. True for a link that does not exist."""
    from healthsync.db.models import PasswordReset
    from healthsync.security import token_hash

    with session_scope() as s:
        r = s.get(PasswordReset, token_hash(token or ""))
        return r is None or bool(r.shown_to_admin)


def reset_user(token: str) -> User | None:
    import time

    from healthsync.db.models import PasswordReset
    from healthsync.security import token_hash

    with session_scope() as s:
        r = s.get(PasswordReset, token_hash(token or ""))
        if r is None or r.used or r.expires_at < time.time():
            return None
        user = s.get(User, r.user_id)
        s.expunge(user)
        return user


_LINK_GONE = "This reset link has expired or was already used. Ask for a new one."


def _use_reset(token: str) -> None:
    """Mark a reset link used, once. Raises when another request used it first."""
    from sqlalchemy import update

    from healthsync.db.models import PasswordReset
    from healthsync.security import token_hash

    with session_scope() as s:
        won = s.execute(update(PasswordReset).where(PasswordReset.token_hash == token_hash(token), PasswordReset.used.is_(False))
                        .values(used=True)).rowcount
    if not won:
        raise AccountError(_LINK_GONE)


def redeem_reset(token: str, password: str) -> User:
    user = reset_user(token)
    if user is None:
        raise AccountError(_LINK_GONE)
    if len(password or "") < MIN_PASSWORD:  # a short password must not use the link up
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    _use_reset(token)  # before anything changes, so only one of two racing requests goes on
    set_password(user.id, password)
    with session_scope() as s:
        s.get(User, user.id).password_signin = True  # a new password is a choice to use one
    end_web_sessions(user.id)
    revoke_claude(user.id)  # a reset may follow a leaked password, so Claude must sign in again
    notify(user, "reset used")
    return user


def redeem_reset_without_password(token: str) -> User:
    """Use a reset link for an account with password sign-in off. The link is the proof of the
    email, so nothing is chosen. A link an admin was shown cannot be used this way. Password and passkeys stay; every other browser and Claude
    sign out. The caller signs the person in."""
    user = reset_user(token)
    if user is None or user.dormant:  # a dormant account never signs in
        raise AccountError(_LINK_GONE)
    if user.password_signin or reset_shown_to_admin(token):  # an admin may have seen a copied link
        raise AccountError("Choose a new password with this link.")
    _use_reset(token)
    end_web_sessions(user.id)
    revoke_claude(user.id)
    notify(user, "reset used")
    return user


# ---------------------------------------------------------------- export and deletion


TOKEN_NAMES = ("oura", "garmin_api_key", "garmin_token", "garmin_connect", "garmin_connect_pending", "anthropic_api_key", "strava")


# Columns of personal tables the export leaves out: credentials are not data to hand around.
EXPORT_LEFT_OUT = {"passkeys": ("credential_id", "public_key", "sign_count", "transports")}


def export_zip(user_id: int, path: str) -> None:
    """Write everything stored for a user to a zip: one CSV per table and profile.json.
    Tokens and the password hash are left out."""
    import csv
    import io
    import json
    import zipfile

    from healthsync.db.models import Base, UserOwned
    from healthsync.tenancy import as_user, current_profile

    def cell(v):
        if isinstance(v, (dict, list)):
            return json.dumps(v)
        return v.isoformat() if hasattr(v, "isoformat") else v

    with as_user(user_id), zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        prof = current_profile()
        zf.writestr("profile.json", json.dumps({k: getattr(prof, k) for k in ("email", "owner_name", "sex", "birth_date",
                                                                             "height_cm", "timezone", "medications", "drug_aliases")}, indent=2))
        for mapper in sorted(Base.registry.mappers, key=lambda m: m.local_table.name):
            cls = mapper.class_
            if not issubclass(cls, UserOwned):
                continue
            left_out = EXPORT_LEFT_OUT.get(mapper.local_table.name, ())
            cols = [c.key for c in mapper.column_attrs if c.key != "user_id" and c.key not in left_out]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(cols)
            with session_scope() as s:
                for row in s.scalars(select(cls).order_by(cls.id)):
                    w.writerow([cell(getattr(row, c)) for c in cols])
            zf.writestr(f"{mapper.local_table.name}.csv", buf.getvalue())


def delete_account(user_id: int) -> dict:
    """Delete a user and everything stored for them: rows in every personal table, Claude
    sign-ins, tokens, uploaded files and their SQL views. Refuses to delete the last admin."""
    from sqlalchemy import delete

    from healthsync.db.models import Base, OAuthGrant, PasswordReset, Upload, UserOwned, get_engine
    from healthsync.tenancy import as_user, forget_profile, unscoped, user_token_store

    user = get(user_id)
    if user is None:
        raise AccountError("No such account.")
    if user.is_owner and _owner_count() <= 1:
        raise AccountError("This is the only owner account, so it cannot be deleted.")
    with as_user(user_id), session_scope() as s:
        s3_keys = [k for k in s.scalars(select(Upload.s3_key)) if k]
    _delete_s3(s3_keys)
    store = user_token_store(user_id)
    try:  # tell Strava to drop its access; best effort, nothing here may stop the deletion
        from healthsync.collectors import strava

        if store.load(strava.TOKEN_NAME):
            strava.deauthorize(store)
    except Exception:  # noqa: BLE001
        pass
    for name in TOKEN_NAMES:
        try:
            store.delete(name)
        except Exception:  # a token that is missing or cannot be deleted must not stop the rest
            pass
    counts: dict[str, int] = {}
    with unscoped(), session_scope() as s:
        for mapper in Base.registry.mappers:
            cls = mapper.class_
            if issubclass(cls, UserOwned):
                counts[mapper.local_table.name] = s.execute(delete(cls).where(cls.user_id == user_id)).rowcount or 0
        grants = [g for g in s.scalars(select(OAuthGrant)) if (g.data or {}).get("user_id") == user_id]
        for g in grants:
            s.delete(g)
        s.execute(delete(PasswordReset).where(PasswordReset.user_id == user_id))
        s.delete(s.get(User, user_id))
    from healthsync import sql_sandbox

    with get_engine().begin() as conn:
        sql_sandbox.drop_user_views(conn, user_id)
    forget_profile(user_id)
    return {"rows": counts, "claude_sign_ins": len(grants), "uploaded_files": len(s3_keys)}


def _delete_s3(keys: list[str]) -> None:
    """Delete uploaded files, every version of each (the bucket keeps versions)."""
    from healthsync.config import get_settings

    settings = get_settings()
    if not keys or not settings.s3_bucket:
        return
    import boto3

    s3 = boto3.client("s3", region_name=settings.aws_region)
    for key in keys:
        resp = s3.list_object_versions(Bucket=settings.s3_bucket, Prefix=key)
        doomed = [{"Key": v["Key"], "VersionId": v["VersionId"]} for v in resp.get("Versions", []) + resp.get("DeleteMarkers", []) if v["Key"] == key]
        if doomed:
            s3.delete_objects(Bucket=settings.s3_bucket, Delete={"Objects": doomed})


# ---------------------------------------------------------------- roles, dormant accounts and the event log


def _owner_count(exclude_dormant: bool = True) -> int:
    return sum(1 for u in all_users() if u.is_owner and not (exclude_dormant and u.dormant))


def log_event(actor, target, action: str, detail: str = "") -> None:
    from healthsync.db.models import AccountEvent

    with session_scope() as s:
        s.add(AccountEvent(actor_id=actor.id if actor else None, actor_email=actor.email if actor else "",
                           target_id=target.id if target else None, target_email=target.email if target else "",
                           action=action, detail=detail[:255]))


def recent_events(limit: int = 30) -> list:
    from healthsync.db.models import AccountEvent

    with session_scope() as s:
        rows = list(s.scalars(select(AccountEvent).order_by(AccountEvent.at.desc(), AccountEvent.id.desc()).limit(limit)))
        for r in rows:
            s.expunge(r)
        return rows


def can_manage(actor, target) -> bool:
    """Whether actor may make target dormant, reactivate it, delete it or send it a reset link.
    Owners manage anyone but themselves; admins manage members only."""
    if actor is None or target is None or actor.id == target.id or actor.dormant:
        return False
    if actor.is_owner:
        return True
    return actor.role == "admin" and target.role == "member"


def _actor_and_target(actor_id: int, target_id: int):
    actor, target = get(actor_id), get(target_id)
    if actor is None or not actor.is_admin or actor.dormant:
        raise PermissionDenied("Only owners and admins can do that.")
    if target is None:
        raise AccountError("No such account.")
    return actor, target


def set_role(actor_id: int, target_id: int, role: str) -> None:
    """Owners change roles. The last active owner keeps the owner role."""
    actor, target = _actor_and_target(actor_id, target_id)
    if not actor.is_owner:
        raise PermissionDenied("Only an owner can change roles.")
    if role not in ROLES:
        raise AccountError("Choose owner, admin or member.")
    if target.role == role:
        return
    if target.is_owner and role != "owner" and _owner_count() <= 1 and not target.dormant:
        raise AccountError("There must always be at least one owner. Make someone else an owner first.")
    with session_scope() as s:
        s.get(User, target.id).role = role
    log_event(actor, target, "role", f"{ROLE_LABELS[target.role]} to {ROLE_LABELS[role]}")
    _forget(target.id)


def set_dormant(actor_id: int, target_id: int, dormant: bool) -> None:
    """Make an account dormant (no sign-in, no sync, Claude access ended; data kept) or reactivate it."""
    from datetime import datetime, timezone

    actor, target = _actor_and_target(actor_id, target_id)
    if not can_manage(actor, target):
        raise PermissionDenied("You cannot change that account.")
    if dormant == target.dormant:
        return
    if dormant and target.is_owner and _owner_count() <= 1:
        raise AccountError("The only active owner cannot be made dormant.")
    with session_scope() as s:
        s.get(User, target.id).disabled_at = datetime.now(timezone.utc) if dormant else None
    if dormant:
        revoke_claude(target.id)
    log_event(actor, target, "dormant" if dormant else "reactivated")
    _forget(target.id)


def admin_delete(actor_id: int, target_id: int, confirm_email: str) -> dict:
    """Delete another account and everything stored for it, after the email is typed to confirm."""
    actor, target = _actor_and_target(actor_id, target_id)
    if not can_manage(actor, target):
        raise PermissionDenied("You cannot delete that account.")
    if normalize_email(confirm_email) != target.email:
        raise AccountError(f"Type {target.email} to confirm.")
    result = delete_account(target.id)
    log_event(actor, None, "deleted", target.email)
    return result


def _admin_name(actor) -> str:
    return actor.name or actor.email


def passkey_count_for(user_id: int) -> int:
    """How many passkeys an account has, for the Admin page and API. Only a count, never the passkeys."""
    from healthsync import passkeys
    from healthsync.tenancy import unscoped

    with unscoped():
        return passkeys.count(user_id)


def admin_remove_passkeys(actor_id: int, target_id: int) -> int:
    """Remove every passkey of someone locked out, turn their password sign-in on, sign their
    browsers out, log it and email them. Returns how many were removed. Never shows or adds one."""
    from healthsync.db.models import Passkey
    from healthsync.tenancy import unscoped

    actor, target = _actor_and_target(actor_id, target_id)
    if not can_manage(actor, target):
        raise PermissionDenied("You cannot change that account.")
    with unscoped(), session_scope() as s:
        user = s.scalar(select(User).where(User.id == target.id).with_for_update())
        rows = list(s.scalars(select(Passkey).where(Passkey.user_id == target.id)))
        if not rows:
            raise AccountError("That account has no passkeys.")
        for row in rows:
            s.delete(row)
        user.password_signin = True
        n = len(rows)
    end_web_sessions(target.id)
    revoke_claude(target.id)  # the usual reason is a lost device, so app and Claude sign-ins end too
    log_event(actor, target, "passkeys removed", f"{n} passkey{'s' if n != 1 else ''}")
    notify(get(target.id), "admin changed", "removed your passkeys", _admin_name(actor))
    return n


def admin_password_signin_on(actor_id: int, target_id: int) -> None:
    """Turn someone's password sign-in back on, which signs their browsers out. Their passkeys stay."""
    actor, target = _actor_and_target(actor_id, target_id)
    if not can_manage(actor, target):
        raise PermissionDenied("You cannot change that account.")
    if target.password_signin:
        raise AccountError("Password sign-in is already on for that account.")
    set_password_signin(target.id, True)
    log_event(actor, target, "password sign-in on")
    notify(get(target.id), "admin changed", "turned password sign-in back on", _admin_name(actor))


def admin_reset_link(actor_id: int, target_id: int, hours: int = RESET_HOURS) -> str:
    actor, target = _actor_and_target(actor_id, target_id)
    if not can_manage(actor, target):
        raise PermissionDenied("You cannot send that account a reset link.")
    token = create_reset(target.id, hours, shown_to_admin=True)
    log_event(actor, target, "reset link")
    return token


def _forget(user_id: int) -> None:
    from healthsync.tenancy import forget_profile

    forget_profile(user_id)
