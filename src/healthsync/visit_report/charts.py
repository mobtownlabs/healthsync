"""Draws a report chart's plot area on a ReportLab canvas. Titles, subtitles and notes are pdf.py's.

Three kinds, told apart by what the chart holds: `panels` (lines or bars over dates, stacked on one
time axis, with dose markers and shaded bands), `hours` (glucose by hour with percentile bands) and
`rows` (before and at peak, as dumbbells). Vector shapes only, so the file stays small and sharp.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from reportlab.lib.colors import HexColor, white
from reportlab.pdfbase.pdfmetrics import stringWidth

SANS, BOLD = "ReportSans", "ReportSans-Bold"
INK, GREY, GRID, SHADE = HexColor("#1f1f1f"), HexColor("#5f5f5f"), HexColor("#e2e2e0"), HexColor("#f0f0ec")
BLUE, BLUE_MID, BLUE_LIGHT, STONE = HexColor("#257de0"), HexColor("#a9c8ef"), HexColor("#dfebf9"), HexColor("#b9b9ae")

LEFT, RIGHT = 34, 14  # room for the axis labels and for the last point's label
LABEL = 8.5
ROW = 17


def heights(spec: dict) -> tuple[float, float]:
    """The least and the preferred height of the plot area."""
    if "rows" in spec:
        groups = len({r["group"] for r in spec["rows"]})
        h = ROW * len(spec["rows"]) + 16 * groups + 34
        return h, h
    if "hours" in spec:
        return 165, 215
    n = len(spec["panels"])
    extra = 22 + (18 if spec["markers"] else 0) + (14 if spec["bands"] else 0)
    each = (105, 165) if n == 1 else (66, 92)
    return n * each[0] + extra, n * each[1] + extra


def draw(c, spec: dict, x: float, top: float, w: float, h: float) -> None:
    """Draw into the box whose top left corner is (x, top)."""
    c.saveState()
    c.setLineJoin(1)
    c.setLineCap(1)
    (_dumbbells if "rows" in spec else _by_hour if "hours" in spec else _over_time)(c, spec, x, top, w, h)
    c.restoreState()


# ---------------------------------------------------------------- shared parts


def _text(c, x: float, y: float, value: str, font: str = SANS, size: float = LABEL, color=GREY, align: str = "left") -> None:
    c.setFont(font, size)
    c.setFillColor(color)
    {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}[align](x, y, value)


def _halo(c, x: float, y: float, value: str) -> None:
    """A white edge behind a label, so lines passing under it do not run through the figures."""
    t = c.beginText(x, y)
    t.setFont(BOLD, LABEL)
    t.setTextRenderMode(1)
    c.setStrokeColor(white)
    c.setLineWidth(2.4)
    t.textOut(value)
    t.setTextRenderMode(0)
    c.drawText(t)


def _line(c, x0: float, y0: float, x1: float, y1: float, color=GRID, width: float = 0.6, dash: tuple | None = None) -> None:
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setDash(*(dash or ()))
    c.line(x0, y0, x1, y1)
    c.setDash()


def _polyline(c, pts: list[tuple[float, float]], color=BLUE, width: float = 1.6) -> None:
    c.setStrokeColor(color)
    c.setLineWidth(width)
    p = c.beginPath()
    p.moveTo(*pts[0])
    for pt in pts[1:]:
        p.lineTo(*pt)
    c.drawPath(p, stroke=1, fill=0)


def _dot(c, x: float, y: float, r: float, color=BLUE) -> None:
    c.setFillColor(color)
    c.circle(x, y, r, stroke=0, fill=1)


def ticks(low: float, high: float, want: int) -> list[float]:
    """Round steps that cover low to high, about `want` of them."""
    if high <= low:
        low, high = low - 1, high + 1
    raw = (high - low) / max(want, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw * 0.999)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [round(i * step, 6) for i in range(first, last + 1)]


class _Labels:
    """Places value labels next to points, leaving out any that would touch one already placed."""

    def __init__(self, left: float, right: float):
        self.boxes: list[tuple[float, float, float, float]] = []
        self.left, self.right = left, right

    def put(self, c, x: float, y: float, value: str, above: bool) -> bool:
        w = stringWidth(value, BOLD, LABEL)
        x = min(max(x, self.left + w / 2), self.right - w / 2)
        for up in (above, not above):
            base = y + 5.5 if up else y - 12
            box = (x - w / 2 - 2, base - 1.5, x + w / 2 + 2, base + 7.5)
            if not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in self.boxes):
                self.boxes.append(box)
                _halo(c, x - w / 2, base, value)
                _text(c, x, base, value, BOLD, LABEL, INK, "center")
                return True
        return False


# ---------------------------------------------------------------- over time


def _date_ticks(a: date, b: date, monthly: bool) -> list[tuple[date, str]]:
    days = (b - a).days
    if not monthly and days <= 45:
        return [(a + timedelta(days=k), f"{a + timedelta(days=k):%b} {(a + timedelta(days=k)).day}") for k in range(0, days + 1, 7)]
    if days > 1100:
        years = list(range(a.year + 1, b.year + 1))
        step = math.ceil(len(years) / 9) or 1
        return [(date(y, 1, 1), str(y)) for y in years[::step]]
    months = []
    m = a.replace(day=1)
    while m <= b:
        if m >= a:
            months.append(m)
        m = (m + timedelta(days=32)).replace(day=1)
    step = math.ceil(len(months) / 13) if monthly else math.ceil(len(months) / 8)
    shown = months[:: step or 1]
    return [(m, f"{m:%b %Y}" if i == 0 or (m.year != shown[i - 1].year) else f"{m:%b}") for i, m in enumerate(shown)]


def _over_time(c, spec: dict, x: float, top: float, w: float, h: float) -> None:
    a, b = date.fromisoformat(spec["x0"]), date.fromisoformat(spec["x1"])
    left, right = x + LEFT, x + w - RIGHT
    inner0, inner1 = left + 8, right - 8

    def at(d: str | date) -> float:
        d = date.fromisoformat(d) if isinstance(d, str) else d
        return inner0 + (inner1 - inner0) * ((d - a).days / max((b - a).days, 1))

    strip = 14 if spec["bands"] else 0
    marker_row = 18 if spec["markers"] else 0
    floor = top - h + 22 + marker_row
    for band in spec["bands"]:
        x0, x1 = max(at(band["from"]), left), min(at(band["to"]), right)
        c.setFillColor(SHADE)
        c.rect(x0, floor - marker_row, x1 - x0, top - floor + marker_row, stroke=0, fill=1)
    _band_labels(c, spec["bands"], at, left, right, top - 10)

    n = len(spec["panels"])
    each = (top - strip - floor) / n
    for i, panel in enumerate(spec["panels"]):
        ptop = top - strip - i * each
        if panel["label"]:
            _text(c, x, ptop - 10, panel["label"], BOLD, 9, INK)
            ptop -= 15
        bottom = floor + (n - 1 - i) * each + (10 if i < n - 1 else 4)
        _panel(c, panel, at, left, right, ptop, bottom, (a, b))

    for m in spec["markers"]:
        y = floor - 12
        _text(c, left - 5, y + 1, m["label"], SANS, LABEL, GREY, "right")
        c.setFillColor(INK)
        for d in m["dates"]:
            mx = at(d)
            p = c.beginPath()
            p.moveTo(mx - 3.4, y)
            p.lineTo(mx + 3.4, y)
            p.lineTo(mx, y + 6.6)
            p.close()
            c.drawPath(p, stroke=0, fill=1)
    axis = floor - marker_row
    _line(c, left, axis, right, axis, STONE, 0.8)
    edge = left - 12
    for d, label in _date_ticks(a, b, bool(spec.get("monthly"))):
        tx, half = at(d), stringWidth(label, SANS, LABEL) / 2
        if tx - half < edge or tx + half > right + RIGHT:
            continue
        _line(c, tx, axis, tx, axis - 3, STONE, 0.8)
        _text(c, tx, axis - 13, label, align="center")
        edge = tx + half + 5


def _band_labels(c, bands: list[dict], at, left: float, right: float, y: float) -> None:
    """The widest band's label first; a label goes inside its band, or beside it, or is left out."""
    taken: list[tuple[float, float]] = [(max(at(b["from"]), left), min(at(b["to"]), right)) for b in bands]
    for i in sorted(range(len(bands)), key=lambda i: taken[i][0] - taken[i][1]):
        (x0, x1), label = taken[i], bands[i]["label"]
        w = stringWidth(label, BOLD, LABEL)
        others = [t for j, t in enumerate(taken) if j != i]
        if w <= x1 - x0 - 4:
            _text(c, (x0 + x1) / 2, y, label, BOLD, LABEL, INK, "center")
            continue
        for lo in (x1 + 4, x0 - 4 - w):
            if lo >= left and lo + w <= right and not any(lo < t[1] and t[0] < lo + w for t in others):
                _text(c, lo, y, label, BOLD, LABEL, INK)
                taken.append((lo, lo + w))
                break


