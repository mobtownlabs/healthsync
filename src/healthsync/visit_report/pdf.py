"""Lays a report document out on US Letter pages and writes the PDF, with ReportLab.

ReportLab is pure Python and draws straight to the page, so a full report needs little memory and no
browser or system libraries, which matters on the one small server. The document's text is always
escaped before it reaches ReportLab's markup, so nothing in it can add formatting, links or files.

Layout works on `atoms` (a paragraph, a table, a chart), placed page by page:
- a heading always stays with what follows it
- a table moves to the next page whole when it fits on one, and otherwise repeats its header
- a chart shrinks a little to fit, and when it cannot, the section's later bullets or tables come
  first, so a page is not left half empty
"""

from __future__ import annotations

import functools
import io
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from healthsync.visit_report import charts
from healthsync.visit_report.charts import BOLD, GREY, INK, SANS

PAGE_W, PAGE_H = letter
MARGIN = 54
WIDTH = PAGE_W - 2 * MARGIN
BODY_HEIGHT = PAGE_H - 2 * MARGIN
SERIF = "ReportSerif"
RULE, HEAD_FILL = HexColor("#dcdcda"), HexColor("#f2f2f2")
WORTH_FILLING = 110  # points of white at a page end worth moving a later block up for


@functools.cache
def _fonts() -> None:
    folder = Path(__file__).parent / "fonts"
    for name, file in ((SERIF, "SourceSerif4-Regular"), (SANS, "SourceSans3-Regular"), (BOLD, "SourceSans3-Semibold")):
        pdfmetrics.registerFont(TTFont(name, folder / f"{file}.ttf"))
    pdfmetrics.registerFontFamily(SANS, normal=SANS, bold=BOLD, italic=SANS, boldItalic=BOLD)
    pdfmetrics.registerFontFamily(SERIF, normal=SERIF, bold=SERIF, italic=SERIF, boldItalic=SERIF)


def _style(name: str, font: str, size: float, leading: float, color=INK) -> ParagraphStyle:
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading, textColor=color, allowWidows=0, allowOrphans=0, splitLongWords=1)


TITLE = _style("title", SERIF, 25, 30)
HEADING = _style("heading", SERIF, 18, 23)
SUBHEADING = _style("subheading", BOLD, 11.5, 16)
BODY = _style("body", SANS, 11.5, 16.5)
SMALL = _style("small", SANS, 9.5, 13, GREY)
CELL = _style("cell", SANS, 10.5, 14)
CELL_HEAD = _style("cell_head", SANS, 10.5, 14, GREY)
CHART_TITLE = _style("chart_title", BOLD, 11.5, 15)


# ---------------------------------------------------------------- atoms


@dataclass(eq=False)
class Atom:
    before: float = 0  # space above, dropped at the top of a page
    keep_with_next: bool = False
    block: int = 0  # atoms of one block move together
    movable: bool = False  # may come before a chart or table that does not fit

    def least(self) -> float:
        return self.height(1e6)

    def height(self, available: float) -> float:
        raise NotImplementedError

    def split(self, available: float) -> tuple[Atom, Atom] | None:
        return None

    def draw(self, c: Canvas, top: float, h: float) -> None:
        raise NotImplementedError


@dataclass(eq=False)
class TextAtom(Atom):
    """A paragraph, with an optional bullet, number or tick box in its margin."""

    para: Paragraph | None = None
    indent: float = 0
    marker: str = ""

    def height(self, available: float) -> float:
        return self.para.wrap(WIDTH - self.indent, 1e6)[1]

    def split(self, available: float) -> tuple[Atom, Atom] | None:
        parts = self.para.split(WIDTH - self.indent, available)
        if len(parts) != 2:
            return None
        return (TextAtom(self.before, False, self.block, self.movable, parts[0], self.indent, self.marker),
                TextAtom(0, self.keep_with_next, self.block, self.movable, parts[1], self.indent, ""))

    def draw(self, c: Canvas, top: float, h: float) -> None:
        self.para.wrap(WIDTH - self.indent, 1e6)
        self.para.drawOn(c, MARGIN + self.indent, top - h)
        base = top - self.para.style.leading + 4.5
        if self.marker == "bullet":
            c.setFillColor(INK)
            c.circle(MARGIN + self.indent - 11, base + 3.6, 1.8, stroke=0, fill=1)
        elif self.marker == "box":
            c.setStrokeColor(GREY)
            c.setLineWidth(0.8)
            c.roundRect(MARGIN + self.indent - 18, base - 1.8, 11, 11, 2.5, stroke=1, fill=0)
        elif self.marker:
            c.setFont(SANS, 11.5)
            c.setFillColor(INK)
            c.drawRightString(MARGIN + self.indent - 4, base, self.marker)


