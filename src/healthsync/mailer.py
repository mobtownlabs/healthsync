"""Email for invites and password resets, through Amazon SES.

Sends only when EMAIL_SENDER is set (an address on a domain verified in SES). Without it,
`send` returns False and the pages show the link for the admin to pass on by hand.
"""

from __future__ import annotations

import logging

from healthsync.config import get_settings

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(get_settings().email_sender)


def send(to: str, subject: str, text: str) -> bool:
    """Send a plain-text email. True if SES accepted it. Never raises."""
    settings = get_settings()
    if not settings.email_sender:
        return False
    try:
        import boto3

        extra = {"ReplyToAddresses": [settings.email_reply_to]} if settings.email_reply_to else {}
        boto3.client("sesv2", region_name=settings.aws_region).send_email(
            FromEmailAddress=settings.email_sender,
            Destination={"ToAddresses": [to]},
            Content={"Simple": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": text}}}},
            **extra,
        )
        return True
    except Exception as exc:  # the caller falls back to showing the link
        log.warning("Email to a user failed: %s", type(exc).__name__)
        return False


def invite_text(link: str, inviter: str, days: int) -> str:
    return (
        f"{inviter} invited you to healthsync, a private place to keep your health data and talk about it with Claude.\n\n"
        f"Create your account here (the link works once, for {days} days):\n{link}\n\n"
        "You will need an Anthropic API key, from console.anthropic.com, so meal analysis is billed to you.\n"
    )


def reset_text(link: str, life: str) -> str:
    return (
        "Someone asked to reset the password for your healthsync account.\n\n"
        f"Choose a new password here (the link works once, for {life}):\n{link}\n\n"
        "If this was not you, ignore this email. Your password has not changed.\n"
    )


_NOT_YOU = "If this was not you, reply to this email or contact the person who invited you.\n"


def passkey_added_text(name: str) -> str:
    return f"A passkey named {name} was added to your healthsync account. You can now sign in with it.\n\n{_NOT_YOU}"


def passkey_removed_text(name: str) -> str:
    return f"The passkey named {name} was removed from your healthsync account.\n\n{_NOT_YOU}"


def reset_used_text() -> str:
    return (
        "A reset link for your healthsync account was used. Every other browser and your Claude "
        "connection were signed out, and your passkeys were kept.\n\n" + _NOT_YOU
    )


def admin_changed_text(change: str, admin: str) -> str:
    return f"{admin} {change} on your healthsync account. Your other browsers were signed out.\n\n{_NOT_YOU}"
