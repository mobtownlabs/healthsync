"""Claude in one place (ai.py): the operator's key for every account, a model per task, and daily
limits counted in the database, so a restart or a second web process does not reset them."""

from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from healthsync import accounts, ai, tenancy
from healthsync.config import get_settings
from healthsync.db.models import AiUsage, session_scope


@pytest.fixture
def people(db):
    member = accounts.create("member@example.com", "a long enough passphrase")
    return 1, member.id


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "made-up-operator-key")


def test_every_account_gets_the_operators_key(people, key, monkeypatch):
    made = []
    monkeypatch.setattr(ai.anthropic, "Anthropic", lambda **kw: made.append(kw) or SimpleNamespace())
    for uid in people:
        with tenancy.as_user(uid):
            ai.client(timeout=5)
    assert [m["api_key"] for m in made] == ["made-up-operator-key"] * 2
    assert made[0]["timeout"] == 5


def test_no_key_or_an_unknown_provider_is_unavailable(people, monkeypatch):
    with tenancy.as_user(people[1]):
        with pytest.raises(ai.Unavailable):
            ai.client()
        monkeypatch.setattr(get_settings(), "anthropic_api_key", "made-up-operator-key")
        monkeypatch.setattr(get_settings(), "ai_provider", "somewhere-else")
        with pytest.raises(ai.Unavailable):
            ai.client()


def test_each_task_has_its_own_model(monkeypatch):
    monkeypatch.setattr(get_settings(), "meal_tag_model", "model-default")
    monkeypatch.setattr(get_settings(), "ai_model_photo", "model-for-photos")
    assert ai.model("photo") == "model-for-photos"
    assert ai.model("nutrition") == "model-default"
    with pytest.raises(ValueError):
        ai.model("poetry")


def test_a_persons_daily_limit_is_kept_in_the_database(people, monkeypatch):
    monkeypatch.setitem(ai.LIMITS, "photo", 3)
    with tenancy.as_user(people[1]):
        for _ in range(3):
            ai.allow("photo")
        with pytest.raises(ai.Limited) as hit:
            ai.allow("photo")
        assert hit.value.per_person
        ai.allow("text")  # other tasks have their own count
    with tenancy.as_user(people[0]):
        ai.allow("photo")  # and other people theirs
    with tenancy.as_user(people[1]), session_scope() as s:
        row = s.scalar(select(AiUsage).where(AiUsage.task == "photo"))
        assert (row.day, row.calls) == (date.today(), 3)


def test_the_server_wide_limit_counts_everyone(people, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_daily_limit", 2)
    with tenancy.as_user(people[0]):
        ai.allow("text")
    with tenancy.as_user(people[1]):
        ai.allow("photo")
        with pytest.raises(ai.Limited) as hit:
            ai.allow("estimate")
        assert not hit.value.per_person


def test_token_counts_are_added_to_the_days_row(people):
    with tenancy.as_user(people[1]):
        ai.allow("nutrition")
        ai.record("nutrition", SimpleNamespace(input_tokens=120, output_tokens=30))
        ai.record("nutrition", SimpleNamespace(input_tokens=80, output_tokens=20, cache_read_input_tokens=50))
        ai.record("nutrition", None)  # a fake client without usage changes nothing
        with session_scope() as s:
            row = s.scalar(select(AiUsage).where(AiUsage.task == "nutrition"))
            assert (row.calls, row.input_tokens, row.output_tokens) == (1, 250, 50)


def test_forget_api_keys_counts_first_and_deletes_only_when_asked(people):
    for uid in people:
        tenancy.user_token_store(uid).save(ai.OLD_KEY_NAME, {"key": "made-up"})
    assert ai.forget_api_keys(delete=False) == 2
    assert all(tenancy.user_token_store(uid).load(ai.OLD_KEY_NAME) for uid in people)
    assert ai.forget_api_keys(delete=True) == 2
    assert not any(tenancy.user_token_store(uid).load(ai.OLD_KEY_NAME) for uid in people)
    assert ai.forget_api_keys(delete=False) == 0
