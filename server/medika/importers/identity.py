"""Check explicit patient identities within a single import, before committing it."""
from __future__ import annotations

import re
import unicodedata

from medika.contracts import PatientHint
from medika.importers.base import MixedPatients


class PatientCheck:
    """Missing details are common. Conflicting details require separate files.

    Compare patient names independently of word order, accents, and single
    initials. A shared family name or date of birth alone cannot override
    conflicting given names. Keep identifiers only for this comparison.
    """

    def __init__(self) -> None:
        self.name: set[str] = set()
        self.birth: str | None = None
        self.identifiers: dict[str, str] = {}
        self.patient: PatientHint | None = None

    def identifier(self, system: str | None, value: str | None) -> None:
        if value and isinstance(value, str) and isinstance(system, str) and system:
            if self.identifiers.setdefault(system, value) != value:
                raise MixedPatients()

    def observe(self, patient: PatientHint | None) -> None:
        if not patient:
            return
        if patient.birth_date:
            day = patient.birth_date[:10]
            if self.birth and day != self.birth:
                raise MixedPatients()
            self.birth = day
        normal = unicodedata.normalize("NFKD", (patient.name or "").casefold())
        normal = "".join(c for c in normal if not unicodedata.combining(c))
        tokens = {s for s in re.findall(r"[^\W\d_]+", normal) if len(s) > 1}
        if not (self.name <= tokens or tokens <= self.name):
            raise MixedPatients()
        if len(tokens) > len(self.name):
            self.name = tokens
        old = self.patient
        self.patient = PatientHint(
            name=(old.name if old else None) or patient.name,
            birth_date=self.birth,
            sex=(old.sex if old else None) or patient.sex,
        )
