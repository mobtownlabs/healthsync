"""A whole healthsync server with made-up data, for the Android test.

    python server.py --dir DIR --port 8099 [--show-passkey-offer]

Makes a fresh SQLite database in DIR, with the real migrations, one test account and some data.
Then it runs `healthsync web` and `healthsync mcp` as they are, and joins them on one port the way
deploy/Caddyfile does (the list of paths that go to the MCP server is read from that file).
A stand-in for the Claude API gives fixed answers, so meals are read and estimated without a key.
The test account's passkey offer after a password sign-in is hidden, so the device runs land on
Home. The browser test passes --show-passkey-offer to see it.
Everything here is made up, the password too. It listens on this machine only.
"""

import argparse
import http.client
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]

EMAIL = "test.owner@example.com"
PASSWORD = "made up test passphrase"
NAME = "Testy Owner"
SCHEDULED_DRUG = "examplemed"
LOGGED_DRUG = "othermed"


def settings_env(folder: Path, port: int) -> dict[str, str]:
    """The server's settings. Nothing is inherited from a real HEALTHSYNC_ environment."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEALTHSYNC_")}
    return env | {
        "HEALTHSYNC_DATABASE_URL": f"sqlite:///{folder}/healthsync.sqlite",
        "HEALTHSYNC_PUBLIC_URL": f"http://localhost:{port}",
        "HEALTHSYNC_TOKEN_STORE": "file",
        "HEALTHSYNC_TOKEN_DIR": f"{folder}/tokens",
        "HEALTHSYNC_SECRET_KEY": "only-for-this-test",
        "HEALTHSYNC_TIMEZONE": "UTC",
        "HEALTHSYNC_ANTHROPIC_API_KEY": "made-up",
        # No email here, so sign-up shows its code on the page, for tests that create an account.
        "HEALTHSYNC_SIGNUP_CODE_ON_PAGE": "1",
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port + 3}",  # claude(), so nothing reaches the real one
        "TZ": "UTC",  # the made-up data is placed around now in the account's time zone
    }


def seed(show_passkey_offer: bool = False) -> None:
    """About six weeks of data up to now, so every screen has something to show. The passkey offer
    after a password sign-in is hidden, so the device runs land on Home, unless show_passkey_offer."""
    from healthsync import accounts, tenancy
    from healthsync.db.models import (
        BloodPressure,
        GlucoseReading,
        HealthEvent,
        LabResult,
        MedicationDose,
        PhoneSample,
        User,
        session_scope,
    )
    from healthsync.db.upsert import upsert_raw

    user = accounts.create(EMAIL, PASSWORD, name=NAME, role="owner", timezone="UTC", sex="female",
                           birth_date="1980-01-01", height_cm=170.0, medications=f"{SCHEDULED_DRUG}, {LOGGED_DRUG}")
    # The account is one that has already been through setup, so signing in lands on Home. The walkthrough has its own step.
    with tenancy.unscoped(), session_scope() as s:
        s.get(User, user.id).setup_done_at = datetime.now(timezone.utc)
        if not show_passkey_offer:
            s.get(User, user.id).passkey_offer_hidden_at = datetime.now(timezone.utc)
    now = datetime.now().replace(second=0, microsecond=0)
    midnight = now.replace(hour=0, minute=0)
    today = date.today()

    with tenancy.as_user(user.id), session_scope() as s:
        t = midnight - timedelta(days=42)
        while t <= now:
            s.add(GlucoseReading(ts=t, mg_dl=135.0 if t.hour == 9 else 100.0, device="test", source="clarity_csv"))
            t += timedelta(minutes=15)
        for d in range(1, 15):
            s.add(HealthEvent(ts=midnight - timedelta(days=d) + timedelta(hours=8), kind="meal",
                              detail=f"Test breakfast {d}", carbs_g=20.0 + d, source="clarity_csv"))
        # An hour of steps for each hour so far today and for the 30 days before, so Activity has a day to compare.
        hour = midnight - timedelta(days=30)
        while hour <= now:
            s.add(PhoneSample(platform="health_connect", external_id=f"seed-steps-{hour:%Y%m%d%H}", type="steps", start_ts=hour,
                              end_ts=hour + timedelta(hours=1), day=hour.date(), value=400.0, unit="count",
                              source_app="test", device="test"))
            hour += timedelta(hours=1)
        s.add(HealthEvent(ts=midnight, kind="meal", detail="Test seeded lunch", carbs_g=30.0, source="clarity_csv"))
        for d in range(1, 6):
            s.add(BloodPressure(ts=midnight - timedelta(days=7 * d) + timedelta(hours=7), systolic=118 + d, diastolic=76,
                                pulse=60, source="manual"))
            s.add(MedicationDose(ts=midnight - timedelta(days=7 * d) + timedelta(hours=8), drug=SCHEDULED_DRUG,
                                 dose_mg=2.5, note="", source="web"))
        for days, value in ((200, 5.9), (20, 5.6)):
            s.add(LabResult(collected=today - timedelta(days=days), test="Panel", analyte="Hemoglobin A1c", value=str(value),
                            value_num=value, units="%", ref_range="<5.7"))
        rows = []
        for d in range(35):
            day = today - timedelta(days=d)
            rows += [
                {"source": "oura", "kind": "sleep", "record_id": f"s{d}", "day": day,
                 "payload": {"type": "long_sleep", "total_sleep_duration": 27000, "deep_sleep_duration": 5400,
                             "rem_sleep_duration": 6300, "average_hrv": 40, "lowest_heart_rate": 52}},
                {"source": "garmin", "kind": "daily_summary", "record_id": f"d{d}", "day": day,
                 "payload": {"totalSteps": 8000 + 10 * d, "restingHeartRate": 58, "intensityMinutes": {"moderate": 20, "vigorous": 5}}},
                {"source": "garmin", "kind": "steps_daily", "record_id": f"t{d}", "day": day, "payload": {"totalSteps": 8000 + 10 * d}},
            ]
        for i in range(5):
            rows.append({"source": "garmin", "kind": "weight_range", "record_id": f"w{i}", "day": today - timedelta(days=7 * i),
                         "payload": {"weight": 80000.0 + 300 * i, "bodyFat": 25.0}})
        upsert_raw(s, rows)


def mcp_paths() -> list[str]:
    """The paths Caddy sends to the MCP server, from deploy/Caddyfile."""
    line = re.search(r"^\s*@mcp path (.+)$", (REPO / "deploy/Caddyfile").read_text(), re.M)
    if not line:
        raise SystemExit("deploy/Caddyfile no longer has an '@mcp path' line")
    return shlex.split(line[1])


def is_mcp(path: str, patterns: list[str]) -> bool:
    return any(path.startswith(p[:-1]) if p.endswith("*") else path == p for p in patterns)


def proxy(port: int, web_port: int, mcp_port: int) -> ThreadingHTTPServer:
    patterns = mcp_paths()
    hop = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "content-length"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self) -> None:
            to_mcp = is_mcp(self.path.split("?")[0], patterns)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in hop}
            headers |= {"Content-Length": str(len(body)), "X-Forwarded-For": self.client_address[0], "X-Forwarded-Proto": "http"}
            conn = http.client.HTTPConnection("127.0.0.1", mcp_port if to_mcp else web_port, timeout=60)
            try:
                conn.request(self.command, self.path, body, headers)
                res = conn.getresponse()
                data = res.read()
            except OSError as exc:
                self.send_error(502, str(exc))
                return
            finally:
                conn.close()
            self.send_response(res.status)
            for k, v in res.getheaders():
                if k.lower() not in hop | {"server", "date"}:
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = forward

        def log_message(self, fmt: str, *args) -> None:
            # No query strings. Even here, sign-in codes do not belong in a public log.
            line = re.sub(r"\?\S*", "?...", fmt % args)
            print(f"{datetime.now():%H:%M:%S} {line}", file=sys.stderr, flush=True)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


FOOD = {"food": "Test food", "amount": "1 cup", "kcal": 300, "carbs_g": 30, "protein_g": 20, "fat_g": 10, "fiber_g": 5}
PRICED: set[str] = set()  # meals priced before, by description, so a second estimate shows it is new
PRICED_LOCK = threading.Lock()


def priced_food(line: str) -> dict:
    """300 calories the first time a meal is priced, 320 every time after, so Redo can be told apart."""
    words = re.split(r" \(logged carbs |\. Use exactly ", line)[0]
    with PRICED_LOCK:
        again = words in PRICED
        PRICED.add(words)
    return {**FOOD, "kcal": 320} if again else FOOD


def claude_says(system: str, prompt: str) -> dict:
    """The answer for each of healthsync's questions about meals, told apart by their instructions."""
    ids = [int(m) for m in re.findall(r"^(\d+): ", prompt, re.M)]
    if "food log and list the meals" in system:
        said = {"day": "yesterday", "minute": 0, "half": "am", "usual": "none", "carbs_g": None}
        return {"meals": [{"description": "Test eggs", "hour": 9, **said}, {"description": "Test latte", "hour": 11, **said}]}
    if "estimate the nutrition" in system:
        with open("estimate-calls.log", "a") as log:  # in the server's folder, for the test to count
            log.write("estimate\n")
        lines = re.findall(r"^(\d+): (.*)$", prompt, re.M)
        return {"meals": [{"id": int(i), "foods": [priced_food(line)]} for i, line in lines]}
    if "sort food tags" in system:
        return {"tags": [{"tag": "test food", "group": "Test group"}]}
    return {"meals": [{"id": i, "tags": ["test food"]} for i in ids]}