def _panel(c, panel: dict, at, left: float, right: float, top: float, bottom: float, dates: tuple[date, date]) -> None:
    known = [(at(d), v) for d, v in panel["points"] if v is not None]
    values = [v for _, v in known]
    ref, bars = panel.get("ref"), panel["mark"] == "bars"
    low, high = min([*values, *([ref["y"]] if ref else [])]), max([*values, *([ref["y"]] if ref else [])])
    marks = ticks(0 if bars else low, max(high, 1) if bars else high, 4 if top - bottom > 85 else 2)
    y0, y1 = marks[0], marks[-1]

    # Room inside the panel for a label over the highest point and under the lowest one.
    base, span = bottom + (0 if bars else 12), top - 10 - bottom - (0 if bars else 12)

    def up(v: float) -> float:
        return base + span * (v - y0) / (y1 - y0)

    digits = max(0, -math.floor(math.log10(marks[1] - marks[0]) + 1e-9))
    for t in marks:
        _line(c, left, up(t), right, up(t))
        _text(c, left - 5, up(t) - 3, f"{t:,.{digits}f}", align="right")
    shown = f"{{:.{panel['digits']}f}}".format
    labels = _Labels(left, right + RIGHT)
    if bars:
        width = max((right - left - 16) * 7 / max((dates[1] - dates[0]).days, 1) * 0.72, 1)
        c.setFillColor(BLUE)
        for px, v in known:
            if v > 0:
                x0 = max(px, left)
                c.rect(x0, base, min(width, right - x0), up(v) - base, stroke=0, fill=1)
        px, v = max(known, key=lambda p: p[1])
        if v > 0:
            labels.put(c, px + width / 2, up(v) - 2, shown(v), True)
        return
    if ref:
        _line(c, left, up(ref["y"]), right, up(ref["y"]), INK, 0.8, (3, 3))
        if ref["label"]:
            _reference_label(c, ref["label"], up(ref["y"]), [(px, up(v)) for px, v in known], left, right, labels)
    run: list[tuple[float, float]] = []
    runs = [run]
    for d, v in panel["points"]:
        if v is None:
            if run:
                run = []
                runs.append(run)
        else:
            run.append((at(d), up(v)))
    radius = 2.6 if len(known) <= 60 else 1.6
    for r in runs:
        if len(r) > 1:
            _polyline(c, r)
        for px, py in r:
            _dot(c, px, py, radius)
    _too_little(c, panel["points"], at, up, values)
    order = list(range(len(known)))
    first_choice = [len(known) - 1, values.index(max(values)), values.index(min(values)), 0]
    for i in dict.fromkeys(first_choice + (order if len(known) <= 18 else [])):
        around = [values[j] for j in (i - 1, i + 1) if 0 <= j < len(values)]
        labels.put(c, known[i][0], up(values[i]), shown(values[i]), not around or values[i] >= sum(around) / len(around))


