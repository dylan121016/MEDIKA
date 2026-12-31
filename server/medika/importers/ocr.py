"""On-device OCR with macOS Vision (``VNRecognizeTextRequest``) through PyObjC.

Owner: importers. Nothing leaves the Mac. The first call in a process can take a while
(the system loads its text models once); later calls take tens of milliseconds per page.

Lines are rebuilt from Vision's boxes, with three spaces wherever there is a wide gap, so
a photographed or scanned lab table reads like a PDF's layout text and the same row
parsers work on both (``labtext.py``).
"""

from __future__ import annotations

import io
import math
import sys
from dataclasses import dataclass, field
from statistics import median
from typing import Any

MAX_SIDE = 4000


@dataclass
class OcrResult:
    lines: list[str] = field(default_factory=list)
    text_angle: float = 0.0  # which way the text runs, degrees (90 = bottom to top)
    confidence: float = 0.0  # mean over recognised pieces, 0..1
    pieces: int = 0

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def chars(self) -> int:
        return sum(len(line.replace(" ", "")) for line in self.lines)


def available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision  # noqa: F401
    except Exception:
        return False
    return True


def _png(img: Any) -> bytes:
    if max(img.size) > MAX_SIDE:
        img = img.copy()
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _handler(img: Any):
    import Vision
    from Foundation import NSData

    data = _png(img)
    return Vision.VNImageRequestHandler.alloc().initWithData_options_(
        NSData.dataWithBytes_length_(data, len(data)), None)


def flatten_page(img: Any) -> Any:
    """Find the sheet of paper in a photo and straighten it (Vision document segmentation,
    then a perspective warp), the way the Notes app scans a page. Returns the image unchanged
    when no clear page is found."""
    if not available():
        return img
    import objc
    import Vision
    from PIL import Image

    with objc.autorelease_pool():
        req = Vision.VNDetectDocumentSegmentationRequest.alloc().init()
        ok = _handler(img).performRequests_error_([req], None)
        if isinstance(ok, tuple):
            ok = ok[0]
        res = list(req.results() or []) if ok else []
        if not res:
            return img
        o = res[0]
        if float(o.confidence()) < 0.5:
            return img
        W, H = img.size
        def pt(p):  # Vision: normalised, origin bottom-left
            return (p.x * W, (1 - p.y) * H)
        tl, tr, br, bl = pt(o.topLeft()), pt(o.topRight()), pt(o.bottomRight()), pt(o.bottomLeft())
    import math

    width = int(max(math.dist(tl, tr), math.dist(bl, br)))
    height = int(max(math.dist(tl, bl), math.dist(tr, br)))
    if width * height < 0.2 * W * H or width < 200 or height < 200:
        return img
    quad = (*tl, *bl, *br, *tr)
    return img.transform((width, height), Image.QUAD, quad, Image.BICUBIC)


def recognise(img: Any, *, languages: list[str] | None = None) -> OcrResult:
    """OCR a PIL image. Returns rebuilt lines (top to bottom), corrected for skew."""
    if not available():
        return OcrResult()
    import objc
    import Vision

    W, H = img.size
    pieces: list[tuple[str, float, float, float, float, float]] = []  # text, conf, x, y, w, h
    angles: list[float] = []
    with objc.autorelease_pool():
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)  # accurate
        req.setUsesLanguageCorrection_(False)  # keep numbers and units exactly as printed
        if languages:
            req.setRecognitionLanguages_(languages)
        ok = _handler(img).performRequests_error_([req], None)
        if isinstance(ok, tuple):
            ok = ok[0]
        if not ok:
            return OcrResult()
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            c = cands[0]
            bb = obs.boundingBox()
            pieces.append((str(c.string()), float(c.confidence()), bb.origin.x, bb.origin.y,
                           bb.size.width, bb.size.height))
            tl, tr = obs.topLeft(), obs.topRight()
            dx, dy = (tr.x - tl.x) * W, (tr.y - tl.y) * H
            if math.hypot(dx, dy) > 60:  # long pieces give a reliable direction
                angles.append(math.atan2(dy, dx))
    direction = median(angles) if len(angles) >= 3 else 0.0
    tilt = direction if abs(direction) < 0.4 else 0.0  # small tilts are undone when rebuilding lines
    res = _rebuild(pieces, tilt, W, H)
    res.text_angle = math.degrees(direction)
    return res


def text_boxes(img: Any) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Vision's text pieces with their boxes, normalised [x, y, w, h] with a top-left origin
    (the page reader's convention), for re-reading table cells with Vision's characters."""
    if not available():
        return []
    import objc
    import Vision

    out: list[tuple[str, tuple[float, float, float, float]]] = []
    with objc.autorelease_pool():
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)
        req.setUsesLanguageCorrection_(False)
        ok = _handler(img).performRequests_error_([req], None)
        if isinstance(ok, tuple):
            ok = ok[0]
        if not ok:
            return []
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            bb = obs.boundingBox()
            x, y, w, h = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
            out.append((str(cands[0].string()), (float(x), float(1.0 - y - h), float(w), float(h))))
    return out


def _rebuild(pieces: list[tuple[str, float, float, float, float, float]], angle: float = 0.0,
             W: float = 1.0, H: float = 1.0) -> OcrResult:
    if not pieces:
        return OcrResult()
    if abs(angle) > 0.002:
        # Undo the page's tilt so a table row's cells share a line again: rotate each box's
        # position (in pixels) by -angle about the image centre, then back to 0..1.
        ca, sa = math.cos(-angle), math.sin(-angle)
        out = []
        for text, conf, x, y, w, h in pieces:
            cx, cy = (x + w / 2) * W - W / 2, (y + h / 2) * H - H / 2
            rx, ry = cx * ca - cy * sa, cx * sa + cy * ca
            out.append((text, conf, (rx + W / 2) / W - w / 2, (ry + H / 2) / H - h / 2, w, h))
        pieces = out
    heights = [p[5] for p in pieces if p[5] > 0]
    mh = median(heights) if heights else 0.01
    # Vision's origin is bottom-left: sort by the centre line from the top.
    items = sorted(pieces, key=lambda p: (-(p[3] + p[5] / 2), p[2]))
    rows: list[list[tuple[str, float, float, float, float, float]]] = []
    centers: list[float] = []
    for p in items:
        yc = p[3] + p[5] / 2
        if rows and abs(centers[-1] - yc) < 0.55 * mh:
            rows[-1].append(p)
            centers[-1] = (centers[-1] * (len(rows[-1]) - 1) + yc) / len(rows[-1])
        else:
            rows.append([p])
            centers.append(yc)
    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda p: p[2])
        out = ""
        prev_end = None
        for text, _conf, x, _y, w, _h in row:
            if prev_end is None:
                out = text
            else:
                gap = x - prev_end
                char_w = max(w / max(len(text), 1), 1e-4)
                out += "   " if gap > 1.6 * char_w else " "
                out += text
            prev_end = x + w
        lines.append(out)
    from medika.importers.common import latin_lookalikes

    lines = latin_lookalikes("\n".join(lines)).split("\n")  # "ТРО" from Vision -> "TPO"
    conf = sum(p[1] for p in pieces) / len(pieces)
    return OcrResult(lines=lines, confidence=conf, pieces=len(pieces))
