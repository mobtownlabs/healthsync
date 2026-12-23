"""Passkeys in the release app on an emulator, against a real server with made-up data.

    python passkeys_test.py app.apk

Run after signed_in_test.py, on the same emulator. CI's emulator (google_apis, no Google account and
no screen lock) cannot save a real passkey, because Chrome on Android saves them through Credential
Manager and Google Password Manager. So the test tries the strongest proof first and falls back:

- Full. Chrome's DevTools socket is forwarded with adb, and the Custom Tab's page gets Chrome's
  virtual authenticator (`WebAuthn.enable`, `WebAuthn.addVirtualAuthenticator`). The test signs in by
  password, opens Profile, taps Manage passkeys, confirms with the password, adds a passkey, goes
  Back to the app, signs out, and signs in again with that passkey on /mcp-login (the same
  credential, given to the new tab's authenticator). The server must have the passkey, used.
- Fallback, when DevTools or the virtual authenticator cannot be used on Android. With Chrome's data
  cleared first, Manage passkeys opens the Passkeys page in the Custom Tab in the app link's own
  session ("Signed in as ..., for this page only."), Add a passkey shows (the page's script shows it
  only where WebAuthn is available) and reaches Chrome's passkey screen or the page's cancelled
  message ("Try again") without a crash, Back to the app returns to Profile, and /mcp-login offers
  "Sign in with a passkey". "Confirm it is you first." or "This page expired." after Add fails the run.

The run says which branch it reached in one line starting BRANCH, and fails when even the fallback
is not proven. Everything it saw is in $OUT (passkeys-test by default): a screenshot and the
screen's XML at each step, outcome.json (every step and what it found), cdp.jsonl (every DevTools
message and its answer, private keys left out), logcat with a passkey excerpt, and the server's log.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

os.environ.setdefault("OUT", "passkeys-test")

import server  # noqa: E402
import signed_in_test as base  # noqa: E402  its OUT and DATA follow $OUT, set above
import websocket  # noqa: E402
from phone import APP, Failed, Node, Phone  # noqa: E402

PORT = base.PORT
CHROME = base.CHROME
OUT = base.OUT
SITE = f"http://localhost:{PORT}"
AUTHENTICATOR = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                 "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}
# The page's answers after Add a passkey. A cancelled, timed out or failed request ends in "Try again",
# which is what a phone that cannot make the passkey shows. The other two mean the flow itself broke.
CANCELLED = ("Try again",)
BROKEN = ("Confirm it is you first.", "This page expired.")
PROMPTS = ("No thanks", "Never")  # Chrome's own questions, such as saving the password
FIRST_RUN = ("Use without an account", "Stay signed out", "Accept & continue", "No thanks", "Not now", "Got it")


class Record:
    """What happened at each step, printed and kept in outcome.json as it goes."""

    def __init__(self) -> None:
        self.steps: list[dict] = []
        self.branch = ""

    def note(self, step: str, ok: bool | None, detail: object = "") -> None:
        mark = {True: "ok", False: "NO", None: "--"}[ok]
        print(f"  [{mark}] {step}{f'. {detail}' if detail != '' else ''}", flush=True)
        self.steps.append({"step": step, "ok": ok, "detail": detail})
        self.save()

    def save(self) -> None:
        (OUT / "outcome.json").write_text(json.dumps({"branch": self.branch, "steps": self.steps}, indent=2, default=str))


def redact(value: object) -> object:
    """A DevTools message without private keys, for the public artifact."""
    if isinstance(value, dict):
        return {k: "(left out)" if k == "privateKey" else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class Tab:
    """One page in Chrome, through the DevTools protocol. Every message goes to cdp.jsonl."""

    def __init__(self, ws_url: str):
        # No Origin header, which Chrome refuses unless started with --remote-allow-origins.
        self.ws = websocket.create_connection(ws_url, timeout=20, suppress_origin=True)
        self.last = 0

    def send(self, method: str, params: dict | None = None) -> dict:
        self.last += 1
        self.ws.send(json.dumps({"id": self.last, "method": method, "params": params or {}}))
        events = []
        while True:
            reply = json.loads(self.ws.recv())
            if reply.get("id") == self.last:
                break
            events.append(reply.get("method"))
        with open(OUT / "cdp.jsonl", "a") as log:
            log.write(json.dumps({"method": method, "params": redact(params or {}), "reply": redact(reply),
                                  "events": events}) + "\n")
        if "error" in reply:
            raise Failed(f"DevTools refused {method}. {reply['error'].get('message', reply['error'])}")
        return reply.get("result", {})

    def evaluate(self, expression: str) -> object:
        return self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True}).get("result", {}).get("value")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


FACTS = """JSON.stringify({support: (document.getElementById('pk-support') || {}).textContent,
publicKeyCredential: typeof PublicKeyCredential, secure: window.isSecureContext, path: location.pathname,
userAgent: navigator.userAgent})"""


def open_tab(p: Phone, rec: Record, path: str) -> Tab | None:
    """The Custom Tab's page at `path`, through DevTools, or None with the reason recorded."""
    try:
        sockets = sorted(set(re.findall(r"@(\S*devtools_remote\S*)", p.shell("cat", "/proc/net/unix", check=False))))
        rec.note(f"DevTools sockets on the phone ({path})", bool(sockets), sockets)
        url = p.devtools()
        target, targets = None, []
        end = time.monotonic() + 30
        while target is None and time.monotonic() < end:
            with urllib.request.urlopen(f"{url}/json/list", timeout=10) as res:
                targets = json.load(res)
            target = next((t for t in targets if t.get("type") == "page" and t.get("url", "").startswith(SITE)
                           and urlsplit(t["url"]).path == path), None)
            time.sleep(0.5)
        rec.note(f"DevTools targets ({path})", target is not None,
                 [f"{t.get('type')} {t.get('url', '').split('?')[0]}" for t in targets])
        if target is None:
            return None
        port = urlsplit(url).port
        tab = Tab(target.get("webSocketDebuggerUrl") or f"ws://127.0.0.1:{port}/devtools/page/{target['id']}")
        rec.note(f"what the page at {path} says about WebAuthn", True, json.loads(str(tab.evaluate(FACTS))))
        return tab
    except Exception as exc:
        rec.note(f"DevTools for {path}", False, f"{type(exc).__name__}: {exc}")
        return None