def _reference_label(c, label: str, y: float, pts: list[tuple[float, float]], left: float, right: float, labels: _Labels) -> None:
    """Beside the dashed line, in the first spot along it that no point or line segment crosses."""
    w = stringWidth(label, SANS, LABEL)
    for lo in (right - w - 4, left + 4, *(left + 4 + k * 20 for k in range(1, int((right - left - w) / 20)))):
        for base in (y + 4, y - 11):
            near = [p for p in pts if lo - 30 < p[0] < lo + w + 30]
            crosses = any(base - 14 < p[1] < base + 18 for p in near) or any(
                a[0] < lo + w and lo < b[0] and min(a[1], b[1]) < base + 9 and max(a[1], b[1]) > base - 3
                for a, b in zip(pts, pts[1:], strict=False))
            if not crosses:
                _text(c, lo, base, label, color=INK)
                labels.boxes.append((lo, base - 2, lo + w, base + 8))
                return
    _text(c, left + 4, y + 4, label, color=INK)


def _too_little(c, points: list[list], at, up, values: list[float]) -> None:
    """Names a break in the line that is wide enough for the words."""
    words = "too little data"
    gap: list[str] = []
    for d, v in [*points, [None, 0]]:
        if v is None:
            gap.append(d)
            continue
        if gap and at(gap[-1]) - at(gap[0]) > stringWidth(words, SANS, LABEL) - 10:
            _text(c, (at(gap[0]) + at(gap[-1])) / 2, up(sum(values) / len(values)), words, align="center")
        gap = []


# ---------------------------------------------------------------- by hour of the day


