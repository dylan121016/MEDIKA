"""The tagger's deterministic half: merging the two taggers, lookup, normalisation, assertion."""

from medika.contracts import Entity
from medika.specialists import tagger
from medika.specialists.spans import Span


def _find(text, mention, n=0):
    i = -1
    for _ in range(n + 1):
        i = text.index(mention, i + 1)
    return i, i + len(mention)


def test_build_entities_end_to_end_without_models():
    text = ("Father had a heart attack. Denies chest pain. Glucose 128 mg/dL. "
            "Takes Zoloft and SERTRALINE 50MG. Tdap given. PRN.")
    s1, e1 = _find(text, "heart attack")
    s2, e2 = _find(text, "chest pain")
    s3, e3 = _find(text, "Glucose")
    s4, e4 = _find(text, "Zoloft")
    s5, e5 = _find(text, "PRN")
    disease = [Span(s1, e1, "DISEASE", 0.9), Span(s2, e2, "DISEASE", 0.95)]
    chemical = [Span(s3, e3, "CHEM", 0.9), Span(s4, e4, "CHEM", 0.9), Span(s5, e5, "CHEM", 0.6)]
    ents = tagger.build_entities(text, disease, chemical, drop_not_self=False)
    got = [(e.text, e.label) for e in ents]
    assert got == [
        ("heart attack", "condition"), ("chest pain", "condition"), ("Glucose", "test"),
        ("Zoloft", "medication"), ("SERTRALINE", "medication"), ("Tdap", "medication"),
    ]
    assert all(isinstance(e, Entity) for e in ents)
    # fail closed: without an assertion field, a relative's or denied condition is left out
    kept = tagger.build_entities(text, disease, chemical, drop_not_self=True)
    assert [e.text for e in kept] == ["Glucose", "Zoloft", "SERTRALINE", "Tdap"]
    if "assertion" in Entity.model_fields:  # once the contract carries it (requested from the lead)
        by = {e.text: e for e in tagger.build_entities(text, disease, chemical)}
        assert by["heart attack"].assertion == "family"
        assert by["chest pain"].assertion == "negated"
        assert by["Zoloft"].normalized == "sertraline" and by["Zoloft"].code == "36437"
    else:
        assert [e.text for e in tagger.build_entities(text, disease, chemical)] == [e.text for e in kept]


def test_known_medicine_beats_a_condition_claim_on_the_same_words():
    text = "Started on metformin."
    s, e = _find(text, "metformin")
    ents = tagger.build_entities(text, [Span(s, e, "DISEASE", 0.6)], [Span(s, e, "CHEM", 0.9)])
    assert [(x.text, x.label) for x in ents] == [("metformin", "medication")]


def test_unknown_chemical_inside_a_condition_keeps_the_condition():
    text = "Has carbon monoxide poisoning."
    s, e = _find(text, "carbon monoxide poisoning")
    si, ei = _find(text, "carbon monoxide")
    ents = tagger.build_entities(text, [Span(s, e, "DISEASE", 0.9)], [Span(si, ei, "CHEM", 0.9)])
    labels = [(x.text, x.label) for x in ents]
    assert labels == [("carbon monoxide poisoning", "condition")]


def test_disease_names_are_not_vaccines():
    text = "HPV positive. Had varicella at age 5. Admitted with pneumococcal pneumonia. Flu shot today."
    spans = [Span(*_find(text, m), "DISEASE", 0.9) for m in ("HPV", "varicella", "pneumococcal pneumonia")]
    ents = tagger.build_entities(text, spans, [], drop_not_self=False)
    assert [(x.text, x.label) for x in ents] == [
        ("HPV", "condition"), ("varicella", "condition"), ("pneumococcal pneumonia", "condition"),
        ("Flu shot", "medication"),
    ]


# ---------------------------------------------------------------- portal notes (importers, 2026-12-08)
# Sentences from tests/importers/epic_narrative.py; spans as the OpenMed taggers returned them
# (tests/importers/data/epic_narrative_tagger.json).

def _tag(text, disease_words, chemical_words=()):
    disease = [Span(*_find(text, w), "DISEASE", 0.9) for w in disease_words]
    chemical = [Span(*_find(text, w), "CHEM", 0.9) for w in chemical_words]
    return {e.text: e for e in tagger.build_entities(text, disease, chemical, drop_not_self=False)}


def test_a_screening_or_exam_named_after_a_condition_is_not_the_condition():
    text = ("DIABETES MANAGEMENT:\nFoot exam normal. Referred for diabetic eye exam.\n"
            "Depression screening: PHQ-2 score 0, negative. Influenza vaccine given. Hypertension, stable.")
    by = _tag(text, ["diabetic", "Depression", "Influenza", "Hypertension"])
    assert by["Depression"].label == "test" and by["diabetic"].label == "test"
    assert all(e.label != "condition" for k, e in by.items() if k.startswith("Influenza"))  # the vaccine, not flu
    assert by["Hypertension"].label == "condition"


def test_abbreviations_and_lay_wordings_share_one_name():
    text = ("Assessment: HTN, T2DM and HLD. Also DM2, GERD and Elevated cholesterol; Hypercholesterolemia. "
            "high blood pressure, diabetes mellitus, type 2. Migraines. Sore throat.")
    by = _tag(text, ["HTN", "T2DM", "HLD", "DM2", "GERD", "Elevated cholesterol", "Hypercholesterolemia",
                     "high blood pressure", "diabetes mellitus, type 2", "Migraines", "Sore throat"])
    norm = {k: v.normalized for k, v in by.items()}
    assert norm["HTN"] == norm["high blood pressure"] == "hypertension"
    assert norm["T2DM"] == norm["DM2"] == norm["diabetes mellitus, type 2"] == "type 2 diabetes mellitus"
    assert norm["HLD"] == norm["Elevated cholesterol"] == norm["Hypercholesterolemia"] == "hyperlipidemia"
    assert norm["GERD"] == "gastroesophageal reflux disease"
    assert norm["Migraines"] == "migraine"
    assert norm["Sore throat"] == "sore throat"  # not a long-term condition: left as written
    assert all(v.code is None for v in by.values())  # names only, no codes


def test_high_cholesterol_is_a_condition_not_the_medicine_cholesterol():
    text = "History of high blood pressure, type 2 diabetes and high cholesterol. Takes atorvastatin."
    by = _tag(text, ["high blood pressure", "type 2 diabetes"], ["cholesterol", "atorvastatin"])
    assert "cholesterol" not in by
    assert by["high cholesterol"].label == "condition" and by["high cholesterol"].normalized == "hyperlipidemia"
    assert by["atorvastatin"].label == "medication"
