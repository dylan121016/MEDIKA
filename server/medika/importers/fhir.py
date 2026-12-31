"""FHIR R4 and DSTU2: Bundles, bare resources, NDJSON, and zips of them.

Owner: importers. Also used by the Apple Health importer for ``clinical-records/*.json``.

Versions are told apart by shape, per field, not by a version marker (DSTU2 uses
``MedicationOrder``, ``Immunization.date``, string ``clinicalStatus``, single
``interpretation``; R4 uses ``MedicationRequest``, ``occurrenceDateTime``, CodeableConcept
statuses and lists). References are resolved through ``fullUrl``, ``Type/id`` and
``#contained`` ids before mapping.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from medika.contracts import PatientHint
from medika.importers import safety
from medika.importers.base import BaseImporter, ImportProblem, JobContext, MixedPatients, UnsafeAssignment, commit_drafts
from medika.importers.common import (
    Draft, clean_text, fact_key, hint, interp_flag, lab_flag, parse_number, parse_when, plausible,
    bp_flag_for, dose_words, frequency_words, short_title, tidy_med_name, who,
)

SYSTEMS: dict[str, str] = {
    "http://loinc.org": "LOINC", "urn:oid:2.16.840.1.113883.6.1": "LOINC",
    "http://snomed.info/sct": "SNOMED", "urn:oid:2.16.840.1.113883.6.96": "SNOMED",
    "http://www.nlm.nih.gov/research/umls/rxnorm": "RxNorm", "urn:oid:2.16.840.1.113883.6.88": "RxNorm",
    "http://hl7.org/fhir/sid/cvx": "CVX", "urn:oid:2.16.840.1.113883.12.292": "CVX",
    "http://hl7.org/fhir/sid/icd-10-cm": "ICD-10", "http://hl7.org/fhir/sid/icd-10": "ICD-10",
    "urn:oid:2.16.840.1.113883.6.90": "ICD-10", "urn:oid:2.16.840.1.113883.6.3": "ICD-10",
    "http://hl7.org/fhir/sid/icd-9-cm": "ICD-9", "urn:oid:2.16.840.1.113883.6.103": "ICD-9",
    "http://hl7.org/fhir/sid/ndc": "NDC", "urn:oid:2.16.840.1.113883.6.69": "NDC",
    "http://www.ama-assn.org/go/cpt": "CPT", "urn:oid:2.16.840.1.113883.6.12": "CPT",
}
_PREFER = ("LOINC", "RxNorm", "CVX", "SNOMED", "ICD-10", "CPT", "NDC", "ICD-9")
_SEMANTIC_TAG = re.compile(
    r"\s*\((procedure|disorder|finding|situation|observable entity|regime/therapy|substance|"
    r"product|body structure|qualifier value|event|morphologic abnormality|record artifact|"
    r"assessment scale|physical object|environment)\)\s*$", re.I)

SKIP_STATUS = {"entered-in-error", "cancelled", "refuted", "draft"}


def tidy_title(s: str | None) -> str:
    return _SEMANTIC_TAG.sub("", clean_text(s)) if s else ""


def as_list(x: Any) -> list:
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def cc_text(cc: Any) -> str:
    """Human text of a CodeableConcept (text, else first display, else code)."""
    if isinstance(cc, str):
        return tidy_title(cc)
    if not isinstance(cc, dict):
        return ""
    if cc.get("text"):
        return tidy_title(cc["text"])
    for c in as_list(cc.get("coding")):
        if isinstance(c, dict) and c.get("display"):
            return tidy_title(c["display"])
    for c in as_list(cc.get("coding")):
        if isinstance(c, dict) and c.get("code"):
            return str(c["code"])
    return ""


def cc_code(cc: Any) -> tuple[str | None, str | None]:
    """(system label, code) preferring LOINC, RxNorm, CVX, SNOMED, ICD-10."""
    if not isinstance(cc, dict):
        return None, None
    found: dict[str, str] = {}
    first: tuple[str | None, str | None] = (None, None)
    for c in as_list(cc.get("coding")):
        if not isinstance(c, dict) or not c.get("code"):
            continue
        label = SYSTEMS.get(str(c.get("system", "")).rstrip("/"))
        if label and label not in found:
            found[label] = str(c["code"])
        if first == (None, None):
            first = (label, str(c["code"]))
    for p in _PREFER:
        if p in found:
            return p, found[p]
    return first


def cc_codes(cc: Any) -> list[str]:
    return [str(c.get("code")) for c in as_list((cc or {}).get("coding")) if isinstance(c, dict) and c.get("code")]


def status_code(x: Any) -> str | None:
    """R4 CodeableConcept status or DSTU2 string status -> lower-case code."""
    if isinstance(x, str):
        return x.strip().lower()
    if isinstance(x, dict):
        codes = cc_codes(x)
        if codes:
            return codes[0].lower()
        return (x.get("text") or "").strip().lower() or None
    return None


def when_of(res: dict, *fields: str) -> str | None:
    for f in fields:
        v = res.get(f)
        if isinstance(v, dict):  # Period
            v = v.get("start") or v.get("end")
        if v:
            w = plausible(parse_when(v))
            if w:
                return w
    return None


def qty(q: Any) -> tuple[float | None, str | None, str | None]:
    """(value, unit, comparator) of a Quantity."""
    if not isinstance(q, dict):
        return None, None, None
    v = parse_number(q.get("value"))
    unit = q.get("unit") or q.get("code")
    return v, (clean_text(unit) or None) if unit else None, q.get("comparator")


# ---------------------------------------------------------------- reading files


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        # Never choose one of two patient names, references or result values.
        raise UnsafeAssignment("This health file repeats a field. Request a new export before adding it.")
    return fields


def _parse_json_bytes(data: bytes) -> Any:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return json.loads(text, object_pairs_hook=_unique_fields)


def resources_from_json(obj: Any, *, entry_url: str | None = None) -> Iterator[dict]:
    """Every resource in a Bundle (recursively), a bare resource, or a list of either."""
    if isinstance(obj, list):
        for o in obj:
            yield from resources_from_json(o)
        return
    if not isinstance(obj, dict):
        return
    rt = obj.get("resourceType")
    if rt == "Bundle":
        for e in as_list(obj.get("entry")):
            if not isinstance(e, dict):
                continue
            r = e.get("resource")
            if isinstance(r, dict):
                url = e.get("fullUrl")
                if url is not None and not isinstance(url, str):
                    raise MixedPatients()
                yield from resources_from_json(r, entry_url=url)
        return
    if isinstance(rt, str):
        # Only a Bundle entry may supply the resource's base URL.
        if "_fullUrl" in obj:
            raise UnsafeAssignment("This file uses an ambiguous record address. Request a new export.")
        yield {**obj, "_fullUrl": entry_url} if entry_url else obj


def resources_from_bytes(data: bytes, name: str = "") -> Iterator[dict]:
    text_head = data[:2048].lstrip()
    if name.lower().endswith(".ndjson") or (text_head.startswith(b"{") and b"\n{" in data[:1_000_000]
                                            and not _looks_single_json(data)):
        for line in data.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                yield from resources_from_json(_parse_json_bytes(line))
            except ValueError:
                continue
        return
    try:
        obj = _parse_json_bytes(data)
    except ValueError as exc:
        raise ImportProblem("This file looks damaged, so MEDIKA could not read it.") from exc
    yield from resources_from_json(obj)


def _looks_single_json(data: bytes) -> bool:
    try:
        json.loads(data.decode("utf-8-sig"))
        return True
    except ValueError:
        return False


def _is_fhir_head(head: bytes) -> bool:
    h = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    return h.startswith((b"{", b"[")) and b'"resourceType"' in head


def iter_path_resources(path: Path) -> Iterator[dict]:
    """Resources from a JSON/NDJSON file or a zip (or folder) of them."""
    if path.is_dir():
        for p in safety.walk_folder(path):
            if p.suffix.lower() in (".json", ".ndjson"):
                yield from resources_from_bytes(p.read_bytes(), p.name)
        return
    if zipfileish(path):
        zf = safety.open_zip(path)
        with zf:
            for e in safety.entries(zf):
                if e.name.lower().endswith((".json", ".ndjson")):
                    try:
                        yield from resources_from_bytes(safety.read_entry(zf, e), e.name)
                    except UnsafeAssignment:
                        raise
                    except ImportProblem:
                        continue
        return
    yield from resources_from_bytes(path.read_bytes(), path.name)


def zipfileish(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"PK\x03\x04"
    except OSError:
        return False


# ---------------------------------------------------------------- mapping


@dataclass
class Attachment:
    """An embedded document (base64 ``data``) to store as a file and link to ``draft``."""

    draft: Draft
    data: bytes
    content_type: str
    name: str


@dataclass
class FhirResult:
    drafts: list[Draft] = field(default_factory=list)
    attachments: list[Attachment] = field(default_factory=list)
    patient: PatientHint | None = None
    patients: int = 0
    skipped: int = 0
    excluded_results: int = 0
    versions: set[str] = field(default_factory=set)


class _Index:
    def __init__(self) -> None:
        self.by_ref: dict[str, dict] = {}

    def add(self, r: dict) -> None:
        rt, rid = r.get("resourceType"), r.get("id")
        if rt and rid:
            self.by_ref[f"{rt}/{rid}"] = r
        if r.get("_fullUrl"):
            self.by_ref[r["_fullUrl"]] = r
            # "https://server/fhir/Patient/123" -> also "Patient/123"
            m = re.search(r"([A-Za-z]+/[^/]+)$", r["_fullUrl"])
            if m:
                self.by_ref.setdefault(m[1], r)

    def resolve(self, ref: Any, parent: dict | None = None) -> dict | None:
        if not isinstance(ref, dict):
            return None
        target = ref.get("reference")
        if not target:
            return None
        if target.startswith("#") and parent is not None:
            for c in as_list(parent.get("contained")):
                if isinstance(c, dict) and c.get("id") == target[1:]:
                    return c
            return None
        return self.by_ref.get(target) or self.by_ref.get(re.sub(r"^.*?([A-Za-z]+/[^/]+)$", r"\1", target))

    def name_of(self, ref: Any, parent: dict | None = None) -> str | None:
        if isinstance(ref, list):
            ref = ref[0] if ref else None
        if not isinstance(ref, dict):
            return None
        if ref.get("display"):
            return clean_text(ref["display"])
        r = self.resolve(ref, parent)
        if not r:
            return None
        if r.get("name"):
            n = r["name"]
            if isinstance(n, str):
                return clean_text(n)
            if isinstance(n, list) and n:
                return _human_name(n[0])
            if isinstance(n, dict):
                return _human_name(n)
        return None


def _human_name(n: Any) -> str | None:
    if not isinstance(n, dict):
        return None
    if n.get("text"):
        return clean_text(n["text"])
    given = " ".join(as_list(n.get("given")))
    fam = n.get("family")
    if isinstance(fam, list):
        fam = " ".join(fam)
    prefix = " ".join(as_list(n.get("prefix")))
    full = " ".join(p for p in (prefix, given, fam or "") if p)
    return clean_text(full) or None


def _patient_hint(p: dict) -> PatientHint | None:
    names = as_list(p.get("name"))
    best = next((n for n in names if isinstance(n, dict) and n.get("use") in ("official", "usual")), None)
    best = best or (names[0] if names else None)
    nm = None
    if isinstance(best, dict):
        given = " ".join(as_list(best.get("given")))
        fam = best.get("family")
        if isinstance(fam, list):
            fam = " ".join(fam)
        nm = best.get("text") or " ".join(x for x in (given, fam or "") if x)
    return hint(nm, p.get("birthDate"), p.get("gender"))


def _categories(res: dict) -> set[str]:
    cats: set[str] = set()
    for c in as_list(res.get("category")):
        for code in cc_codes(c):
            cats.add(code.lower())
        if isinstance(c, dict) and c.get("text"):
            cats.add(c["text"].strip().lower())
    return cats


def _interp(res: dict) -> str | None:
    for cc in as_list(res.get("interpretation")):
        for code in cc_codes(cc):
            f = interp_flag(code)
            if f:
                return f
        if isinstance(cc, dict) and cc.get("text"):
            f = interp_flag(cc["text"])
            if f:
                return f
    return None


def _range(res: dict) -> tuple[float | None, float | None, str | None]:
    """Only an unambiguous, unconditional reference interval in the result's unit."""
    from medika.db.labcatalog import norm_unit

    empty = None, None, None
    ranges = as_list(res.get("referenceRange"))
    if len(ranges) != 1 or not isinstance(ranges[0], dict):
        return empty
    rr = ranges[0]
    if any(k in rr for k in ("appliesTo", "age", "meaning", "modifierExtension")):
        return empty
    if "type" in rr and cc_codes(rr["type"]) != ["normal"]:
        return empty
    unit = norm_unit(qty(res.get("valueQuantity"))[1])
    for field in ("low", "high"):
        if field in rr:
            v, u, comp = qty(rr[field])
            if v is None or comp or (u and norm_unit(u) != unit):
                return empty
    lo, hi = qty(rr.get("low"))[0], qty(rr.get("high"))[0]
    if lo is not None and hi is not None and lo > hi:
        return empty
    txt = clean_text(rr.get("text")) or None
    if not txt and (lo is not None or hi is not None):
        txt = f"{lo:g}-{hi:g}" if lo is not None and hi is not None else (
            f">={lo:g}" if lo is not None else f"<={hi:g}")
    return lo, hi, txt


