"""Page structure from Apple's document reader (``medika-docread``, macOS 26+).

Owner: importers (D177). Used for STRUCTURE only: which value sits in which row and under
which column header, where a band table gives ranges by sex and age, and where on the page a
value is (the highlight box web shows). The characters come from Vision's text reader, which
misreads less ("IDL" from the page reader is Vision's "LDL"): a cell's text is re-read from the
Vision pieces that fall inside it.

The helper is found through ``MEDIKA_DOCREAD``, else ``$MEDIKA_HOME/bin/medika-docread``; when it
is missing, on macOS before 26 (exit 3), or too slow, reading is exactly as before.
It runs as an argv list (never a shell), in ``--serve`` mode: one process for the server's life,
started (and warmed with a tiny page) on the first picture, restarted if it dies or hangs, and
closed at shutdown. While it is still getting ready a page may wait up to 60 s; once warm, 20 s.
"""

from __future__ import annotations

import json
import logging
import os
import re
import select
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PAGE_SECONDS = 20.0  # once warm: a page that takes longer falls back to today's reading
WARM_SECONDS = 60.0  # while the helper is still getting ready (Vision loads; slower under a model)
Box = tuple[float, float, float, float]  # x, y, w, h; normalised; top-left origin


def locate() -> str | None:
    if sys.platform != "darwin":
        return None  # the page reader is a macOS 26+ helper
    exe = os.environ.get("MEDIKA_DOCREAD")
    if exe and os.path.isfile(exe) and os.access(exe, os.X_OK):
        return exe
    home = os.environ.get("MEDIKA_HOME")
    if home:
        p = Path(home) / "bin" / "medika-docread"
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


class _Reader:
    """One ``medika-docread --serve`` process: a path per line in, a JSON object per line out."""

    def __init__(self, exe: str) -> None:
        self.exe = exe
        self.proc = subprocess.Popen([exe, "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.warm = False  # True after its first page came back

    def read(self, path: str, timeout: float) -> dict[str, Any] | None:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(path + "\n")
        self.proc.stdin.flush()
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            raise TimeoutError
        line = self.proc.stdout.readline()
        if not line:
            raise EOFError(self.proc.poll())
        self.warm = True
        return json.loads(line)

    def close(self) -> None:
        if self.proc.poll() is None:
            with _suppress():
                assert self.proc.stdin is not None
                self.proc.stdin.close()  # the helper's own way out
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            pass


_lock = threading.Lock()
_reader: _Reader | None = None
_unavailable = False  # exit 3 (macOS before 26): no helper for the rest of this run
_warming: threading.Thread | None = None


def _warm_png() -> bytes:
    """A tiny page with a few words and a small table: what makes Vision load its models."""
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (600, 300), "white")
    d = ImageDraw.Draw(img)
    for i, row in enumerate(("Test   Result   Range", "Glucose   92   65-99", "Sodium   140   135-146")):
        d.text((40, 40 + 50 * i), row, fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _ask(png: bytes, timeout: float) -> tuple[dict[str, Any] | None, str]:
    """One page through the (long-lived) helper, under the lock. Returns (json, outcome)."""
    global _reader, _unavailable
    exe = locate()
    if _unavailable:
        return None, "not available (macOS before 26)"
    if exe is None:
        return None, "not installed"
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png)
        path = f.name
    try:
        if _reader is None or _reader.proc.poll() is not None or _reader.exe != exe:
            if _reader is not None:
                _reader.close()
            _reader = _Reader(exe)  # started once, kept for the server's life; restarted if it died
        out = _reader.read(path, timeout)
    except TimeoutError:
        log.warning("page reader took longer than %s s; reading this page as before", timeout)
        if _reader:
            _reader.close()
        _reader = None
        return None, "too slow"
    except (EOFError, OSError, ValueError) as exc:
        code = _reader.proc.poll() if _reader else None
        if code == 3:
            _unavailable = True  # needs macOS 26
        log.info("page reader unavailable (%s, exit %s)", type(exc).__name__, code)
        if _reader:
            _reader.close()
        _reader = None
        return None, "not available (macOS before 26)" if code == 3 else "helper stopped"
    finally:
        with _suppress():
            os.unlink(path)
    if not isinstance(out, dict) or not out.get("ok"):
        return None, "page failed"  # exit 4 / a bad page: this page as before
    return out, "used"


def is_warm() -> bool:
    return _reader is not None and _reader.warm and _reader.proc.poll() is None


def warm() -> None:
    """Start the helper and let it read a tiny page in the background, so the first real
    page does not wait for Vision to load. Safe to call often."""
    global _warming
    if _unavailable or locate() is None or is_warm() or (_warming is not None and _warming.is_alive()):
        return

    def run() -> None:
        with _lock:
            if not is_warm():
                _ask(_warm_png(), WARM_SECONDS * 1.5)

    _warming = threading.Thread(target=run, name="medika-docread-warm", daemon=True)
    _warming.start()


def read_page_outcome(png: bytes, *, timeout: float | None = None) -> tuple[dict[str, Any] | None, str]:
    """The page reader's JSON for one page (or None: read the page as before), and what
    happened: "used", "not installed", "not available (macOS before 26)", "too slow",
    "page failed", "helper stopped", "still getting ready"."""
    if _unavailable:
        return None, "not available (macOS before 26)"
    if locate() is None:
        return None, "not installed"
    cold = not is_warm()
    if not _lock.acquire(timeout=WARM_SECONDS if cold else PAGE_SECONDS + 5):
        return None, "still getting ready"  # the warm-up is still running
    try:
        limit = timeout if timeout is not None else (PAGE_SECONDS if is_warm() else WARM_SECONDS)
        return _ask(png, limit)
    finally:
        _lock.release()


def read_page(png: bytes, *, timeout: float | None = None) -> dict[str, Any] | None:
    return read_page_outcome(png, timeout=timeout)[0]


def close() -> None:
    """Stop the page reader (server shutdown)."""
    global _reader
    with _lock:
        if _reader is not None:
            _reader.close()
            _reader = None


class _suppress:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: Any) -> bool:
        return True


