"""Accounts: create users, check sign-ins, set passwords.

Passwords use the same scrypt hashing as the original single-owner passphrase, so the first
admin's passphrase keeps working as their password. Emails are stored lowercase.
"""

from __future__ import annotations

from sqlalchemy import func, select

from healthsync.db.models import User, session_scope
from healthsync.security import hash_passphrase, verify_passphrase

MIN_PASSWORD = 12


class AccountError(ValueError):
    pass


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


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
    return user if (user and ok and user.password_hash != "!") else None


def password_version(user: User | None) -> str:
    """A short fingerprint of the password hash, kept in the session: when the password
    changes, sessions signed in with the old one stop working."""
    import hashlib

    return hashlib.sha256((user.password_hash if user else "").encode()).hexdigest()[:16]


def revoke_claude(user_id: int) -> int:
    """End every Claude connector sign-in for a user. Returns how many grants were removed."""
    from healthsync.db.models import OAuthGrant

    with session_scope() as s:
        grants = [g for g in s.scalars(select(OAuthGrant)) if (g.data or {}).get("user_id") == user_id]
        for g in grants:
            s.delete(g)
        return len(grants)


def create(email: str, password: str, name: str = "", is_admin: bool = False, **profile) -> User:
    email = normalize_email(email)
    if "@" not in email or "." not in email.split("@")[-1]:
        raise AccountError("Enter a valid email address.")
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    with session_scope() as s:
        if s.scalar(select(User).where(User.email == email)):
            raise AccountError("An account with that email already exists.")
        user = User(email=email, password_hash=hash_passphrase(password), name=name.strip(), is_admin=is_admin, **profile)
        s.add(user)
        s.flush()
        s.expunge(user)
        return user


def set_password(user_id: int, password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    with session_scope() as s:
        s.get(User, user_id).password_hash = hash_passphrase(password)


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


def change_password(user_id: int, current: str, new: str) -> None:
    user = get(user_id)
    if user is None or not verify_passphrase(current or "", user.password_hash):
        raise AccountError("Your current password is not right.")
    set_password(user_id, new)


# ---------------------------------------------------------------- invites and reset links


INVITE_DAYS = 7
RESET_HOURS = 24


def create_invite(created_by: int, email: str = "", days: int = INVITE_DAYS) -> str:
    """A one-time sign-up link token. Only its hash is stored; the token is shown once."""
    import time

    from healthsync.db.models import Invite
    from healthsync.security import new_token, token_hash

    email = normalize_email(email)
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


def create_reset(user_id: int, hours: int = RESET_HOURS) -> str:
    """A one-time password reset link token for a user. Only its hash is stored."""
    import time

    from healthsync.db.models import PasswordReset
    from healthsync.security import new_token, token_hash

    token = new_token()
    with session_scope() as s:
        s.add(PasswordReset(token_hash=token_hash(token), user_id=user_id, expires_at=time.time() + hours * 3600))
    return token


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


def redeem_reset(token: str, password: str) -> User:
    from healthsync.db.models import PasswordReset
    from healthsync.security import token_hash

    user = reset_user(token)
    if user is None:
        raise AccountError("This reset link has expired or was already used. Ask for a new one.")
    set_password(user.id, password)
    with session_scope() as s:
        s.get(PasswordReset, token_hash(token)).used = True
    revoke_claude(user.id)  # a reset may follow a leaked password, so Claude must sign in again
    return user


# ---------------------------------------------------------------- export and deletion


TOKEN_NAMES = ("oura", "garmin_api_key", "garmin_token", "garmin_connect", "garmin_connect_pending", "anthropic_api_key")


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
            cols = [c.key for c in mapper.column_attrs if c.key != "user_id"]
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
    if user.is_admin and sum(1 for u in all_users() if u.is_admin) <= 1:
        raise AccountError("This is the only admin account, so it cannot be deleted.")
    with as_user(user_id), session_scope() as s:
        s3_keys = [k for k in s.scalars(select(Upload.s3_key)) if k]
    _delete_s3(s3_keys)
    store = user_token_store(user_id)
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