def _observation_date(r: dict) -> str | None:
    # Observation.issued is when the result was made available. Only use
    # the actual effective date, never January 1 for a partial year.
    for field in ("effectiveDateTime", "effectivePeriod", "effectiveInstant", "effective"):
        v = r.get(field)
        if isinstance(v, dict):
            v = v.get("start")
        if isinstance(v, str) and re.match(r"^\d{4}-\d\d-\d\d(?:[T ]|$)", v):
            return plausible(parse_when(v))
    return None


def _value(res: dict) -> tuple[float | None, str | None, str | None]:
    """(value_num, value_text, unit) from any value[x]."""
    if "valueQuantity" in res:
        v, unit, comp = qty(res["valueQuantity"])
        raw = (res["valueQuantity"] or {}).get("value")
        if comp:
            return None, f"{comp}{raw}", unit
        return v, None, unit
    for k in ("valueInteger", "valueDecimal"):
        if k in res:
            return parse_number(res[k]), None, None
    if "valueString" in res:
        s = clean_text(res["valueString"])
        return None, s or None, None
    if "valueCodeableConcept" in res:
        return None, cc_text(res["valueCodeableConcept"]) or None, None
    if "valueBoolean" in res:
        return None, "Yes" if res["valueBoolean"] else "No", None
    if "valueRange" in res:
        r = res["valueRange"] or {}
        lo, hi = qty(r.get("low"))[0], qty(r.get("high"))[0]
        return None, f"{lo if lo is not None else ''}-{hi if hi is not None else ''}", qty(r.get("low"))[1]
    if "valueRatio" in res:
        r = res["valueRatio"] or {}
        n, d = qty(r.get("numerator"))[0], qty(r.get("denominator"))[0]
        return None, f"{n}:{d}", None
    if "valuePeriod" in res or "valueDateTime" in res:
        return None, clean_text(str(res.get("valueDateTime") or res.get("valuePeriod"))), None
    return None, None, None


