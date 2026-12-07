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
