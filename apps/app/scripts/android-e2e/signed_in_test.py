"""Sign in to the release app on an emulator and use it, against a real server with made-up data.

    python signed_in_test.py app.apk health-writer.apk

The unit tests replace everything native, so this is what finds a build that breaks after sign-in:
the browser tab, the secure store, the date and time pickers, notifications, Health Connect, and
making and sharing a PDF. Each step checks the screen, and the server's database where something is
stored. When a step fails the others still run, so one run shows everything that is broken.

The app must be built with EXPO_PUBLIC_API_URL=http://localhost:8099 and
HEALTHSYNC_ALLOW_HTTP_FOR_TESTS=1 (see app.config.ts). Screenshots, the screen's XML, logcat and
the server's log go to $OUT, signed-in-test by default.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import server
from phone import APP, Failed, Node, Phone

PORT = 8099  # what the test build was made to talk to
CHROME = "com.android.chrome"
WRITER = "ai.greenmountainsystems.healthsync.testwriter"
OUT = Path(os.environ.get("OUT", "signed-in-test")).resolve()
DATA = OUT / "server"


def rows(sql: str, *args) -> list[tuple]:
    """Read the server's own database."""
    db = sqlite3.connect(f"file:{DATA}/healthsync.sqlite?mode=ro", uri=True, timeout=10)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def estimate_calls() -> int:
    """How many times the fake Claude was asked to price meals."""
    log = DATA / "estimate-calls.log"
    return len(log.read_text().split()) if log.exists() else 0


def one_estimate(p: Phone, asked: int, when: str) -> None:
    """The fake Claude was asked for one estimate since `asked`, waiting for its log to catch up."""
    p.wait_until("the estimate call in the fake Claude's log", lambda: estimate_calls() >= asked + 1)
    if estimate_calls() != asked + 1:
        raise Failed(f"the fake Claude priced the meal {estimate_calls() - asked} times {when}, not once")


def first(nodes: list[Node], *labels: str, pkg: str = "") -> Node | None:
    return next((n for label in labels for n in nodes if n.says(label) and n.enabled and n.pkg.startswith(pkg)), None)


# ---------------------------------------------------------------- the steps


def home_after_sign_in(p: Phone, timeout: float) -> None:
    """Home, through the walkthrough a sign-in opens while a setup step is missing (on a fresh
    emulator Health Connect is never connected). One tap on Skip setup must be enough."""
    seen = p.wait("Home, or the walkthrough a sign-in opens", lambda ns: first(ns, "Hello, Testy", "Skip setup", pkg=APP), timeout)
    if seen.says("Skip setup"):
        p.save("walkthrough-after-sign-in")
        p.tap(seen)
        p.wait("Home after one tap on Skip setup", lambda ns: first(ns, "Hello, Testy", pkg=APP), 30)


def sign_in(p: Phone) -> None:
    """Through the real browser tab, with Chrome's own first-run questions."""
    p.open_app()
    p.tap(p.wait("the Sign in button", lambda ns: first(ns, "Sign in", pkg=APP)))

    asked = set()
    since: dict[str, float] = {}

    def login_page(nodes: list[Node]) -> Node | None:
        field = next((n for n in nodes if n.pkg == CHROME and "EditText" in n.cls and not n.password), None)
        heading = next((n for n in nodes if n.has("Sign in to the healthsync app")), None)
        if field and heading:
            # The page shows "Sign in with a passkey" a moment after it loads, which moves the form
            # down, and a tap meant for the email field then lands on that button and opens Android's
            # passkey sheet. So the field counts once the button is in, or after 3 s without it.
            settled = any(n.has("Or sign in with your email and password") for n in nodes)
            since.setdefault("field", time.monotonic())
            if settled or time.monotonic() - since["field"] > 3:
                return field
            return None
        question = first(nodes, "Use without an account", "Stay signed out", "Accept & continue", "No thanks", "Not now", "Got it",
                         pkg=CHROME)
        if question:
            asked.add(question.text or question.desc)
            p.tap(question)
        return None

    p.type_into(p.wait("the sign-in page in the browser tab", login_page, 120), server.EMAIL)
    print(f"  Chrome asked first: {', '.join(sorted(asked)) or 'nothing'}")
    p.type_into(p.wait("the password field", lambda ns: next((n for n in ns if n.pkg == CHROME and n.password), None)), server.PASSWORD)
    p.save("sign-in-page")
    p.tap(p.wait("the page's Sign in button", lambda ns: next(
        (n for n in ns if n.pkg == CHROME and n.says("Sign in") and "Button" in n.cls), None)))
    home_after_sign_in(p, 60)
    if not rows("select 1 from oauth_grants where client_id = 'healthsync-app' and kind = 'refresh'"):
        raise Failed("the server has no sign-in for the app")


