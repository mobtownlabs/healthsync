#!/usr/bin/env python3
"""Send the Google Play listing and test builds through the Play Developer API.

    python apps/app/store/play_upload.py                                   # compare, change nothing
    python apps/app/store/play_upload.py --listing --apply                 # text and graphics
    python apps/app/store/play_upload.py --aab app.aab --apply             # internal testing

A build's release notes are release-notes/<version>.txt, unless --notes gives them. Merging a new
version into main does all this by itself (.github/workflows/android-release.yml).

The text comes from google-play.md and the images from graphics/. Without --apply nothing is sent.
Builds go to internal testing only; production releases stay in Play Console.

PLAY_SERVICE_ACCOUNT is the email of a service account invited in Play Console. There is no key
file. gcloud makes a short-lived token for it, so your own Google account needs the Service Account
Token Creator role on it. PLAY_ACCESS_TOKEN gives a ready-made token instead, as in the workflow.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOTES = HERE / "release-notes"
PACKAGE = "ai.greenmountainsystems.healthsync"
API = f"androidpublisher/v3/applications/{PACKAGE}"
HOST = "https://androidpublisher.googleapis.com"
SCOPE = "https://www.googleapis.com/auth/androidpublisher"
LANGUAGE = "en-US"
LIMITS = {"title": 30, "shortDescription": 80, "fullDescription": 4000}
IMAGES = {"icon": "icon-512.png", "featureGraphic": "feature-graphic.png", "phoneScreenshots": "phone-*.png"}


def listing(markdown: str) -> dict[str, str]:
    """The title and descriptions from google-play.md, checked against Play's length limits."""

    def section(heading: str) -> str:
        m = re.search(rf"^## {heading}.*?\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
        if not m:
            raise SystemExit(f"google-play.md has no section called {heading}")
        return m.group(1).strip()

    name = re.search(r"^\| App name\s*\|\s*(.*?)\s*\|", markdown, re.M)
    if not name:
        raise SystemExit("google-play.md has no App name row")
    out = {"title": name.group(1), "shortDescription": section("Short description"),
           "fullDescription": section("Full description")}
    for key, limit in LIMITS.items():
        if not 0 < len(out[key]) <= limit:
            raise SystemExit(f"{key} is {len(out[key])} characters, Play allows 1 to {limit}")
    return out


def app_version() -> str:
    m = re.search(r"^  version: '([\d.]+)'", (HERE.parent / "app.config.ts").read_text(), re.M)
    if not m:
        raise SystemExit("app.config.ts has no version")
    return m.group(1)


def release_notes(version: str) -> str:
    """What testers read in Play for this version."""
    path = NOTES / f"{version}.txt"
    if not path.is_file():
        raise SystemExit(f"Write the release notes for testers in store/release-notes/{path.name}")
    text = path.read_text().strip()
    if not 0 < len(text) <= 500:
        raise SystemExit(f"{path.name} is {len(text)} characters, Play allows 1 to 500")
    return text


def graphics() -> dict[str, list[Path]]:
    out = {kind: sorted((HERE / "graphics").glob(pattern)) for kind, pattern in IMAGES.items()}
    missing = [kind for kind, files in out.items() if not files]
    if missing:
        raise SystemExit(f"No graphics for {', '.join(missing)}")
    return out


class Play:
    def __init__(self) -> None:
        self.token = os.environ.get("PLAY_ACCESS_TOKEN", "")
        if self.token:
            return
        account = os.environ.get("PLAY_SERVICE_ACCOUNT")
        if not account:
            raise SystemExit("Set PLAY_SERVICE_ACCOUNT to the service account's email")
        self.token = subprocess.run(
            ["gcloud", "auth", "print-access-token", f"--impersonate-service-account={account}", f"--scopes={SCOPE}"],
            check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        ).stdout.strip()

    def call(self, method: str, path: str, body: dict | None = None, upload: Path | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        if upload:
            url, data = f"{HOST}/upload/{API}/{path}?uploadType=media", upload.read_bytes()
            headers["Content-Type"] = "image/png" if upload.suffix == ".png" else "application/octet-stream"
        else:
            url, data = f"{HOST}/{API}/{path}", json.dumps(body).encode() if body is not None else b""
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=None if method == "GET" else data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            if method == "GET" and err.code == 404:
                return {}
            raise SystemExit(f"Play refused {method} {path} ({err.code}): {err.read().decode()[:1500]}") from None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--listing", action="store_true", help="send the text and graphics")
    p.add_argument("--aab", type=Path, help="app bundle to release to internal testing")
    p.add_argument("--notes", default="", help="release notes, instead of the file for this version")
    p.add_argument("--draft", action="store_true", help="save the release as a draft")
    p.add_argument("--apply", action="store_true", help="send the changes; without it nothing is sent")
    a = p.parse_args()
    if len(a.notes) > 500:
        raise SystemExit("Release notes can be up to 500 characters")
    if a.aab and not a.aab.is_file():
        raise SystemExit(f"No file at {a.aab}")
    notes = a.notes or (release_notes(app_version()) if a.aab else "")
    if a.apply and not (a.listing or a.aab):
        raise SystemExit("Choose --listing, --aab or both")

    text, images = listing((HERE / "google-play.md").read_text()), graphics()
    play = Play()
    edit = play.call("POST", "edits")["id"]
    done = False
    try:
        now = play.call("GET", f"edits/{edit}/listings/{LANGUAGE}")
        for key, value in text.items():
            old = now.get(key) or ""
            print(f"{key}: {'same' if old == value else f'{old[:60]!r} -> {value[:60]!r} ({len(value)} characters)'}")
        changed = {}
        for kind, files in images.items():
            there = [i["sha256"] for i in play.call("GET", f"edits/{edit}/listings/{LANGUAGE}/{kind}").get("images", [])]
            if there != [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]:
                changed[kind] = files
            state = f"{len(there)} on Play -> {', '.join(f.name for f in files)}" if kind in changed else "same"
            print(f"{kind}: {state}")
        for t in play.call("GET", f"edits/{edit}/tracks").get("tracks", []):
            for r in t.get("releases", []):
                print(f"{t['track']} has {r.get('name')} ({r['status']})")
        if not a.apply:
            print("Nothing was sent.")
            return

        if a.listing:
            play.call("PUT", f"edits/{edit}/listings/{LANGUAGE}", {"language": LANGUAGE, **text})
            for kind, files in changed.items():
                play.call("DELETE", f"edits/{edit}/listings/{LANGUAGE}/{kind}")
                for f in files:
                    play.call("POST", f"edits/{edit}/listings/{LANGUAGE}/{kind}", upload=f)
        if a.aab:
            code = play.call("POST", f"edits/{edit}/bundles", upload=a.aab)["versionCode"]
            release = {"status": "draft" if a.draft else "completed", "versionCodes": [str(code)]}
            release["releaseNotes"] = [{"language": LANGUAGE, "text": notes}]
            play.call("PUT", f"edits/{edit}/tracks/internal", {"track": "internal", "releases": [release]})
            print(f"Version code {code} for internal testing ({release['status']})")
        play.call("POST", f"edits/{edit}:validate")
        play.call("POST", f"edits/{edit}:commit")
        done = True
        print("Sent to Play.")
    finally:
        if not done:
            play.call("DELETE", f"edits/{edit}")


if __name__ == "__main__":
    sys.exit(main())