# ---------------------------------------------------------------- rows


@dataclass
class Cell:
    text: str
    box: Box
    header: str = ""  # the column's own (lowest) header: "Result", "Men", "11/30/2026"
    header_all: str = ""  # every header row above it, spans included: "Previous 06/10/2026 Result"


@dataclass
class Row:
    label: str
    label_box: Box
    cells: list[Cell] = field(default_factory=list)
    table: int = 0
    band: bool = False  # a row of a table whose columns are sex or age groups

    @property
    def box(self) -> Box:
        return union([self.label_box, *(c.box for c in self.cells)])


def union(boxes: list[Box]) -> Box:
    boxes = [b for b in boxes if b and b[2] > 0 and b[3] > 0]
    if not boxes:
        return (0.0, 0.0, 0.0, 0.0)
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return (round(x0, 4), round(y0, 4), round(x1 - x0, 4), round(y1 - y0, 4))


def _inside(piece: Box, cell: Box) -> float:
    """Share of the piece's area that lies inside the cell."""
    px, py, pw, ph = piece
    cx, cy, cw, ch = cell
    ix = max(0.0, min(px + pw, cx + cw) - max(px, cx))
    iy = max(0.0, min(py + ph, cy + ch) - max(py, cy))
    return (ix * iy) / (pw * ph) if pw * ph > 0 else 0.0


def _reread(text: str, box: Box, pieces: list[tuple[str, Box]]) -> str:
    """The cell's text in Vision's characters, only where Vision saw the same thing: the
    pieces inside the cell, joined, when their letters and digits equal the layout's (then
    the layout's spacing and punctuation: "162", not "1 62"); else the one piece most like the
    layout's text, when it is close ("LDL" for the layout's "IDL"). On a skewed photo a piece
    can spill into the next row's cell; it is never merged in."""
    from difflib import SequenceMatcher

    t = text.strip()
    inside = [(b[0], s_) for s_, b in pieces if _inside(b, box) >= 0.5]
    if not inside or not t:
        return t
    alnum = lambda s_: re.sub(r"[^0-9A-Za-z]", "", s_).lower()  # noqa: E731
    joined = " ".join(s_ for _, s_ in sorted(inside)).strip()
    if alnum(joined) == alnum(t):
        return t
    best = max((s_ for _, s_ in inside), key=lambda s_: SequenceMatcher(None, s_.lower(), t.lower()).ratio())
    if best.strip() and SequenceMatcher(None, best.lower(), t.lower()).ratio() >= 0.75 and len(best) <= 1.3 * len(t) + 2:
        return best.strip()
    return t