def add_authenticator(tab: Tab, rec: Record, credential: dict | None = None) -> str | None:
    """Chrome's virtual authenticator on the tab's page, optionally holding a passkey made before."""
    try:
        tab.send("WebAuthn.enable", {"enableUI": False})
        rec.note("WebAuthn.enable", True)
        found = tab.send("WebAuthn.addVirtualAuthenticator", {"options": AUTHENTICATOR})["authenticatorId"]
        rec.note("WebAuthn.addVirtualAuthenticator", True, found)
        if credential is not None:
            tab.send("WebAuthn.addCredential", {"authenticatorId": found, "credential": credential})
            rec.note("WebAuthn.addCredential, the passkey added on the Passkeys page", True, credential.get("credentialId"))
        return found
    except Exception as exc:
        rec.note("the virtual authenticator", False, f"{type(exc).__name__}: {exc}")
        return None


def credentials(tab: Tab, rec: Record, authenticator: str) -> list[dict]:
    """The passkeys the virtual authenticator holds, or none when DevTools cannot say."""
    try:
        return tab.send("WebAuthn.getCredentials", {"authenticatorId": authenticator})["credentials"]
    except Exception as exc:
        rec.note("WebAuthn.getCredentials", False, f"{type(exc).__name__}: {exc}")
        return []


# ---------------------------------------------------------------- the screen in the tab


def button(nodes: list[Node], label: str) -> Node | None:
    return next((n for n in nodes if n.pkg == CHROME and n.says(label) and "Button" in n.cls and n.enabled), None)


def on_page(p: Phone, what: str, look: Callable[[list[Node]], Node | None], timeout: float = 45,
            scroll: bool = True, answer: tuple[str, ...] = PROMPTS, asked: set[str] | None = None) -> Node:
    """Something on the page in the Custom Tab. When the page has stopped changing and it is not in
    view, scroll down, and back up from the end. Chrome's own questions (`answer`) are answered, and
    the ones answered go into `asked`."""
    end = time.monotonic() + timeout
    before, down, last = None, True, None
    while time.monotonic() < end:
        p.no_crash(f"while waiting for {what}")
        nodes = p.nodes()
        prompt = next((n for n in nodes if n.pkg == CHROME and n.text in answer and "Button" in n.cls), None)
        if prompt:
            if asked is not None:
                asked.add(prompt.text)
            p.tap(prompt)
            continue
        found = look(nodes)
        if found is not None and found.height > 24:
            if found == last:
                return found
            last = found
            time.sleep(0.3)
            continue
        page = [n for n in nodes if n.pkg == CHROME]
        if scroll and page and page == before:
            p.swipe(up=down)
            moved = [n for n in p.nodes() if n.pkg == CHROME]
            if moved == page:
                down = not down
        before = page
        time.sleep(0.4)
    raise Failed(f"{what} did not appear in the browser tab within {timeout:.0f} seconds")


