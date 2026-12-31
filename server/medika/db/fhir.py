"""Export one family member's records as a FHIR R4 Bundle (type ``collection``). Owner: vault.

For taking records to a new doctor or another app. Every record becomes the closest FHIR
resource: labs and measurements -> Observation (blood pressure with systolic and diastolic
components), condition -> Condition, medication -> MedicationStatement, allergy ->
AllergyIntolerance, immunization -> Immunization, procedure -> Procedure, encounter ->
Encounter, everything else -> DocumentReference (title, date and summary; originals are
not embedded). Values are exported exactly as stored, in their original units.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ulid import ULID

from medika import config
from medika.contracts import Member, Record, now_iso
from medika.db import labcatalog

SYSTEMS = {
    "LOINC": "http://loinc.org",
    "SNOMED": "http://snomed.info/sct",
    "RxNorm": "http://www.nlm.nih.gov/research/umls/rxnorm",
    "ICD-10": "http://hl7.org/fhir/sid/icd-10-cm",
    "CVX": "http://hl7.org/fhir/sid/cvx",
}
UCUM = "http://unitsofmeasure.org"
INTERPRETATION = {
    "low": ("L", "Low"), "high": ("H", "High"), "critical_low": ("LL", "Critical low"),
    "critical_high": ("HH", "Critical high"), "normal": ("N", "Normal"), "abnormal": ("A", "Abnormal"),
}


def _concept(rec: Record) -> dict[str, Any]:
    concept: dict[str, Any] = {"text": rec.title}
    if rec.code:
        system = SYSTEMS.get(rec.code_system or "", rec.code_system)
        coding = {"code": rec.code, "display": rec.title}
        if system:
            coding["system"] = system
        concept["coding"] = [coding]
    return concept


# MEDIKA's normalised unit spelling -> its UCUM code. Units not listed go out as text only.
_UCUM = {
    "mg/dL": "mg/dL", "mmol/L": "mmol/L", "umol/L": "umol/L", "nmol/L": "nmol/L",
    "pmol/L": "pmol/L", "g/dL": "g/dL", "g/L": "g/L", "mg/L": "mg/L", "ng/mL": "ng/mL",
    "pg/mL": "pg/mL", "ng/dL": "ng/dL", "ug/dL": "ug/dL", "U/L": "U/L", "mIU/L": "m[IU]/L",
    "uIU/mL": "u[IU]/mL", "%": "%", "fL": "fL", "pg": "pg", "10^3/uL": "10*3/uL",
    "10^6/uL": "10*6/uL", "mL/min/1.73m2": "mL/min/{1.73_m2}", "mg/g": "mg/g", "kg": "kg",
    "lb": "[lb_av]", "cm": "cm", "in": "[in_i]", "kg/m2": "kg/m2", "mmHg": "mm[Hg]",
    "bpm": "/min", "/min": "/min", "°C": "Cel", "°F": "[degF]", "s": "s", "h": "h",
    "mEq/L": "meq/L", "mmol/mol": "mmol/mol", "mm/h": "mm/h",
}


def _quantity(value: float | Decimal, unit: str | None) -> dict[str, Any]:
    q: dict[str, Any] = {"value": value}
    if unit:
        q["unit"] = unit
        code = _UCUM.get(labcatalog.norm_unit(unit))
        if code:
            q.update(system=UCUM, code=code)
    return q


def _period(rec: Record) -> dict[str, str] | None:
    if not rec.occurred_at and not rec.ended_at:
        return None
    p = {}
    if rec.occurred_at:
        p["start"] = rec.occurred_at
    if rec.ended_at:
        p["end"] = rec.ended_at
    return p


def _observation(rec: Record, subject: dict[str, str]) -> dict[str, Any]:
    category = "vital-signs" if rec.kind == "vital" else "laboratory"
    obs: dict[str, Any] = {
        "resourceType": "Observation", "status": "final",
        "category": [{"coding": [{
            "system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": category,
        }]}],
        "code": _concept(rec), "subject": subject,
    }
    if rec.occurred_at:
        obs["effectiveDateTime"] = rec.occurred_at
    if labcatalog.series_key(rec.title, rec.code) == labcatalog.BP_KEY:
        sys_v = rec.value_num if rec.value_num is not None else rec.detail.get("systolic")
        dia_v = rec.detail.get("diastolic")
        if dia_v is None and rec.value_text and "/" in rec.value_text:
            try:
                sys_v, dia_v = (float(x) for x in rec.value_text.split("/", 1))
            except ValueError:
                pass
        obs["code"] = {"coding": [{"system": SYSTEMS["LOINC"], "code": "85354-9",
                                   "display": "Blood pressure panel"}], "text": "Blood pressure"}
        obs["component"] = [
            {"code": {"coding": [{"system": SYSTEMS["LOINC"], "code": code, "display": name}]},
             "valueQuantity": _quantity(float(v), "mmHg")}
            for code, name, v in (("8480-6", "Systolic blood pressure", sys_v),
                                  ("8462-4", "Diastolic blood pressure", dia_v))
            if v is not None
        ]
    elif rec.value_num is not None:
        obs["valueQuantity"] = _quantity(rec.value_num, rec.unit)
    elif rec.value_text:
        obs["valueString"] = rec.value_text
    if rec.ref_low is not None or rec.ref_high is not None or rec.ref_text:
        rng: dict[str, Any] = {}
        if rec.ref_low is not None:
            rng["low"] = _quantity(rec.ref_low, rec.unit)
        if rec.ref_high is not None:
            rng["high"] = _quantity(rec.ref_high, rec.unit)
        if rec.ref_text:
            rng["text"] = rec.ref_text
        obs["referenceRange"] = [rng]
    if rec.flag in INTERPRETATION:
        code, display = INTERPRETATION[rec.flag]
        obs["interpretation"] = [{"coding": [{
            "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
            "code": code, "display": display,
        }]}]
    if rec.provider:
        obs["performer"] = [{"display": rec.provider}]
    return obs


def _resource(rec: Record, subject: dict[str, str]) -> dict[str, Any]:
    note = [{"text": rec.summary}] if rec.summary else None
    if rec.kind in ("lab", "vital"):
        res = _observation(rec, subject)
    elif rec.kind == "condition":
        status = {"resolved": "resolved", "active": "active"}.get(rec.status or "active", "active")
        res = {
            "resourceType": "Condition", "code": _concept(rec), "subject": subject,
            "clinicalStatus": {"coding": [{
                "system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": status,
            }]},
        }
        if rec.occurred_at:
            res["onsetDateTime"] = rec.occurred_at
        if rec.ended_at:
            res["abatementDateTime"] = rec.ended_at
    elif rec.kind == "medication":
        res = {
            "resourceType": "MedicationStatement",
            "status": {"active": "active", "stopped": "stopped", "completed": "completed"}.get(
                rec.status or "", "unknown"),
            "medicationCodeableConcept": _concept(rec), "subject": subject,
        }
        if period := _period(rec):
            res["effectivePeriod"] = period
        dose = " ".join(str(rec.detail[k]) for k in ("dose", "route", "frequency") if rec.detail.get(k))
        if dose:
            res["dosage"] = [{"text": dose}]
        if rec.detail.get("reason"):
            res["reasonCode"] = [{"text": str(rec.detail["reason"])}]
    elif rec.kind == "allergy":
        res = {"resourceType": "AllergyIntolerance", "code": _concept(rec), "patient": subject}
        if rec.occurred_at:
            res["recordedDate"] = rec.occurred_at
        if rec.detail.get("reaction"):
            reaction: dict[str, Any] = {"manifestation": [{"text": str(rec.detail["reaction"])}]}
            if rec.detail.get("severity") in ("mild", "moderate", "severe"):
                reaction["severity"] = rec.detail["severity"]
            res["reaction"] = [reaction]
    elif rec.kind == "immunization":
        res = {
            "resourceType": "Immunization", "status": "completed", "vaccineCode": _concept(rec),
            "patient": subject, "occurrenceDateTime": rec.occurred_at or rec.created_at,
        }
    elif rec.kind == "procedure":
        res = {"resourceType": "Procedure", "status": "completed", "code": _concept(rec), "subject": subject}
        if rec.occurred_at:
            res["performedDateTime"] = rec.occurred_at
    elif rec.kind == "encounter":
        res = {
            "resourceType": "Encounter", "status": "finished",
            "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB"},
            "type": [_concept(rec)], "subject": subject,
        }
        if period := _period(rec):
            res["period"] = period
        if rec.provider:
            res["serviceProvider"] = {"display": rec.provider}
    else:  # document, imaging, note, symptom
        text = rec.summary or rec.value_text
        res = {
            "resourceType": "DocumentReference", "status": "current", "subject": subject,
            "type": {"text": rec.kind}, "description": f"{rec.title}: {text}" if text else rec.title,
            "content": [{"attachment": {"title": rec.title}}],
        }
        if rec.occurred_at:
            res["date"] = rec.occurred_at if "T" in rec.occurred_at else rec.occurred_at + "T00:00:00Z"
        note = None
    if note and res["resourceType"] in ("Observation", "Condition", "MedicationStatement",
                                         "AllergyIntolerance", "Immunization", "Procedure"):
        res["note"] = note
    res["id"] = rec.id
    res["meta"] = {"source": f"{config.APP_NAME.lower()}:{rec.source}"}
    return res


def _urn(ulid_text: str) -> str:
    try:
        return f"urn:uuid:{ULID.from_str(ulid_text).to_uuid()}"
    except (ValueError, TypeError):
        return f"urn:medika:{ulid_text}"


def member_bundle(member: Member, records: list[Record]) -> dict[str, Any]:
    patient: dict[str, Any] = {"resourceType": "Patient", "id": member.id, "name": [{"text": member.name}]}
    if member.sex in ("female", "male"):
        patient["gender"] = member.sex
    elif member.sex:
        patient["gender"] = "other" if member.sex == "other" else "unknown"
    if member.birth_date:
        patient["birthDate"] = member.birth_date
    subject = {"reference": _urn(member.id), "display": member.name}
    entries = [{"fullUrl": _urn(member.id), "resource": patient}]
    for rec in records:
        entries.append({"fullUrl": _urn(rec.id), "resource": _resource(rec, subject)})
    return {
        "resourceType": "Bundle", "type": "collection", "timestamp": now_iso(),
        "meta": {"source": f"{config.APP_NAME} {config.VERSION}"}, "entry": entries,
    }