# A date, never a number or a range: "11/20", "11/20/2026", "20-11-2026", "20.11.2026",
# "2026-11-20", "Nov 20"; not "12.0-15.5" or "4.0-11.0".
_DATE = re.compile(r"(?<![\d.])(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{1,2}-\d{1,2}-\d{2,4}|\d{1,2}\.\d{1,2}\.\d{4}|"
                   r"\d{4}-\d{2}-\d{2})(?![\d.])|"
                   r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b", re.I)
_BAND_HEADER = re.compile(r"(?i)\b(men|women|males?|females?|adults?|child(?:ren)?|infants?|boys?|girls?|"
                          r"newborns?|adolescents?|paediatric|pediatric)\b|\b\d+\s*(?:-|–|to)\s*\d+\s*(?:y|yr|yrs|years?|mo|months?)\b|"
                          r"\bunder\s*\d+|\bover\s*\d+")
_HEADER_WORDS = re.compile(r"(?i)\b(test|result|value|units?|ref(?:erence)?|range|interval|normal|flag|"
                           r"previous|prior|last|current|date|collected|dose|how often|status|medicine|name)\b")
RANGE_HEADER = re.compile(r"(?i)\b(ref(?:erence)?|range|interval|normal|limits?)\b")


def is_date(text: str) -> bool:
    return bool(_DATE.fullmatch(text.strip())) or bool(_DATE.search(text) and len(text.strip()) <= 14)


def date_in(text: str | None) -> str | None:
    """The date printed inside a header or label ("Previous 06/10/2026", "11/20 morning")."""
    m = _DATE.search(text or "")
    return m.group(0) if m else None


EARLIER = re.compile(r"(?i)\b(previous|prior|last|earlier|old|before)\b")


def _header_like(text: str) -> bool:
    t = text.strip()
    # words, a date ("Previous 06/10/2026" too: its only digits are the date's), or a group
    return bool(t) and (not re.search(r"\d", _DATE.sub("", t)) or bool(_BAND_HEADER.search(t)))


def rows_from(page: dict[str, Any] | None, pieces: list[tuple[str, Box]]) -> list[Row]:
    """Every table row on the page, with its label (column 0), each cell re-read with Vision's
    characters, and the column headers it sits under. The header rows are the first run of
    rows that are mostly words or dates (not always row 0: a fax may start with an empty row;
    a date may span the columns of its own header row above "Result | Units"). A cell that
    spans columns or rows applies to every column or row it spans."""
    out: list[Row] = []
    for ti, table in enumerate((page or {}).get("tables") or []):
        grid: dict[int, dict[int, Cell]] = {}
        spans: list[tuple[int, int, int, int, Cell]] = []
        for c in table.get("cells") or []:
            try:
                box = tuple(float(v) for v in c.get("bbox") or (0, 0, 0, 0))
                r, col = int(c["row"]), int(c["col"])
                cell = Cell(_reread(str(c.get("text") or ""), box, pieces), box)  # type: ignore[arg-type]
                grid.setdefault(r, {})[col] = cell
                rs, cs = max(1, int(c.get("row_span") or 1)), max(1, int(c.get("col_span") or 1))
                if rs > 1 or cs > 1:
                    spans.append((r, col, rs, cs, cell))
            except (KeyError, TypeError, ValueError):
                continue
        for r, col, rs, cs, cell in spans:  # a spanning cell covers every column and row it spans
            for rr in range(r, r + rs):
                for cc in range(col, col + cs):
                    grid.setdefault(rr, {}).setdefault(cc, Cell(cell.text, cell.box))

        def header_row(r: int) -> bool:
            filled = [c for c in grid[r].values() if c.text]
            return len(filled) >= 1 and sum(_header_like(c.text) for c in filled) >= 0.6 * len(filled) and (
                len({c.text for c in filled}) >= 2 or any(is_date(c.text) for c in filled))

        def more_header(r: int) -> bool:
            """A further header row: every cell is header-like and one names a column kind or
            carries a date or a sex/age group (a data row of words, "Aspirin | daily", is not)."""
            filled = [c for c in grid[r].values() if c.text]
            return bool(filled) and all(_header_like(c.text) for c in filled) and any(
                date_in(c.text) or _BAND_HEADER.search(c.text) or _HEADER_WORDS.search(c.text) for c in filled)

        order = sorted(grid)
        heads: list[int] = []
        for r in order:
            if (header_row(r) if not heads else more_header(r)):
                heads.append(r)
            elif heads:
                break  # the header rows are one run at the top
            elif any(c.text for c in grid[r].values()):
                break  # data before any header: no header rows
        if heads and not any(len({c.text for c in grid[h].values() if c.text}) >= 2 for h in heads):
            heads = []  # a lone date line is not a header
        low = {col: c.text for h in heads for col, c in grid[h].items() if c.text}  # the last header row wins
        full: dict[int, str] = {}
        for h in heads:
            for col, c in grid[h].items():
                if c.text and c.text not in full.get(col, ""):
                    full[col] = f"{full.get(col, '')} {c.text}".strip()
        band = bool(low) and sum(bool(_BAND_HEADER.search(t)) for col, t in low.items() if col) >= 2
        for r in order:
            if r in heads or (heads and r < heads[0]):
                continue
            cols = grid[r]
            label = cols.get(0)
            if label is None or not label.text or not re.search(r"[A-Za-z]{2}", label.text) and not date_in(label.text):
                continue  # no label: today's line logic covers it
            cells = [Cell(c.text, c.box, low.get(col, ""), full.get(col, "")) for col, c in sorted(cols.items())
                     if col and c.text]
            if cells:
                out.append(Row(label.text, label.box, cells, ti, band))
    return out


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", re.sub(r"\([^)]*\)", " ", s.lower()))