def page_says(p: Phone, nodes: list[Node]) -> str:
    """The page's error text under the Add or Sign in button, if there is one."""
    return next((n.text for n in nodes if n.pkg == CHROME and any(e in n.text for e in CANCELLED + BROKEN)), "")


def what_add_did(p: Phone, rec: Record, before: set[str], timeout: float = 75) -> str:
    """What tapping Add a passkey did. "added" (the server has it), "error: ..." (the page's cancelled or failed
    message), "refused: ..." (the page says the flow broke), or "nothing: ..." when none came. `before` is the tab's text before the tap. Another app's screen
    (Google Play services, Credential Manager), or new text from Chrome itself (its passkey sheet), is
    recorded and closed with Back once, then the page's own answer is waited for. The page gives up
    by itself after 60 seconds, the options' timeout."""
    seen: list[str] = []
    last_new: set[str] = set()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        p.no_crash("after Add a passkey")
        if base.rows("select count(*) from passkeys")[0][0]:
            return "added"
        nodes = p.nodes()
        said = page_says(p, nodes)
        if said:
            p.save("add-page-error")
            if any(e in said for e in BROKEN):
                return f"refused: {said}"
            return f"error: {said}" + (f" (after {'; '.join(seen)})" if seen else "")
        other = sorted({n.pkg for n in nodes if n.pkg not in (CHROME, APP, "com.android.systemui", "") and "inputmethod" not in n.pkg})
        new = {n.text or n.desc for n in nodes if n.pkg == CHROME and (n.text or n.desc)} - before
        if not seen and (other or (new and new == last_new)):
            texts = [n.text or n.desc for n in nodes if (n.pkg in other or (n.text or n.desc) in new) and (n.text or n.desc)][:15]
            seen.append(f"a screen from {', '.join(other) or CHROME} saying {texts}")
            rec.note("another screen after Add a passkey, closed with Back", None, seen[-1])
            p.save("add-other-screen")
            p.key("BACK")
        last_new = new
        time.sleep(1)
    p.save("add-nothing")
    return "nothing: " + ("; ".join(seen) or "no passkey screen, no error and no passkey on the server")


# ---------------------------------------------------------------- the steps


def manage_passkeys(p: Phone, rec: Record) -> None:
    """Profile's Manage passkeys opens the Passkeys page in the Custom Tab, signed in as the test account
    through the app's short link. Chrome's data is cleared first, so no website cookie is left from an
    earlier run (the server's secret key and account are the same every time), and the page must show
    the wording only the link's session has."""
    cleared = p.shell("pm", "clear", CHROME).strip()
    if "Success" not in cleared:
        raise Failed(f"could not clear Chrome's data, pm said {cleared!r}")
    rec.note("cleared Chrome's data, so no website session is left", True)
    base.open_from_more(p, "Profile")
    p.tap_on("Manage passkeys", "Profile")
    asked: set[str] = set()
    only_link = f"Signed in as {server.EMAIL}, for this page only."
    on_page(p, "the Passkeys page in the app link's session", lambda ns: next(
        (n for n in ns if n.pkg == CHROME and n.has(only_link)), None), 120, scroll=False,
        answer=FIRST_RUN + PROMPTS, asked=asked)
    rec.note("Chrome asked first", None, ", ".join(sorted(asked)) or "nothing")
    front = p.in_front()
    p.save("passkeys-page")
    if CHROME not in front:
        raise Failed(f"the Passkeys page is not in Chrome's tab, the screen in front is {front}")
    rec.note("Manage passkeys opens the Passkeys page in Chrome's tab, in the app link's session for the test account",
             True, front)


def confirm_with_password(p: Phone, rec: Record) -> None:
    """The app's link never counts as proof of who the person is, so the page asks first."""
    field = on_page(p, "the password field on the Passkeys page", lambda ns: next(
        (n for n in ns if n.pkg == CHROME and n.password and "EditText" in n.cls), None))
    p.type_into(field, server.PASSWORD)
    p.tap(on_page(p, "Confirm with your password", lambda ns: button(ns, "Confirm with your password")))
    on_page(p, "the confirmation", lambda ns: next(
        (n for n in ns if n.pkg == CHROME and n.has("You can change your passkeys")), None), scroll=False)
    rec.note("confirmed with the password on the Passkeys page", True)


