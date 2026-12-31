"""Conditions and medicines found in free text by the specialists' entity tagger.

Owner: importers. Used on notes, Word letters, C-CDA narrative sections that have no
structured entries, and text read off photos and scans. Only mentions the tagger marks as
the person's own (``present`` or ``historical``) are proposed; ``negated``, ``family`` and
``possible`` mentions never become records. Proposals are model-read items: confidence below
1, so the import asks the person to check them. When no tagger is installed this does
nothing (the clerk is kept for lab tables).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable

from medika.contracts import SpecialistInput
from medika.importers.base import JobContext
from medika.importers.common import Draft, clean_text, fact_key, same_condition

log = logging.getLogger(__name__)

CONFIDENCE = 0.8
MAX_TEXT = 40_000
OWN = ("present", "historical")
MIN_SCORE = 0.8  # real medicine and condition mentions score ~0.95; lab analytes ~0.6


def without_table_rows(text: str, rows) -> str:
    """The text with the lines the lab-table reader already used taken out: "POTASSIUM 4.2
    mmol/L" is a result, not a medicine the person takes."""
    used = {r.raw.strip() for r in rows}
    return "\n".join(ln for ln in text.splitlines() if ln.strip() not in used)


def _is_test_name(*names: str | None) -> bool:
    from medika.db.labcatalog import lookup

    for n in names:
        if n and lookup(n) is not None:
            return True
    return False


def tagger(ctx: JobContext):
    try:
        from medika.specialists import find
    except ImportError:
        return None
    try:
        return find(list(ctx.specialists or ()), "ner")
    except Exception:
        return None


def _words(s: str | None) -> list[str]:
    import re

    return re.findall(r"[a-z0-9]+", (s or "").lower())


def _already_listed(name: str, existing: list[list[str]]) -> bool:
    """'metformin' is already listed when a title like 'Metformin 500 mg tablet' exists."""
    w = _words(name)
    if not w:
        return True
    n = len(w)
    return any(e[i:i + n] == w for e in existing for i in range(len(e) - n + 1))


def same_fact(kind: str, name: str, existing: str) -> bool:
    """``name`` is already said by ``existing``: for conditions the same words in any order
    ("Diabetes mellitus type 2" in "Type 2 diabetes mellitus without complication"), for
    medicines the name inside a fuller title ("metformin" in "Metformin 500 mg tablet")."""
    if kind == "condition" and same_condition(name, existing):
        return True
    return _already_listed(name, [_words(existing)])


_ABBREVIATION = re.compile(r"^[A-Z][A-Z0-9]{1,4}$")
_SENTENCE_END = re.compile(r"(?:[.!?](?=\s|$)|\n)")


def evidence(text: str, start: int, end: int) -> str | None:
    """The sentence (or line) of ``text`` holding the span, cleaned; None if the span is
    not in the text. A suggestion is always shown with the words it was read from."""
    if not (0 <= start < end <= len(text)):
        return None
    left = 0
    for m in _SENTENCE_END.finditer(text, 0, start):
        left = m.end()
    m = _SENTENCE_END.search(text, end)
    right = m.end() if m else len(text)
    sent = clean_text(text[left:right]).strip(" |")
    if len(sent) > 300:  # a run-on line: the words around the mention
        a, b = max(0, start - 120), min(len(text), end + 120)
        sent = ("…" if a else "") + clean_text(text[a:b]) + ("…" if b < len(text) else "")
    return sent or None


def names_a_thing(title: str, not_names: Iterable[str | None]) -> bool:
    """``title`` is the document's own title, a section heading, the organisation or a
    clinician (or a part of a title), never a finding: "Summary of Care from Kaiser" is
    not a condition (owner, 2026-12-09)."""
    t = " ".join(_words(title))
    if not t:
        return True
    for n in not_names:
        w = " ".join(_words(n))
        if w and (t == w or f" {t} " in f" {w} "):
            return True
    return False


def note_kind(section: str | None, code: str | None = None) -> str:
    """Plain words for the kind of note a mention came from (web: "A visit note from …")."""
    s = (section or "").lower()
    if code in ("18842-5", "8648-8") or "discharge" in s or "hospital course" in s:
        return "discharge summary"
    if code in ("11506-3", "10164-2", "51848-0", "51847-2", "11488-4") or re.search(
            r"progress|visit|office|assessment|history of present|consult|clinic", s):
        return "visit note"
    return "note"