_BP_PANELS = {"85354-9", "55284-4", "35094-2"}
_SYS, _DIA = "8480-6", "8462-4"


def _vital_code(code: str | None, title: str) -> bool:
    from medika.db.labcatalog import lookup

    lab = lookup(title, code)
    return lab is not None and lab.kind == "vital"


class Mapper:
    def __init__(self, idx: _Index, *, member_sex: str | None = None, birth_date: str | None = None) -> None:
        self.idx = idx
        self.out = FhirResult()
        self.sex = member_sex
        self.birth = birth_date
        self.report_of: dict[str, str] = {}  # Observation ref -> DiagnosticReport title

    # -- entry point
    def map(self, r: dict) -> None:
        rt = r.get("resourceType")
        fn: Callable[[dict], None] | None = getattr(self, f"m_{rt}", None)
        if fn is None:
            return
        st = status_code(r.get("status"))
        if rt == "Observation" and (
            st in SKIP_STATUS | {"registered", "preliminary", "partial", "canceled", "superseded"}
            or "modifierExtension" in r or "dataAbsentReason" in r
        ):
            self.out.excluded_results += 1
            self.out.skipped += 1
            return
        if st in SKIP_STATUS or status_code(r.get("verificationStatus")) in SKIP_STATUS:
            self.out.skipped += 1
            return
        start = len(self.out.drafts)
        try:
            fn(r)
            if rt == "Observation" and st != "final":
                for d in self.out.drafts[start:]:
                    if d.kind not in ("lab", "vital"):
                        continue
                    state = st if st in {"corrected", "amended"} else "unknown"
                    d.held = True
                    d.detail["fhir_status"] = state
                    d.detail["review_reason"] = (
                        "The report does not say this is final. Verify it against the final report."
                        if state == "unknown" else
                        f"The lab marked this as {state}. Check the updated result and look for an older version.")
        except (TypeError, ValueError, AttributeError, KeyError):
            self.out.skipped += 1  # one odd resource never sinks the whole file

    def add(self, d: Draft) -> Draft:
        self.out.drafts.append(d)
        return d

    def provider(self, r: dict, *fields: str) -> str | None:
        for f in fields:
            v = r.get(f)
            if v is None:
                continue
            if isinstance(v, list):
                for item in v:
                    ref = item.get("actor") or item.get("individual") or item if isinstance(item, dict) else None
                    n = self.idx.name_of(ref, r)
                    if n:
                        return n
            else:
                ref = v.get("actor") if isinstance(v, dict) and "actor" in v else v
                n = self.idx.name_of(ref, r)
                if n:
                    return n
        return None

    # -- resources
    def m_Patient(self, r: dict) -> None:
        self.out.patients += 1
        if self.out.patient is None:
            self.out.patient = _patient_hint(r)

    def m_Observation(self, r: dict) -> None:
        cats = _categories(r)
        title = cc_text(r.get("code")) or "Result"
        system, code = cc_code(r.get("code"))
        when = _observation_date(r)
        comps = [c for c in as_list(r.get("component"))
                 if isinstance(c, dict) and "modifierExtension" not in c and "dataAbsentReason" not in c]
        performer = self.provider(r, "performer")
        report = self.report_of.get(f"Observation/{r.get('id')}") or self.report_of.get(r.get("_fullUrl", ""))
        # Blood pressure: one paired vital
        comp_codes = {c2: c for c in comps for c2 in cc_codes(c.get("code"))}
        if code in _BP_PANELS or (_SYS in comp_codes and _DIA in comp_codes):
            from medika.db.labcatalog import norm_unit

            s, su, sc = qty(comp_codes.get(_SYS, {}).get("valueQuantity"))
            d, du, dc = qty(comp_codes.get(_DIA, {}).get("valueQuantity"))
            if (s is not None and d is not None and not sc and not dc
                    and norm_unit(su) == norm_unit(du) == "mmHg"):
                text = f"{s:g}/{d:g}"
                self.add(Draft(
                    kind="vital", title="Blood pressure", code_system="LOINC", code="85354-9",
                    occurred_at=when, value_num=s, value_text=text, unit="mmHg",
                    flag=bp_flag_for(s, d, birth_date=self.birth, when=when), detail={"systolic": s, "diastolic": d},
                    provider=performer,
                    key=fact_key("vital", "85354-9", "Blood pressure", when, text),
                ))
                return
        kind = self._kind(cats, code, title, r)
        v, vt, unit = _value(r)
        if v is None and vt is None and comps:
            for c in comps:
                ctitle = cc_text(c.get("code")) or title
                csys, ccode = cc_code(c.get("code"))
                cv, cvt, cunit = _value(c)
                if cv is None and cvt is None:
                    continue
                lo, hi, rtxt = _range(c)
                self._obs_draft(kind, ctitle, csys, ccode, when, cv, cvt, cunit, lo, hi, rtxt,
                                _interp(c), performer, report, panel=title, cats=cats)
            return
        if v is None and vt is None:
            if r.get("dataAbsentReason") or not (r.get("note") or r.get("comments")):
                self.out.skipped += 1
                return
            vt = clean_text(" ".join(n.get("text", "") for n in as_list(r.get("note")) if isinstance(n, dict))
                            or r.get("comments"))
        lo, hi, rtxt = _range(r)
        self._obs_draft(kind, title, system, code, when, v, vt, unit, lo, hi, rtxt, _interp(r),
                        performer, report, cats=cats)

    def _kind(self, cats: set[str], code: str | None, title: str, r: dict) -> str:
        if "vital-signs" in cats or "vital signs" in cats:
            return "vital"
        if "laboratory" in cats or "lab" in cats:
            return "lab"
        if cats & {"social-history", "survey", "exam", "therapy", "activity", "sdoh"}:
            return "note"
        if "imaging" in cats:
            return "imaging"
        if _vital_code(code, title):
            return "vital"
        if "valueQuantity" in r or "component" in r:
            return "lab"
        return "note"

    def _obs_draft(self, kind, title, system, code, when, v, vt, unit, lo, hi, rtxt, flag,
                   performer, report, panel=None, cats: set[str] | None = None) -> None:
        cats = cats or set()
        if kind == "note" and "survey" in cats and not re.search(r"score|total", title, re.I):
            self.out.skipped += 1  # questionnaire items: only their totals are worth a record
            return
        if kind == "note" and cats & {"social-history", "sdoh"}:
            # The same answer at every visit ("Never smoked") is one fact, dated by its latest.
            self.add(Draft(
                kind="note", title=title, summary=f"{title}: {vt if vt is not None else v}",
                occurred_at=when, code_system=system, code=code, value_text=vt, value_num=v,
                unit=unit, provider=performer,
                key=fact_key("note", code, title, None, vt if vt is not None else v),
            ))
            return
        title = short_title(title, code) if kind in ("lab", "vital") else title
        if kind == "note":
            text = f"{title}: {vt if vt is not None else (f'{v:g} {unit or ""}'.strip() if v is not None else '')}"
            self.add(Draft(
                kind="note", title=title, summary=text, occurred_at=when, code_system=system,
                code=code, value_text=vt, value_num=v, unit=unit, provider=performer,
                key=fact_key("note", code, title, when, vt if vt is not None else v),
            ))
            return
        flag = lab_flag(v, lo, hi, explicit=flag, title=title, code=code, unit=unit, kind=kind,
                        sex=self.sex, birth_date=self.birth, when=when)
        self.add(Draft(
            kind=kind, title=title, occurred_at=when, code_system=system, code=code,
            value_num=v, value_text=vt, unit=unit, ref_low=lo, ref_high=hi, ref_text=rtxt,
            flag=flag, provider=performer,
            detail={"panel": panel or report},
            key=fact_key(kind, code, title, when, v if v is not None else vt, unit),
        ))

    def m_Condition(self, r: dict) -> None:
        title = cc_text(r.get("code"))
        if not title:
            return
        system, code = cc_code(r.get("code"))
        st = status_code(r.get("clinicalStatus"))
        status = {"active": "active", "recurrence": "active", "relapse": "active",
                  "inactive": "resolved", "remission": "resolved", "resolved": "resolved"}.get(st or "")
        onset = when_of(r, "onsetDateTime", "onsetPeriod", "recordedDate", "dateRecorded", "assertedDate")
        if status is None:
            status = "resolved" if r.get("abatementDateTime") or r.get("abatementPeriod") else "active"
        ended = when_of(r, "abatementDateTime", "abatementPeriod")
        cats = sorted(_categories(r))
        self.add(Draft(
            kind="condition", title=title, occurred_at=onset, ended_at=ended, status=status,  # type: ignore[arg-type]
            code_system=system, code=code, provider=self.provider(r, "asserter", "recorder"),
            detail={"category": cats[0] if cats else None, "severity": cc_text(r.get("severity")) or None,
                    "note": clean_text(" ".join(n.get("text", "") for n in as_list(r.get("note")) if isinstance(n, dict))) or None},
            key=fact_key("condition", code, title, onset),
        ))

    def _med_name(self, r: dict) -> tuple[str, str | None, str | None]:
        cc = r.get("medicationCodeableConcept")
        if not cc and isinstance(r.get("medicationReference"), dict):
            med = self.idx.resolve(r["medicationReference"], r)
            cc = (med or {}).get("code") or {"text": r["medicationReference"].get("display")}
        if not cc and isinstance(r.get("medication"), dict):  # R5-ish CodeableReference
            cc = r["medication"].get("concept") or {"text": (r["medication"].get("reference") or {}).get("display")}
        title = cc_text(cc)
        system, code = cc_code(cc)
        return title, system, code

    def _dosage(self, r: dict) -> dict:
        ds = as_list(r.get("dosageInstruction") or r.get("dosage"))
        if not ds:
            return {}
        d = ds[0] if isinstance(ds[0], dict) else {}
        out: dict[str, Any] = {"text": clean_text(d.get("text")) or None}
        dose = None
        for dr in as_list(d.get("doseAndRate")):
            if isinstance(dr, dict) and dr.get("doseQuantity"):
                dose = dr["doseQuantity"]
        dose = dose or d.get("doseQuantity")
        if isinstance(dose, dict) and dose.get("value") is not None:
            out["dose"] = dose_words(dose.get("value"), dose.get("unit") or dose.get("code"))
        rep = ((d.get("timing") or {}).get("repeat") or {})
        if rep.get("frequency") and rep.get("period"):
            out["frequency"] = frequency_words(rep["frequency"], rep["period"], rep.get("periodUnit"))
        if d.get("route"):
            out["route"] = cc_text(d["route"]) or None
        if d.get("asNeededBoolean") or d.get("asNeededCodeableConcept"):
            out["as_needed"] = True
        return out

    def _medication(self, r: dict, when_fields: tuple[str, ...], who: tuple[str, ...]) -> None:
        title, system, code = self._med_name(r)
        title = tidy_med_name(title)
        if not title:
            return
        rt = r.get("resourceType")
        st = status_code(r.get("status")) or ""
        status = {"active": "active", "on-hold": "active", "intended": "active",
                  "completed": "completed", "stopped": "stopped", "not-taken": "stopped",
                  "cancelled": "stopped", "unknown": "unknown"}.get(st, "unknown")
        if rt == "MedicationDispense":
            status = "completed"
        when = when_of(r, *when_fields)
        dosage = self._dosage(r)
        ended = None
        for f in ("effectivePeriod",):
            if isinstance(r.get(f), dict) and r[f].get("end"):
                ended = plausible(parse_when(r[f]["end"]))
        reasons = [cc_text(x) for x in as_list(r.get("reasonCode")) + as_list(r.get("reasonCodeableConcept"))]
        summary = ", ".join(x for x in (dosage.get("dose"), dosage.get("text") or dosage.get("frequency"), dosage.get("route")) if x) or None
        detail = {**dosage, "reason": ", ".join(x for x in reasons if x) or None, "resource": rt}
        if rt == "MedicationDispense":
            q = r.get("quantity") or {}
            detail["quantity"] = q.get("value")
            detail["days_supply"] = (r.get("daysSupply") or {}).get("value")
        self.add(Draft(
            kind="medication", title=title, summary=summary, occurred_at=when, ended_at=ended,
            status=status,  # type: ignore[arg-type]
            code_system=system, code=code, provider=self.provider(r, *who), detail=detail,
            key=fact_key("medication", code, title, when, rt),
        ))

    def m_MedicationRequest(self, r: dict) -> None:
        if r.get("intent") in ("proposal", "plan") and status_code(r.get("status")) not in ("active", "completed"):
            return
        self._medication(r, ("authoredOn",), ("requester",))

    def m_MedicationOrder(self, r: dict) -> None:  # DSTU2
        self._medication(r, ("dateWritten", "dateEnded"), ("prescriber",))

    def m_MedicationStatement(self, r: dict) -> None:
        if r.get("wasNotTaken") is True:  # DSTU2
            return
        self._medication(r, ("effectiveDateTime", "effectivePeriod", "dateAsserted"), ("informationSource",))

    def m_MedicationDispense(self, r: dict) -> None:
        self._medication(r, ("whenHandedOver", "whenPrepared"), ("performer",))

    def m_AllergyIntolerance(self, r: dict) -> None:
        cc = r.get("code") or r.get("substance")
        title = cc_text(cc)
        if not title:
            return
        system, code = cc_code(cc)
        st = status_code(r.get("clinicalStatus")) or status_code(r.get("status")) or "active"
        status = "resolved" if st in ("resolved", "inactive") else "active"
        reactions = []
        for rx in as_list(r.get("reaction")):
            if not isinstance(rx, dict):
                continue
            for m in as_list(rx.get("manifestation")):
                t = cc_text(m)
                if t:
                    reactions.append(t)
            if rx.get("description"):
                reactions.append(clean_text(rx["description"]))
        when = when_of(r, "onsetDateTime", "onset", "recordedDate", "assertedDate")
        cats = [c if isinstance(c, str) else cc_text(c) for c in as_list(r.get("category"))]
        self.add(Draft(
            kind="allergy", title=title, status=status, occurred_at=when, code_system=system, code=code,  # type: ignore[arg-type]
            summary=("Reaction: " + ", ".join(dict.fromkeys(reactions))) if reactions else None,
            detail={"criticality": r.get("criticality"), "category": ", ".join(c for c in cats if c) or None,
                    "reactions": list(dict.fromkeys(reactions)) or None, "type": r.get("type")},
            provider=self.provider(r, "recorder", "asserter"),
            key=fact_key("allergy", code, title, ""),
        ))

    def m_Immunization(self, r: dict) -> None:
        if r.get("wasNotGiven") is True or status_code(r.get("status")) == "not-done":
            return
        title = cc_text(r.get("vaccineCode"))
        if not title:
            return
        system, code = cc_code(r.get("vaccineCode"))
        when = when_of(r, "occurrenceDateTime", "date", "occurrenceString", "recorded")
        self.add(Draft(
            kind="immunization", title=title, occurred_at=when, status="completed",
            code_system=system, code=code, provider=self.provider(r, "performer"),
            detail={"lot": r.get("lotNumber"), "site": cc_text(r.get("site")) or None,
                    "route": cc_text(r.get("route")) or None},
            key=fact_key("immunization", code, title, when),
        ))

    def m_Procedure(self, r: dict) -> None:
        title = cc_text(r.get("code"))
        if not title or status_code(r.get("status")) in ("not-done", "preparation"):
            return
        system, code = cc_code(r.get("code"))
        when = when_of(r, "performedDateTime", "performedPeriod", "performedString")
        ended = None
        if isinstance(r.get("performedPeriod"), dict):
            ended = plausible(parse_when(r["performedPeriod"].get("end")))
        reasons = [cc_text(x) for x in as_list(r.get("reasonCode"))]
        self.add(Draft(
            kind="procedure", title=title, occurred_at=when, ended_at=ended, status="completed",
            code_system=system, code=code, provider=self.provider(r, "performer"),
            detail={"reason": ", ".join(x for x in reasons if x) or None,
                    "body_site": cc_text((as_list(r.get("bodySite")) or [None])[0]) or None},
            key=fact_key("procedure", code, title, when),
        ))

    def m_Encounter(self, r: dict) -> None:
        types = [cc_text(t) for t in as_list(r.get("type"))]
        cls = r.get("class")
        cls_text = cls.get("display") or cls.get("code") if isinstance(cls, dict) else cls
        title = next((t for t in types if t), None) or {
            "AMB": "Office visit", "ambulatory": "Office visit", "IMP": "Hospital stay",
            "inpatient": "Hospital stay", "EMER": "Emergency visit", "emergency": "Emergency visit",
            "VR": "Video visit", "HH": "Home visit", "outpatient": "Outpatient visit",
            "wellness": "Check-up",
        }.get(str(cls_text or ""), "Visit")
        when = when_of(r, "period")
        ended = plausible(parse_when((r.get("period") or {}).get("end"))) if isinstance(r.get("period"), dict) else None
        reasons = [cc_text(x) for x in as_list(r.get("reasonCode")) + as_list(r.get("reason"))]
        where = self.idx.name_of(r.get("serviceProvider"), r)
        who = None
        for p in as_list(r.get("participant")):
            if isinstance(p, dict):
                who = self.idx.name_of(p.get("individual") or p.get("actor"), r)
                if who:
                    break
        reason = ", ".join(x for x in reasons if x) or None
        self.add(Draft(
            kind="encounter", title=title, occurred_at=when, ended_at=ended, status="completed",
            summary=f"Reason: {reason}" if reason else None,
            code_system=cc_code((as_list(r.get("type")) or [None])[0])[0],
            code=cc_code((as_list(r.get("type")) or [None])[0])[1],
            provider=" · ".join(x for x in (who, where) if x) or None,
            detail={"class": cls_text, "reason": reason, "clinician": who, "place": where},
            key=fact_key("encounter", None, title, when, (r.get("period") or {}).get("start") if isinstance(r.get("period"), dict) else None),
        ))

    def _attachments(self, draft: Draft, atts: Iterable[Any], fallback_name: str) -> None:
        for i, a in enumerate(atts):
            if not isinstance(a, dict):
                continue
            data = a.get("data")
            ct = (a.get("contentType") or "").split(";")[0].strip().lower()
            if not data and a.get("url"):
                b = self.idx.by_ref.get(a["url"]) or self.idx.by_ref.get(
                    re.sub(r"^.*?(Binary/[^/]+)$", r"\1", a["url"]))
                if b and b.get("resourceType") == "Binary":
                    data = b.get("data") or b.get("content")
                    ct = ct or (b.get("contentType") or "").lower()
            if not data:
                continue
            try:
                raw = base64.b64decode(data, validate=False)
            except (binascii.Error, ValueError):
                continue
            if not raw:
                continue
            ext = {"application/pdf": ".pdf", "text/plain": ".txt", "text/html": ".html",
                   "image/jpeg": ".jpg", "image/png": ".png", "application/xml": ".xml",
                   "text/xml": ".xml", "text/rtf": ".rtf"}.get(ct, "")
            name = clean_text(a.get("title")) or fallback_name
            if ext and not name.lower().endswith(ext):
                name += ext
            if i == 0 or not self.out.attachments or self.out.attachments[-1].draft is not draft:
                # The same note often arrives twice (DiagnosticReport and DocumentReference):
                # key the document by its bytes so it lands once.
                draft.key = "document|" + hashlib.sha256(raw).hexdigest()
            self.out.attachments.append(Attachment(draft, raw, ct, name if i == 0 else f"{i + 1}-{name}"))

    def m_DiagnosticReport(self, r: dict) -> None:
        title = cc_text(r.get("code")) or "Report"
        for ref in as_list(r.get("result")):
            if isinstance(ref, dict) and ref.get("reference"):
                self.report_of[ref["reference"]] = title
                m = re.search(r"(Observation/[^/]+)$", ref["reference"])
                if m:
                    self.report_of[m[1]] = title
        forms = as_list(r.get("presentedForm"))
        conclusion = clean_text(r.get("conclusion")) or None
        if not forms and not conclusion:
            return  # a plain panel header: its results carry the panel name instead
        when = when_of(r, "effectiveDateTime", "effectivePeriod", "issued")
        cats = sorted(_categories(r))
        kind = "imaging" if set(cats) & {"rad", "radiology", "imaging", "img"} else "document"
        d = self.add(Draft(
            kind=kind, title=title, summary=conclusion, occurred_at=when, status="completed",  # type: ignore[arg-type]
            provider=self.provider(r, "performer", "resultsInterpreter"),
            detail={"category": cats[0] if cats else None, "resource": "DiagnosticReport"},
            search_text=conclusion,
            key=fact_key(kind, cc_code(r.get("code"))[1], title, when, r.get("id")),
        ))
        self._attachments(d, forms, title)

    def m_DocumentReference(self, r: dict) -> None:
        title = cc_text(r.get("type")) or clean_text(r.get("description")) or "Document"
        when = when_of(r, "date", "created", "indexed")
        if not when:
            for c in as_list((r.get("context") or {}).get("period")):
                when = when_of({"p": c}, "p")
        d = self.add(Draft(
            kind="document", title=title, summary=clean_text(r.get("description")) or None,
            occurred_at=when, status="completed",
            provider=self.provider(r, "author", "custodian"),
            detail={"resource": "DocumentReference"},
            key=fact_key("document", cc_code(r.get("type"))[1], title, when, r.get("id")),
        ))
        self._attachments(d, [c.get("attachment") for c in as_list(r.get("content")) if isinstance(c, dict)], title)

    def m_ImagingStudy(self, r: dict) -> None:
        mods = [c.get("code") for c in as_list(r.get("modality")) if isinstance(c, dict)]
        for s in as_list(r.get("series")):
            m = (s or {}).get("modality")
            if isinstance(m, dict) and m.get("code"):
                mods.append(m["code"])
        title = clean_text(r.get("description")) or (
            "Imaging study" + (f" ({', '.join(dict.fromkeys(mods))})" if mods else ""))
        when = when_of(r, "started")
        self.add(Draft(
            kind="imaging", title=title, occurred_at=when, status="completed",
            detail={"modalities": list(dict.fromkeys(mods)) or None,
                    "series": r.get("numberOfSeries"), "images": r.get("numberOfInstances")},
            key=fact_key("imaging", None, title, when, r.get("id")),
        ))

    def m_CarePlan(self, r: dict) -> None:
        cats = [cc_text(c) for c in as_list(r.get("category"))]
        title = clean_text(r.get("title")) or next((c for c in cats if c), "") or "Care plan"
        acts = []
        for a in as_list(r.get("activity")):
            det = (a or {}).get("detail") or {}
            t = cc_text(det.get("code")) or clean_text(det.get("description"))
            if t:
                acts.append(t)
        if status_code(r.get("status")) in ("revoked",):
            return
        when = when_of(r, "period", "created")
        summary = clean_text(r.get("description")) or ("Includes: " + ", ".join(dict.fromkeys(acts)) if acts else None)
        self.add(Draft(
            kind="note", title=f"Care plan: {title}" if not title.lower().startswith("care plan") else title,
            summary=summary, occurred_at=when,
            status="active" if status_code(r.get("status")) == "active" else "completed",
            detail={"activities": list(dict.fromkeys(acts)) or None, "resource": "CarePlan"},
            key=fact_key("note", None, "careplan " + title, when),
        ))

    def m_Goal(self, r: dict) -> None:
        desc = cc_text(r.get("description"))
        if not desc:
            return
        when = when_of(r, "startDate", "statusDate")
        self.add(Draft(
            kind="note", title=f"Goal: {desc}", occurred_at=when,
            status="active" if status_code(r.get("lifecycleStatus") or r.get("status")) in ("active", "accepted", "in-progress") else "completed",
            detail={"resource": "Goal"}, key=fact_key("note", None, "goal " + desc, when),
        ))


