"""In-memory raster pages for import and viewing. No active PDF in the web view.

PDFium cannot be used concurrently, even across different documents. Every native
call (including disposal) shares one lock. Return independent pixels so OCR, PNG
compression and a human waiting on another page never hold that lock.
"""
from __future__ import annotations

import io
import math
import threading
from collections import Counter
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from medika.errors import BadRequest
from medika.importers.base import NeedsPassword

if TYPE_CHECKING:
    from PIL import Image

_LOCK = threading.RLock()
_MAX_SIDE = 3200
Box = tuple[float, float, float, float]


def _find_line(page, bitmap, text, line: str) -> Box | None:
    """Only mark a unique literal match, in the coordinate system of these pixels."""
    if not 5 <= len(line) <= 400 or "\0" in line:
        return None
    with closing(text.search(line, match_whole_word=True)) as matches:
        found = matches.get_next()
        if not found or matches.get_next() or not 1 <= (n := text.count_rects(*found)) <= 40:
            return None
        transform = bitmap.get_posconv(page)
        points = []
        for index in range(n):
            left, bottom, right, top = text.get_rect(index)
            points.extend([transform.to_bitmap(left, bottom), transform.to_bitmap(right, top)])
        xs, ys = zip(*points)
        x, y = max(0, min(xs)), max(0, min(ys))
        w, h = min(bitmap.width, max(xs)) - x, min(bitmap.height, max(ys)) - y
        if w <= 0 or h <= 0 or w * h > 0.15 * bitmap.width * bitmap.height:
            return None
        return (x / bitmap.width, y / bitmap.height, w / bitmap.width, h / bitmap.height)


class Pages:
    def __init__(self, doc: Any):
        self._doc = doc
        self.count = len(doc)

    def render(self, index: int, *, width: int | None = None, scale: float = 3,
               max_side: int = _MAX_SIDE, line: str = "") -> tuple[Image.Image, Box | None]:
        image, marks = self.render_lines(index, [line] if line else [], width=width, scale=scale, max_side=max_side)
        return image, marks[0] if marks else None

    def render_lines(self, index: int, lines: list[str], *, width: int | None = None, scale: float = 3,
                     max_side: int = _MAX_SIDE) -> tuple[Image.Image, list[Box | None]]:
        """Share one bounded render and text layer across all the lab rows on a page."""
        if not 0 <= index < self.count:
            raise BadRequest("That page is outside this PDF.", code="page_range")
        with _LOCK, closing(self._doc[index]) as page:
            w, h = page.get_size()
            if not all(math.isfinite(v) and v > 0 for v in (w, h)):
                raise BadRequest("This page has no readable size.")
            # Never allocate from unbounded aspect ratios or media boxes.
            zoom = min(width / w if width else scale, min(max_side, _MAX_SIDE) / max(w, h))
            with closing(page.render(scale=zoom)) as bitmap:
                marks: list[Box | None] = [None] * len(lines)
                if lines:
                    # A single printed row may contain both current and past results.
                    # Never assign its location arbitrarily to one of them.
                    labels = [" ".join(line.split()) for line in lines]
                    counts = Counter(label.casefold() for label in labels)
                    with suppress(Exception), closing(page.get_textpage()) as text:
                        for i, label in enumerate(labels):
                            if label and counts[label.casefold()] == 1:
                                with suppress(Exception):  # no match must not hide the original
                                    marks[i] = _find_line(page, bitmap, text, label)
                return bitmap.to_pil().convert("RGB"), marks


@contextmanager
def document(src: Path | bytes, password: str | None = None) -> Iterator[Pages]:
    import pypdfium2 as pdfium

    with _LOCK:
        try:
            doc = pdfium.PdfDocument(bytes(src) if isinstance(src, (bytes, bytearray)) else str(src),
                                     password=password)
        except pdfium.PdfiumError as exc:
            if exc.err_code == pdfium.raw.FPDF_ERR_PASSWORD:
                if password:
                    raise NeedsPassword("That password did not open the PDF. Please try again.") from None
                raise NeedsPassword() from None
            raise BadRequest("MEDIKA could not open this PDF.") from None
        try:
            pages = Pages(doc)
        except BaseException:
            doc.close()
            raise
    try:
        yield pages
    finally:
        with _LOCK:
            doc.close()


def render_png(data: bytes, number: int, password: str | None, line: str) -> tuple[bytes, int, Box | None]:
    png, count, marks = render_png_lines(data, number, password, [line] if line else [])
    return png, count, marks[0] if marks else None


def render_png_lines(data: bytes, number: int, password: str | None,
                     lines: list[str]) -> tuple[bytes, int, list[Box | None]]:
    if b"%PDF-" not in data[:1024] or data.startswith(b"PK\x03\x04"):
        raise BadRequest("This file is not a PDF.")
    try:
        with document(data, password) as pages:
            image, marks = pages.render_lines(number - 1, lines, width=1700)
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return buf.getvalue(), pages.count, marks
    except (NeedsPassword, BadRequest):
        raise
    except Exception:
        raise BadRequest("MEDIKA could not display this page. You can still save the original.") from None
