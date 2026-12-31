"""Topic lookup, deliberately narrower than the model's reference search.

Match whole topic names, not conditions that happen to mention a symptom
somewhere in an article. There is no diagnosis, personal ranking or history.
"""
from __future__ import annotations

import re
from pathlib import Path

from medika.contracts import ReadingTopic
from medika.knowledge import guides, labs, references


def _words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


# Only aliases for the same topic. Do not infer a disease from a symptom.
_PHRASES = (
    (r"\bthroat (?:is sore|hurts?|aches?)\b", "sore throat"),
    (r"\b(?:belly|tummy|stomach)(?: aches?| pain| hurts?| hurt)\b|\bstomachache\b", "abdominal pain"),
    (r"\b(?:head hurts?|headaches)\b", "headache"),
    (r"\bback (?:hurts?|aches?)\b", "back pain"),
    (r"\ballergies\b", "allergy"),
    (r"\bcoughing\b", "cough"),
    (r"\b(?:sleep better|better sleep|sleep tips|healthy sleep habits)\b", "healthy sleep"),
    (r"\b(?:cannot|can t|trouble|difficulty) (?:falling asleep|sleeping|sleep)\b", "insomnia"),
    (r"\b(?:a cold|cold symptoms)\b", "common cold"),
)
# Short aliases like "AS", "IT" and "MS" can have several meanings.
_SHORT = {"ldl", "hdl", "a1c", "tsh", "alt", "ast", "cbc", "crp", "psa", "wbc", "rbc", "b12"}


def _sections(text: str) -> dict[str, str]:
    """Keep complete, short Q&A sections together, including any qualifications."""
    headings = list(re.finditer(r"^(?:What|Where|Which|Who|How|Can|Why|When|Is|Are|Do) [^\n]{3,110}\?\s*$",
                                text, re.M))
    sections = {}
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        if 30 <= len(body) <= 2400 and not (i == 0 and heading.start() == 0):
            sections[heading.group().strip()] = body
    return sections


def lookup(question: str, *, home: Path) -> list[ReadingTopic]:
    text = _words(question)
    for pattern, alias in _PHRASES:
        text = re.sub(pattern, alias, text)
    if not text:
        return []
    # Longest matches first. A search for sleep apnea should not lead with sleep.
    candidates = []
    for lab in labs.LABS:
        if lab.kind == "lab" and lab.what:
            candidates.append((lab.key, lab.name, [lab.key, *lab.synonyms, *lab.loinc]))
    candidates.extend(references.topic_names(home=home))
    hits = []
    for key, title, aliases in candidates:
        for name in (title, *aliases):
            term = _words(name)
            if (len(term) < 4 and term not in _SHORT) or term.isnumeric():
                continue
            if term == "blood pressure" and term != _words(title):
                continue  # some articles list it as an alias for low blood pressure
            index = (" " + text + " ").find(" " + term + " ")
            if index >= 0:
                hits.append((-len(term), index, name != title, key, title))

    out: list[ReadingTopic] = []
    used = set()
    spans = []
    for length, start, _, key, title in sorted(hits):
        end = start - length
        if key in used or any(a <= start and end <= b for a, b in spans):
            continue
        if lab := labs.get(key):
            guide = guides.BY_KEY.get(key)
            out.append(ReadingTopic(title=title, source="MEDIKA test library",
                                    summary=lab.what + (" " + guide.insight if guide else ""),
                                    question=guide.question if guide else None,
                                    reference_id=guide.id if guide else None))
        elif ref := references.get(key, home=home):
            out.append(ReadingTopic(title=ref.title, source=ref.source, reference_id=ref.id,
                                    summary=references.snippet(ref, max_chars=440), sections=_sections(ref.text)))
        else:
            continue
        used.add(key)
        spans.append((start, end))
        if len(out) == 3:
            break
    return out
