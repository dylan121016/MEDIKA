"""Who a mention is about and whether it is affirmed: deterministic rules, no model.

A tagger finds "chest pain" in "Denies chest pain" and "breast cancer" in "Her mother had
breast cancer". Neither is this person's condition, and an importer must not file them as
one. This module gives every span an assertion, in the spirit of NegEx/ConText (Chapman et
al.): it looks at the words before the span, inside the same clause, and sometimes just
after it.

    present     "54 y/o M with HTN"
    negated     "Denies chest pain", "no evidence of stroke", "no melanoma"
    family      "Father had a heart attack", "family history of colon cancer"
    possible    "might be asthma", "to rule out gestational diabetes", "may cause drowsiness"
    historical  "history of breast cancer", "Hx of migraines"

Order of precedence: family, then possible, then negated, then historical, else present.
Measured on the frozen synthetic set in tests/specialists (see docs/architecture.md).
"""

from __future__ import annotations

import re
from typing import Literal

Assertion = Literal["present", "negated", "family", "historical", "possible"]

# A clause ends at sentence punctuation, a line break, a semicolon or a colon, and at words
# that turn the sentence ("but", "however"). A full stop only counts when followed by space
# or the end, so "102.3" and "1.4" do not split.
_BOUNDARY = re.compile(r"(?:[.!?](?=\s|$)|[\n;:]|\b(?:but|however|although|though|except|apart from)\b)", re.I)
_WINDOW_WORDS = 8

_RELATIVE = (
    r"(?:mother|father|mom|mum|dad|parents?|brother|sister|siblings?|grandmother|grandfather|"
    r"grandparents?|grandma|grandpa|aunt|uncle|cousin|maternal|paternal)"
)
_FAMILY_BEFORE = re.compile(
    r"\b(?:family history|family hx|fhx?)\b"
    # a relative, up to three words, then a verb of having. The words between must not be
    # a reporting verb or a pronoun: "his mother reports he has been wheezing" is about him.
    rf"|\b{_RELATIVE}\b(?:\W+(?!(?:reports?|reported|says|said|states|stated|notes|noted|"
    rf"thinks|mentions|he|she|they|patient)\b)\w+){{0,3}}?\W+"
    rf"(?:had|has|have|having|with|died|diagnosed|history|suffered|passed)\b",
    re.I,
)
_NO_FAMILY = re.compile(r"\b(?:no|denies|negative)\b.{0,20}\bfamily (?:history|hx)\b", re.I)
_FAMILY_AFTER = re.compile(rf"^\W{{0,3}}\(?\s*(?:in\s+(?:his|her|their)\s+)?{_RELATIVE}\b", re.I)

_POSSIBLE_BEFORE = re.compile(
    r"\b(?:possibl[ey]|probabl[ey]|likely|might|may|could|suspect(?:ed)?|suspicion|"
    r"concern(?:ing)? for|worried about|rule out|r/o|questionable|query|differential)\b|\?",
    re.I,
)
_POSSIBLE_AFTER = re.compile(r"^\W{0,3}(?:\?|is suspected|suspected|not excluded|cannot be excluded)", re.I)

_NEGATED_BEFORE = re.compile(
    r"\b(?:no|not|denie[sd]|deny|denying|without|negative for|free of|absence of|absent|"
    r"never had|no evidence of|no signs? of)\b",
    re.I,
)
_NEGATED_AFTER = re.compile(
    r"^\W{0,3}(?:was |is |were |has been )?(?:ruled out|excluded|absent|not (?:seen|present|found))",
    re.I,
)

_HISTORICAL_BEFORE = re.compile(
    r"\b(?:history of|hx of|h/o|past medical history|pmh|previous(?:ly)?|prior|past|former(?:ly)?|"
    r"in the past|years ago|as a child|resolved)\b",
    re.I,
)


def _clause(text: str, start: int, end: int) -> tuple[str, str]:
    """Words before the span in its clause (at most _WINDOW_WORDS) and text after it."""
    left_full = text[:start]
    cut = 0
    for m in _BOUNDARY.finditer(left_full):
        cut = m.end()
    left = left_full[cut:]
    words = left.split()
    if len(words) > _WINDOW_WORDS:
        left = " ".join(words[-_WINDOW_WORDS:])
    right_full = text[end:]
    m = _BOUNDARY.search(right_full)
    right = right_full[: m.start()] if m else right_full
    return left, right[:60]


def assertion_for(text: str, start: int, end: int) -> Assertion:
    """The assertion of the span ``text[start:end]``."""
    left, right = _clause(text, start, end)
    if _FAMILY_BEFORE.search(left) or _FAMILY_AFTER.search(right):
        if _NO_FAMILY.search(left):  # "no family history of X": nobody has it
            return "negated"
        return "family"
    if _POSSIBLE_BEFORE.search(left) or _POSSIBLE_AFTER.search(right):
        return "possible"
    if _NEGATED_BEFORE.search(left) or _NEGATED_AFTER.search(right):
        return "negated"
    if _HISTORICAL_BEFORE.search(left):
        return "historical"
    return "present"
