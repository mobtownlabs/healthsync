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
