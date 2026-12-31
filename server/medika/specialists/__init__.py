"""Optional add-on models behind the Specialist plug-in interface. Owner: specialists.

``load_specialists(home)`` is called once at app start. It is cheap: it builds two small
objects, downloads nothing, loads no weights and imports no model library (MLX, OpenMed and
tokenizers are imported only when a specialist first runs). Both add-ons are always
returned; ``available()`` says whether each is installed and ready right now, so an add-on
the user turns on later works without a restart.

Add-ons (see docs/specialists.md for the evaluation and licences):

- ``openmed-tagger`` (capability ``ner``): conditions and medicines in free text, with
  RxNorm normalisation and negation/family/possible/historical assertions.
- ``openmed-deid`` (capability ``deid``): redacts identifiers before sharing.
- ``openfda-medicine-labels`` (capability ``medicines``): what the FDA label says about a
  medicine or a combination, from a reference built at install (``medika medicines build``).
"""

from __future__ import annotations

from pathlib import Path

from medika.contracts import Specialist
from medika.specialists.catalogue import ADDONS, describe
from medika.specialists.deidentifier import Deidentifier
from medika.specialists.medicine_labels import MedicineReference
from medika.specialists.tagger import EntityTagger

__all__ = ["ADDONS", "Deidentifier", "EntityTagger", "MedicineReference", "describe", "find",
           "load_specialists"]


def load_specialists(home: Path) -> list[Specialist]:
    return [EntityTagger(home), Deidentifier(home), MedicineReference(home)]


def find(specialists, capability: str) -> Specialist | None:
    """The first available specialist with ``capability``, or None. For importers and brain:
    ``tagger = find(specialists, "ner")``."""
    for s in specialists:
        if capability in s.capabilities and s.available():
            return s
    return None
