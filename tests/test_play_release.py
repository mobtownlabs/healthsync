"""What goes to Google Play: the listing text, the release notes and the one track builds may use."""

import importlib.util
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "apps" / "app"
spec = importlib.util.spec_from_file_location("play_upload", APP / "store" / "play_upload.py")
play_upload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(play_upload)


def test_this_version_has_release_notes():
    version = re.search(r"^  version: '([\d.]+)'", (APP / "app.config.ts").read_text(), re.M).group(1)
    assert play_upload.app_version() == version
    assert play_upload.release_notes(version).strip()


def test_notes_are_required_and_fit_play(tmp_path, monkeypatch):
    monkeypatch.setattr(play_upload, "NOTES", tmp_path)
    with pytest.raises(SystemExit, match="9.9.9.txt"):
        play_upload.release_notes("9.9.9")
    (tmp_path / "9.9.9.txt").write_text("x" * 501)
    with pytest.raises(SystemExit, match="500"):
        play_upload.release_notes("9.9.9")


def test_listing_fits_play():
    text = play_upload.listing((APP / "store" / "google-play.md").read_text())
    assert text["title"] == "healthsync" and "Health Connect" in text["fullDescription"]
    with pytest.raises(SystemExit, match="shortDescription is 81"):
        play_upload.listing("| App name | a |\n\n## Short description (80)\n\n" + "x" * 81 + "\n\n## Full description\n\nb\n")


def test_a_build_goes_to_internal_testing_only(tmp_path, monkeypatch):
    calls = []

    class Fake:
        def call(self, method, path, body=None, upload=None):
            calls.append((method, path, body))
            return {"id": "e1"} if path == "edits" else {"versionCode": 7} if path.endswith("/bundles") else {}

    aab = tmp_path / "app.aab"
    aab.write_bytes(b"made up")
    monkeypatch.setattr(play_upload, "Play", Fake)
    monkeypatch.setattr("sys.argv", ["play_upload.py", "--aab", str(aab), "--notes", "Hi", "--apply"])
    play_upload.main()
    tracks = [c for c in calls if c[0] == "PUT"]
    assert [c[1] for c in tracks] == ["edits/e1/tracks/internal"]
    assert tracks[0][2]["releases"][0]["versionCodes"] == ["7"]
    assert calls[-1][1] == "edits/e1:commit"
    assert not any("listings" in c[1] for c in calls if c[0] != "GET")


def test_a_token_from_the_environment_needs_no_gcloud(monkeypatch):
    monkeypatch.setenv("PLAY_ACCESS_TOKEN", "made-up")
    monkeypatch.setattr(play_upload.subprocess, "run", lambda *a, **k: pytest.fail("gcloud was called"))
    assert play_upload.Play().token == "made-up"
