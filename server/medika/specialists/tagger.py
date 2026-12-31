"""The entity tagger add-on: conditions and medicines in free text (capability "ner").

Two small OpenMed models (a disease tagger and a chemical tagger, both trained on BC5CDR
PubMed abstracts) run through MLX; then deterministic code does the rest:

- medicines.classify drops abbreviations and turns lab analytes ("Glucose 128 mg/dL") into
  label "test";
- medicines.find_known adds RxNorm names and vaccines the chemical tagger missed;
- medicines.normalise maps each medicine to its RxNorm ingredient and RxCUI;
- assertion.assertion_for marks negated, family, possible and historical mentions.

Procedures and anatomy are not tagged: no model we tried was good enough (docs/specialists.md).
"""

from __future__ import annotations

from pathlib import Path

from medika.contracts import Entity, SpecialistCapability, SpecialistInput, SpecialistResult
from medika.errors import BadRequest, ModelUnavailable
from medika.specialists import catalogue, conditions as cond_names, medicines
from medika.specialists.assertion import assertion_for
from medika.specialists.spans import Span

_ENTITY_FIELDS = set(Entity.model_fields)


def make_entity(text: str, start: int, end: int, label: str, score: float | None, **extra) -> Entity:
    """Build an Entity, adding normalized/code/assertion only if the contract has them."""
    data = {"text": text[start:end], "label": label, "start": start, "end": end,
            "score": None if score is None else round(float(score), 3)}
    data.update({k: v for k, v in extra.items() if k in _ENTITY_FIELDS})
    return Entity(**data)


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


# Until contracts.Entity carries `assertion`, a caller cannot tell "Denies chest pain" from
# "chest pain". Fail closed: leave out mentions that are not this person's (negated,
# family, possible) rather than return them looking like facts.
SELF_ASSERTIONS = ("present", "historical")


def build_entities(text: str, disease: list[Span], chemical: list[Span],
                   *, drop_not_self: bool | None = None) -> list[Entity]:
    """Pure post-processing of the two taggers' spans (unit-tested without models).

    ``drop_not_self`` defaults to True while the contract has no ``assertion`` field."""
    if drop_not_self is None:
        drop_not_self = "assertion" not in _ENTITY_FIELDS
    conditions = [(sp.start, sp.end, sp.score) for sp in disease]

    # medicine candidates: the chemical tagger, plus names found by lookup
    cands: list[tuple[int, int, float | None]] = [(sp.start, sp.end, sp.score) for sp in chemical]
    for s, e, _kind in medicines.find_known(text):
        # a known name replaces a tagged span that overlaps it and is shorter or unknown
        cands = [c for c in cands if not (_overlap((s, e), c[:2]) and (
            c[1] - c[0] < e - s or medicines.normalise(text[c[0]:c[1]]) is None))]
        if not any(_overlap((s, e), c[:2]) for c in cands):
            cands.append((s, e, None))

    cands = [(s, medicines.trim_dose(text, s, e), score) for s, e, score in cands]
    others: list[tuple[int, int, str, float | None, dict]] = []
    measured: dict[tuple[int, int], str] = {}
    for s, e, score in sorted(cands):
        mc = cond_names.measure_condition(text, s, e)
        if mc:  # "high cholesterol": a condition, not the medicine cholesterol
            if not any(_overlap((mc[0], e), c[:2]) for c in conditions):
                conditions.append((mc[0], e, score))
                measured[(mc[0], e)] = mc[1]
            continue
        vac = medicines.vaccine(text[s:e])
        if vac:
            label, extra = "medication", {"normalized": vac[0], "code_system": "CVX", "code": vac[1]}
        else:
            label = medicines.classify(text, s, e)
            if label is None:
                continue
            extra = {}
            n = medicines.normalise(text[s:e]) if label == "medication" else None
            if n:
                extra = {"normalized": n.ingredient, "code": n.rxcui,
                         "code_system": "RxNorm" if n.rxcui else None}
        clash = [c for c in conditions if _overlap((s, e), c[:2])]
        if clash:
            # a chemical inside a longer condition ("iron deficiency anemia", "insulin
            # resistance"), or an unknown one, leaves the condition alone; a known medicine
            # over the same words ("metformin" tagged as both) replaces it
            inside = any(c[0] <= s and e <= c[1] and (c[1] - c[0]) > (e - s) for c in clash)
            if inside or not extra:
                continue
            conditions = [c for c in conditions if c not in clash]
        others.append((s, e, label, score, extra))

    out = []
    for s, e, score in sorted(conditions):
        a = assertion_for(text, s, e)
        if cond_names.is_service(text, e):  # "Depression screening", "diabetic eye exam": a test or service
            out.append(make_entity(text, s, e, "test", score, assertion=a,
                                   normalized=" ".join(text[s:e].lower().split())))
            continue
        if drop_not_self and a not in SELF_ASSERTIONS:
            continue
        out.append(make_entity(text, s, e, "condition", score, assertion=a,
                               normalized=measured.get((s, e)) or cond_names.canonical(text[s:e])))
    for s, e, label, score, extra in others:
        a = assertion_for(text, s, e)
        if drop_not_self and a not in SELF_ASSERTIONS and label != "test":
            continue
        out.append(make_entity(text, s, e, label, score, assertion=a, **extra))
    return sorted(out, key=lambda x: (x.start, x.end))


class EntityTagger:
    name = catalogue.TAGGER.id
    capabilities: frozenset[SpecialistCapability] = frozenset({"ner"})

    def __init__(self, home: Path) -> None:
        self.home = home
        self._host = None

    def available(self) -> bool:
        return catalogue.addon_ready(catalogue.TAGGER, self.home)

    def _hosted(self):
        if self._host is None:
            from medika.specialists.backends import ModelHost

            self._host = ModelHost({
                "disease": catalogue.repo_dir(catalogue.DISEASE_REPO, self.home),
                "chemical": catalogue.repo_dir(catalogue.PHARMA_REPO, self.home),
            })
        return self._host

    async def run(self, capability: SpecialistCapability, data: SpecialistInput) -> SpecialistResult:
        if capability != "ner":
            raise BadRequest("This add-on only finds conditions and medicines.")
        if not data.text or not data.text.strip():
            return SpecialistResult(specialist=self.name)
        if not self.available():
            raise ModelUnavailable("This add-on is not installed. Turn it on in Settings.")
        text = data.text

        def work(models, t):
            return build_entities(t, models["disease"].tag(t), models["chemical"].tag(t))

        entities = await self._hosted().call(work, text)
        return SpecialistResult(specialist=self.name, entities=entities)

    async def aclose(self) -> None:
        if self._host is not None:
            await self._host.aclose()
