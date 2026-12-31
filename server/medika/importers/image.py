"""Photos and pictures: JPG, PNG, HEIC/HEIF, TIFF, GIF, BMP, WebP.

Owner: importers. A photo is either a picture of paper (a lab report, a prescription, a
vaccine card), which is read like a scanned PDF, or a medical image or photo (an X-ray, a
rash), kept as an ``imaging`` record with a preview the doctor model can look at later.
Which one is decided by how much text Vision finds; the person can override it
(``ReviewRequest.treat_as``).

HEIC is converted with macOS's own ``sips`` (pillow-heif's wheels bundle x265, which is
GPL, so it is not used). EXIF orientation is applied before anything else.
"""

from __future__ import annotations

import asyncio
import logging
import re
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from medika.contracts import ModelClient, PatientHint
from medika.importers import labtext, ocr
from medika.importers.base import BaseImporter, ImportProblem, JobContext, commit_drafts
from medika.importers.common import Draft, hint
from medika.importers.pdf import DocText, ingest_text

log = logging.getLogger(__name__)

IMAGE_MAGIC = (
    (b"\xff\xd8\xff", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"GIF8", "gif"), (b"BM", "bmp"),
    (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"),
)
HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif")
DOC_MIN_CHARS = 120  # this much readable text (and enough lines) = a picture of paper
DOC_MIN_LINES = 5
def _readable(lines: list[str]) -> bool:
    """A photo with readable text is a document, whatever is on it (a handwritten log, a
    card, a label): at least three lines of two or more words. Text burned into a scan is
    short markers ("R", "DOE^JOHN", "120 kV")."""
    def wordy(ln: str) -> bool:
        words = re.findall(r"[A-Za-z]{2,}", ln)
        return len(words) >= 2 or (any(len(w) >= 4 for w in words) and len(re.findall(r"[A-Za-z0-9]+", ln)) >= 3)

    return sum(wordy(ln) for ln in lines) >= 3

MAX_PIXELS = 120_000_000
HEIC_TIMEOUT = 90  # seconds; a healthy decode takes under one


def image_kind(head: bytes) -> str | None:
    for magic, kind in IMAGE_MAGIC:
        if head.startswith(magic):
            return kind
    if head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS:
        return "heic"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def load_image(path: Path, workdir: Path, cancel=None):
    """Open any supported picture as an upright RGB PIL image."""
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with open(path, "rb") as f:
        kind = image_kind(f.read(16))
    src = path
    if kind == "heic":
        # macOS's own decoder, in a separate process so a stalled decoder can be timed out
        # (HEIC goes through the system's HEVC service, which can stop answering; an
        # in-process ImageIO call would hang the import with no way to stop it).
        out = workdir / "converted.jpg"
        sips = shutil.which("sips") or "/usr/bin/sips"
        try:
            _convert(sips, path, out, cancel)
        except subprocess.TimeoutExpired as exc:
            raise ImportProblem("Your Mac's photo decoder did not answer, so MEDIKA could not open this "
                                "HEIC photo just now. Try again in a little while, or save it as a JPEG.") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise ImportProblem("We could not read this photo; try a clearer one, or save it as a JPEG.") from exc
        src = out
    try:
        img = Image.open(src)
        img.load()
    except Image.DecompressionBombError as exc:
        raise ImportProblem("This picture is too large for MEDIKA to open.") from exc
    except Exception as exc:
        raise ImportProblem("We could not read this photo; try a clearer one.") from exc
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img


def _convert(sips: str, path: Path, out: Path, cancel) -> None:
    """Run sips, stopping it at once when the person presses Stop (``cancel`` is the job's
    threading.Event) or when it takes longer than HEIC_TIMEOUT."""
    import time

    from medika.importers.base import Cancelled

    proc = subprocess.Popen([sips, "-s", "format", "jpeg", str(path), "--out", str(out)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + HEIC_TIMEOUT
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if time.monotonic() > end:
                raise subprocess.TimeoutExpired(cmd="sips", timeout=HEIC_TIMEOUT)
            time.sleep(0.1)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(5)
    if proc.returncode != 0 or not out.exists():
        raise subprocess.CalledProcessError(proc.returncode or 1, "sips")


def preview_png(img, max_side: int = 1600) -> bytes:
    im = img.copy()
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def looks_grayscale(img) -> bool:
    if img.mode == "L":
        return True
    import numpy as np

    a = np.asarray(img.convert("RGB").resize((64, 64)), dtype=np.int16)
    return float((a.max(axis=2) - a.min(axis=2)).mean()) < 12


class ImageImporter(BaseImporter):
    name = "image"
    source = "image"

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            return 0.0
        try:
            with open(path, "rb") as f:
                head = f.read(16)
        except OSError:
            return 0.0
        return 0.9 if image_kind(head) else 0.0

    def identify(self, path: Path, cancel=None) -> PatientHint | None:
        # beside the job's own staged copy (under MEDIKA_HOME/run/imports), never the system temp
        # the same upright read as who_is_on: a page photographed sideways read column-wise
        # gives "Patient   Date of birth   Sex" and a label taken for a name (web, 90° photos)
        with tempfile.TemporaryDirectory(prefix="img-", dir=path.parent) as td:
            hint_, has_text = who_is_on(path, workdir=Path(td), cancel=cancel)
        return hint_ if has_text else None

    async def run(self, ctx: JobContext) -> None:
        await asyncio.to_thread(self._run, ctx)

    def _run(self, ctx: JobContext) -> None:
        ctx.progress(0.05, "Opening the photo…", force=True)
        workdir = Path(tempfile.mkdtemp(prefix="medika-img-", dir=_scratch(ctx)))
        try:
            img = load_image(ctx.path, workdir, ctx.cancel_event)
            if ctx.file_id:
                ctx.vault.set_file_preview(ctx.file_id, preview_png(img))
            ctx.progress(0.2, "Looking at the photo…", force=True)
            res = ocr.OcrResult()
            if ocr.available():
                flat = ocr.flatten_page(img) if ctx.treat_as != "imaging" else img
                res = ocr.recognise(flat)
                quarter = round(res.text_angle / 90) * 90 % 360
                if ctx.treat_as != "imaging" and quarter:
                    # The text runs sideways or upside down (a page photographed turned): turn
                    # the photo so the text reads left to right, then read it again.
                    turned = img.rotate(-quarter, expand=True)
                    r2 = ocr.recognise(ocr.flatten_page(turned))
                    if (len(r2.lines) >= len(res.lines) and r2.chars >= 0.8 * res.chars
                            and ((r2.chars >= DOC_MIN_CHARS and len(r2.lines) >= DOC_MIN_LINES)
                                 or _readable(r2.lines))):
                        # kept only when turned it reads as a document; a scan with a sideways
                        # label stays as it was
                        res, img, ctx.rotate = r2, turned, (-quarter) % 360
                        if ctx.file_id:
                            ctx.vault.set_file_preview(ctx.file_id, preview_png(img))
            as_doc = ctx.treat_as == "document" or (
                ctx.treat_as != "imaging" and ((res.chars >= DOC_MIN_CHARS and len(res.lines) >= DOC_MIN_LINES)
                                               or _readable(res.lines)))
            name = ctx.label or ctx.path.name
            if as_doc:
                ctx.progress(0.5, "Reading the photo…", force=True)
                ingest_text(ctx, DocText(text=res.text, ocr_used=True, pages=1, ocr_confidence=res.confidence),
                            file_id=ctx.file_id, fallback_title="Photo of a document", photo=True)
                if not res.text.strip():
                    ctx.note = ("The text reader could not read the writing in this photo. MEDIKA will look at "
                                "the picture itself; if nothing comes of it, try a clearer photo, flat and in good light.")
                return
            gray = looks_grayscale(img)
            title = "X-ray or scan" if gray else "Photo"
            ctx.title = title
            detail = {"width": img.width, "height": img.height, "text_found": res.chars or None,
                      "grayscale": gray, "original_name": name}
            if ctx.file_id:
                ctx.vault.set_file_text(ctx.file_id, res.text) if res.text.strip() else None
            commit_drafts(ctx, [Draft(
                kind="imaging", title=title, status="completed", file_id=ctx.file_id,
                occurred_at=_exif_date(ctx.path),
                summary=None, detail=detail, search_text=res.text[:5000] or None,
                key=f"imaging|file|{ctx.file_id}" if ctx.file_id else f"imaging|{name}",
            )], file_id=ctx.file_id)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def read_with_model(self, ctx: JobContext, client: ModelClient) -> bool:
        from medika.importers import clerk

        return await clerk.read_document(ctx, client)


def _scratch(ctx: JobContext) -> str | None:
    home = getattr(ctx.vault, "home", None)
    if home is None:
        return None
    d = Path(home) / "run" / "imports"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return str(d)


def _exif_date(path: Path) -> str | None:
    from PIL import Image

    from medika.importers.common import parse_when, plausible

    try:
        with Image.open(path) as im:
            exif = im.getexif()
            raw = exif.get(0x0132) or exif.get_ifd(0x8769).get(0x9003)
    except Exception:
        return None
    if not raw:
        return None
    s = str(raw).strip()
    # "2026:11:02 09:15:00" -> "2026-11-02 09:15:00"
    if len(s) >= 19 and s[4] == ":" and s[7] == ":":
        s = s[:4] + "-" + s[5:7] + "-" + s[8:10] + "T" + s[11:19]
    return plausible(parse_when(s))


__all__ = ["ImageImporter", "hint"]


def inspect_page(img):
    """One fast text pass. Return the same orientation to the model.

    Decoding and OCR errors must reach chat so it can stop instead of
    answering from an unrelated profile. A real photo without document
    text is a different result.
    """
    if not ocr.available():
        raise ImportProblem("The on-device text reader is unavailable.")
    res = ocr.recognise(ocr.flatten_page(img))
    quarter = round(res.text_angle / 90) * 90 % 360
    if quarter:
        turned = img.rotate(-quarter, expand=True)
        second = ocr.recognise(ocr.flatten_page(turned))
        if len(second.lines) >= len(res.lines) and second.chars >= 0.8 * res.chars:
            img, res = turned, second
    has_text = (res.chars >= DOC_MIN_CHARS and len(res.lines) >= DOC_MIN_LINES) or _readable(res.lines)
    if not has_text:
        return img, None, ""
    return img, labtext.patient_hint(labtext.parse_report(res.text)), res.text


def who_is_on(image: bytes | str | Path, *, workdir: Path | None = None,
              cancel=None) -> tuple[PatientHint | None, bool]:
    """Best-effort identity hint for the import queue. Chat calls
    inspect_page directly so a decoder failure is never treated as a photo."""
    try:
        with tempfile.TemporaryDirectory(prefix="medika-who-", dir=workdir) as tmp:
            if isinstance(image, (bytes, bytearray)):
                src = Path(tmp) / "picture"
                src.write_bytes(bytes(image))
            else:
                src = Path(image)
            img = load_image(src, Path(tmp), cancel)
            _, patient, text = inspect_page(img)
            return patient, bool(text)
    except Exception:
        log.info("could not read who the picture names")
        return None, False
