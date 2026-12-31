"""Resolve a person named in a question without opening a chart.

Use names from the profile picker, including locked members. A match can
narrow a question to one profile, never widen it to the whole family.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from medika.contracts import Member

_RELATIONS = {
    "mother": "mum|mom|mother|mommy|mummy|mama|ma",
    "father": "dad|father|daddy|papa|pa",
    "daughter": "daughter", "son": "son", "wife": "wife", "husband": "husband",
    "partner": "partner|wife|husband",
    "grandmother": "grandma|granny|grandmother|nan|nana|nanna|gran",
    "grandfather": "grandpa|grandad|granddad|grandfather|gramps",
    "brother": "brother", "sister": "sister", "baby": "baby",
}

# A month in a report, a verb like "rose", and a question starting with
# "Will" should not silently change whose results are shown.
_COMMON = frozenset("""
    jan april may june july august dawn summer autumn winter faith hope grace joy angel
    ray will bill mark pat rose miles grant ivy lily art chase cole drew max gene
    frank rob stan sue chip chance sandy ash crystal reed jack pop page dale sky kit
    eve robin melody pearl case barb ty jul aug mar
""".split())
_BEFORE = re.compile(r"\b(?:can|could|should|does|did|has|is|help|tell|ask)\s+$")
_AFTER = re.compile(r"\s+(?:has|had|is|was|feels?|seems?|says?|takes?|needs?|can't|cannot|woke|reports)\b")


def _key(value: str) -> str:
    return " ".join(value.casefold().replace("’", "'").split())


def resolve(text: str, members: Sequence[Member]) -> Member | Literal["choose"] | None:
    """An explicit full name takes precedence over a shared first name or relation."""
    question = _key(text)
    names: dict[str, set[str]] = {}
    for m in members:
        full = _key(m.name)
        if not full:
            continue
        for label in {full, full.split()[0]}:
            if len(label) >= 2:
                names.setdefault(label, set()).add(m.id)

    found: set[str] = set()
    if names:
        # Match the longest whole name at each position, consuming its surname.
        labels = "|".join(re.escape(k) for k in sorted(names, key=len, reverse=True))
        for match in re.finditer(rf"(?<![\w-])({labels})('s)?(?![\w-])", question):
            label = match[1]
            if label in _COMMON and not match[2]:
                if not (_BEFORE.search(question[:match.start()]) or _AFTER.match(question[match.end():])):
                    continue
            found.update(names[label])

    for relation, words in _RELATIONS.items():
        if not re.search(rf"\b(?:my|our|the) (?:{words})\b|\b(?:{words})'s\b", question):
            continue
        fits = {m.id for m in members if _key(m.relation or "") in {relation, *words.split("|")}}
        if not found.intersection(fits):
            found.update(fits)

    if len(found) > 1:
        return "choose"
    return next((m for m in members if m.id in found), None)