def _patient_ref(resource: dict, ref: str) -> str:
    """Resolve REST-relative subjects against the containing FHIR Bundle entry.

    Only compare addresses. Never issue a request. Bare files have no server
    base and retain the local patient ID. A UUID fullUrl supplies no REST base.
    """
    ref = re.sub(r"/_history/[^/]+$", "", ref.rstrip("/"))
    url = resource.get("_fullUrl")
    if not url or not ref.startswith("Patient/"):
        return ref
    match = re.fullmatch(r"(https?://[^/?#\s]+(?:/[^/?#\s]+)*)/([A-Za-z]+)/([A-Za-z0-9.-]{1,64})", url)
    if (not match or match[2] != resource["resourceType"]
            or (resource.get("id") and match[3] != resource["id"])):
        raise MixedPatients()
    return match[1] + "/" + ref


def check_patient(resources: Iterable[dict]) -> PatientHint | None:
    """Check explicit Patient identities and clinical references without fetching URLs.

    A reference can be a versioned URL, a relative Patient/<id>, a
    Bundle fullUrl or an identifier. A contained resource has local scope.
    """
    from medika.importers.identity import PatientCheck

    check = PatientCheck()
    aliases: set[str] = set()
    subjects: set[str] = set()
    full_urls: set[str] = set()
    patients = 0
    for r in resources:
        if not isinstance(r, dict):
            continue
        rt = r.get("resourceType")
        if rt == "Patient":
            check.observe(_patient_hint(r))
            rid, url = r.get("id"), r.get("_fullUrl")
            if isinstance(rid, str) and rid:
                check.identifier("Patient", rid)
                aliases.update(("Patient/" + rid, "urn:uuid:" + rid))
            for identifier in as_list(r.get("identifier")):
                if isinstance(identifier, dict):
                    check.identifier(identifier.get("system"), identifier.get("value"))
            if isinstance(url, str) and url:
                if url.startswith(("http://", "https://")):
                    patient_id = re.search(r"/Patient/([A-Za-z0-9.-]{1,64})$", url)
                    if not patient_id:
                        raise MixedPatients()
                    check.identifier("Patient", patient_id[1])
                full_urls.add(url)
                aliases.add(url)
            if patients and (not rid or not aliases or len(full_urls) > 1):
                raise MixedPatients()
            patients += 1
            continue
        if not isinstance(rt, str):
            continue
        clinical = hasattr(Mapper, f"m_{rt}") or rt == "Composition"
        for field in ("subject", "patient"):
            subject = r.get(field)
            if subject is None:
                continue
            if not isinstance(subject, dict):
                if clinical:
                    raise MixedPatients()
                continue
            ref = subject.get("reference")
            if not clinical and not (isinstance(ref, str) and re.search(r"(?:^|/)Patient/", ref)):
                continue
            if subject.get("type") not in (None, "Patient", "http://hl7.org/fhir/StructureDefinition/Patient"):
                raise MixedPatients()
            if ref is not None and not isinstance(ref, str):
                raise MixedPatients()
            identifier = subject.get("identifier")
            if isinstance(identifier, dict):
                check.identifier(identifier.get("system"), identifier.get("value"))
            if not ref:
                continue
            if ref.startswith("#"):
                local = next((c for c in as_list(r.get("contained")) if isinstance(c, dict)
                              and c.get("id") == ref[1:] and c.get("resourceType") == "Patient"), None)
                if not local:
                    raise MixedPatients()
                check.observe(_patient_hint(local))
            else:
                subjects.add(_patient_ref(r, ref))
    # One absolute origin at most. Two providers can reuse the same local ID.
    origins = {ref.rsplit("/Patient/", 1)[0] for ref in subjects | full_urls if "/Patient/" in ref}
    if len(origins) > 1:
        raise MixedPatients()
    for ref in subjects:
        if ref in aliases:
            continue
        m = re.search(r"(?:^|/)Patient/([^/]+)$", ref)
        if m:
            check.identifier("Patient", m[1])
        elif ref.startswith("urn:uuid:"):
            check.identifier("Patient", ref[len("urn:uuid:"):])
        elif aliases or re.search(r"(?:^|/)(?:Group|Location|Device)/", ref):
            raise MixedPatients()
        else:
            check.identifier("Patient", ref)
    return check.patient


