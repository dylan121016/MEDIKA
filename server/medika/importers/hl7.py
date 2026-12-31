"""One exported HL7 v2 ORU^R01 with final lab observations.

No listener, acknowledgements or changes to existing records. Reject a
partial, revised or multi-patient message in full. NTEs and administrative
fields stay in the encrypted original, out of the chart and Ask index.
Field definitions: HL7 2.5.1 chapters 2, 2A, 3, 7 (see docs/importing.md).
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from medika.contracts import PatientHint
from medika.db import labcatalog
from medika.importers import labcsv
from medika.importers.base import ImportProblem, MixedPatients
from medika.importers.common import Draft, hint

EXTENSIONS = {".hl7", ".hl7v2", ".er7", ".oru"}
_HEADER = re.compile(rb"^(?:\xef\xbb\xbf)?[\r\n \t\x0b]*(?:MSH|BHS|FHS)[^a-zA-Z0-9\s]")
_ESCAPES = {"F": "|", "S": "^", "T": "&", "E": "\\", "R": "~"}
_SINGLE = "Use one HL7 ORU^R01 message for one person per file."
_FINAL = ("Use a report with final results only. Preliminary, corrected, deleted or canceled results "
          "can’t be merged safely. Check the latest report with the lab.")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


def matches(path: Path, head: bytes | None = None) -> bool:
    if path.suffix.lower() in EXTENSIONS:
        return True
    if head is None:
        with path.open("rb") as f:
            head = f.read(4096)
    return bool(_HEADER.match(head))


def _at(parts: list[str], n: int) -> str:
    return parts[n].strip() if len(parts) > n else ""


def _text(raw: str, line: int) -> str:
    if raw == '""':
        return ""
    if re.search(r"[\x00-\x1f\x7f\u2028-\u202e\u2066-\u2069]", raw):
        raise ImportProblem(f"Check the text on line {line}.")
    # Split components before decoding separators. Never interpret arbitrary
    # binary, formatting commands, custom character sets or local escapes.
    if "\\" in re.sub(r"\\[FSTER]\\", "", raw):
        raise ImportProblem(f"Line {line} contains an unsupported HL7 escape.")
    return re.sub(r"\\([FSTER])\\", lambda m: _ESCAPES[m[1]], raw.strip())


def _date(raw: str, line: int) -> str:
    if not raw:
        return ""
    m = re.fullmatch(r"([0-9]{8})((?:[0-9]{2}){0,3})(\.[0-9]{1,4})?([+-][0-9]{4})?", raw)
    if not m or (m[3] and len(m[2]) != 6):
        raise ImportProblem(f"Check the date on line {line}. MEDIKA needs a full year, month and day.")
    try:
        day = datetime.strptime(m[1], "%Y%m%d").date().isoformat()
        time, zone = m[2], m[4] or ""
        if zone and (int(zone[1:3]) > 23 or int(zone[3:]) > 59):
            raise ValueError
        if not time:
            return day
        stamp = day + "T" + ":".join(time[i:i+2] for i in range(0, len(time), 2))
        return datetime.fromisoformat(stamp + (m[3] or "") + zone).isoformat()
    except ValueError:
        raise ImportProblem(f"Check the date or time on line {line}.") from None


def _patient(fields: list[str], line: int) -> PatientHint | None:
    parts = _at(fields, 5).split("~")[0].split("^")
    name = " ".join(_text(_at(parts, n).split("&")[0], line) for n in (1, 2, 0)).strip()
    birth = _date(_at(fields, 7), line)[:10]
    return hint(name, birth, _at(fields, 8))


def _value(kind: str, raw: str, line: int) -> str:
    if "~" in raw or "&" in raw:
        raise ImportProblem(f"Line {line} has more than one value. Use a report with a single value per result.")
    if kind == "NM" and _NUMBER.fullmatch(raw):
        return raw
    if kind == "SN":
        sn = raw.split("^")
        if (len(sn) <= 4 and not any(sn[2:]) and _at(sn, 0) in {"", "=", "<", ">", "<=", ">="}
                and _NUMBER.fullmatch(_at(sn, 1))):
            op = _at(sn, 0)
            return ("" if op == "=" else op) + _at(sn, 1)
    if kind == "ST" and "^" not in raw:
        return _text(raw, line)
    if kind in {"CE", "CWE"}:
        # A code alone might be a concept ID, not a measured number.
        label = _text(_at(raw.split("^"), 1), line)
        if label and not _NUMBER.fullmatch(label):
            return label
    raise ImportProblem(f"Line {line} needs a single numeric, text or named coded result. Try the lab’s PDF or CSV.")


def _observation(obx: list[str], line: int, collected: str) -> Draft:
    if _at(obx, 11) != "F":
        raise ImportProblem(_FINAL)
    if any("~" in _at(obx, n) for n in (3, 6, 7, 14)):
        raise ImportProblem(f"Check the repeated fields on line {line}.")
    ident = _at(obx, 3).split("^")
    title = _text(_at(ident, 1) or _at(ident, 4), line)
    codes = {_at(ident, i) for i in (0, 3) if _at(ident, i+2).upper() in {"LN", "LOINC"}}
    if len(codes) > 1:
        raise ImportProblem(f"Conflicting LOINC codes on line {line}.")
    code = next(iter(codes), "")
    if not title and code:
        info = labcatalog.lookup(code=code)
        title = info.name if info else ""
    units = _at(obx, 6).split("^")
    printed = _at(obx, 14)
    row = {
        "test": title, "loinc": code, "value": _value(_at(obx, 2), _at(obx, 5), line),
        "date": _date(printed, line) if printed else collected,
        "unit": _text(_at(units, 0) or _at(units, 1), line),
        "range": _text(_at(obx, 7), line), "flag": _text(_at(obx, 8), line),
    }
    return labcsv.draft_result(row, line, hl7=True)


def read(path: Path) -> labcsv.Table:
    if path.stat().st_size > labcsv.MAX_BYTES:
        raise ImportProblem("Use one HL7 message under 4 MB with up to 1,000 results.")
    try:
        text = path.read_bytes().decode("utf-8-sig").strip(" \t\r\n")
    except UnicodeDecodeError:
        raise ImportProblem("Export the HL7 report as UTF-8 or ASCII.") from None
    if text.startswith("\x0b") and text.endswith("\x1c"):
        text = text[1:-1].strip("\r\n")
    if not text.startswith("MSH|^~\\&|") or "\x0b" in text or "\x1c" in text or "\x00" in text:
        raise ImportProblem(_SINGLE + " Use the standard field separators.")
    patient, rows = None, []
    seen_pid = False
    collected = None
    for line, segment in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if not segment:
            continue
        if len(segment) > 65_536 or not re.match(r"^[A-Z][A-Z0-9]{2}\|", segment):
            raise ImportProblem(f"Check the HL7 segment on line {line}.")
        fields = segment.split("|")
        kind = fields[0]
        if kind == "MSH":
            # The field separator itself counts as MSH-1.
            if line != 1:
                raise MixedPatients()
            if _at(fields, 8).split("^")[:2] != ["ORU", "R01"]:
                raise ImportProblem(_SINGLE)
            if _at(fields, 17).upper() not in {"", "ASCII", "UNICODE UTF-8", "UTF-8"}:
                raise ImportProblem("Export the HL7 report as UTF-8 or ASCII.")
        elif kind == "PID":
            if seen_pid:
                raise MixedPatients()
            if collected is not None:
                raise ImportProblem(_SINGLE)
            seen_pid, patient = True, _patient(fields, line)
        elif kind == "ORC":
            if _at(fields, 1) not in {"RE", "SC", ""} or _at(fields, 5) not in {"", "CM"}:
                raise ImportProblem(_FINAL)
            collected = None
        elif kind == "OBR":
            if not seen_pid:
                raise ImportProblem(_SINGLE)
            if _at(fields, 25) not in {"", "F"}:
                raise ImportProblem(_FINAL)
            collected = _date(_at(fields, 7), line)
        elif kind == "OBX":
            if collected is None:
                raise ImportProblem(_SINGLE)
            if len(rows) >= labcsv.MAX_ROWS:
                raise ImportProblem("Use one HL7 file with up to 1,000 results.")
            rows.append(_observation(fields, line, collected))
        elif kind in {"BHS", "FHS", "FTS", "BTS", "DSC", "MSA", "MRG"}:
            raise ImportProblem(_SINGLE)
    if not rows:
        raise ImportProblem("This HL7 message has no final lab results.")
    return labcsv.Table(patient, rows)