def same_test(label: str, name: str) -> bool:
    """A row label names this test: the same lab-table entry, or most of the name's words."""
    from medika.db.labcatalog import lookup

    a, b = lookup(re.sub(r"\([^)]*\)", "", label).strip()), lookup(name)
    if a is not None and b is not None:
        return a.key == b.key
    want, have = set(_words(name)), set(_words(label))
    return bool(want) and len(want & have) >= max(1, round(0.6 * len(want)))


def find_row(rows: list[Row], name: str) -> Row | None:
    for r in rows:
        if not r.band and same_test(r.label, name):
            return r
    return None


def bind(rows: list[Row], name: str, value: str) -> tuple[Row | None, Cell | None]:
    """The row for this test that holds this value, and the value's cell; (None, None) when
    no row binds it (the caller then reads the page as before)."""
    for r in rows:
        if not r.band and same_test(r.label, name):
            c = value_cell(r, value)
            if c is not None:
                return r, c
    return None, None


def band_text(rows: list[Row], name: str) -> str | None:
    """'Men: 13.5-17.5 / Women: 12.0-15.5 / Children under 12: 11.5-14.5' from a separate band
    table whose row names this test."""
    for r in rows:
        if r.band and same_test(r.label, name):
            parts = [f"{c.header}: {c.text}" for c in r.cells if c.header and re.search(r"\d", c.text)]
            if parts:
                return " / ".join(parts)
    return None


def value_cell(row: Row, value: str) -> Cell | None:
    from medika.importers.clerk import _norm, value_in_text

    for c in row.cells:
        if RANGE_HEADER.search(c.header or "") and not date_in(c.header_all):
            continue  # a range cell never holds the result
        if value_in_text(value, _norm(c.text)):
            return c
    return None


def range_cell(row: Row) -> Cell | None:
    return next((c for c in row.cells if RANGE_HEADER.search(c.header or "")), None)


def row_date(row: Row, cell: Cell | None) -> str | None:
    """The printed date that belongs to this value: in its column's headers (spanning ones
    included), else in its row label; None when the table gives it none (the page's own date
    then applies, as today)."""
    if cell is not None:
        d = date_in(cell.header_all) or date_in(cell.header)
        if d:
            return d
    return date_in(row.label)


def earlier_column(cell: Cell | None) -> bool:
    """A "Previous" / "Prior" / "Last" column: real results, on its own date."""
    return cell is not None and bool(EARLIER.search(cell.header_all or cell.header or ""))


def describe(rows: list[Row]) -> str:
    """The page's table rows for the model, beside the picture."""
    if not rows:
        return ""
    lines = []
    for r in rows:
        cells = " | ".join(f"{c.header}: {c.text}" if c.header else c.text for c in r.cells)
        lines.append(f"- {r.label} | {cells}")
    return ("Table rows from the page's layout (row label | column header: cell). Use them to "
            "tell which value belongs to which test and which date or range column:\n" + "\n".join(lines))


def row_lines(rows: list[Row]) -> str:
    """Each row as one printed line, so a quote of a row is found on the page."""
    return "\n".join(" ".join([r.label, *(c.text for c in r.cells)]) for r in rows)
