"""One test per row from a portal or spreadsheet. Parse in full before writing.

Only a table with named test and result columns qualifies. Dates are never
guessed from the computer's locale. All rows wait for the owner's review.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import datetime

from medika.contracts import PatientHint
from medika.db import labcatalog
from medika.importers.base import ImportProblem, JobContext, MixedPatients, commit_drafts
from medika.importers.common import Draft, fact_key, hint, interp_flag, plausible

EXTENSIONS = (".csv", ".tsv")
MAX_ROWS = 1_000
MAX_BYTES = 4 * 1024**2

# Deliberately no bare "Name" or "ID". Both often refer to something else.
_COLUMNS = {
    "test": ("test", "test name", "component", "component name", "analyte", "lab test",
             "lab name", "observation", "observation name", "measurement", "marker"),
    "value": ("value", "result", "test result", "result value", "test value", "measurement value"),
    "date": ("date", "collected", "collection date", "collected at", "specimen date",
             "sample date", "date collected", "test date", "result date", "datetime", "date time"),
    "unit": ("unit", "units", "unit of measure", "result units", "measurement unit"),
    "low": ("low", "ref low", "reference low", "reference range low", "normal low", "lower limit"),
    "high": ("high", "ref high", "reference high", "reference range high", "normal high", "upper limit"),
    "range": ("reference range", "ref range", "normal range", "reference interval", "range"),
    "flag": ("flag", "interpretation", "abnormal flag", "result flag"),
    "source_status": ("source status", "result status", "observation status", "status"),
    "loinc": ("loinc", "loinc code", "loinc number"),
    "provider": ("provider", "facility", "laboratory", "lab", "performing lab", "organization"),
    "person": ("patient", "patient name", "patient full name", "full name"),
    "person_id": ("patient id", "patient identifier", "medical record number", "mrn"),
    "birth": ("birth date", "birthdate", "date of birth", "patient dob", "dob"),
}
_NAMES = {name.replace(" ", ""): key for key, names in _COLUMNS.items() for name in names}
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", re.I)
_INTERVAL = re.compile(r"([+-]?\d*\.?\d+)\s*(?:-|–|—|to)\s*([+-]?\d*\.?\d+)", re.I)


@dataclass
class Table:
    patient: PatientHint | None
    rows: list[Draft]


def _number(raw: str, line: int) -> float | None:
    # 1,300 could be either 1.3 or 1300. Keep it as printed and require a check.
    if re.fullmatch(r"[+-]?\d+,\d{1,2}", raw):
        raw = raw.replace(",", ".")
    if not _NUMBER.fullmatch(raw):
        return None
    n = float(raw)
    if not math.isfinite(n) or (n == 0 and re.search("[1-9]", raw.lower().split("e")[0])):
        raise ImportProblem(f"Row {line} has a number outside the supported range.")
    return n


def _date(raw: str, line: int) -> str | None:
    if not raw:
        return None
    try:
        if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", raw):
            result = datetime.strptime(raw.replace("/", "-"), "%Y-%m-%d").date().isoformat()
        elif re.match(r"\d{4}-\d{2}-\d{2}[T ]", raw):
            result = datetime.fromisoformat(raw).isoformat()
        elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", raw):
            a, b, year = map(int, raw.split("/"))
            if a <= 12 and b <= 12 and a != b:
                raise ValueError
            result = datetime(year, b, a).date().isoformat() if a > 12 else datetime(year, a, b).date().isoformat()
        else:
            raise ValueError
        if plausible(result):
            return result
    except ValueError:
        pass
    raise ImportProblem(f"Check the date in row {line}. Use YYYY-MM-DD, for example 2026-04-21.")


def _bounds(row: dict[str, str], line: int) -> tuple[float | None, float | None, str | None]:
    lo, hi, text = row.get("low", ""), row.get("high", ""), row.get("range", "")
    if text and not (lo or hi):
        if match := _INTERVAL.fullmatch(text):
            lo, hi = match.groups()
        elif match := re.fullmatch(r"(<=|>=|≤|≥)\s*([+-]?\d*\.?\d+)", text):
            if match[1] in ("<=", "≤"):
                hi = match[2]
            else:
                lo = match[2]
        else:
            # Strict cut-offs and complex/multi-band ranges must stay as written.
            return None, None, text
    low, high = _number(lo, line), _number(hi, line)
    if ((lo and low is None) or (hi and high is None)
            or (low is not None and high is not None and low > high)):
        raise ImportProblem(f"Check the reference range in row {line}. Use numbers in Low and High.")
    if text and (row.get("low") or row.get("high")):
        if _bounds({"range": text}, line)[:2] != (low, high):
            raise ImportProblem(f"Row {line} has conflicting reference ranges. Keep just one range.")
    return low, high, text or None


def draft_result(row: dict[str, str], line: int, *, hl7: bool = False) -> Draft:
    if any(re.search(r"[\x00-\x1f\x7f\u2028-\u202e\u2066-\u2069]", v) for v in row.values()):
        raise ImportProblem(f"Remove line breaks and control characters inside row {line}.")
    title, raw = row["test"], row["value"]
    if not title or not raw:
        raise ImportProblem(f"Row {line} needs both a test name and a result.")
    if len(title) > 90 or len(raw) > 300 or len(row.get("unit", "")) > 80 or len(row.get("range", "")) > 200:
        raise ImportProblem(f"Check the length of the fields in row {line}. Use one result per row.")
    if any(re.match(r"(?:=|[+@-]\s*[a-zA-Z]+\s*\()", v) for v in row.values()):
        raise ImportProblem(f"Row {line} contains a formula. Export values only and try again.")
    value = _number(raw, line)
    unit = row.get("unit") or None
    code = row.get("loinc") or None
    if code and not re.fullmatch(r"\d{1,7}-\d", code):
        raise ImportProblem(f"Check the LOINC column in row {line}. Leave it blank if you have no code.")
    if code:
        by_name, by_code = labcatalog.lookup(title, unit=unit), labcatalog.lookup(code=code)
        if by_name and by_code and by_name.key != by_code.key:
            raise ImportProblem(f"The LOINC code and test name in row {line} refer to different tests.")
    when = _date(row.get("date", ""), line)
    low, high, interval = _bounds(row, line)
    flag = interp_flag(row.get("flag"))
    if hl7 and row.get("flag") not in {"H", "HH", "L", "LL", "N", "A", "AA"}:
        flag = None  # e.g. < and > describe the instrument scale in HL7 v2.
    check = []
    status = row.get("source_status", "").lower()
    if status not in {"", "final", "f", "completed", "amended", "corrected", "unknown"}:
        raise ImportProblem(f"Row {line} has an unfinished or unrecognized result status. Export final results only.")
    revision = status if status in {"amended", "corrected", "unknown"} else None
    if revision == "unknown":
        check.append("Check that this is the final report.")
    elif revision:
        check.append(f"The report is marked {revision}. Check for an earlier version.")
    if not when:
        check.append("The test date is missing.")
    if value is None and re.match(r"[+-]?[\d.]", raw):
        check.append("The result will be kept as text.")
    if value is not None and not unit:
        check.append("No unit was supplied.")
    if row.get("flag") and not flag:
        check.append("Check the original flag.")
    if interval and low is None and high is None:
        check.append("The reference range will be kept as text.")
    return Draft(
        kind="lab", title=title, occurred_at=when, status="completed", held=True,
        code_system="LOINC" if code else None, code=code, provider=row.get("provider") or None,
        value_num=value, value_text=raw if value is None else None, unit=unit,
        ref_low=low, ref_high=high, ref_text=interval, flag=flag,
        key=fact_key("lab", code, title, when, value if value is not None else raw, unit),
        detail={("hl7_line" if hl7 else "csv_row"): line, "read_from": "HL7" if hl7 else "spreadsheet",
                **({"fhir_status": revision} if revision else {}),
                "printed_result": raw,
                "printed_flag": row.get("flag"), "review_reason": " ".join(check) or None},
    )


def parse(text: str, *, entry: bool = False, date: str | None = None, provider: str | None = None) -> Table | None:
    """Return None for an unrelated CSV. A malformed lab table fails as a whole."""
    text = text.lstrip("\ufeff \r\n")
    if not text:
        return None
    try:
        for sep in (",", "\t", ";"):
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True, skipinitialspace=True)
            try:
                header = next(reader)
            except csv.Error:
                continue
            columns = [_NAMES.get(re.sub(r"[^a-z0-9]", "", h.lower())) for h in header]
            known = [c for c in columns if c]
            if "value" in known and "test" in known:
                break
        else:
            return None
        if len(header) > 80 or len(set(known)) != len(known):
            raise ImportProblem("Check the column names. Use one column per field and at most 80 columns.")
        if entry:
            if any(k in known for k in ("person", "person_id", "birth")):
                raise ImportProblem("Paste only the test columns for one person. Leave out names, IDs and birth dates.")
            if None in columns:
                raise ImportProblem("There’s an unknown column. Keep only the test, result and optional lab columns.")
            if ("date" in known and date) or ("provider" in known and provider):
                raise ImportProblem("The table already has a date or lab column. Clear the matching field above.")
        rows, person = [], {}
        for cells in reader:
            if not any(c.strip() for c in cells):
                continue
            line = reader.line_num
            if len(cells) != len(header):
                raise ImportProblem(f"Row {line} has the wrong number of columns. Check separators and quotes.")
            if len(rows) >= MAX_ROWS:
                raise ImportProblem("Split this table into files of at most 1,000 results each.")
            row = {k: v.strip() for k, v in zip(columns, cells, strict=True) if k}
            if any(len(s) > 1_024 or "\0" in s for s in row.values()):
                raise ImportProblem(f"Check row {line} for long or unreadable fields.")
            for key in ("person", "birth", "person_id"):
                if not (val := row.get(key)):
                    continue
                if key == "birth":
                    val = _date(val, line)[:10]
                if person.setdefault(key, val).casefold() != val.casefold():
                    raise MixedPatients()
            if entry:
                if len(rows) >= 100:
                    raise ImportProblem("Paste up to 100 results at a time, or import a spreadsheet as a file.")
                if date:
                    row["date"] = date
                if provider:
                    row["provider"] = provider
            rows.append(draft_result(row, line))
        if not rows:
            raise ImportProblem("This table has headings but no results.")
        return Table(hint(person.get("person"), person.get("birth")), rows)
    except csv.Error as exc:
        raise ImportProblem("Check the quotation marks and column lengths in this table.") from exc


def stage(ctx: JobContext, table: Table, *, hl7: bool = False) -> None:
    ctx.check()
    ctx.patient = table.patient
    title = "HL7 lab results" if hl7 else "Lab results from a spreadsheet"
    ctx.title = ctx.label or title
    # The original remains encrypted. Do not index its raw text: a rejected
    # row must not come back through document search or Ask excerpts.
    document = Draft(
        kind="document", title=title, status="completed", held=True,
        key=f"document|file|{ctx.file_id or ctx.import_id}", file_id=ctx.file_id,
        detail={"format": "hl7" if hl7 else "csv"},
        summary="1 result." if len(table.rows) == 1 else f"{len(table.rows)} results.",
    )
    # One bounded transaction. The review gate also applies to the original document.
    commit_drafts(ctx, [document, *table.rows], file_id=ctx.file_id, batch=MAX_ROWS + 1)
    ctx.review = ctx.created > 0
