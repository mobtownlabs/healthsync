"""Use an Android emulator the way a person does: read the screen, tap, type and scroll.

Reading goes through uiautomator2, because Android's own `uiautomator dump` waits for the screen to
stop changing and the countdowns never do. Everything else is plain adb. Waits are for something to
appear, never for a fixed time, and every wait also checks that the app has not crashed.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import uiautomator2

APP = "ai.greenmountainsystems.healthsync"


class Failed(AssertionError):
    """Something a person would call broken. The message says what was expected and when."""


@dataclass(frozen=True)
class Node:
    text: str
    desc: str
    id: str  # a React Native testID, or an Android id such as android:id/button1
    cls: str
    pkg: str
    enabled: bool
    checked: bool
    password: bool
    focused: bool
    box: tuple[int, int, int, int]

    @property
    def y(self) -> int:
        return (self.box[1] + self.box[3]) // 2

    @property
    def height(self) -> int:
        return self.box[3] - self.box[1]

    def says(self, label: str) -> bool:
        return label in (self.text, self.desc)

    def has(self, part: str) -> bool:
        return part in self.text or part in self.desc


def parse(xml: str) -> list[Node]:
    """The visible nodes of a uiautomator dump, in order."""
    out = []
    for el in ET.fromstring(xml).iter("node"):
        a = el.attrib
        left, top, right, bottom = (int(n) for n in re.findall(r"-?\d+", a.get("bounds", "[0,0][0,0]")))
        if a.get("visible-to-user") == "false" or right <= left or bottom <= top:
            continue
        out.append(Node(a.get("text", ""), a.get("content-desc", ""), a.get("resource-id", ""), a.get("class", ""),
                        a.get("package", ""), a.get("enabled") == "true", a.get("checked") == "true",
                        a.get("password") == "true", a.get("focused") == "true", (left, top, right, bottom)))
    return out


class Phone:
    def __init__(self, out: Path):
        self.out = out
        self.ui = uiautomator2.connect()
        self.width, self.height = self.ui.window_size()

    # ------------------------------------------------------------ adb

    def adb(self, *args: str, check: bool = True) -> str:
        done = subprocess.run(["adb", *args], capture_output=True, text=True, errors="replace", timeout=120)
        if check and done.returncode:
            raise Failed(f"adb {' '.join(args)} failed. {done.stderr.strip() or done.stdout.strip()}")
        return done.stdout

    def shell(self, *args: str, check: bool = True) -> str:
        return self.adb("shell", shlex.join(args), check=check)

    def open_app(self) -> None:
        self.shell("am", "start", "-W", "-n", f"{APP}/.MainActivity")

    def key(self, name: str) -> None:
        self.shell("input", "keyevent", f"KEYCODE_{name}")

    def in_front(self) -> str:
        """The activity on top, such as com.android.intentresolver/.ChooserActivity."""
        found = re.search(r"ResumedActivity: ?ActivityRecord\{\S+ \S+ (\S+)", self.shell("dumpsys", "activity", "activities"))
        return found[1] if found else ""

    def devtools(self) -> str:
        """Chrome's DevTools on this machine. Forwards Chrome's socket on the phone to a free local port
        (as `adb forward tcp:9222 localabstract:chrome_devtools_remote` would) and returns its address."""
        port = self.adb("forward", "tcp:0", "localabstract:chrome_devtools_remote").strip()
        return f"http://127.0.0.1:{int(port)}"

    def no_crash(self, when: str) -> None:
        if APP in self.adb("logcat", "-b", "crash", "-d"):
            raise Failed(f"the app crashed {when}")
        if f"ANR in {APP}" in self.adb("logcat", "-d", "-s", "ActivityManager:E"):
            raise Failed(f"the app froze {when}")

    # ------------------------------------------------------------ the screen

    def xml(self) -> str:
        return self.ui.dump_hierarchy(compressed=False, max_depth=100)

    def nodes(self) -> list[Node]:
        return parse(self.xml())

    def save(self, name: str) -> None:
        """A screenshot and the screen's XML, for the run's artifact."""
        (self.out / f"{name}.png").write_bytes(
            subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)
        (self.out / f"{name}.xml").write_text(self.xml())

    def wait(self, what: str, look: Callable[[list[Node]], Node | None], timeout: float = 45) -> Node:
        """The node `look` finds, once it has stopped moving."""
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            self.no_crash(f"while waiting for {what}")
            found = look(self.nodes())
            if found is not None and found == last:
                return found
            last = found
            time.sleep(0.2)
        raise Failed(f"{what} did not appear within {timeout:.0f} seconds")

    def wait_until(self, what: str, true: Callable[[], object], timeout: float = 45):
        """Wait for something that is not on the screen, such as a row on the server."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.no_crash(f"while waiting for {what}")
            value = true()
            if value:
                return value
            time.sleep(0.5)
        raise Failed(f"{what} did not happen within {timeout:.0f} seconds")

    def tap(self, node: Node) -> None:
        self.shell("input", "tap", str((node.box[0] + node.box[2]) // 2), str(node.y))

    def type_into(self, node: Node, text: str) -> None:
        self.tap(node)
        # The same field by what it is, not where, because the page moves when the keyboard opens.
        self.wait("the cursor in the field", lambda ns: next(
            (n for n in ns if n.focused and (n.cls, n.desc, n.password) == (node.cls, node.desc, node.password)), None), 15)
        self.shell("input", "text", text.replace(" ", "%s"))
        self.wait("the typed text", lambda ns: next(
            (n for n in ns if n.focused and n.text and (n.password or n.text == text)), None), 15)
        self.hide_keyboard()

    def hide_keyboard(self) -> None:
        """Back closes the on-screen keyboard, which covers the lower half of the screen."""
        def shown() -> bool:
            return any("inputmethod" in n.pkg for n in self.nodes())

        if shown():
            self.key("BACK")
            self.wait_until("the keyboard to close", lambda: not shown(), 15)

    # ------------------------------------------------------------ healthsync's own screens

    def tab_bar(self, nodes: list[Node]) -> int:
        """Where the tab bar starts. Content is above it."""
        return min((n.box[1] for n in nodes if n.pkg == APP and n.says("More") and n.y > self.height * 0.85),
                   default=self.height)

    def content(self, nodes: list[Node]) -> list[Node]:
        bar = self.tab_bar(nodes)
        return [n for n in nodes if n.pkg == APP and n.box[3] <= bar + 2]

    def no_error_banner(self, where: str) -> None:
        self.check_banner(self.nodes(), where)

    def check_banner(self, nodes: list[Node], where: str) -> None:
        for banner in (n for n in nodes if n.id == "error-banner"):
            left, top, right, bottom = banner.box
            said = [n.text for n in nodes if n.text and left <= n.box[0] and top <= n.box[1] and n.box[2] <= right and n.box[3] <= bottom]
            raise Failed(f"an error banner on {where} says {' '.join(said)!r}")

    def go_to_tab(self, name: str, title: str | None = None) -> None:
        self.tap(self.wait(f"the {name} tab", lambda ns: next(
            (n for n in reversed(ns) if n.pkg == APP and n.says(name) and n.y > self.height * 0.85), None)))
        self.to_top(title or name)

    def swipe(self, up: bool) -> None:
        """Scroll by just under half a screen, slowly enough not to fling."""
        x, low, high = str(self.width // 2), str(int(self.height * 0.72)), str(int(self.height * 0.30))
        self.shell("input", "swipe", x, *((low, x, high) if up else (high, x, low)), "700")

    def to_top(self, title: str) -> None:
        """Wait for a screen by its title, scrolling up if it was left part way down. It stops as
        soon as the title shows, because pulling further would refresh the screen."""
        end = time.monotonic() + 45
        while time.monotonic() < end:
            self.no_crash(f"while opening {title}")
            nodes = self.content(self.nodes())
            if any(n.says(title) for n in nodes):
                return
            if any(n.text for n in nodes) and not any(n.desc == "Loading" for n in nodes):
                self.swipe(up=False)
            else:
                time.sleep(0.3)
        raise Failed(f"the {title} screen did not open")

    def scroll_to(self, what: str, look: Callable[[Node], bool], where: str) -> Node:
        """Scroll down until a node shows in full enough to tap."""
        before = None
        for _ in range(40):
            self.no_crash(f"while looking for {what} on {where}")
            nodes = self.content(self.nodes())
            found = next((n for n in nodes if look(n) and n.height > 24), None)
            if found:
                return self.wait(what, lambda ns: next((n for n in self.content(ns) if look(n)), None))
            if nodes == before:
                # A meal estimate that is still loading can hold the screen still. Wait it out.
                if any(n.has("Estimating calories") for n in nodes) and self.estimate_done():
                    before = None
                    continue
                break
            before = nodes
            self.swipe(up=True)
        raise Failed(f"{what} is not on {where}")

    def estimate_done(self) -> bool:
        """Wait up to 30 seconds for "Estimating calories" to go away. True when it did."""
        end = time.monotonic() + 30
        while time.monotonic() < end:
            time.sleep(0.5)
            if not any(n.has("Estimating calories") for n in self.content(self.nodes())):
                return True
        return False

    def tap_on(self, label: str, where: str, cls: str = "") -> Node:
        """Scroll to something with exactly this label and tap it."""
        node = self.scroll_to(f'"{label}"', lambda n: n.says(label) and cls in n.cls, where)
        self.tap(node)
        return node

    def read(self, where: str, *expected: str) -> None:
        """Read a whole screen from where it is to the footer, as a person scrolling would. Fails
        on an error banner anywhere, or when an expected text is nowhere."""
        missing = set(expected)
        before = None
        # What loads late is waited for at the top, before scrolling past it.
        self.wait_until(f"{where} to load", lambda: not any(n.desc == "Loading" for n in self.nodes()))
        for _ in range(80):
            self.no_crash(f"while reading {where}")
            nodes = self.nodes()
            self.check_banner(nodes, where)
            nodes = self.content(nodes)
            missing = {m for m in missing if not any(n.has(m) for n in nodes)}
            if any(n.text.startswith("©") for n in nodes) or nodes == before:
                break
            before = nodes
            self.swipe(up=True)
        else:
            raise Failed(f"{where} never ended")
        if missing:
            raise Failed(f"{where} does not show {', '.join(sorted(missing))}")