def every_screen(p: Phone) -> None:
    """Every tab and every item under More, read to the footer, with the made-up data on it."""
    p.go_to_tab("Home", "Hello, Testy")
    p.read("Home", "Today", "3 days", "Week", "Glucose", "Sleep", "Activity", "Meals", "Recent doses", server.SCHEDULED_DRUG,
           "Open the readout")
    glucose_timeline(p)
    sleep_timeline(p)

    p.go_to_tab("Charts")
    p.read("Charts, Glucose", "Mean glucose", "Glucose by hour of day")
    p.to_top("Charts")
    p.tap_on("Body and fitness", "Charts")
    p.wait("the body charts", lambda ns: next((n for n in p.content(ns) if n.says("Body fat") or n.says("Weight")), None))
    p.read("Charts, Body and fitness", "Weight", "Systolic blood pressure", "Sleep")
    p.to_top("Charts")
    p.tap_on("Labs", "Charts")
    p.wait("the lab charts", lambda ns: next((n for n in p.content(ns) if n.says("Hemoglobin A1c")), None))
    p.read("Charts, Labs", "Hemoglobin A1c")
    tile_opens_its_chart(p)

    p.go_to_tab("Meals")
    p.read("Meals", "Before and after, by meal", "Test breakfast 1")

    p.go_to_tab("Doses")
    p.read("Doses", "Add a schedule", "Log a dose", "Logged doses", f"{server.SCHEDULED_DRUG} 2.50 mg")

    p.go_to_tab("More")
    p.read("More", "Sign out", "Notifications")
    for item, expected in {
        "Connections": ("Oura", "Garmin", "Health Connect", f"http://localhost:{PORT}/mcp"),
        "Readout": ("Share as PDF", "Glucose", "Blood pressure", "Hemoglobin A1c"),
        "Upload": ("Choose file", "History"),
        "Profile": (server.EMAIL, "Save profile", "Change password", "Export my data"),
        "Admin": ("People", server.EMAIL, "Create invite"),
    }.items():
        open_from_more(p, item)
        p.read(item, *expected)

    p.go_to_tab("More")
    p.tap_on("Read the disclaimer", "More")
    p.wait("the disclaimer", lambda ns: next((n for n in ns if n.pkg == APP and n.has("provided “as is”")), None))
    p.read("the disclaimer", "not a medical device")
    p.key("BACK")
    p.wait("More again", lambda ns: first(ns, "Read the disclaimer", pkg=APP))


def setup_walkthrough(p: Phone) -> None:
    """Set up healthsync from More, walked with Skip and Next to the end, which returns Home with the
    setup card. The cards push a step's buttons below the fold, so they are scrolled to, and each step
    must open at its top."""
    p.go_to_tab("More")
    p.tap_on("Set up healthsync", "More")
    p.wait("the welcome screen", lambda ns: first(ns, "Welcome to healthsync", pkg=APP))
    p.save("setup-1-welcome")
    p.tap_on("Next", "Welcome to healthsync")
    p.wait("the About you screen", lambda ns: first(ns, "About you", pkg=APP))
    p.save("setup-2-about-you")
    p.tap_on("Skip", "About you")
    p.wait("the Connect your data screen", lambda ns: first(ns, "Connect your data", pkg=APP))
    p.no_error_banner("Connect your data")
    p.save("setup-3-connect-your-data")
    p.tap_on("Skip", "Connect your data")
    p.wait("the Use it with your AI assistant screen at its top", lambda ns: first(ns, "Use it with your AI assistant", pkg=APP))
    p.no_error_banner("Use it with your AI assistant")
    p.save("setup-4-use-it-in-claude")
    p.tap_on("Skip", "Use it with your AI assistant")
    p.wait("Home after setup", lambda ns: first(ns, "Hello, Testy", pkg=APP))
    p.save("setup-5-home")
    p.no_error_banner("Home after setup")
    # The seeded account has only its profile done: no source tokens or Clarity upload, no phone
    # batch yet (Health Connect is a later step) and no Claude sign-in. Android shows all four items.
    p.scroll_to("the setup card", lambda n: n.says("Finish setting up, 1 of 4 done"), "Home")
    p.to_top("Hello, Testy")


