"""The privacy filter add-on (capability "deid"): redact identifiers before sharing.

A 38 MB OpenMed PII model (e5-small, 8-bit, MLX) plus the rules in ``deid.py``. Returns the
redacted text and one Entity per removed span (label: name, birth_date, address, phone,
email, url, id_number, organization, age). An entity's ``text`` is its placeholder
("[name]"), never the identifier itself; share only ``SpecialistResult.text``.
"""

from __future__ import annotations

from pathlib import Path

from medika.contracts import Entity, SpecialistCapability, SpecialistInput, SpecialistResult
from medika.errors import BadRequest, ModelUnavailable
from medika.specialists import catalogue, deid


def redact_with(text: str, model_spans) -> tuple[str, list]:
    """Pure part: (redacted text, entities) from the PII tagger's spans."""
    raw = [(sp.start, sp.end, sp.type, sp.score) for sp in model_spans]
    spans = deid.combine(text, deid.model_spans(raw))
    # The entity's text is the placeholder, not the identifier, so nothing downstream can
    # leak it by accident; start/end still point into the original.
    entities = [
        Entity(text=deid.PLACEHOLDER.get(s.label, "[removed]"), label=s.label, start=s.start,
               end=s.end, score=round(float(s.score), 3))
        for s in spans
    ]
    return deid.redact(text, spans), entities


class Deidentifier:
    name = catalogue.DEIDENTIFIER.id
    capabilities: frozenset[SpecialistCapability] = frozenset({"deid"})

    def __init__(self, home: Path) -> None:
        self.home = home
        self._host = None

    def available(self) -> bool:
        return catalogue.addon_ready(catalogue.DEIDENTIFIER, self.home)

    def _hosted(self):
        if self._host is None:
            from medika.specialists.backends import ModelHost

            self._host = ModelHost({"pii": catalogue.repo_dir(catalogue.PII_REPO, self.home)})
        return self._host

    async def run(self, capability: SpecialistCapability, data: SpecialistInput) -> SpecialistResult:
        if capability != "deid":
            raise BadRequest("This add-on only removes personal details.")
        if not data.text or not data.text.strip():
            return SpecialistResult(specialist=self.name, text=data.text or "")
        if not self.available():
            raise ModelUnavailable("This add-on is not installed. Turn it on in Settings.")

        def work(models, t):
            return redact_with(t, models["pii"].tag(t))

        redacted, entities = await self._hosted().call(work, data.text)
        return SpecialistResult(specialist=self.name, entities=entities, text=redacted)

    async def aclose(self) -> None:
        if self._host is not None:
            await self._host.aclose()
