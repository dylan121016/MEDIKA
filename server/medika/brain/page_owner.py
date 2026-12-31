"""Whose page is it? Decided in code before the model writes a word (QA pass 5).

A page attached in chat can name someone other than the person being asked about: a
neighbour's thyroid result, a scan for "Jane Q Doe". The answer must not explain it as the
selected person's own. Importers record the name and birth date a file shows
(``Import.patient``); this module compares them with the family, strictly:

- both birth dates known: equal means the same person, different means a different person;
- otherwise the first and the last name must both appear on the page;
- anything weaker ("J Rivera", "Elena" alone) is not a clear match.

``Vault.match_member`` is looser on purpose (it suggests whose file an import is) and is
not used here.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Sequence

from medika.contracts import Member, PatientHint
from medika.importers.base import MixedPatients
from medika.importers.identity import PatientCheck

# "confirmed": the person said in Add a record that the page is the selected member's.
OwnerKind = Literal["match", "confirmed", "family", "other", "unsure", "unnamed", "mixed"]


@dataclass
class PageOwner:
    kind: OwnerKind
    name: str | None = None  # the name as the page shows it, tidied
    member: Member | None = None  # the family member the page is for (kind "family")
    hint: PatientHint | None = None

    @property
    def first(self) -> str | None:
        """What to call the page's person in a sentence: their first name."""
        if self.member is not None:
            return self.member.name.split()[0]
        if not self.name:
            return None
        parts = self.name.split()
        return parts[0] if parts else None


def _tokens(text: str | None) -> list[str]:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return [t for t in re.findall(r"[a-z]+", text.lower())]


def tidy_name(name: str | None) -> str | None:
    """"DOMINGUES, RAFAEL" → "Rafael Domingues"; "jane q doe" → "Jane Q Doe"."""
    if not name or not name.strip():
        return None
    n = name.strip()
    if "," in n:
        last, _, rest = n.partition(",")
        n = f"{rest.strip()} {last.strip()}".strip()
    n = re.sub(r"\s+", " ", n)
    if n.isupper() or n.islower():
        n = " ".join(w[:1].upper() + w[1:].lower() for w in n.split(" "))
    return n


def same_person(hint: PatientHint, member: Member) -> bool | None:
    """True: clearly this member. False: clearly not. None: cannot tell."""
    hb = (hint.birth_date or "")[:10] or None
    mb = (member.birth_date or "")[:10] or None
    page = set(_tokens(hint.name))
    names = _tokens(member.name)
    first, last = (names[0], names[-1]) if names else (None, None)
    if hb and mb:
        if hb != mb:
            return False
        # Twins can share a surname and birthday. Require the given
        # name when a full name is available, or ask if only initials match.
        if not page:
            return True
        if first and first in page:
            return True if len(names) == 1 or last in page or len(page) == 1 else None
        if last and last in page:
            return False if any(len(t) > 1 for t in page - {last}) else None
        return False
    if not page or not names:
        return None
    if first in page and last in page:
        return True
    if not ({t for t in names if len(t) > 1} & page):
        return False
    return None  # some overlap ("Elena", "J Rivera"): not clear


def decide(hints: Sequence[PatientHint | None], member: Member | None,
           members: Sequence[Member]) -> PageOwner:
    """Whose page it is, from the patient hints of the attached imports."""
    check = PatientCheck()
    try:
        for page in hints:
            check.observe(page)
    except MixedPatients:
        return PageOwner("mixed")
    hint = check.patient
    if hint is None or not (hint.name or hint.birth_date):
        return PageOwner("unnamed")
    name = tidy_name(hint.name)
    candidates = {m.id: m for m in members}
    if member:
        candidates[member.id] = member
    clear = [m for m in candidates.values() if same_person(hint, m) is True]
    if len(clear) > 1:
        return PageOwner("unsure", name=name, hint=hint)
    if clear:
        match = member is not None and clear[0].id == member.id
        return PageOwner("match" if match else "family", name=name, member=clear[0], hint=hint)
    if member is not None and same_person(hint, member) is None:
        return PageOwner("unsure", name=name, hint=hint)
    return PageOwner("other", name=name, hint=hint)