def map_resources(resources: Iterable[dict], *, member_sex: str | None = None,
                  birth_date: str | None = None) -> FhirResult:
    """Map FHIR resources (any version, any order) to drafts. Pure: no vault, no files."""
    res = [r for r in resources if isinstance(r, dict)]
    check_patient(res)
    idx = _Index()
    for r in res:
        idx.add(r)
    m = Mapper(idx, member_sex=member_sex, birth_date=birth_date)
    # Reports first so their results can carry the panel name.
    for r in res:
        if r.get("resourceType") == "DiagnosticReport":
            m.map(r)
    for r in res:
        if r.get("resourceType") != "DiagnosticReport":
            m.map(r)
        if r.get("resourceType") in ("MedicationOrder",) or (
            r.get("resourceType") == "Immunization" and "date" in r and "occurrenceDateTime" not in r
        ):
            m.out.versions.add("DSTU2")
        elif r.get("resourceType") in ("MedicationRequest",) or "occurrenceDateTime" in r:
            m.out.versions.add("R4")
    return m.out


# ---------------------------------------------------------------- storing embedded files


def store_attachments(ctx: JobContext, result: FhirResult) -> None:
    """Save each embedded document as a file in the vault and link it to its draft."""
    from medika.importers import pdf as pdfmod

    for att in result.attachments:
        ctx.check()
        kind = ("pdf" if att.content_type == "application/pdf" or att.data[:5] == b"%PDF-" else
                "image" if att.content_type.startswith("image/") else
                "text" if att.content_type.startswith("text/") else "other")
        fref = ctx.vault.add_file(att.data, original_name=att.name, mime=att.content_type or None,
                                  kind=kind)  # type: ignore[arg-type]
        text = None
        if kind == "text":
            text = att.data.decode("utf-8", "replace")
            if att.content_type == "text/html":
                text = pdfmod.html_to_text(text)
        elif kind == "pdf":
            try:
                text = pdfmod.quick_text(att.data)
                png = pdfmod.render_preview(att.data)
                if png:
                    ctx.vault.set_file_preview(fref.id, png)
            except Exception:  # an odd embedded PDF still gets stored
                text = None
        if text:
            text = clean_text(text) if len(text) < 200 else text.strip()
            ctx.vault.set_file_text(fref.id, text)
            att.draft.search_text = text[:20000]
            if not att.draft.summary:
                att.draft.summary = clean_text(text)[:300] or None
        if att.draft.file_id is None:
            att.draft.file_id = fref.id


