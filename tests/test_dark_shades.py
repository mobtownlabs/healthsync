"""The website's chart shades must be at least as visible in dark mode as in light mode.

Mirrors apps/app/src/__tests__/darkShades.test.ts: visibility is the OKLab distance (x100) between a
shade laid over its surface and the surface itself.
"""
import math
import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent / "src/healthsync/web/static/charts.css").read_text()
FLOOR = 6
ZONES = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59", "critical": "#dc3c3d"}


def _rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _oklab(rgb) -> tuple[float, float, float]:
    r, g, b = (_lin(x) for x in rgb)
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l_ + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l_ - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l_ + 0.7827717662 * m - 0.8086757660 * s)


def visibility(color: str, alpha: float, surface: str) -> float:
    c, s = _rgb(color), _rgb(surface)
    mixed = tuple(round(c[i] * alpha + s[i] * (1 - alpha)) for i in range(3))
    return 100 * math.dist(_oklab(mixed), _oklab(s))


def _vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", block))


def _surfaces() -> tuple[dict[str, str], dict[str, str]]:
    light = _vars(CSS.split("@media")[0])
    dark = _vars(CSS.split("@media (prefers-color-scheme: dark)")[1].split("}\n}")[0])
    return light, dark


def _zone_opacity(zone: str, dark: bool) -> float:
    """The fill-opacity a zone gets: its own rule, else the shared .viz-zone rule, in that mode."""
    text = CSS
    if dark:
        blocks = re.findall(r"@media \(prefers-color-scheme: dark\) \{(.*?)\n\}", CSS, re.S)
        text = "\n".join(blocks)
    else:
        text = re.sub(r"@media \(prefers-color-scheme: dark\) \{.*?\n\}", "", CSS, flags=re.S)
    def rule(cls: str) -> float | None:
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if re.search(rf"\.{cls}(?![\w-])", selectors) and (m := re.search(r"fill-opacity:\s*([\d.]+)", body)):
                return float(m.group(1))
        return None

    for found in (rule(f"viz-zone-{zone}"), rule("viz-zone")):
        if found is not None:
            return found
    assert dark, "every zone has a light-mode opacity"
    return _zone_opacity(zone, dark=False)


def _rgba(value: str) -> tuple[str, float]:
    r, g, b, a = re.match(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", value).groups()
    return "#%02x%02x%02x" % (int(r), int(g), int(b)), float(a)


def _shades():
    light, dark = _surfaces()
    out = {}
    for name, (lv, dv) in {"grid": (light["grid"], dark["grid"]), "border": (light["border"], dark["border"])}.items():
        out[name] = ((lv, 1.0, light["surface-1"]), (dv, 1.0, dark["surface-1"]))
    for name in ("span", "band"):
        out[name] = ((*_rgba(light[name]), light["surface-1"]), (*_rgba(dark[name]), dark["surface-1"]))
    for zone, color in ZONES.items():
        out[f"zone {zone}"] = ((color, _zone_opacity(zone, False), light["surface-1"]),
                               (color, _zone_opacity(zone, True), dark["surface-1"]))
    return out


@pytest.mark.parametrize("name", list(_shades()))
def test_dark_shade_is_as_visible_as_light(name):
    light, dark = _shades()[name]
    assert visibility(*dark) >= min(visibility(*light), 12)
    assert visibility(*dark) >= FLOOR


def test_healthy_range_zone_is_clearly_visible_in_dark_mode():
    _, dark = _shades()["zone good"]
    assert visibility(*dark) >= 8