async def propose(ctx: JobContext, text: str, *, when: str | None, file_id: str | None,
                  existing: Iterable[str] = (), kinds: Iterable[str] = ("condition", "medication"),
                  section: str | None = None, section_code: str | None = None, suggest: bool = False,
                  not_names: Iterable[str | None] = ()) -> list[Draft]:
    """Proposed records for the person's own conditions and medicines in ``text``.
    ``kinds`` limits what is proposed: a document whose own list of diagnoses (or
    medicines) was already read gets no tagged ones of that kind, because prose around a
    list (return-if instructions, the hospital course) mentions things the person does not
    have.

    ``suggest`` (structured downloads, design L13): what a note mentions is an optional
    suggestion beside a finished import, never a review that blocks it. Every proposal
    carries the sentence it was read from (``detail.evidence``), and ``not_names`` (the
    document's title, the section heading, the organisation, the author) are never one."""
    tg = tagger(ctx)
    text = (text or "").strip()
    if tg is None or not text:
        return []
    try:
        res = await tg.run("ner", SpecialistInput(text=text[:MAX_TEXT]))
    except Exception:
        log.warning("entity tagger failed on import %s", ctx.import_id, exc_info=True)
        return []
    existing = list(existing)
    have = {clean_text(t).lower() for t in existing}
    names = {w for n in (getattr(ctx.patient, "name", None),) for w in _words(n) if len(w) > 2}
    if ctx.member_id:
        try:
            names |= {w for w in _words(ctx.vault.get_member(ctx.member_id).name) if len(w) > 2}
        except Exception:
            pass
    allowed = set(kinds)
    not_names = [*not_names, section]
    out: list[Draft] = []
    for e in res.entities:
        if e.label not in ("condition", "medication") or e.label not in allowed:
            continue
        if "\n" in (e.text or ""):
            continue  # ran across two lines (a heading into the next row): not one mention
        if getattr(e, "code_system", None) == "CVX":
            continue  # a vaccine named in the text (given, due or declined) is not a medicine taken
        if set(_words(e.text)) <= names:
            continue  # a person's name read as a condition
        assertion = getattr(e, "assertion", None) or "present"
        if assertion not in OWN:
            continue
        if e.score is not None and e.score < MIN_SCORE:
            continue
        if _is_test_name(e.text, e.normalized):
            continue  # "Potassium", "Vitamin D", "BUN": lab test names, never a medicine or condition
        raw = clean_text(e.normalized or e.text)
        if len(raw) < 3:
            continue
        if (e.label == "condition" and _ABBREVIATION.match(clean_text(e.text)) and not getattr(e, "code", None)
                and _words(e.normalized) == _words(e.text)):
            # An abbreviation the tagger could not expand ("HTN" is "hypertension" in
            # ``normalized``): MEDIKA cannot tell which listed condition it is, so it would
            # offer one the person already has. Expanded ones are matched by their name.
            continue
        title = raw[0].upper() + raw[1:]
        if names_a_thing(title, not_names) or names_a_thing(e.text, not_names):
            continue
        said = evidence(text, e.start, e.end) if e.start is not None and e.end is not None else None
        if not said or clean_text(e.text).lower() not in said.lower():
            continue  # no sentence it was read from, no proposal
        if (title.lower() in have or clean_text(e.text).lower() in have
                or any(same_fact(e.label, raw, x) for x in existing)):
            continue
        have.add(title.lower())
        existing.append(title)
        code_system = getattr(e, "code_system", None)
        code = getattr(e, "code", None)
        out.append(Draft(
            kind=e.label, title=title, occurred_at=when, file_id=file_id,  # type: ignore[arg-type]
            status="active" if assertion == "present" else "unknown",
            code_system=code_system, code=code, confidence=CONFIDENCE,
            detail={"read_from": "tagged in the text", "mention": e.text, "assertion": assertion,
                    "evidence": said, **({"section": section} if section else {}),
                    **({"suggestion": True, "note_kind": note_kind(section, section_code),
                        **({"note_date": when[:10]} if when else {})} if suggest else {})},
            held=True,
            key=fact_key(e.label, code, title, when, "tagged"),
        ))
    if out and not suggest:
        ctx.review = True
    return out


def propose_sync(ctx: JobContext, text: str, **kw) -> list[Draft]:
    """``propose`` from a worker thread (importers parse in threads; the tagger is async)."""
    if tagger(ctx) is None:
        return []
    if ctx.loop is None:
        return asyncio.run(propose(ctx, text, **kw))
    fut = asyncio.run_coroutine_threadsafe(propose(ctx, text, **kw), ctx.loop)
    return fut.result(timeout=300)