def add_button(p: Phone, rec: Record) -> Node:
    found = on_page(p, 'the "Add a passkey" button', lambda ns: button(ns, "Add a passkey"))
    p.save("add-a-passkey")
    rec.note('"Add a passkey" shows, so the page found WebAuthn (the script shows it only then)', True)
    return found


def back_to_the_app(p: Phone, rec: Record) -> None:
    p.tap(on_page(p, '"Back to the app"', lambda ns: next(
        (n for n in ns if n.pkg == CHROME and n.says("Back to the app")), None)))
    p.wait("Profile again", lambda ns: base.first(ns, "Manage passkeys", pkg=APP), 30)
    p.save("profile-after-passkeys")
    rec.note("Back to the app returns to Profile", True, p.in_front())


def sign_out(p: Phone, rec: Record) -> None:
    p.go_to_tab("More")
    p.tap_on("Sign out", "More")
    p.wait("the welcome screen", lambda ns: base.first(ns, "Sign in", pkg=APP))
    rec.note("signed out", True)


def passkey_on_sign_in_page(p: Phone, rec: Record) -> Node:
    p.tap(p.wait("the Sign in button", lambda ns: base.first(ns, "Sign in", pkg=APP)))
    found = on_page(p, '"Sign in with a passkey" on the sign-in page', lambda ns: button(ns, "Sign in with a passkey"), 120,
                    scroll=False)
    p.save("mcp-login")
    rec.note('the app\'s sign-in page (/mcp-login) offers "Sign in with a passkey"', True, p.in_front())
    return found


def logcat_excerpt(p: Phone, name: str) -> None:
    log = p.adb("logcat", "-d", check=False)
    (OUT / f"{name}-logcat.txt").write_text(log)
    keep = re.compile(r"(?i)webauthn|fido|passkey|credential ?manager|cr_auth|devtools|chromium.*credential")
    (OUT / f"{name}-logcat-passkeys.txt").write_text("\n".join(line for line in log.splitlines() if keep.search(line)))


# ---------------------------------------------------------------- the run


def attempt(p: Phone, rec: Record, failures: list[str], name: str, step: Callable[[], object]) -> object:
    """One step. Gives what the step returned, or True when that was None. A failure is recorded
    with a screenshot and logcat, and gives None."""
    try:
        result = step()
        return True if result is None else result
    except Exception as exc:
        if not isinstance(exc, Failed):
            traceback.print_exc()
        failures.append(f"{name}. {exc}")
        rec.note(name, False, str(exc))
        for save in (lambda: p.save(f"failed-{len(failures)}"), lambda: logcat_excerpt(p, f"failed-{len(failures)}")):
            try:
                save()
            except Exception as again:
                print(f"  could not save the evidence, {again}")
        return None