def glucose_timeline(p: Phone) -> None:
    """The Glucose card opens its zoomable timeline, and its back link returns to Home."""
    p.to_top("Hello, Testy")
    p.tap(p.scroll_to("the Glucose card", lambda n: n.desc.startswith("Glucose, ") and n.desc.endswith("Opens the timeline"), "Home"))
    p.wait("the timeline's 24 h button", lambda ns: first(ns, "24 h", pkg=APP))
    p.save("timeline-glucose")
    p.no_error_banner("the timeline")
    p.tap(p.wait("the back link to Home", lambda ns: next(
        (n for n in ns if n.pkg == APP and n.says("Home") and n.y < p.height * 0.5), None)))
    p.wait("Home again", lambda ns: first(ns, "Hello, Testy", pkg=APP))


def sleep_timeline(p: Phone) -> None:
    """The Sleep card opens its nights, each split into deep, REM and light sleep."""
    p.to_top("Hello, Testy")
    p.tap(p.scroll_to("the Sleep card", lambda n: n.desc.startswith("Sleep, ") and n.desc.endswith("Opens the timeline"), "Home"))
    for name in ("Deep", "REM", "Light"):
        p.wait(f"{name} in the sleep legend", lambda ns, name=name: first(ns, name, pkg=APP))
    p.save("timeline-sleep")
    p.no_error_banner("the sleep timeline")
    p.tap(p.wait("the back link to Home", lambda ns: next(
        (n for n in ns if n.pkg == APP and n.says("Home") and n.y < p.height * 0.5), None)))
    p.wait("Home again", lambda ns: first(ns, "Hello, Testy", pkg=APP))


def tile_opens_its_chart(p: Phone) -> None:
    """The HRV tile on Home opens Body and fitness (Charts was left on Labs) scrolled to the HRV chart."""
    p.go_to_tab("Home", "Hello, Testy")
    p.tap(p.scroll_to("the HRV tile", lambda n: n.desc.startswith("HRV, ") and n.desc.endswith("Opens the details"), "Home"))
    p.wait("the HRV chart in view", lambda ns: next(
        (n for n in ns if n.pkg == APP and n.says("Heart rate variability") and n.y < p.height * 0.6), None))
    p.save("charts-hrv")
    p.to_top("Charts")
    # Home keeps its place, and later steps start from its top.
    p.go_to_tab("Home", "Hello, Testy")


def open_from_more(p: Phone, item: str) -> None:
    p.go_to_tab("More")
    row = p.tap_on(item, "More")
    # The new screen has the same words in its title, and may open part way down.
    p.wait_until(f"{item} in place of More", lambda: row not in p.nodes())
    p.to_top(item)