def claude(port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text = json.dumps(claude_says(asked["system"], str(asked["messages"][0]["content"])))
            data = json.dumps({"id": "msg_test", "type": "message", "role": "assistant", "model": asked["model"],
                               "content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "stop_sequence": None,
                               "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def wait_for(port: int, path: str, child: subprocess.Popen) -> None:
    for _ in range(120):
        if child.poll() is not None:
            raise SystemExit(f"The server on port {port} stopped at start-up.")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", path)
            if conn.getresponse().status < 500:
                return
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"Nothing answered on port {port}.")


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--dir", type=Path, required=True)
    args.add_argument("--port", type=int, default=8099)
    args.add_argument("--show-passkey-offer", action="store_true",
                      help="offer a passkey after the password sign-in (the browser test); device runs leave it hidden")
    opts = args.parse_args()
    folder = opts.dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "healthsync.sqlite").exists():
        raise SystemExit(f"{folder} already has a database. Use a new folder.")

    env = settings_env(folder, opts.port)
    os.environ.clear()
    os.environ.update(env)
    time.tzset()
    os.chdir(folder)  # so no .env of a real server is read
    healthsync = [sys.executable, "-m", "healthsync.cli"]
    subprocess.run([*healthsync, "migrate"], check=True)
    seed(show_passkey_offer=opts.show_passkey_offer)

    threading.Thread(target=claude(opts.port + 3).serve_forever, daemon=True).start()
    web_port, mcp_port = opts.port + 1, opts.port + 2
    children = [
        subprocess.Popen([*healthsync, "web", "--port", str(web_port)]),
        subprocess.Popen([*healthsync, "mcp", "--port", str(mcp_port)]),
    ]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        wait_for(web_port, "/api/v1/auth/config", children[0])
        wait_for(mcp_port, "/healthz", children[1])
        server = proxy(opts.port, web_port, mcp_port)
        print(f"READY http://localhost:{opts.port}", flush=True)
        server.serve_forever()
    finally:
        for child in children:
            child.terminate()


if __name__ == "__main__":
    main()
