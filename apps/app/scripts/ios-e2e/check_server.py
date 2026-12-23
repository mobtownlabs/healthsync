"""Check what the app on the simulator did on the test server.

    python -I check_server.py DIR
    python -I check_server.py passkeys DIR MAESTRO_OUTPUT FLOW_STATUS OUTCOME_JSON

DIR is the folder given to android-e2e/server.py. Its database is read read only.

The first form exits 1 with a sentence unless the app signed in and Apple Health sent at least one
batch. The simulator's Health store is empty, so the first sync sends one empty batch, and that
batch marks Apple Health synced.

The second form says how far passkeys.yaml got, in one line starting BRANCH, from the flow's exit
status, the PASSKEY-STEP lines it logged (found in MAESTRO_OUTPUT, its --test-output-dir) and the
passkeys on the server. It writes all of it to OUTCOME_JSON, and exits 1 when not even the smaller
proof holds. With EXPECT_BRANCH set (full or fallback), it also exits 1 when the flow reached
another branch, and says both.
"""

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

PROVES = {
    "full": "Proves a passkey was added on the Passkeys page that Profile opens in the app's sign-in sheet, "
            "through Apple's passkey sheet and the simulator's Face ID, and used to sign in again on "
            "/mcp-login through the app. The server holds it, marked used.",
    "fallback": "Proves Profile's Manage passkeys opens the Passkeys page in the app's sheet for the right account, "
                "Add a passkey shows (WebAuthn works there) and leads to Apple's passkey sheet or the page's "
                "error, Back to the app returns to Profile, and /mcp-login offers Sign in with a passkey. "
                "Making and using a passkey on an iPhone is not proven here.",
    "none": "Not even the smaller proof holds, see the flow's output and the PASSKEY-STEP lines.",
}


def problem(folder: Path) -> str | None:
    """What is missing on the server, or None."""
    path = folder / "healthsync.sqlite"
    if not path.exists():
        return f"there is no server database at {path}"
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    try:
        signed_in = db.execute(
            "select 1 from oauth_grants where client_id = 'healthsync-app' and kind = 'refresh' limit 1").fetchone()
        synced = db.execute(
            "select 1 from sync_state where source = 'apple_health' and last_success is not null limit 1").fetchone()
    finally:
        db.close()
    if not signed_in:
        return "the server has no sign-in for the app"
    if not synced:
        return "the server has no batch from Apple Health"
    return None


def passkey_rows(folder: Path) -> tuple[int, int]:
    """How many passkeys the server holds, and how many were used to sign in."""
    db = sqlite3.connect(f"file:{folder / 'healthsync.sqlite'}?mode=ro", uri=True, timeout=10)
    try:
        return db.execute("select count(*), count(last_used_at) from passkeys").fetchone()
    finally:
        db.close()


def logged_steps(maestro_output: Path) -> list[str]:
    """The PASSKEY-STEP lines the flow logged, in order. Maestro keeps no console output in
    commands.json (logMessages stays empty, run 51242176996), so a step is an evalScript command
    that ran (COMPLETED) and whose script holds 'PASSKEY-STEP ...'."""
    found: list[str] = []
    for path in sorted(maestro_output.rglob("commands.json")):
        for entry in json.loads(path.read_text()):
            script = (entry.get("command", {}).get("evalScriptCommand") or {}).get("scriptString", "")
            match = re.search(r"'PASSKEY-STEP ([^']*)'", script)
            if match and entry.get("metadata", {}).get("status") == "COMPLETED":
                found.append(match.group(1))
    return found


def passkeys_branch(flow_status: int, steps: list[str], rows: tuple[int, int]) -> tuple[str, str]:
    """The branch reached, and why."""
    total, used = rows
    said = {line.split("=", 1)[0]: line.split("=", 1)[1] for line in steps if "=" in line}
    if flow_status != 0:
        return "none", f"the flow failed (exit {flow_status})"
    if total == 1 and used == 1 and said.get("signin") == "ok (signed in with the passkey)":
        return "full", "one passkey, added and used through the app"
    if total:
        return "none", f"the server holds {total} passkey(s), {used} used, but the flow did not sign in with one"
    why = said.get("add", "no outcome logged for Add a passkey")
    if "add-error" in said:
        why += f", then the page said {said['add-error']!r}"
    return "fallback", f"no passkey was made. Add a passkey led to {why}"


def passkeys_main(folder: Path, maestro_output: Path, flow_status: int, outcome: Path) -> None:
    steps = logged_steps(maestro_output)
    rows = passkey_rows(folder)
    branch, why = passkeys_branch(flow_status, steps, rows)
    sheet = next((s.split("=", 1)[1] for s in steps if s.startswith("sheet=")), "not reached")
    outcome.write_text(json.dumps({"branch": branch, "why": why, "flow_status": flow_status, "steps": steps,
                                   "passkeys": rows[0], "used": rows[1], "sheet": sheet}, indent=2))
    print("Passkey steps the flow logged:")
    for line in steps:
        print(f"  {line}")
    print(f"The server holds {rows[0]} passkey(s), {rows[1]} used. The Passkeys page's sheet was {sheet}.")
    print(f"BRANCH {branch}: {why}. {PROVES[branch]}")
    expected = os.environ.get("EXPECT_BRANCH", "")
    if expected and expected not in ("full", "fallback"):
        raise SystemExit(f"Failed, EXPECT_BRANCH must be one of full, fallback, not {expected!r}.")
    if expected and branch != expected:
        raise SystemExit(f"Failed, EXPECT_BRANCH is {expected} but the flow reached {branch}.")
    if branch == "none":
        raise SystemExit("Failed, the passkeys flow did not prove even the smaller proof.")


def main() -> None:
    if len(sys.argv) == 6 and sys.argv[1] == "passkeys":
        passkeys_main(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), Path(sys.argv[5]))
        return
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_server.py DIR, or check_server.py passkeys DIR MAESTRO_OUTPUT FLOW_STATUS OUTCOME_JSON")
    found = problem(Path(sys.argv[1]))
    if found:
        raise SystemExit(f"Failed, {found}.")
    print("The server has the app's sign-in and a batch from Apple Health.")


if __name__ == "__main__":
    main()