@dataclass(eq=False)
class ChipsAtom(Atom):
    """The date and name under the title, on grey tabs."""

    chips: tuple[str, ...] = ()

    def height(self, available: float) -> float:
        return 18

    def draw(self, c: Canvas, top: float, h: float) -> None:
        x = MARGIN
        for i, chip in enumerate(self.chips):
            room = WIDTH - (x - MARGIN) - 30
            while stringWidth(chip, SANS, 10) > room:
                chip = chip[:-2].rstrip() + "…"
            if i:
                c.setFillColor(GREY)
                c.drawCentredString(x + 6, top - 12.5, "·")
                x += 12
            w = stringWidth(chip, SANS, 10) + 12
            c.setFillColor(HEAD_FILL)
            c.roundRect(x, top - 17, w, 16.5, 3, stroke=0, fill=1)
            c.setFont(SANS, 10)
            c.setFillColor(GREY)
            c.drawString(x + 6, top - 12.5, chip)
            x += w


CELL_PAD_X, CELL_PAD_Y = 7, 5


def fit_widths(lines: list[tuple[str, ...]]) -> tuple[float, ...]:
    """Each column as wide as its text needs, narrowed towards its longest word when they do not all fit."""
    pad = 2 * CELL_PAD_X + 1

    def size(value: str) -> float:
        return stringWidth(value, SANS, CELL.fontSize)

    columns = list(zip(*lines, strict=True))
    want = [max(map(size, column)) + pad for column in columns]
    least = [min(max(size(word) for value in column for word in ["", *value.split()]), 150) + pad for column in columns]
    total = sum(want)
    if total <= WIDTH:
        return tuple(w * WIDTH / total for w in want) if total > 0.8 * WIDTH else tuple(want)
    if sum(least) >= WIDTH:
        return tuple(w * WIDTH / sum(least) for w in least)
    share = (WIDTH - sum(least)) / (total - sum(least))
    return tuple(lo + (hi - lo) * share for lo, hi in zip(least, want, strict=True))


@dataclass(eq=False)
class TableAtom(Atom):
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    widths: tuple[float, ...] = ()
    continued: bool = False  # the rest of a table longer than a page

    def __post_init__(self) -> None:
        self.widths = self.widths or fit_widths([self.columns, *self.rows])
        self.cells = [self._row(self.columns, CELL_HEAD), *(self._row(r, CELL) for r in self.rows)]
        self.row_heights = [max(p.wrap(w - 2 * CELL_PAD_X, 1e6)[1] for p, w in zip(r, self.widths, strict=True)) + 2 * CELL_PAD_Y
                            for r in self.cells]

    def _row(self, values: tuple[str, ...], style: ParagraphStyle) -> list[Paragraph]:
        return [Paragraph(escape(v), style) for v in values]

    def height(self, available: float) -> float:
        return sum(self.row_heights)

    def split(self, available: float) -> tuple[Atom, Atom] | None:
        used, n = self.row_heights[0], 0
        while n < len(self.rows) and used + self.row_heights[n + 1] <= available:
            used += self.row_heights[n + 1]
            n += 1
        if n < min(3, len(self.rows)) or n == len(self.rows):
            return None
        return (TableAtom(self.before, False, self.block, False, self.columns, self.rows[:n], self.widths, self.continued),
                TableAtom(0, False, self.block, False, self.columns, self.rows[n:], self.widths, True))

    def draw(self, c: Canvas, top: float, h: float) -> None:
        total = sum(self.widths)
        c.saveState()
        shape = c.beginPath()
        shape.roundRect(MARGIN, top - h, total, h, 3)
        c.clipPath(shape, stroke=0, fill=0)
        c.setFillColor(HEAD_FILL)
        c.rect(MARGIN, top - self.row_heights[0], total, self.row_heights[0], stroke=0, fill=1)
        c.restoreState()
        c.setStrokeColor(RULE)
        c.setLineWidth(0.6)
        c.roundRect(MARGIN, top - h, total, h, 3, stroke=1, fill=0)
        y = top
        for i, (cells, rh) in enumerate(zip(self.cells, self.row_heights, strict=True)):
            x = MARGIN
            if i:
                c.line(MARGIN, y, MARGIN + total, y)
            for p, w in zip(cells, self.widths, strict=True):
                _, ph = p.wrap(w - 2 * CELL_PAD_X, 1e6)
                p.drawOn(c, x + CELL_PAD_X, y - CELL_PAD_Y - ph)
                x += w
            y -= rh
        x = MARGIN
        for w in self.widths[:-1]:
            x += w
            c.line(x, top, x, top - h)


