"""apps/app/scripts/ios-e2e/check_server.py's passkeys verdict, with made-up outcomes."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "apps/app/scripts/ios-e2e/check_server.py"
_spec = importlib.util.spec_from_file_location("ios_e2e_check_server", SCRIPT)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

FULL = (["add=sheet", "signin=ok (signed in with the passkey)"], (1, 1))
FALLBACK = (["add=error", "add-error=Not allowed"], (0, 0))


def _run(monkeypatch, tmp_path, outcome, expect=None, flow_status=0):
    steps, rows = outcome
    monkeypatch.setattr(check, "logged_steps", lambda _: steps)
    monkeypatch.setattr(check, "passkey_rows", lambda _: rows)
    if expect is None:
        monkeypatch.delenv("EXPECT_BRANCH", raising=False)
    else:
        monkeypatch.setenv("EXPECT_BRANCH", expect)
    out = tmp_path / "outcome.json"
    check.passkeys_main(tmp_path, tmp_path, flow_status, out)
    return json.loads(out.read_text())


def test_no_expectation_accepts_the_fallback(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, FALLBACK)["branch"] == "fallback"
    assert "BRANCH fallback" in capsys.readouterr().out


def test_expected_full_reached_full(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, FULL, expect="full")["branch"] == "full"


def test_expected_full_but_fallback_fails(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, tmp_path, FALLBACK, expect="full")
    assert str(exc.value) == "Failed, EXPECT_BRANCH is full but the flow reached fallback."
    assert "BRANCH fallback" in capsys.readouterr().out  # the outcome is still printed and written
    assert json.loads((tmp_path / "outcome.json").read_text())["branch"] == "fallback"


def test_none_still_fails_without_an_expectation(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="did not prove even the smaller proof"):
        _run(monkeypatch, tmp_path, FALLBACK, flow_status=1)


def test_unknown_expectation_fails(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="EXPECT_BRANCH must be one of full, fallback"):
        _run(monkeypatch, tmp_path, FULL, expect="everything")
