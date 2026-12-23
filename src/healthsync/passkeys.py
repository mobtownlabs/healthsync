"""Passkeys: WebAuthn registration and sign-in, around Duo Labs' `webauthn` library.

Each ceremony starts with options and a `ticket`. The challenge is kept on the server under that
ticket (an `oauth_grants` row of kind `pk_challenge`), lives `CHALLENGE_SECONDS`, is used once, and
is bound to the caller's `bind` value (the website session's random `pk_bind`, or the `/mcp-login`
request). Passkeys are discoverable and always need user verification, so no email is typed. The
person's user handle (`users.passkey_handle`, 32 random bytes) is what the authenticator returns,
and it must match the owner of the credential. Only public keys are stored. Nothing here logs keys,
challenges or credential ids.

Removing a passkey lives in `accounts.remove_passkey`, because it touches the password switch.

The app has no WebAuthn of its own, so it opens the website's Passkeys page in its browser sheet
with `app_link`: a random single-use token (an `oauth_grants` row of kind `pk_link`, stored
hashed) that lives `APP_LINK_SECONDS`. `open_app_link` uses it up and gives the account, and the
page then opens a web session limited to the Passkeys page for `APP_SESSION_SECONDS`.
"""

from __future__ import annotations

import hmac
import json
import secrets
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from healthsync import tenancy

# accounts imports this module only inside its functions, so importing it here makes no cycle.
from healthsync.accounts import AccountError
from healthsync.config import get_settings
from healthsync.db.models import Passkey, User, session_scope

CHALLENGE_SECONDS = 300
APP_LINK_SECONDS = 120
APP_SESSION_SECONDS = 900
APP_SCOPE = "passkeys"  # the website session's scope for a session opened from the app's link
TIMEOUT_MS = 60000
RP_NAME = "healthsync"
NAME_MAX = 64
CREDENTIAL_ID_MAX = 1023  # bytes, the WebAuthn limit; base64url makes it 1364 characters
_KIND = "pk_challenge"
_LINK_KIND = "pk_link"
_TRANSPORTS = {t.value for t in AuthenticatorTransport}

DID_NOT_WORK = "That passkey did not work. Try again, or sign in another way."
EXPIRED = "This sign-in expired. Start again."
NOT_ADDED = "That passkey could not be added. Try again."
NOT_FOUND = "That passkey was not found."
NO_NAME = "Enter a name for the passkey."
TOO_MANY = "Too many attempts. Try again in 15 minutes."


class PasskeyError(AccountError):
    """A passkey step was refused. The message is safe to show."""


def rp() -> tuple[str, str]:
    """The relying party ID (the host of PUBLIC_URL) and the expected origin, normalised as a browser
    reports it: lowercase scheme and host, no default port, no path."""
    parts = urlsplit(get_settings().public_url.strip())
    scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
    port = parts.port
    if port is None or (scheme, port) in (("https", 443), ("http", 80)):
        return host, f"{scheme}://{host}"
    return host, f"{scheme}://{host}:{port}"


def _new_ticket(data: dict, challenge: bytes) -> str:
    from healthsync.mcp_server.oauth import stash

    ticket = secrets.token_urlsafe(32)
    stash(_KIND, ticket, {**data, "challenge": bytes_to_base64url(challenge)}, CHALLENGE_SECONDS)
    return ticket


def _take_ticket(ticket: str, purpose: str, bind: str, user_id: int | None = None) -> dict:
    """The challenge for a ticket, used up. Raises the expired message when it is missing, used,
    out of date, for another purpose or user, or bound to another session."""
    from healthsync.mcp_server.oauth import take

    data = take(_KIND, ticket) if isinstance(ticket, str) else None
    if (not data or data.get("purpose") != purpose or not bind or not isinstance(bind, str)
            or not hmac.compare_digest(str(data.get("bind", "")).encode(), bind.encode())
            or data.get("user_id") != user_id):
        raise PasskeyError(EXPIRED)
    return data


def _need_bind(bind: str) -> None:
    if not bind:
        raise ValueError("A passkey challenge must be bound to a session or request.")


def _clean_name(name: str) -> str:
    return " ".join((name or "").split())[:NAME_MAX]