@dataclass(eq=False)
class ChartAtom(Atom):
    spec: dict | None = None

    INSET = 8

    def __post_init__(self) -> None:
        inner = WIDTH - 2 * self.INSET
        self.head = [Paragraph(escape(self.spec["title"]), CHART_TITLE), Paragraph(escape(self.spec["subtitle"]), SMALL)]
        self.foot = [Paragraph(escape(self.spec["note"]), SMALL)] if self.spec["note"] else []
        self.around = sum(p.wrap(inner, 1e6)[1] for p in [*self.head, *self.foot]) + 8 + (4 if self.foot else 0)
        self.plot = charts.heights(self.spec)

    def least(self) -> float:
        return self.around + self.plot[0]

    def height(self, available: float) -> float:
        return self.around + max(self.plot[0], min(self.plot[1], available - self.around))

    def draw(self, c: Canvas, top: float, h: float) -> None:
        inner, y = WIDTH - 2 * self.INSET, top
        for p in self.head:
            ph = p.wrap(inner, 1e6)[1]
            p.drawOn(c, MARGIN + self.INSET, y - ph)
            y -= ph
        y -= 8
        plot = h - self.around
        charts.draw(c, self.spec, MARGIN + self.INSET, y, inner, plot)
        y -= plot + 4
        for p in self.foot:
            p.drawOn(c, MARGIN + self.INSET, y - p.wrap(inner, 1e6)[1])


# ---------------------------------------------------------------- document to atoms


def _para(value: str, style: ParagraphStyle, label: str = "") -> Paragraph:
    body = escape(value).replace("\n", "<br/>")
    return Paragraph(f"<b>{escape(label)}</b> {body}" if label else body, style)


def _block_atoms(b: dict, block: int, widths: tuple[float, ...] = ()) -> list[Atom]:
    kind = b["kind"]
    if kind == "text":
        return [TextAtom(7, False, block, False, _para(b["text"], SMALL if b.get("small") else BODY))]
    if kind == "subheading":
        return [TextAtom(14, True, block, False, _para(b["text"], SUBHEADING))]
    if kind == "bullets":
        return [TextAtom(10 if i == 0 else 4, False, block, True, _para(x["text"], BODY, x["label"]), 20, "bullet") for i, x in enumerate(b["items"])]
    if kind == "table":
        return [TableAtom(12, False, block, True, tuple(b["columns"]), tuple(tuple(r) for r in b["rows"]), widths)]
    if kind == "chart":
        return [ChartAtom(14, False, block, False, b)]
    if kind == "checklist":
        return [TextAtom(7 if i == 0 else 4, False, block, False, _para(x, BODY), 22, "box") for i, x in enumerate(b["items"])]
    if kind == "questions":
        out: list[Atom] = []
        for n, g in enumerate(b["groups"]):
            topic = g["topic"] or ("Other questions" if n else "")
            if topic:
                out.append(TextAtom(12, True, block, False, _para(topic, SUBHEADING)))
            for q in g["items"]:
                number = sum(a.marker != "" for a in out) + 1
                out.append(TextAtom(5, False, block, False, _para(q, BODY), 24, f"{number}."))
        return out
    raise ValueError(f"unknown block {kind}")


def _sections(doc: dict) -> list[list[Atom]]:
    s = doc["summary"]
    front: list[Atom] = [
        TextAtom(0, True, 0, False, _para(doc["title"], TITLE)),
        ChipsAtom(8, False, 0, False, tuple(x for x in (f"Prepared {doc['prepared']}", doc["name"]) if x)),
        TextAtom(26, True, 0, False, _para("Summary", HEADING)),
        TextAtom(6, False, 0, False, _para(s["paragraph"], BODY)),
        *(_block_atoms({"kind": "bullets", "items": s["bullets"]}, 1) if s["bullets"] else []),
    ]
    if s["wants"]:
        front.append(TextAtom(10, False, 2, False, _para(s["wants"]["text"], BODY, s["wants"]["label"])))
    out = [front]
    block = 3
    for sec in doc["sections"]:
        atoms: list[Atom] = [TextAtom(26, True, block, False, _para(sec["title"], HEADING))]
        sets: dict[str, list[tuple[str, ...]]] = {}
        for b in sec["blocks"]:
            if b.get("set"):
                sets.setdefault(b["set"], [tuple(b["columns"])]).extend(tuple(r) for r in b["rows"])
        widths = {name: fit_widths(lines) for name, lines in sets.items()}
        for b in sec["blocks"]:
            # A subheading belongs to the block after it, so the two move together.
            block += not (atoms[-1].keep_with_next and len(atoms) > 1)
            made = _block_atoms(b, block, widths.get(b.get("set"), ()))
            if atoms[-1].keep_with_next and len(atoms) > 1:
                made[0].before = 6
            atoms += made
        out.append(atoms)
        block += 1
    out[-1].append(TextAtom(12, False, block, False, _para(doc["footer"], BODY)))
    return out


