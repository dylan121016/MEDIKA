"""Who a picture attached in chat names, before the model sees it (QA, final build).

A phone photo attached with "+" travels as a picture, not an import, so it never passed the
whose-page check: a neighbour's thyroid page was explained as the asker's own. Every picture
attached to a question is read here with importers' fast text pass (the same text reader the
Add page uses, under a second, no model); the name and birth date it prints go through the
same ``page_owner.decide`` as imports.

``PageRead.has_text`` is False for a picture with no document text (a rash, a pill): those go
on exactly as before.
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from medika.contracts import PatientHint

log = logging.getLogger(__name__)


@dataclass
class PageRead:
    hint: PatientHint | None = None
    has_text: bool = False
    text: str = ""
    rows: list = field(default_factory=list)  # importers' LabRow, when the page has results
    # The model's read of the name, asked only when the text reader found none:
    # "found" | "none" | "failed" | None (not asked yet).
    model_status: str | None = None
    model_hint: PatientHint | None = None
    failed: bool = False
    preview: bytes | None = field(default=None, repr=False)


def read_picture(data: bytes, name: str = "page.jpg") -> PageRead:
    """Decode, orient and check the picture once. An unreadable upload and
    a non-document photo must not take the same route through chat."""
    from medika.importers import image, labtext

    try:
        with tempfile.TemporaryDirectory(prefix="medika-pic-") as folder:
            path = Path(folder) / "picture"
            path.write_bytes(data)
            original = image.load_image(path, Path(folder))
            upright, patient, text = image.inspect_page(original)
            # Always send a decodable image. Keep only this turn's copy.
            png = image.preview_png(upright)
        try:
            rows = labtext.parse_rows(text) if text else []
        except Exception:
            rows = []
        return PageRead(hint=patient, has_text=bool(text), text=text, rows=rows, preview=png)
    except Exception as exc:
        log.warning("could not verify the attached picture (%s)", type(exc).__name__)
        return PageRead(failed=True)


# ---------------------------------------------------------------- the model's read of the name
# When the text reader finds document text but no name (a dark photo, a page set out in an
# unusual way), the model is asked one small question about the picture before anything else
# (QA on 0ad5c65: the model then wrote about "results for Rafael Domingues" with a care card
# under a line that said the page had no name).

NAME_SYSTEM = """You read the header of a medical page in a photo. Report only what is printed on the page: the patient's name, date of birth and sex. Do not guess, and do not use names of doctors, clinics or laboratories. Use null for anything not printed. Reply with JSON only."""

NAME_SCHEMA = {
    "type": "object",
    "properties": {
        "patient_name": {"type": ["string", "null"]},
        "birth_date": {"type": ["string", "null"]},
        "sex": {"type": ["string", "null"]},
    },
    "required": ["patient_name", "birth_date", "sex"],
}
NAME_TIMEOUT = 30.0


def model_image(data: bytes, name: str = "page.jpg") -> bytes | None:
    """The picture as an upright PNG the model can read (HEIC decoded, EXIF applied)."""
    try:
        from medika.importers import image

        with tempfile.TemporaryDirectory(prefix="medika-pic-") as wd:
            src = Path(wd) / (Path(name).name or "page.jpg")
            src.write_bytes(data)
            return image.preview_png(image.load_image(src, Path(wd)))
    except Exception:
        log.exception("could not prepare the attached picture for the model")
        return None


async def model_read_name(client, png: bytes | None) -> tuple[str, PatientHint | None]:
    """("found", hint), ("none", None) when the model sees no name or birth date either, or
    ("failed", None). Never raises."""
    import asyncio

    from medika.brain.card import extract_json
    from medika.contracts import ChatMessage

    if png is None:
        return "failed", None
    try:
        result = await asyncio.wait_for(client.chat(
            [ChatMessage(role="system", content=NAME_SYSTEM),
             ChatMessage(role="user", content="What patient name, date of birth and sex are printed on this page?")],
            json_schema=NAME_SCHEMA, thinking=False, max_tokens=400, temperature=0.0, images=[png]),
            timeout=NAME_TIMEOUT)
        data = extract_json(result.content)
    except Exception:
        log.warning("the model could not read the page's name", exc_info=True)
        return "failed", None
    if not isinstance(data, dict):
        return "failed", None
    try:
        from medika.importers.common import hint

        found = hint(data.get("patient_name") or None, data.get("birth_date") or None, data.get("sex") or None)
    except Exception:
        return "failed", None
    return ("found", found) if found is not None else ("none", None)