def log_a_dose(p: Phone) -> None:
    """Yesterday at 9:30 in the morning, chosen on Android's calendar and clock."""
    when = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=9, minute=30)
    p.go_to_tab("Doses")
    p.tap_on(server.LOGGED_DRUG, "Doses")
    p.type_into(p.scroll_to("the dose field", lambda n: n.says("Dose in mg (optional)") and "EditText" in n.cls, "Doses"), "5")

    p.tap(p.scroll_to("the date", lambda n: n.desc.startswith("When, date"), "Doses"))
    day = re.compile(f"0?{when.day} {when:%B %Y}")

    def on_calendar(nodes: list[Node]) -> Node | None:
        found = next((n for n in nodes if day.fullmatch(n.desc)), None)
        back = first(nodes, "Previous month")
        if not found and back and any(re.fullmatch(r"\d\d? \w+ \d{4}", n.desc) for n in nodes):
            p.tap(back)
        return found

    p.tap(p.wait(f"{when:%d %B} on the calendar", on_calendar))
    p.save("date-picker")
    press_ok(p)
    p.wait("the chosen date", lambda ns: next((n for n in ns if n.desc.startswith("When, date") and f"{when:%b} {when.day}," in n.desc), None))

    p.tap(p.scroll_to("the time", lambda n: n.desc.startswith("When, time"), "Doses"))
    p.tap(p.wait("9 on the clock", lambda ns: next((n for n in ns if n.says("9") and "android:id/" not in n.id), None)))
    p.tap(p.wait("30 on the clock", lambda ns: next((n for n in ns if n.says("30") and "android:id/" not in n.id), None)))
    p.tap(p.wait("AM", lambda ns: next((n for n in ns if n.id == "android:id/am_label"), None)))
    p.save("time-picker")
    press_ok(p)
    p.wait("the chosen time", lambda ns: next((n for n in ns if n.desc.startswith("When, time") and "9:30 AM" in n.desc), None))

    p.tap_on("Log dose", "Doses")
    stored = p.wait_until("the dose on the server", lambda: rows(
        "select ts, dose_mg, source from medication_doses where drug = ?", server.LOGGED_DRUG))
    if len(stored) != 1 or not stored[0][0].startswith(f"{when:%Y-%m-%d} 09:30:00") or stored[0][1] != 5:
        raise Failed(f"the server stored {stored}, not 5 mg at {when:%Y-%m-%d} 09:30")
    print(f"  the server has {server.LOGGED_DRUG}, 5 mg, {stored[0][0][:16]}")
    p.scroll_to("the dose in the list", lambda n: n.has(f"{server.LOGGED_DRUG} 5"), "Doses")
    p.no_error_banner("Doses")


def press_ok(p: Phone) -> None:
    p.tap(p.wait("OK", lambda ns: next((n for n in ns if n.id == "android:id/button1"), None)))