def run(p: Phone, rec: Record) -> tuple[str, list[str]]:
    failures: list[str] = []
    print("--- sign in with the password", flush=True)
    if attempt(p, rec, failures, "sign in", lambda: base.sign_in(p)) is None:
        return "none", failures
    rec.note("signed in with the password", True)

    print("--- the Passkeys page from Profile", flush=True)
    if attempt(p, rec, failures, "Manage passkeys", lambda: manage_passkeys(p, rec)) is None:
        return "none", failures
    tab = open_tab(p, rec, "/passkeys")
    authenticator = add_authenticator(tab, rec) if tab else None
    attempt(p, rec, failures, "confirm with the password", lambda: confirm_with_password(p, rec))
    add = attempt(p, rec, failures, "Add a passkey shows", lambda: add_button(p, rec))

    credential, why_not = None, ""
    if add is not None:
        p.adb("logcat", "-c", check=False)
        before = {n.text or n.desc for n in p.nodes() if n.pkg == CHROME and (n.text or n.desc)}
        p.tap(add)
        result = what_add_did(p, rec, before)
        logcat_excerpt(p, "add")
        found = credentials(tab, rec, authenticator) if tab and authenticator else []
        rec.note("what Add a passkey did", None, f"{result}; the virtual authenticator holds {len(found)} passkey(s)"
                 if authenticator else result)
        if result == "added":
            if not authenticator:
                rec.note("a passkey was added without the virtual authenticator", None, "unexpected, see the screenshots")
            elif len(found) != 1:
                failures.append(f"the server has a passkey, but the virtual authenticator holds {len(found)}")
            else:
                credential = found[0]
                attempt(p, rec, failures, '"Passkey added." on the page', lambda: on_page(
                    p, '"Passkey added."', lambda ns: next((n for n in ns if n.pkg == CHROME and n.says("Passkey added.")), None)))
        elif found:
            failures.append(f"the virtual authenticator made a passkey but the server did not keep it. {result}")
        elif result.startswith("nothing"):
            failures.append(f"Add a passkey led nowhere within 75 seconds. {result}")
        elif result.startswith("refused"):
            failures.append(f"the page refused Add a passkey, so the flow is broken. {result}")
        else:
            why_not = ("Chrome on Android did not use the virtual authenticator" if authenticator
                       else "no virtual authenticator on the tab")
            rec.note("Add a passkey reaches Chrome's passkey screen or the page's cancelled message, without a crash", True, result)
    if tab:
        tab.close()
    if credential is None and not why_not:
        why_not = "DevTools or the virtual authenticator could not be used" if not authenticator else "no passkey was made"

    attempt(p, rec, failures, "Back to the app", lambda: back_to_the_app(p, rec))
    attempt(p, rec, failures, "sign out", lambda: sign_out(p, rec))
    offered = attempt(p, rec, failures, "Sign in with a passkey on /mcp-login", lambda: passkey_on_sign_in_page(p, rec))

    if offered is not None and credential is not None:
        print("--- sign in with the passkey", flush=True)
        login = open_tab(p, rec, "/mcp-login")
        if login and add_authenticator(login, rec, credential):
            def with_passkey() -> None:
                p.tap(offered)
                p.wait("Home after the passkey sign-in", lambda ns: base.first(ns, "Hello, Testy", pkg=APP), 60)
                used = base.rows("select count(*) from passkeys where last_used_at is not null")[0][0]
                if used != 1:
                    raise Failed(f"Home opened, but the server has {used} used passkeys, not 1")
                p.save("home-after-passkey")
                rec.note("signed in with the passkey, and the server marks it used", True)

            attempt(p, rec, failures, "sign in with the passkey", with_passkey)
        else:
            failures.append("the passkey could not be given to the sign-in page's tab, see cdp.jsonl")
        if login:
            login.close()
        logcat_excerpt(p, "sign-in")
        return ("full" if not failures else "none"), failures

    if offered is not None:
        login = open_tab(p, rec, "/mcp-login")  # what the sign-in page says about WebAuthn, for the record
        if login:
            login.close()
        p.key("BACK")
    logcat_excerpt(p, "end")
    return (f"fallback ({why_not})" if not failures else "none"), failures


PROVES = {
    "full": "a passkey was added on the Passkeys page that Profile opens in Chrome's Custom Tab, and used to sign "
            "in again on /mcp-login through the app, with Chrome's virtual authenticator (over DevTools) standing in "
            "for Credential Manager and the fingerprint. Proves the app's sheet, both pages and the server on Android "
            "Chrome.",
    "fallback": "Profile's Manage passkeys opens the Passkeys page in Chrome's Custom Tab in the app link's own "
                "session for the right account (Chrome's data cleared first), Add a passkey shows (WebAuthn is "
                "available there) and reaches Chrome's passkey screen or the page's cancelled message without a crash, Back to the app returns to Profile, and /mcp-login offers Sign in with a "
                "passkey. Making and using a passkey on Android is not proven here.",
    "none": "not even the fallback is proven, see the failures below and outcome.json.",
}


def set_up_phone(p: Phone, app_apk: str) -> None:
    p.adb("uninstall", APP, check=False)
    p.adb("install", "-r", app_apk)
    p.adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
    p.shell("settings", "put", "secure", "show_ime_with_hard_keyboard", "1")
    p.shell("settings", "put", "global", "hide_error_dialogs", "1")
    p.adb("logcat", "-b", "all", "-c", check=False)


def main() -> None:
    (app_apk,) = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cdp.jsonl").write_text("")
    rec = Record()
    with open(OUT / "server.log", "w") as log:
        srv = subprocess.Popen([sys.executable, str(Path(server.__file__)), "--dir", str(base.DATA), "--port", str(PORT)],
                               stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                if "READY" in (OUT / "server.log").read_text() or srv.poll() is not None:
                    break
                time.sleep(0.5)
            if srv.poll() is not None or "READY" not in (OUT / "server.log").read_text():
                raise SystemExit((OUT / "server.log").read_text())
            phone = Phone(OUT)
            set_up_phone(phone, app_apk)
            branch, failures = run(phone, rec)
        finally:
            srv.terminate()
            srv.wait(20)
    rec.branch = branch
    rec.save()
    print(f"\nBRANCH {branch}: {PROVES[branch.split(' ')[0]]}")
    if failures:
        raise SystemExit("\nFAILED\n" + "\n".join(f"  {f}" for f in failures))
    print("\nPASSED")


if __name__ == "__main__":
    main()
