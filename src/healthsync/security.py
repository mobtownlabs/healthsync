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
    """At most `limit` failed logins per `window` seconds, process-wide. One user, so one bucket."""

    def __init__(self, limit: int = 5, window: float = 900):
        self.limit, self.window = limit, window
        self.failures: deque[float] = deque()

    def blocked(self) -> bool:
        now = time.time()
        while self.failures and now - self.failures[0] > self.window:
            self.failures.popleft()
        return len(self.failures) >= self.limit

    def fail(self) -> None:
        self.failures.append(time.time())


throttle = LoginThrottle()