def reminders(p: Phone) -> None:
    """A daily schedule, Android's own permission question, and alarms for the server's plan."""
    p.go_to_tab("Doses")
    p.tap_on("Add a schedule", "Doses")
    p.wait("the schedule form", lambda ns: first(ns, "Repeats", pkg=APP))
    p.tap_on("Add schedule", "Doses")
    saved = p.wait_until("the schedule on the server", lambda: rows("select drug, pattern, time_of_day from medication_schedules"))
    if saved != [(server.SCHEDULED_DRUG, "daily", "08:00")]:
        raise Failed(f"the server stored {saved}")
    p.to_top("Doses")
    card = p.scroll_to("the reminders card", lambda n: n.says("Turn on reminders") or n.has("Notifications are off"), "Doses")
    if not card.says("Turn on reminders"):
        raise Failed("nobody has been asked yet, but the app says notifications are off and does not offer to turn on reminders")
    p.tap(card)
    ask = p.wait("Android's notification question", lambda ns: next(
        (n for n in ns if n.id.endswith(":id/permission_allow_button")), None))
    p.save("notification-question")
    p.tap(ask)
    p.wait_until("the reminder card to go", lambda: not first(p.nodes(), "Turn on reminders"))

    def alarms() -> set[int]:
        found = re.findall(rf"Alarm\{{\S+ type \d+ origWhen (\d+) whenElapsed -?\d+ {re.escape(APP)}\}}", p.shell("dumpsys", "alarm"))
        return {int(ms) // 1000 for ms in found}

    plan = reminder_plan()
    if len(plan) < 7:
        raise Failed(f"the server plans only {len(plan)} reminders for a daily dose")
    try:
        p.wait_until("Android alarms for every reminder", lambda: plan <= alarms())
    except Failed as exc:
        raise Failed(f"{exc}. The server plans {sorted(plan)}, Android has {sorted(alarms())}") from None
    print(f"  Android will wake the app for all {len(plan)} planned reminders")
    p.no_error_banner("Doses")


def reminder_plan() -> set[int]:
    """What the server tells the app to remind of, in seconds since 1970."""
    os.environ.update(server.settings_env(DATA, PORT))
    from healthsync import schedules, tenancy
    from healthsync.db.models import session_scope

    user_id = rows("select id from users where email = ?", server.EMAIL)[0][0]
    with tenancy.as_user(user_id), session_scope() as s:
        return {int(datetime.fromisoformat(r["at"]).timestamp()) for row in schedules.status(s)["schedules"] for r in row["reminders"]}


def write_health_records(p: Phone, steps: int) -> None:
    """Another app on the phone (health-writer/) puts records in Health Connect."""
    p.adb("logcat", "-c", "-b", "main")
    p.shell("am", "start", "-W", "-n", f"{WRITER}/.WriterActivity", "--ei", "steps", str(steps))

    def answer() -> str:
        log = p.adb("logcat", "-d", "-s", "HealthWriter")
        if "FAILED" in log:
            raise Failed(f"could not add records to Health Connect. {log}")
        return "wrote" if "WROTE" in log else ""

    p.wait_until("the test records in Health Connect", answer)


def health_connect(p: Phone) -> None:
    """Real records, Android's own permission screens, and the rows they become on the server."""
    write_health_records(p, 4321)
    p.open_app()
    open_from_more(p, "Connections")
    p.tap_on("Connect Health Connect", "Connections")
    p.tap_on("Continue", "Connections")
    seen: set[str] = set()

    def granted(nodes: list[Node]) -> Node | None:
        done = next((n for n in nodes if n.pkg == APP and n.text.startswith("Allowed to read")), None)
        dialog = [n for n in nodes if "healthconnect" in n.pkg]
        if done and not dialog:
            return done
        if dialog:
            if len(seen) < 6:
                seen.add(next((n.text for n in dialog if n.text), ""))
            switches = [n for n in dialog if "Switch" in n.cls]
            off = next((n for n in switches if not n.checked), None)
            button = first(dialog, "Get started", "Allow")
            if button and button.text == "Get started":
                p.tap(button)
            elif off:
                p.tap(off)
            elif button:
                p.save(f"health-connect-question-{len(seen)}")
                p.tap(button)
        return None

    allowed = p.wait("Health Connect's permissions, allowed", granted, 120)
    for label in ("Steps", "Heart rate", "Weight", "Blood pressure", "Sleep"):
        if label not in allowed.text:
            raise Failed(f'{label} was allowed, but the app says "{allowed.text}"')

    expected = {("steps", 4321.0), ("weight", 176.37), ("blood_pressure", 121.0), ("resting_heart_rate", 57.0)}
    wait_for_samples(p, expected)
    p.scroll_to("the sync's result", lambda n: n.has("Last sync") and n.has("4 new"), "Connections")
    p.no_error_banner("Connections")

    # A record added later goes through Health Connect's list of changes instead of the first read.
    write_health_records(p, 1234)
    p.open_app()
    p.tap_on("Sync now", "Connections")
    wait_for_samples(p, {("steps", 1234.0)})
    p.no_error_banner("Connections")


def wait_for_samples(p: Phone, expected: set[tuple[str, float]]) -> None:
    def stored() -> set[tuple[str, float]]:
        return set(rows("select type, value from phone_samples where platform = 'health_connect'"))

    try:
        p.wait_until("the records on the server", lambda: expected <= stored(), 90)
    except Failed as exc:
        raise Failed(f"{exc}. Expected {sorted(expected)}, the server has {sorted(stored())}") from None
    print(f"  the server has {sorted(expected)} from Health Connect")


def keyboard_leaves_room(p: Phone) -> None:
    """With the keyboard open on the form's last field, the field shows above it and the form's
    button can be scrolled into view."""
    p.go_to_tab("Doses")
    p.tap(p.scroll_to("the note field", lambda n: n.says("Note (optional)") and "EditText" in n.cls, "Doses"))

    def keyboard_top() -> int:
        tops = [n.box[1] for n in p.nodes() if "inputmethod" in n.pkg and n.height > p.height * 0.15]
        return min(tops, default=0)

    top = p.wait_until("the keyboard to open", keyboard_top)
    p.save("keyboard")
    p.wait("the field being typed in, above the keyboard", lambda ns: next(
        (n for n in ns if n.focused and n.says("Note (optional)") and n.height > 24 and n.box[3] <= top), None), 10)
    x = str(p.width // 2)
    for _ in range(6):
        button = first(p.nodes(), "Log dose", pkg=APP)
        if button and button.height > 24 and button.box[3] <= top:
            p.hide_keyboard()
            return
        p.shell("input", "swipe", x, str(int(top * 0.85)), x, str(int(top * 0.45)), "600")
    raise Failed("the keyboard covers Log dose, and it cannot be scrolled into view")


def log_a_meal(p: Phone) -> None:
    """A meal typed in the app, then listed."""
    p.go_to_tab("Meals")
    p.tap_on("Log a meal", "Meals")
    p.type_into(p.scroll_to("the description", lambda n: n.says("What you ate") and "EditText" in n.cls, "Meals"), "Test porridge")
    if first(p.nodes(), "Carbs in grams (optional)", pkg=APP):
        raise Failed("the meal form still has a carbs box")
    asked = estimate_calls()
    p.tap_on("Read meal", "Meals")
    # The check shows the food and its calories before anything is saved.
    p.scroll_to("the food in the check", lambda n: n.says("Test food"), "Meals")
    p.scroll_to("its calories", lambda n: n.says("300 cal"), "Meals")
    one_estimate(p, asked, "before the save")
    if rows("select 1 from health_events where detail = 'Test porridge'"):
        raise Failed("the meal was saved before it was checked")
    p.tap_on("Remove Test food", "Meals")
    p.scroll_to("the removed food", lambda n: n.says("Test food removed"), "Meals")
    p.tap_on("Undo removing Test food", "Meals")
    p.scroll_to("the food back", lambda n: n.says("300 cal"), "Meals")
    p.tap_on("✓ Save meal", "Meals")
    stored = p.wait_until("the meal on the server", lambda: rows(
        "select carbs_g, source, est_kcal from health_events where kind = 'meal' and detail = 'Test porridge'"))
    if stored != [(None, "app", 300.0)]:
        raise Failed(f"the server stored {stored}")
    p.no_error_banner("Meals")
    p.scroll_to("the meal in the list", lambda n: n.has("Test porridge") and "EditText" not in n.cls, "Meals")


def say_two_meals(p: Phone) -> None:
    """One sentence with two meals and their times, checked, saved with estimates, and added up for the day."""
    p.go_to_tab("Meals")
    p.tap_on("Log a meal", "Meals")
    p.type_into(p.scroll_to("the description", lambda n: n.says("What you ate") and "EditText" in n.cls, "Meals"),
                "Test eggs at 9 then test latte at 11 yesterday")
    p.tap_on("Read meal", "Meals")
    # Something the sentence missed is added to the last meal on the check, and only it is priced.
    # Its box is the one nearest Save, so it is in view when Save is.
    p.scroll_to("both meals in the check", lambda n: n.says("✓ Save 2 meals"), "Meals")
    asked = estimate_calls()
    boxes = [n for n in p.content(p.nodes()) if n.says("Anything else? (optional)") and "EditText" in n.cls]
    if not boxes:
        raise Failed("no Anything else box near Save")
    p.type_into(boxes[-1], "and a test apple")
    p.tap_on("Update estimate", "Meals")
    p.scroll_to("the added food", lambda n: n.says("✓ Save 2 meals"), "Meals")
    one_estimate(p, asked, "for the added food")
    p.tap_on("✓ Save 2 meals", "Meals")
    stored = p.wait_until("both meals with estimates on the server", lambda: (found := rows(
        "select detail, strftime('%H:%M', ts), est_kcal, est_foods from health_events"
        " where detail in ('Test eggs', 'Test latte, and a test apple') order by ts"
    )) and len(found) == 2 and all(m[2] for m in found) and found)
    if [m[:3] for m in stored] != [("Test eggs", "09:00", 300.0), ("Test latte, and a test apple", "11:00", 600.0)] \
            or stored[1][3].count("Test food") != 2:
        raise Failed(f"the server stored {stored}")
    p.to_top("Meals")
    p.no_error_banner("Meals")
    # Yesterday also has Test breakfast 1, whose estimate was still waiting.
    p.scroll_to("yesterday's total", lambda n: n.says("Calories, 1200"), "Meals")
    p.tap_on("Next day", "Meals")
    p.scroll_to("today", lambda n: n.says("Today"), "Meals")
    redo_estimate(p)


def redo_estimate(p: Phone) -> None:
    """Today's card lists Test porridge, logged a moment ago. Its estimate is read again, checked and saved."""
    asked = estimate_calls()
    p.scroll_to("Test porridge on today's card", lambda n: n.has("Test porridge") and "EditText" not in n.cls, "Meals")
    p.tap_on("Redo estimate", "Meals")
    p.scroll_to("the check", lambda n: n.says("Check and save"), "Meals")
    p.scroll_to("the food in the check", lambda n: n.says("Test food"), "Meals")
    # The fake Claude gives 320 the second time a meal is priced, so the new estimate is the one saved.
    p.scroll_to("its new calories", lambda n: n.says("320 cal"), "Meals")
    one_estimate(p, asked, "for Redo")
    p.tap_on("✓ Save meal", "Meals")
    p.wait_until("the check to close", lambda: not first(p.nodes(), "✓ Save meal", pkg=APP))
    stored = p.wait_until("the meal on the server", lambda: rows(
        "select est_kcal, est_foods from health_events where kind = 'meal' and detail = 'Test porridge' and est_kcal = 320"))
    if stored[0][0] != 320.0 or "Test food" not in stored[0][1]:
        raise Failed(f"the server stored {stored}")
    p.no_error_banner("Meals")


def visit_report(p: Phone) -> None:
    """A report with a question, saved on the server, and its PDF in Android's share sheet."""
    open_from_more(p, "Readout")
    p.tap_on("Visit reports", "Readout")
    p.tap_on("Make a report", "Visit reports")
    p.type_into(p.scroll_to("the kind of visit", lambda n: n.says("Kind of visit") and "EditText" in n.cls, "Visit reports"), "Test clinic")
    p.type_into(p.scroll_to("the questions", lambda n: n.says("Questions for the visit") and "EditText" in n.cls, "Visit reports"),
                "Is this a test")
    p.tap_on("Save the report", "Visit reports")
    stored = p.wait_until("the report on the server", lambda: rows("select visit_kind, questions, source from visit_reports"))
    if len(stored) != 1 or stored[0][0] != "Test clinic" or "Is this a test" not in stored[0][1] or stored[0][2] != "app":
        raise Failed(f"the server stored {stored}")
    # In view at once, though the form was left scrolled to its end.
    p.tap(p.wait("Download PDF at the top of the new report", lambda ns: first(p.content(ns), "Download PDF")))
    p.wait_until("the share sheet", lambda: "Chooser" in p.in_front(), 60)
    p.wait("the report in the share sheet", lambda ns: next((n for n in ns if n.has("visit-report")), None))
    p.save("visit-report-share-sheet")
    p.key("BACK")
    p.wait("the report after closing the share sheet", lambda ns: first(ns, "Download PDF", pkg=APP))
    p.no_error_banner("Visit reports")


def share_readout(p: Phone) -> None:
    """The PDF is made on the phone and Android's share sheet opens with it."""
    open_from_more(p, "Readout")
    p.tap_on("Share as PDF", "Readout")
    p.wait_until("the share sheet", lambda: "Chooser" in p.in_front(), 60)
    p.wait("the PDF in the share sheet", lambda ns: next((n for n in ns if n.has("healthsync-readout")), None))
    p.save("share-sheet")
    p.key("BACK")
    p.wait("Readout after closing the share sheet", lambda ns: first(ns, "Share as PDF", pkg=APP))
    p.no_error_banner("Readout")


def stay_signed_in_then_sign_out(p: Phone) -> None:
    """The stored sign-in survives a restart, and Sign out ends it."""
    p.shell("am", "force-stop", APP)
    p.open_app()
    p.wait("Home after closing and reopening", lambda ns: first(ns, "Hello, Testy", pkg=APP))
    p.go_to_tab("More")
    p.tap_on("Sign out", "More")
    p.wait("the welcome screen", lambda ns: first(ns, "Sign in", pkg=APP))


STEPS = [sign_in, every_screen, setup_walkthrough, log_a_dose, keyboard_leaves_room, reminders, health_connect, log_a_meal, say_two_meals, share_readout, visit_report,
         stay_signed_in_then_sign_out]


# ---------------------------------------------------------------- running them


def set_up_phone(p: Phone, app_apk: str, writer_apk: str) -> None:
    p.adb("uninstall", APP, check=False)
    p.adb("install", "-r", app_apk)
    p.adb("install", "-r", writer_apk)
    for kind in ("STEPS", "WEIGHT", "BLOOD_PRESSURE", "RESTING_HEART_RATE"):
        p.shell("pm", "grant", WRITER, f"android.permission.health.WRITE_{kind}")
    p.adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
    # The emulator has a hardware keyboard, which hides the one on the screen unless told otherwise.
    p.shell("settings", "put", "secure", "show_ime_with_hard_keyboard", "1")
    # A slow emulator's own apps may freeze. Their dialogs would cover the app, whose crashes and
    # freezes are read from the log instead.
    p.shell("settings", "put", "global", "hide_error_dialogs", "1")
    p.adb("logcat", "-b", "all", "-c", check=False)


def run(p: Phone) -> list[str]:
    failures = []
    for number, step in enumerate(STEPS, 1):
        name = step.__name__.replace("_", " ")
        print(f"--- {number}. {name}", flush=True)
        started = time.monotonic()
        try:
            step(p)
            p.no_crash(f"during {name}")
        except Exception as exc:
            if not isinstance(exc, Failed):
                traceback.print_exc()
            failures.append(f"{name}. {exc}")
            print(f"FAILED {failures[-1]}", flush=True)
            for save in (p.save, lambda to: save_logs(p, to)):
                try:
                    save(f"{number}-failed")
                except Exception as again:
                    print(f"  could not save the evidence, {again}")
            if step is sign_in:
                break  # nothing after it can work
            p.adb("logcat", "-b", "all", "-c", check=False)
            p.shell("am", "force-stop", APP, check=False)
            p.open_app()
        else:
            p.save(f"{number}-passed")
            print(f"ok, {time.monotonic() - started:.0f} seconds", flush=True)
    return failures


def save_logs(p: Phone, name: str) -> None:
    (OUT / f"{name}-logcat.txt").write_text(p.adb("logcat", "-d", check=False))
    crash = p.adb("logcat", "-b", "crash", "-d", check=False)
    if APP in crash:
        (OUT / f"{name}-crash.txt").write_text(crash)
        print(crash[-6000:])


def main() -> None:
    app_apk, writer_apk = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "server.log", "w") as log:
        srv = subprocess.Popen([sys.executable, str(Path(server.__file__)), "--dir", str(DATA), "--port", str(PORT)],
                               stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                if "READY" in (OUT / "server.log").read_text():
                    break
                if srv.poll() is not None:
                    break
                time.sleep(0.5)
            else:
                srv.terminate()
            if srv.poll() is not None:
                raise SystemExit((OUT / "server.log").read_text())
            phone = Phone(OUT)
            set_up_phone(phone, app_apk, writer_apk)
            failures = run(phone)
        finally:
            srv.terminate()
            srv.wait(20)
    if failures:
        raise SystemExit("\nFAILED\n" + "\n".join(f"  {f}" for f in failures))
    print("\nPASSED")


if __name__ == "__main__":
    main()
