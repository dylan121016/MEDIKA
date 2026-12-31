"""The typed, read-only HealthKit snapshot. See companion/Shared/HealthSnapshot.swift.

The phone cannot name a vault profile, set a record ID, send a file, include
notes or request edits. Its readings are validated again at the vault boundary.
"""
from __future__ import annotations

import re
from datetime import date as Day, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from medika.contracts import Flag, RecordIn
from medika.errors import BadRequest
from medika.importers.apple_health import TYPES
from medika.importers.common import Draft, fact_key

MAX_BYTES = 2 * 1024 * 1024
MAX_READINGS = 5_000
SOURCE_NAME = "MEDIKA for iPhone"
Number = Annotated[float, Field(gt=-1e15, lt=1e15, allow_inf_nan=False)]

# Apple Health type identifier suffix and fixed storage unit. A peer cannot
# choose the title, units or code for a vital sign.
_VITALS = {
    "steps": ("StepCount", None),
    "restingHeartRate": ("RestingHeartRate", "/min"),
    "weight": ("BodyMass", "kg"),
    "exerciseMinutes": ("AppleExerciseTime", "min"),
    "walkingDistance": ("DistanceWalkingRunning", "km"),
    "oxygenSaturation": ("OxygenSaturation", "%"),
    "respiratoryRate": ("RespiratoryRate", "/min"),
    "heartRateVariability": ("HeartRateVariabilitySDNN", "ms"),
    "bloodGlucose": ("BloodGlucose", "mg/dL"),
    "sleep": ("Sleep", "h"),
    "bloodPressure": ("BloodPressure", "mmHg"),
}
_SINGLES = {"weight", "bloodGlucose", "bloodPressure"}
_INVALID = "MEDIKA could not verify these readings. Check both apps for updates and try again."


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    kind: str
    date: str | None = Field(None, max_length=35)
    value: Number | None = None
    diastolic: Number | None = None
    title: str | None = Field(None, min_length=1, max_length=90)
    code: str | None = Field(None, pattern=r"^[0-9]{1,7}-[0-9]$")
    text: str | None = Field(None, min_length=1, max_length=120)
    unit: str | None = Field(None, min_length=1, max_length=48)
    low: Number | None = None
    high: Number | None = None
    range: str | None = Field(None, min_length=1, max_length=140)
    flag: Flag | None = None
    revision: Literal["amended", "corrected"] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.date is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d\d:\d\d))?", self.date):
                raise ValueError("date")
            if not 1900 <= Day.fromisoformat(self.date[:10]).year <= 2200:
                raise ValueError("date")
            datetime.fromisoformat(self.date)
        if self.kind == "lab":
            if not self.title or (self.text is None) == (self.value is None) or self.diastolic is not None:
                raise ValueError("result")
            if self.low is not None and self.high is not None and self.low > self.high:
                raise ValueError("range")
            for field in (self.title, self.text, self.unit, self.range):
                if field is not None and (not field.strip() or not field.isprintable()):
                    raise ValueError("field")
        else:
            if self.kind not in _VITALS or self.value is None or self.value < 0 or not self.date:
                raise ValueError("measurement")
            if self.kind not in _SINGLES and len(self.date) != 10:
                raise ValueError("daily")
            if self.kind == "bloodPressure":
                if not self.value or not self.diastolic or self.diastolic < 0:
                    raise ValueError("pair")
            elif self.diastolic is not None:
                raise ValueError("diastolic")
            if any(x is not None for x in (self.title, self.code, self.text, self.unit,
                                           self.low, self.high, self.range, self.flag, self.revision)):
                raise ValueError("extra")
        return self

    def draft(self) -> Draft:
        detail = {"source": SOURCE_NAME}
        if self.kind == "lab":
            if self.revision:
                detail["fhir_status"] = self.revision
            return Draft(
                kind="lab", title=self.title, code=self.code, code_system="LOINC" if self.code else None,
                occurred_at=self.date, status="completed", value_num=self.value, value_text=self.text,
                unit=self.unit, ref_low=self.low, ref_high=self.high, ref_text=self.range, flag=self.flag,
                detail=detail, key=fact_key("lab", self.code, self.title, self.date,
                                            self.value if self.value is not None else self.text, self.unit),
            )
        t, unit = _VITALS[self.kind]
        text = None
        key = f"ah|{t}|{self.date}"
        if self.kind == "sleep":
            title, code = "Sleep", "93832-4"
        elif self.kind == "bloodPressure":
            title, code = "Blood pressure", "85354-9"
            text = f"{self.value:g}/{self.diastolic:g}"
            detail.update(systolic=self.value, diastolic=self.diastolic)
        else:
            title, code, _ = TYPES[t]
        if self.kind in _SINGLES:
            # Apple export.xml uses this timestamp spelling. Reuse the same
            # dedupe key where the original day, time, zone and reading match.
            start = datetime.fromisoformat(self.date).strftime("%Y-%m-%d %H:%M:%S %z")
            key = f"ah|{t}|{start}|{text or f'{self.value:.4g}'}"
        else:
            detail["daily"] = True
        return Draft(kind="vital", title=title, code=code, code_system="LOINC" if code else None,
                     occurred_at=self.date, value_num=self.value, value_text=text,
                     unit=unit, key=key, detail=detail)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    version: Literal[1]
    readings: list[Reading] = Field(min_length=1, max_length=MAX_READINGS)


def records(data: bytes | bytearray, member_id: str) -> list[RecordIn]:
    if len(data) > MAX_BYTES:
        raise BadRequest("Send fewer readings at once.")
    try:
        packet = Snapshot.model_validate_json(data)
    except ValidationError:
        raise BadRequest(_INVALID) from None
    unique = {}
    for r in packet.readings:
        rec = r.draft().to_record(member_id=member_id, source="apple_health", import_id=None)
        if unique.setdefault(rec.dedupe_key, rec) != rec:
            # Never let two conflicting versions of a result silently compete.
            raise BadRequest("Some readings conflict. Try a smaller selection.")
    return list(unique.values())
