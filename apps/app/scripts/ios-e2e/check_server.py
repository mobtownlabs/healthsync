"""Check that the app on the simulator reached the test server.

    python -I check_server.py DIR

DIR is the folder given to android-e2e/server.py. Reads its database read only, and exits 1 with a
sentence unless the app signed in and Apple Health sent at least one batch. The simulator's Health
store is empty, so the first sync sends one empty batch, and that batch marks Apple Health synced.
"""

import sqlite3
import sys
from pathlib import Path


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


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_server.py DIR")
    found = problem(Path(sys.argv[1]))
    if found:
        raise SystemExit(f"Failed, {found}.")
    print("The server has the app's sign-in and a batch from Apple Health.")


if __name__ == "__main__":
    main()
