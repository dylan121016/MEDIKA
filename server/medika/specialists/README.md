# medika/specialists

**Owner:** specialists builder. Evaluation, licences and what was left out: `docs/specialists.md`.

Optional add-ons behind `contracts.Specialist`, downloaded only when the user turns them on:

| Name | Capability | Input → output |
|---|---|---|
| `openmed-tagger` | `ner` | `SpecialistInput(text)` → `entities`: label `condition`, `medication` or `test` (lab analytes), with span, score and, once the contract carries them, `normalized`, `code_system`/`code` (RxNorm or CVX) and `assertion` (present, negated, family, possible, historical) |
| `openmed-deid` | `deid` | `SpecialistInput(text)` → `text` with placeholders (`[name]`, `[phone]`, ...) and one entity per removed span |
| `openfda-medicine-labels` | `medicines` | `SpecialistInput(text="warfarin, Advil")` → `text`: what the labels say (one name: the label sections; several: the passages where one label names another or its class), with source and disclaimer. Structured: `medicine_labels.lookup_medicine(name)`, `medicine_labels.interactions_between(names)` |

Use from importers or brain:

```python
from medika.specialists import find
tagger = find(specialists, "ner")          # None unless installed and ready
if tagger:
    result = await tagger.run("ner", SpecialistInput(text=note))
    mine = [e for e in result.entities if getattr(e, "assertion", "present") in ("present", "historical")]
```

Only entities that are `present` or `historical` are this person's. Never file a `negated`,
`family` or `possible` mention as a condition. While `contracts.Entity` has no `assertion`
field the tagger fails closed and does not return those mentions at all, which is why the
`getattr` default above is safe.

The privacy filter's entities carry placeholders ("[name]") as text, never the identifier;
share only `SpecialistResult.text`.

## Files

- `__init__.py`: `load_specialists(home)` (cheap: no imports of MLX, no weights), `find`.
- `catalogue.py`: add-ons, their Hugging Face files (exact bytes, pinned revisions), licence,
  readiness checks. The runtime downloads into `models_dir()/specialists/<repo id>/`.
- `backends.py`: MLX token classifier and a one-thread model host with idle unload. The only
  module that imports `mlx`, `openmed` or `tokenizers`.
- `tagger.py`, `deidentifier.py`: the two specialists; their pure halves
  (`build_entities`, `redact_with`) are tested without models.
- `assertion.py`, `spans.py`, `medicines.py`, `deid.py`: deterministic rules, no model.
- `data/rxnorm_names.tsv`: RxNorm Current Prescribable Content (public domain), rebuilt with
  `data/build_rxnorm.py path/to/rrf data/rxnorm_names.tsv`.
- `medicine_labels.py`, `medicine_classes.py`: the openFDA medicine reference. The label list
  `data/medicine_labels.tsv` was chosen from the full openFDA export with
  `data/select_labels.py` (input `data/medicine_ingredients.txt`); `medika medicines build`
  fetches those labels at install into `models_dir()/specialists/medicine-labels.sqlite`.
  Never say "no interaction" when no passage is found: say the labels do not mention it.

Dependencies are in the `specialists` extra (`openmed`, `mlx`, `tokenizers`); the base
install works without them and `available()` is then False.

Tests: `server/tests/specialists/`. `test_real_models.py` runs the real add-ons with the
network blocked when they are installed (set `MEDIKA_REAL_MODELS_DIR`, default the app's own
models folder) and skips otherwise.