def _by_hour(c, spec: dict, x: float, top: float, w: float, h: float) -> None:
    hours, (low, high) = spec["hours"], spec["range"]
    left, right, bottom, ptop = x + LEFT, x + w - RIGHT, top - h + 34, top - 4
    marks = ticks(min(low - 5, *(r["p5"] for r in hours)), max(high, *(r["p95"] for r in hours)), 5)

    def up(v: float) -> float:
        return bottom + (ptop - bottom) * (v - marks[0]) / (marks[-1] - marks[0])

    def at(hour: float) -> float:
        return left + (right - left) * hour / 24

    for t in marks:
        _line(c, left, up(t), right, up(t))
        if min(abs(t - low), abs(t - high)) * (ptop - bottom) / (marks[-1] - marks[0]) > 9:
            _text(c, left - 5, up(t) - 3, f"{t:.0f}", align="right")
    for a, b, color in (("p5", "p95", BLUE_LIGHT), ("p25", "p75", BLUE_MID)):
        p = c.beginPath()
        p.moveTo(at(hours[0]["hour"] + 0.5), up(hours[0][a]))
        for r in hours[1:]:
            p.lineTo(at(r["hour"] + 0.5), up(r[a]))
        for r in reversed(hours):
            p.lineTo(at(r["hour"] + 0.5), up(r[b]))
        p.close()
        c.setFillColor(color)
        c.drawPath(p, stroke=0, fill=1)
    for v in (low, high):
        _line(c, left, up(v), right, up(v), INK, 0.8, (3, 3))
        _text(c, left - 5, up(v) - 3, f"{v:.0f}", BOLD, LABEL, INK, "right")
    pts = [(at(r["hour"] + 0.5), up(r["median"])) for r in hours]
    _polyline(c, pts)
    for p in pts:
        _dot(c, *p, 2.2)
    labels = _Labels(left, right)
    for pick, above in ((max, True), (min, False)):
        r = pick(hours, key=lambda r: r["median"])
        labels.put(c, at(r["hour"] + 0.5), up(r["median"]), f"{r['median']:.0f}", above)
    _line(c, left, bottom, right, bottom, STONE, 0.8)
    for hour in range(0, 25, 3):
        label = f"{hour % 12 or 12} {'am' if hour % 24 < 12 else 'pm'}"
        _text(c, at(hour), bottom - 12, label, align="center")
    lx, ly = left, bottom - 29
    for kind, label in (("line", "Median"), (BLUE_MID, "Middle half of readings"), (BLUE_LIGHT, "5th to 95th percentile"),
                        ("dash", f"{low} to {high}")):
        if kind == "line":
            _line(c, lx, ly + 3, lx + 16, ly + 3, BLUE, 1.8)
        elif kind == "dash":
            _line(c, lx, ly + 3, lx + 16, ly + 3, INK, 0.8, (3, 3))
        else:
            c.setFillColor(kind)
            c.rect(lx, ly - 1, 16, 8, stroke=0, fill=1)
        _text(c, lx + 21, ly, label, color=INK)
        lx += 21 + stringWidth(label, SANS, LABEL) + 16


# ---------------------------------------------------------------- before and at peak


def _dumbbells(c, spec: dict, x: float, top: float, w: float, h: float) -> None:
    rows = spec["rows"]
    left, right = x + 148, x + w - 62
    marks = ticks(min(min(r["before"], r["peak"]) for r in rows) - 4, max(max(r["before"], r["peak"]) for r in rows) + 4, 4)

    def at(v: float) -> float:
        return left + (right - left) * (v - marks[0]) / (marks[-1] - marks[0])

    bottom = top - h + 34
    for t in marks:
        _line(c, at(t), top - 12, at(t), bottom)
        _text(c, at(t), bottom - 11, f"{t:.0f}", align="center")
    y, group = top, None
    for r in rows:
        if r["group"] != group:
            group = r["group"]
            _text(c, x, y - 9, group, BOLD, 9, INK)
            if y == top:
                _text(c, x + w, y - 9, "Median rise", BOLD, 9, INK, "right")
            y -= 16
        mid = y - ROW / 2
        _text(c, left - 34, mid - 3, _fit(f"{r['label']} ({r['n']})", left - 40 - x), SANS, 9, INK, "right")
        x0, x1 = at(r["before"]), at(r["peak"])
        _line(c, x0, mid, x1, mid, STONE, 2.4)
        _dot(c, x0, mid, 3.6, STONE)
        _dot(c, x1, mid, 3.6)
        sign = 1 if x1 >= x0 else -1
        _text(c, x0 - 7 * sign, mid - 3, f"{r['before']:.0f}", align="right" if sign > 0 else "left")
        _text(c, x1 + 7 * sign, mid - 3, f"{r['peak']:.0f}", BOLD, LABEL, INK, "left" if sign > 0 else "right")
        _text(c, x + w, mid - 3, f"{r['rise']:+.0f}", SANS, 9, INK, "right")
        y -= ROW
    ly = bottom - 28
    for lx, color, label in ((left, STONE, "Before eating"), (left + 92, BLUE, "2-hour peak")):
        _dot(c, lx + 4, ly + 3, 3.6, color)
        _text(c, lx + 12, ly, label, color=INK)


def _fit(value: str, width: float) -> str:
    if stringWidth(value, SANS, 9) <= width:
        return value
    head, _, count = value.rpartition(" (")
    while head and stringWidth(f"{head}… ({count}", SANS, 9) > width:
        head = head[:-1]
    return f"{head.rstrip()}… ({count}"
