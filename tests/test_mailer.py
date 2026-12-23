"""Emails go through SES with the configured sender and, when set, a Reply-To."""

import sys
from types import SimpleNamespace

from healthsync import config, mailer


def _fake_boto(sent):
    return SimpleNamespace(client=lambda *a, **k: SimpleNamespace(send_email=lambda **kw: sent.append(kw)))


def test_reply_to_is_added_when_configured(monkeypatch):
    sent = []
    monkeypatch.setitem(sys.modules, "boto3", _fake_boto(sent))
    monkeypatch.setenv("HEALTHSYNC_EMAIL_SENDER", "healthsync <no-reply@example.com>")
    monkeypatch.setenv("HEALTHSYNC_EMAIL_REPLY_TO", "support@example.com")
    config.get_settings.cache_clear()
    assert mailer.send("person@example.com", "Hi", "Body") is True
    assert sent[0]["ReplyToAddresses"] == ["support@example.com"]
    monkeypatch.setenv("HEALTHSYNC_EMAIL_REPLY_TO", "")
    config.get_settings.cache_clear()
    mailer.send("person@example.com", "Hi", "Body")
    assert "ReplyToAddresses" not in sent[1]
    config.get_settings.cache_clear()


def test_no_sender_means_no_email(monkeypatch):
    monkeypatch.setenv("HEALTHSYNC_EMAIL_SENDER", "")
    config.get_settings.cache_clear()
    assert mailer.send("person@example.com", "Hi", "Body") is False
    config.get_settings.cache_clear()


def test_notice_texts_use_no_colon_or_double_hyphen_dashes():
    texts = [mailer.passkey_added_text("Laptop"), mailer.passkey_removed_text("Laptop"), mailer.reset_used_text(),
             mailer.admin_changed_text("turned off your password sign-in", "An Admin"),
             mailer.reset_text("https://health.test/reset/x", "1 hour")]
    for text in texts:
        assert ": " not in text and "--" not in text
    for text in texts[:4]:
        assert text.rstrip().endswith("If this was not you, reply to this email or contact the person who invited you.")
    assert "Laptop" in texts[0] and "Laptop" in texts[1]
    assert "An Admin" in texts[3] and "turned off your password sign-in" in texts[3]


def test_reset_text_says_how_long_it_works():
    assert "for 1 hour" in mailer.reset_text("https://health.test/reset/x", "1 hour")
    assert "for 24 hours" in mailer.reset_text("https://health.test/reset/x", "24 hours")
