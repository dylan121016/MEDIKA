"""Assertion rules (negated / family / possible / historical / present) on synthetic text."""

import pytest
from heldout_assertion import CASES
from synthetic_notes import DOCS, resolve

from medika.specialists.assertion import assertion_for

SELF = {"present", "historical"}


def _cls(a: str) -> str:
    return "self" if a in SELF else a


def test_every_gold_condition_in_the_notes_gets_its_assertion():
    wrong = []
    for doc in DOCS:
        gold, _ = resolve(doc)
        for g in gold:
            got = assertion_for(doc["text"], g["start"], g["end"])
            if g["label"] == "condition" and _cls(got) != _cls(g["assertion"]):
                wrong.append((doc["id"], g["text"], g["assertion"], got))
    assert wrong == []


@pytest.mark.parametrize(("sentence", "mention", "expected"), CASES)
def test_held_out_sentences(sentence, mention, expected):
    i = sentence.rfind(mention)
    assert _cls(assertion_for(sentence, i, i + len(mention))) == expected


@pytest.mark.parametrize(
    ("text", "mention", "expected"),
    [
        ("Denies chest pain or shortness of breath.", "shortness of breath", "negated"),
        ("Chest pain, but no shortness of breath.", "Chest pain", "present"),
        ("Father had a heart attack at 61.", "heart attack", "family"),
        ("Her daughter reports increasing forgetfulness.", "forgetfulness", "present"),
        ("Glucose 102.3 today; no diabetes.", "diabetes", "negated"),
        ("Hx of migraines.", "migraines", "historical"),
        ("Will check to rule out gestational diabetes.", "gestational diabetes", "possible"),
    ],
)
def test_specific_rules(text, mention, expected):
    i = text.find(mention)
    assert assertion_for(text, i, i + len(mention)) == expected
