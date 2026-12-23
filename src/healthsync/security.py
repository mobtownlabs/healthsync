"""Passphrase hashing and token helpers shared by the web UI and the MCP OAuth server."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import deque

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1


def hash_passphrase(passphrase: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(passphrase.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=2**26)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_passphrase(passphrase: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(
        passphrase.encode(), salt=base64.b64decode(salt_b64), n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=2**26
    )
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginThrottle:
    """Failed sign-ins per key (an email or an IP address) within a window, per process.

    Keyed, so one person's wrong guesses never lock out other accounts: an email allows 5
    failures in 15 minutes, an IP address 20 (several people can share one network), and a
    passkey credential id 5, like an email."""

    def __init__(self, per_email: int = 5, per_ip: int = 20, window: float = 900):
        self.limits = {"email": per_email, "ip": per_ip}
        self.window = window
        self.failures: dict[str, deque[float]] = {}

    def _count(self, key: str) -> int:
        now = time.time()
        q = self.failures.get(key)
        while q and now - q[0] > self.window:
            q.popleft()
        if q is not None and not q:
            del self.failures[key]  # forget keys with nothing in the window, so the table stays small
        return len(q) if q else 0

    def blocked(self, email: str = "", ip: str = "", credential: str = "") -> bool:
        return (bool(email) and self._count("email:" + email.strip().lower()) >= self.limits["email"]) or (
            bool(ip) and self._count("ip:" + ip) >= self.limits["ip"]) or (
            bool(credential) and self._count("cred:" + credential) >= self.limits["email"])

    def fail(self, email: str = "", ip: str = "", credential: str = "") -> None:
        # Passkey credential ids are base64url, so case matters and they are not lowercased.
        for key in ("email:" + email.strip().lower() if email else "", "ip:" + ip if ip else "",
                    "cred:" + credential if credential else ""):
            if key:
                self.failures.setdefault(key, deque()).append(time.time())

    def reset(self) -> None:
        self.failures.clear()


throttle = LoginThrottle()


def client_ip(forwarded_for: str | None, peer: str | None) -> str:
    """The visitor's address. Caddy is the only proxy and appends the real address last."""
    if forwarded_for:
        return forwarded_for.split(",")[-1].strip()
    return peer or ""