def _stored_handle(user_id: int) -> str | None:
    with session_scope() as s:
        return s.scalar(select(User.passkey_handle).where(User.id == user_id))


def _handle_of(user_id: int) -> str:
    """The person's user handle, made on first use. Set only where it is still empty and read back,
    so two first registrations at once (a double click, two tabs) end up with the same handle."""
    made = bytes_to_base64url(secrets.token_bytes(32))
    with session_scope() as s:
        s.execute(update(User).where(User.id == user_id, User.passkey_handle.is_(None)).values(passkey_handle=made))
    handle = _stored_handle(user_id)
    if not handle:
        raise PasskeyError(NOT_ADDED)
    return handle


# ---------------------------------------------------------------- registration


def registration_options(user_id: int, bind: str) -> dict:
    """Options for navigator.credentials.create(), plus the ticket to send back with the answer."""
    _need_bind(bind)
    rp_id, _ = rp()
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None:
            raise PasskeyError(NOT_ADDED)
        email, display = user.email, user.name or user.email
    handle = _handle_of(user_id)
    with tenancy.as_user(user_id), session_scope() as s:
        existing = list(s.scalars(select(Passkey).where(Passkey.user_id == user_id)))
        exclude = [PublicKeyCredentialDescriptor(
            id=base64url_to_bytes(p.credential_id),
            transports=[AuthenticatorTransport(t) for t in (p.transports or []) if t in _TRANSPORTS])
            for p in existing]
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=RP_NAME, user_name=email, user_id=base64url_to_bytes(handle),
        user_display_name=display, timeout=TIMEOUT_MS, attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=exclude,
    )
    ticket = _new_ticket({"purpose": "register", "user_id": user_id, "bind": bind, "handle": handle},
                         opts.challenge)
    return {**json.loads(options_to_json(opts)), "ticket": ticket}


