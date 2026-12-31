"""De-identification: combine a PII tagger's spans with deterministic rules, then redact.

Used when someone shares a summary outside the family. The model finds names, places and
most identifiers; the rules below catch what the model reads as an ordinary date or misses
(phone and record numbers, birth dates written next to "DOB" or "born"), join pieces of one
name ("GUTIERREZ, ELENA M"), and redact every other mention of a name already found.

Clinical dates are kept on purpose: blanking them ruins a health summary. Ages are kept
unless 90 or over (HIPAA Safe Harbor groups those). States and countries are kept.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# MEDIKA's redaction labels, and the tagger labels (OpenMed PII models, Nemotron-PII scheme)
# that map to each. Labels not listed (date, time, gender, occupation, state, country, ...)
# are kept.
LABEL_MAP: dict[str, str] = {
    "first_name": "name", "last_name": "name", "user_name": "name",
    "date_of_birth": "birth_date",
    "street_address": "address", "city": "address", "county": "address",
    "postcode": "address", "coordinate": "address",
    "phone_number": "phone", "fax_number": "phone",
    "email": "email",
    "url": "url",
    "company_name": "organization",
    "age": "age",
}
for _id_label in (
    "account_number", "ssn", "medical_record_number", "health_plan_beneficiary_number",
    "certificate_license_number", "customer_id", "employee_id", "unique_id", "tax_id",
    "credit_debit_card", "bank_routing_number", "device_identifier", "vehicle_identifier",
    "license_plate", "pin", "cvv", "swift_bic", "api_key", "password", "ipv4", "ipv6",
    "mac_address", "http_cookie", "biometric_identifier",
):
    LABEL_MAP[_id_label] = "id_number"

PLACEHOLDER = {
    "name": "[name]", "birth_date": "[date of birth]", "address": "[address]",
    "phone": "[phone]", "email": "[email]", "url": "[link]", "id_number": "[number]",
    "organization": "[place]", "age": "[age 90+]",
}


@dataclass
class PiiSpan:
    start: int
    end: int
    label: str  # one of PLACEHOLDER's keys, or a kept label such as "date"
    score: float = 1.0
    source: str = "model"  # model | rule


_PHONE = re.compile(
    r"(?<![\w-])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])"  # North America
    r"|(?<![\w-])(?:\+44\s?|0)\d{3,4}\s?\d{3}\s?\d{3,4}(?![\w-])"  # UK
    r"|(?<![\w-])1-8\d\d-\d{3}-\d{4}(?![\w-])"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\bhttps?://[^\s<>()]+|\bwww\.[^\s<>()]+", re.I)
_SSN = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")
# a number after a label that marks an identifier: "MRN: 00482913", "Rx# 4471902", "NPI 10938..."
_LABELLED_ID = re.compile(
    r"\b(?:MRN|MR#|medical record(?: number| no\.?)?|acct|account(?: number| no\.?)?|member id|"
    r"member #|policy(?: number| no\.?| #)?|group(?: number| no\.?| #)?|subscriber id|"
    r"rx ?#|rx number|npi|ssn|social security(?: number)?|patient id|id #|id number|claim(?: #| number)?|"
    r"insurance id|health card|nhs number)\s*[:#.]?\s*([A-Z0-9][A-Z0-9-]{3,})",
    re.I,
)
_LONG_NUMBER = re.compile(r"(?<![\w./-])\d{7,}(?![\w/-])")
_DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})"
)
_BIRTH_DATE = re.compile(
    rf"\b(?:dob|d\.o\.b\.?|date of birth|birth ?date|born(?: on)?)\s*[:\-]?\s*\(?\s*({_DATE})", re.I
)
_AGE = re.compile(r"\b(?:age|aged)\s*[:\-]?\s*(\d{2,3})\b|\b(\d{2,3})\s*(?:y/?o|years? old|yo)\b", re.I)


def rule_spans(text: str) -> list[PiiSpan]:
    """Identifiers found by patterns alone."""
    out: list[PiiSpan] = []
    for rx, label in ((_PHONE, "phone"), (_EMAIL, "email"), (_URL, "url"), (_SSN, "id_number"),
                      (_LONG_NUMBER, "id_number")):
        out += [PiiSpan(m.start(), m.end(), label, 1.0, "rule") for m in rx.finditer(text)]
    out += [PiiSpan(m.start(1), m.end(1), "id_number", 1.0, "rule") for m in _LABELLED_ID.finditer(text)]
    out += [PiiSpan(m.start(1), m.end(1), "birth_date", 1.0, "rule") for m in _BIRTH_DATE.finditer(text)]
    for m in _AGE.finditer(text):
        g = 1 if m.group(1) else 2
        if int(m.group(g)) >= 90:
            out.append(PiiSpan(m.start(g), m.end(g), "age", 1.0, "rule"))
    return out


def model_spans(raw: Iterable[tuple[int, int, str, float]]) -> list[PiiSpan]:
    """Map tagger output (start, end, tagger label, score) to MEDIKA labels."""
    out = []
    for s, e, label, score in raw:
        mapped = LABEL_MAP.get(label, label)
        out.append(PiiSpan(s, e, mapped, score, "model"))
    return out


_JOINER = re.compile(r"^(?:[\s,]+|\s+[A-Z]\.?\s+|,\s*[A-Z]\.?\s+|\s*\.\s*)$")


def _join_names(text: str, spans: list[PiiSpan]) -> list[PiiSpan]:
    """Join pieces of one name: "Daniel" + "J." + "Whitaker", "GUTIERREZ, ELENA M"."""
    names = sorted((s for s in spans if s.label == "name"), key=lambda s: s.start)
    others = [s for s in spans if s.label != "name"]
    merged: list[PiiSpan] = []
    for sp in names:
        if merged and _JOINER.match(text[merged[-1].end:sp.start] or " ") and sp.start - merged[-1].end <= 4:
            merged[-1].end = max(merged[-1].end, sp.end)
            continue
        if merged and sp.start <= merged[-1].end:
            merged[-1].end = max(merged[-1].end, sp.end)
            continue
        merged.append(PiiSpan(sp.start, sp.end, "name", sp.score, sp.source))
    # a trailing single initial: "ELENA M" -> include "M"
    for sp in merged:
        m = re.match(r"^\s[A-Z]\.?(?=\s|$|,)", text[sp.end:sp.end + 3])
        if m:
            sp.end += m.end()
    return merged + others


def _propagate_names(text: str, spans: list[PiiSpan]) -> list[PiiSpan]:
    """Every other mention of a name word already found is redacted too ("Mrs. Okafor")."""
    words = set()
    for sp in spans:
        if sp.label == "name":
            for w in re.findall(r"[A-Za-z][A-Za-z'’-]{2,}", text[sp.start:sp.end]):
                words.add(w.lower())
    if not words:
        return spans
    extra = []
    # capitalised occurrences only: a person called Will or Rose must not blank "will", "rose"
    for m in re.finditer(r"[A-Z][A-Za-z'’-]{2,}", text):
        if m.group(0).lower() in words:
            extra.append(PiiSpan(m.start(), m.end(), "name", 1.0, "rule"))
    return spans + extra


def combine(text: str, model: Sequence[PiiSpan], *, keep_organizations: bool = False) -> list[PiiSpan]:
    """Model spans plus rule spans, joined and de-overlapped. Only labels that get redacted
    are returned."""
    spans = list(model) + rule_spans(text)
    # birth dates: a model "date" right after "DOB"/"born" is a birth date
    for sp in spans:
        if sp.label == "date" and re.search(r"(?:dob|d\.o\.b\.?|birth|born)\W{0,4}$", text[max(0, sp.start - 20):sp.start], re.I):
            sp.label = "birth_date"
    redact = set(PLACEHOLDER) - ({"organization"} if keep_organizations else set())
    spans = [s for s in spans if s.label in redact]
    spans = [s for s in spans if s.label != "age" or _age_is_90_plus(text[s.start:s.end])]
    spans = _join_names(text, spans)
    spans = _propagate_names(text, spans)
    return _flatten(spans)


def _age_is_90_plus(s: str) -> bool:
    digits = re.sub(r"\D", "", s)
    return bool(digits) and int(digits) >= 90


def _flatten(spans: list[PiiSpan]) -> list[PiiSpan]:
    """Remove overlaps; when two overlap, the longer wins and absorbs the other."""
    out: list[PiiSpan] = []
    # at the same start, longer first; at the same extent, a rule's label wins (it is exact)
    for sp in sorted(spans, key=lambda s: (s.start, -(s.end - s.start), s.source != "rule")):
        if out and sp.start < out[-1].end:
            if sp.source == "rule" and out[-1].source != "rule" and sp.end >= out[-1].end:
                out[-1].label, out[-1].source = sp.label, "rule"
            out[-1].end = max(out[-1].end, sp.end)
            continue
        out.append(PiiSpan(sp.start, sp.end, sp.label, sp.score, sp.source))
    return out


def redact(text: str, spans: Sequence[PiiSpan]) -> str:
    """Replace each span with a plain placeholder such as "[name]"."""
    parts, pos = [], 0
    for sp in sorted(spans, key=lambda s: s.start):
        if sp.start < pos:
            continue
        parts.append(text[pos:sp.start])
        parts.append(PLACEHOLDER.get(sp.label, "[removed]"))
        pos = sp.end
    parts.append(text[pos:])
    return "".join(parts)