# ---------------------------------------------------------------- the importer


class FhirImporter(BaseImporter):
    name = "fhir"
    source = "fhir"

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            return 0.0
        try:
            with open(path, "rb") as f:
                head = f.read(4096)
        except OSError:
            return 0.0
        if head[:4] == b"PK\x03\x04":
            return sniff_zip(path)
        if _is_fhir_head(head):
            return 0.95
        return 0.0

    def identify(self, path: Path) -> PatientHint | None:
        return check_patient(iter_path_resources(path))

    async def run(self, ctx: JobContext) -> None:
        import asyncio

        ctx.progress(0.05, "Reading your records…", force=True)
        w = who(ctx.vault, ctx.member_id)
        result = await asyncio.to_thread(lambda: map_resources(
            iter_path_resources(ctx.path), member_sex=w.sex, birth_date=w.birth_date))
        if result.excluded_results:
            ctx.note = ("MEDIKA left out incomplete, canceled or unsupported observations. "
                        "Check the final report for any missing results.")
        if not result.drafts and not result.patients:
            raise ImportProblem(ctx.note or "MEDIKA could not find any health records in this file.")
        ctx.patient = result.patient
        ctx.title = "Health record" + (f" for {result.patient.name}" if result.patient and result.patient.name else "")
        ctx.progress(0.5, "Saving…", force=True)

        def save() -> None:
            store_attachments(ctx, result)
            commit_drafts(ctx, result.drafts)
            ctx.review = any(d.held for d in result.drafts)

        await asyncio.to_thread(save)


def _member_sex(ctx: JobContext) -> str | None:
    try:
        return ctx.vault.get_member(ctx.member_id).sex if ctx.member_id else None
    except Exception:
        return None


def sniff_zip(path: Path) -> float:
    """A zip that is mostly FHIR JSON / NDJSON (and not an Apple Health export)."""
    try:
        zf = safety.open_zip(path)
    except ImportProblem:
        return 0.0
    with zf:
        try:
            items = safety.entries(zf)
        except ImportProblem:
            return 0.0
        if not items:
            return 0.0
        js = [e for e in items if e.name.lower().endswith((".json", ".ndjson"))]
        if not js:
            return 0.0
        fhir = 0
        for e in js[:20]:
            try:
                if _is_fhir_head(safety.head_of_entry(zf, e, 2048)):
                    fhir += 1
            except Exception:
                continue
        share = len(js) / len(items)
        if fhir and share >= 0.8:
            return 0.85
        return 0.0