def register(user_id: int, bind: str, ticket: str, credential: dict, name: str = "", user_agent: str = "") -> Passkey:
    """Check the answer to registration_options and store the passkey for user_id."""
    data = _take_ticket(ticket, "register", bind, user_id)
    rp_id, origin = rp()
    # The authenticator keeps the handle the options carried; it must still be the stored one.
    stored = _stored_handle(user_id)
    if not stored or not hmac.compare_digest(str(data.get("handle", "")).encode(), stored.encode()):
        raise PasskeyError(NOT_ADDED)
    challenge = base64url_to_bytes(data["challenge"])
    try:
        verified = verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
            require_user_verification=True)
    except (WebAuthnException, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise PasskeyError(NOT_ADDED) from exc
    if len(verified.credential_id) > CREDENTIAL_ID_MAX:
        raise PasskeyError(NOT_ADDED)
    cred_id = bytes_to_base64url(verified.credential_id)
    sent = credential["response"].get("transports") if isinstance(credential, dict) else None
    transports = [t for t in sent if isinstance(t, str) and t in _TRANSPORTS] if isinstance(sent, list) else []
    with tenancy.unscoped(), session_scope() as s:
        # One credential id can never resolve to two people.
        if s.scalar(select(func.count()).select_from(Passkey).where(Passkey.credential_id == cred_id)):
            raise PasskeyError(NOT_ADDED)
        row = Passkey(user_id=user_id, credential_id=cred_id, public_key=verified.credential_public_key,
                      sign_count=verified.sign_count, transports=transports,
                      name=_clean_name(name) or default_name(user_agent))
        s.add(row)
        s.flush()
        s.refresh(row)
        s.expunge(row)
    from healthsync import accounts

    accounts.notify(accounts.get(user_id), "passkey added", row.name)
    return row


# ---------------------------------------------------------------- sign-in


def authentication_options(bind: str) -> dict:
    """Options for navigator.credentials.get(). No credentials are listed: the person picks a
    discoverable passkey, so no email is typed."""
    _need_bind(bind)
    opts = generate_authentication_options(
        rp_id=rp()[0], timeout=TIMEOUT_MS, user_verification=UserVerificationRequirement.REQUIRED)
    ticket = _new_ticket({"purpose": "signin", "bind": bind}, opts.challenge)
    return {**json.loads(options_to_json(opts)), "ticket": ticket}


def credential_key(credential) -> str:
    """The credential id in a sign-in answer to count failures under, or "" when it has none worth
    keeping (missing, not text, or longer than any id this server accepts)."""
    cid = credential.get("id") if isinstance(credential, dict) else None
    limit = (CREDENTIAL_ID_MAX * 4 + 2) // 3  # base64url length of the largest allowed id
    return cid if isinstance(cid, str) and 0 < len(cid) <= limit else ""


def _same_handle(sent, stored: str | None) -> bool:
    if not isinstance(sent, str) or not sent or not stored:
        return False
    return hmac.compare_digest(base64url_to_bytes(sent), base64url_to_bytes(stored))


def authenticate(bind: str, ticket: str, credential: dict) -> User:
    """The account a passkey answer signs in. Every refusal gives the same message, so it does not
    tell whether a credential is known. Callers throttle failures per IP and credential id."""
    challenge = base64url_to_bytes(_take_ticket(ticket, "signin", bind)["challenge"])
    rp_id, origin = rp()
    try:
        cred_id = credential["id"]
        if not isinstance(cred_id, str) or not cred_id:
            raise PasskeyError(DID_NOT_WORK)
        with tenancy.unscoped(), session_scope() as s:
            rows = list(s.scalars(select(Passkey).where(Passkey.credential_id == cred_id).limit(2)))
            if len(rows) != 1:
                raise PasskeyError(DID_NOT_WORK)
            row = rows[0]
            user = s.get(User, row.user_id)
            if user is None or user.disabled_at is not None:
                raise PasskeyError(DID_NOT_WORK)
            if not _same_handle(credential["response"].get("userHandle"), user.passkey_handle):
                raise PasskeyError(DID_NOT_WORK)
            verified = verify_authentication_response(
                credential=credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
                credential_public_key=row.public_key, credential_current_sign_count=row.sign_count,
                require_user_verification=True)
            row.sign_count = verified.new_sign_count
            row.last_used_at = datetime.now(UTC)
            s.flush()
            s.expunge(user)
            return user
    except PasskeyError:
        raise
    except (WebAuthnException, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise PasskeyError(DID_NOT_WORK) from exc


# ---------------------------------------------------------------- the person's passkeys


def default_name(user_agent: str) -> str:
    """A name from the browser's user agent, for a passkey the person did not name."""
    ua = user_agent or ""
    for marker, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"),
                         ("Macintosh", "Mac"), ("Windows", "Windows computer")):
        if marker in ua:
            return name
    return "Passkey"


def list_for(user_id: int) -> list[dict]:
    """The person's passkeys, oldest first. Scoped to the signed-in user as well as user_id."""
    with session_scope() as s:
        rows = s.scalars(select(Passkey).where(Passkey.user_id == user_id).order_by(Passkey.id))
        return [{"id": r.id, "name": r.name, "created_at": r.created_at, "last_used_at": r.last_used_at}
                for r in rows]


def rename(user_id: int, passkey_id: int, name: str) -> None:
    name = _clean_name(name)
    if not name:
        raise PasskeyError(NO_NAME)
    with session_scope() as s:
        row = s.scalar(select(Passkey).where(Passkey.id == passkey_id, Passkey.user_id == user_id))
        if row is None:
            raise PasskeyError(NOT_FOUND)
        row.name = name


def count(user_id: int) -> int:
    """How many passkeys the person has. Scoped to the signed-in user, so code acting for another
    account (an admin) wraps the call in tenancy.unscoped()."""
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(Passkey).where(Passkey.user_id == user_id)) or 0


def app_link(user_id: int) -> str:
    """A new single-use token for the app's link to the Passkeys page, for this user only."""
    from healthsync.mcp_server.oauth import stash

    token = secrets.token_urlsafe(32)
    stash(_LINK_KIND, token, {"user_id": int(user_id)}, APP_LINK_SECONDS)
    return token


def open_app_link(token: str) -> User | None:
    """Use up an app link token and return its account. None when the token is unknown, expired,
    already used or the account is gone or dormant."""
    from healthsync import accounts
    from healthsync.mcp_server.oauth import take

    data = take(_LINK_KIND, token) if isinstance(token, str) else None
    if not data or not isinstance(data.get("user_id"), int):
        return None
    user = accounts.get(data["user_id"])
    return None if user is None or user.dormant else user
