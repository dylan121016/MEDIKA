"""Visit-size exports. Build every format from the same minimal preview.

No stable identifiers, inferred dates, source files or free-form notes. Text
inside a result can itself be identifying, so present the preview before save.
"""

from __future__ import annotations

import csv
import io
import math
import re
import unicodedata
from datetime import date
from decimal import Decimal
from uuid import uuid4

import simplejson

from medika.contracts import LabReport, LabReportRequest, Record, ReportReading, Vault, result_revision
from medika.db.fhir import SYSTEMS, _quantity
from medika.errors import BadRequest
from medika.selected_labs import UNAVAILABLE, selected_records


def _number(n: float) -> str:
    if not math.isfinite(n):
        raise BadRequest(UNAVAILABLE)
    return str(n).removesuffix(".0")


def _reference(r: Record) -> str | None:
    if r.ref_text:
        return r.ref_text
    if r.ref_low is not None and r.ref_high is not None:
        return f"{_number(r.ref_low)}–{_number(r.ref_high)}"
    if r.ref_low is not None:
        return f"≥ {_number(r.ref_low)}"
    if r.ref_high is not None:
        return f"≤ {_number(r.ref_high)}"
    return None


def _reading(r: Record, include_provider: bool) -> ReportReading:
    try:
        day = date.fromisoformat((r.occurred_at or "")[:10]).isoformat()
    except ValueError:
        day = None
    value = _number(r.value_num) if r.value_num is not None else (r.value_text or "").strip()
    if not value:
        raise BadRequest(UNAVAILABLE)
    # Retain a reported decimal scale only when it agrees exactly with the
    # current reviewed value. An edit must win over any stale source field.
    printed = r.detail.get("printed_result")
    if (r.value_num is not None and isinstance(printed, str) and len(printed) <= 64
            and re.fullmatch(r"-?(?:0|[1-9][0-9]*)\.[0-9]+", printed)
            and Decimal(printed) == Decimal(value)):
        value = printed
    is_loinc = r.code_system in ("LOINC", SYSTEMS["LOINC"]) and re.fullmatch(r"[0-9]{1,7}-[0-9]", r.code or "")
    return ReportReading(
        title=r.title, date=day, value=value, unit=r.unit, reference=_reference(r), flag=r.flag,
        provider=r.provider if include_provider else None, loinc=r.code if is_loinc else None,
        revision=result_revision(r.detail),
    )


def _cell(text: str | None) -> str:
    """CSV quotes protect delimiters, an apostrophe neutralizes formula starts."""
    if not text:
        return ""
    # Preserve ordinary numeric values, including genuine negative results.
    if re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", text):
        return text
    first = next((c for c in unicodedata.normalize("NFKC", text)
                  if not c.isspace() and not unicodedata.category(c).startswith("C")), "")
    if first in ("=", "+", "-", "@") or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def _csv(name: str | None, readings: list[ReportReading]) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    columns = ["Test", "Date", "Result", "Units", "Reference range", "MEDIKA flag", "LOINC"]
    revisions = any(r.revision for r in readings)
    if revisions:
        columns.append("Source status")
    labs = any(r.provider for r in readings)
    writer.writerow(columns + (["Lab"] if labs else []) + (["Patient"] if name else []))
    for r in readings:
        row = [r.title, r.date, r.value, r.unit, r.reference, r.flag, r.loinc]
        if revisions:
            row.append(r.revision)
        if labs:
            row.append(r.provider)
        if name:
            row.append(name)
        writer.writerow(map(_cell, row))
    return out.getvalue()


def _fhir(name: str | None, readings: list[ReportReading], numeric: list[bool]) -> str:
    """An R4 collection. Use fresh UUIDs even for the same selection.

    A flag may be calculated in MEDIKA. Don't assign it to a laboratory as
    their official interpretation, or infer the lab's finality from a copy.
    """
    patient_id = str(uuid4())
    patient = {"resourceType": "Patient", "id": patient_id}
    if name:
        patient["name"] = [{"text": name}]
    subject = "urn:uuid:" + patient_id
    entries = [{"fullUrl": subject, "resource": patient}]
    for r, is_number in zip(readings, numeric, strict=True):
        identifier = str(uuid4())
        obs = {
            "resourceType": "Observation", "id": identifier, "status": "unknown",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category",
                                      "code": "laboratory"}]}],
            "code": {"text": r.title}, "subject": {"reference": subject},
        }
        if r.revision in ("amended", "corrected"):
            obs["note"] = [{"text": f"The source report was marked {r.revision}. Verify the latest version."}]
        if r.loinc:
            obs["code"]["coding"] = [{"system": SYSTEMS["LOINC"], "code": r.loinc}]
        if r.date:
            obs["effectiveDateTime"] = r.date
        if is_number:
            obs["valueQuantity"] = _quantity(Decimal(r.value), r.unit)
        elif m := re.fullmatch(r"(<=|>=|[<>≤≥])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))", r.value):
            if len(m[2]) <= 64:
                value = Decimal(m[2])
                comparator = {"≤": "<=", "≥": ">="}.get(m[1], m[1])
                obs["valueQuantity"] = {**_quantity(value, r.unit), "comparator": comparator}
        if "valueQuantity" not in obs:
            obs["valueString"] = r.value + (f" {r.unit}" if r.unit and not r.value.endswith(r.unit) else "")
        if r.reference:
            obs["referenceRange"] = [{"text": r.reference}]
        if r.provider:
            obs["performer"] = [{"display": r.provider}]
        entries.append({"fullUrl": "urn:uuid:" + identifier, "resource": obs})
    return simplejson.dumps({"resourceType": "Bundle", "type": "collection", "entry": entries},
                            ensure_ascii=False, use_decimal=True, allow_nan=False, indent=2)


def lab_report(vault: Vault, member_id: str, body: LabReportRequest) -> LabReport:
    vault.check_access(member_id)
    member = vault.get_member(member_id)
    records = selected_records(vault, member, body.record_ids)
    name = member.name if body.include_name else None
    readings = [_reading(r, body.include_provider) for r in records]
    report = LabReport(name=name, readings=readings, csv=_csv(name, readings),
                       fhir=_fhir(name, readings, [r.value_num is not None for r in records]))
    vault.check_access(member_id)
    return report