# ---------------------------------------------------------------- layout


@dataclass
class Placed:
    atom: Atom
    top: float
    height: float

    @property
    def bottom(self) -> float:
        return self.top - self.height


class _Pages:
    def __init__(self) -> None:
        self.pages: list[list[Placed]] = [[]]
        self.y = PAGE_H - MARGIN

    def gap(self, atom: Atom) -> float:
        return atom.before if self.pages[-1] else 0

    def room(self, atom: Atom) -> float:
        return self.y - MARGIN - self.gap(atom)

    def put(self, atom: Atom, h: float) -> None:
        top = self.y - self.gap(atom)
        self.pages[-1].append(Placed(atom, top, h))
        self.y = top - h

    def turn(self) -> None:
        self.pages.append([])
        self.y = PAGE_H - MARGIN


def _start(atom: Atom) -> float:
    """The height an atom needs to begin on a page, which is all of it unless it is text or a long table."""
    least = atom.least()
    if isinstance(atom, TextAtom):
        return min(least, 2 * atom.para.style.leading)
    if isinstance(atom, TableAtom) and least > BODY_HEIGHT:
        return sum(atom.row_heights[:4])
    return least


def _lead(queue: list[Atom]) -> int:
    """How many atoms at the front are headings held to the atom after them."""
    n = 0
    while n < len(queue) - 1 and queue[n].keep_with_next:
        n += 1
    return n


def _fits(pages: _Pages, queue: list[Atom]) -> bool:
    """Whether the next atom can start on this page, with any headings that belong to it."""
    n = _lead(queue)
    need = pages.gap(queue[0]) + sum(a.least() for a in queue[:n]) + sum(a.before for a in queue[1 : n + 1]) + _start(queue[n])
    return need <= pages.y - MARGIN + 0.01


def _pull(pages: _Pages, queue: list[Atom]) -> bool:
    """Move a later block of bullets or a table to the front when it can start here and what is next cannot."""
    n = _lead(queue)
    if pages.room(queue[n]) < WORTH_FILLING:
        return False
    current = queue[n].block
    for block in dict.fromkeys(a.block for a in queue[n + 1:] if a.block != current):
        group = [a for a in queue if a.block == block]
        if group[-1].movable and _fits(pages, group):
            rest = [a for a in queue if a.block != block]
            queue[:] = group + rest
            return True
    return False


def layout(doc: dict) -> list[list[Placed]]:
    """Where everything goes, page by page."""
    _fonts()
    pages = _Pages()
    for queue in _sections(doc):
        while queue:
            if not _fits(pages, queue) and pages.pages[-1]:
                if not _pull(pages, queue):
                    pages.turn()
                continue
            for _ in range(_lead(queue)):
                atom = queue.pop(0)
                pages.put(atom, atom.height(0))
            atom = queue.pop(0)
            room = pages.room(atom)
            h = atom.height(room)
            if h <= room + 0.01:
                pages.put(atom, h)
                continue
            parts = atom.split(room)
            if parts is None:
                if not pages.pages[-1]:  # taller than a page and cannot be split, so let it run over
                    pages.put(atom, h)
                else:
                    queue.insert(0, atom)
                    pages.turn()
                continue
            pages.put(parts[0], parts[0].height(room))
            queue.insert(0, parts[1])
            pages.turn()
    return pages.pages


def render(doc: dict) -> bytes:
    """The PDF. The same document always gives the same bytes."""
    pages = layout(doc)
    out = io.BytesIO()
    c = Canvas(out, pagesize=letter, invariant=1, pageCompression=1, lang="en-US", initialFontName=SANS)
    c.setTitle(f"Visit report, {doc['prepared']}")
    c.setAuthor("healthsync")
    c.setCreator("healthsync")
    for i, page in enumerate(pages):
        for p in page:
            p.atom.draw(c, p.top, p.height)
        c.setFont(SANS, 7.5)
        c.setFillColor(GREY)
        c.drawRightString(PAGE_W - MARGIN, 26, f"{i + 1} / {len(pages)}")
        c.showPage()
    c.save()
    return out.getvalue()
