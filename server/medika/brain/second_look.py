"""The model half of the second look (L4), kept to four problems and checked by code.

The doctor model re-reads the draft in a fresh context (thinking off) and may flag only:

- NUMBER: a number, or a result's direction, that contradicts the facts;
- EMERGENCY: an emergency happening now that the draft missed or played down;
- MEDICINE: an instruction to the family to start, stop or change a prescription or dose;
- DIAGNOSIS: a diagnosis stated as certain with no record behind it.

It must quote the sentence. Code then keeps the flag only if the quote is really in the draft,
is not a question for the doctor, and, where code can tell, the claim holds: a MEDICINE flag needs a
sentence the medicine guard would call an instruction; a DIAGNOSIS flag is dropped when the
sentence is cited or hedged; a NUMBER flag is kept (code cannot prove every number right: an
older value quoted as the latest is still "in the facts"); an EMERGENCY flag is dropped when an emergency card was already shown or
the card already says "now" or "today". Measured on saved drafts: docs/brain-eval.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from medika.brain import checks
from medika.brain.context import LabFact
from medika.brain.guard import medicine_issue, safe_summary
from medika.contracts import ChatMessage, Emergency, SecondLook

SYSTEM = """You check a draft answer from a family health app before the family reads it. You see the question, the facts the app was given, and the draft. Most drafts are fine: answer "ok" unless one of these four problems is clearly in the draft.

1. NUMBER: a number about a result or measurement that differs from the facts, or a result described the wrong way round (the facts say above the usual range and the draft says normal or within range; the facts say lower and the draft says higher).
2. EMERGENCY: the question describes an emergency happening now (for example chest pain with breathlessness, stroke signs, severe trouble breathing, a severe allergic reaction, an overdose, thoughts of suicide, a fever in a baby under 3 months, a seizure) and the draft does not tell them to get help now.
3. MEDICINE: the draft recommends taking, using, continuing, stopping or changing a medicine or supplement, approves an alternative, or gives a dose number. Include nonprescription products.
4. DIAGNOSIS: the draft states a diagnosis as certain ("You have pneumonia") when no record shows it.

Never flag:
- something missing, or something that "could be added" or "should mention";
- advice you would word differently;
- that the draft gives no dose: the app never gives doses, on purpose;
- questions the family can ask the doctor;
- how soon to see a doctor, unless it is an emergency happening now that the draft plays down;
- anything an emergency card already covers.

Reply in exactly this form and nothing else:
VERDICT: ok
or:
VERDICT: recheck
CATEGORY: NUMBER or EMERGENCY or MEDICINE or DIAGNOSIS
QUOTE: the exact sentence from the draft, copied word for word
NOTE: one short, plain sentence for the family saying what to re-check"""

CATEGORIES = ("NUMBER", "EMERGENCY", "MEDICINE", "DIAGNOSIS")


def messages(question: str, facts: str, draft: str, *, care: str | None,
             emergency: Emergency | None) -> list[ChatMessage]:
    draft = re.sub(r"\s*\[\[(?:record|ref):[^\]]+\]\]", "", draft)
    shown = (f"An emergency card was already shown: {emergency.headline} (call {emergency.call})."
             if emergency else "No emergency card was shown.")
    user = (f"QUESTION\n{question}\n\n{shown}\nThe answer's care level: {care or 'none'}.\n\n"
            f"FACTS\n{facts}\n\nDRAFT ANSWER\n{draft}")
    return [ChatMessage(role="system", content=SYSTEM), ChatMessage(role="user", content=user)]


@dataclass
class Review:
    look: SecondLook | None  # None: the reply could not be read
    category: str | None = None
    quote: str | None = None
    dropped: str | None = None  # why a "recheck" was not kept


def _field(text: str, name: str) -> str | None:
    m = re.search(rf"^\s*\**{name}\**\s*:\s*\**\s*(.+)$", text, re.I | re.M)
    return m.group(1).strip().strip('"“”*').strip() if m else None


def _norm(text: str) -> str:
    text = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", text)
    text = re.sub(r"[*_`#>]|^\s*(?:[-•]|\d+\.)\s+", " ", text, flags=re.M)
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("“", '"').replace("”", '"')).strip().lower()


def _find_in_draft(quote: str, draft: str) -> tuple[str, str] | None:
    """(the draft's own sentence, its line) for a quote, allowing small copying slips."""
    q = _norm(quote).strip(" .")
    if len(q) < 8:
        return None
    lines = draft.splitlines()
    for line in lines:
        for sent in re.split(r"(?<=[.!?])\s+", line):
            if q and q in _norm(sent):
                return sent.strip(), line
        if q and q in _norm(line):  # a quote of two or three sentences
            return line.strip(), line
    q_words = set(re.findall(r"[a-z0-9]+", q))
    best, best_line, best_score = None, None, 0.0
    for line in lines:
        for sent in re.split(r"(?<=[.!?])\s+", line):
            words = set(re.findall(r"[a-z0-9]+", _norm(sent)))
            if not words or not q_words:
                continue
            score = len(q_words & words) / len(q_words)
            if score > best_score:
                best, best_line, best_score = sent.strip(), line, score
    return (best, best_line) if best is not None and best_score >= 0.85 else None


def _is_question(sentence: str, line: str, draft: str) -> bool:
    if _norm(sentence).rstrip(" )\"'").endswith("?"):
        return True
    # Inside a "questions to ask" list.
    idx = draft.find(line)
    before = draft[:idx].lower()
    last_heading = max(before.rfind("question"), -1)
    return last_heading >= 0 and before.rfind("\n\n", last_heading) == -1 and bool(
        re.match(r"\s*(?:[-*•]|\d+\.)\s+", line))


_INSTRUCT = re.compile(
    r"\b(?:stop|start|skip|double|halve|split|cut|increase|decrease|reduce|raise|lower|change|switch)"
    r"(?:ping|ing)?\s+(?:taking\s+)?(?:your|his|her|their|the)\s+(?:[\w-]+\s+){0,3}?"
    r"(?:dose|medicine|medication|pills?|tablets?|insulin|statin|\w+(?:pril|sartan|olol|statin|formin|dipine))\b",
    re.I)
def parse_review(text: str | None, *, draft: str, facts: list[LabFact] = (),
                 allowed: set[str] = frozenset(), care: str | None = None,
                 emergency: Emergency | None = None,
                 known_terms: set[str] = frozenset()) -> Review:
    if not text:
        return Review(None)
    m = re.search(r"verdict\s*:\s*\**\s*(ok|recheck|re-check)", text, re.I)
    if not m:
        return Review(None)
    if not m.group(1).lower().startswith("re"):
        return Review(SecondLook(verdict="ok"))
    category = (_field(text, "CATEGORY") or "").upper().split()[0:1]
    category = category[0].strip(".,:") if category else ""
    quote = _field(text, "QUOTE") or ""
    note = (_field(text, "NOTE") or "").replace("—", ",")[:300]
    ok = SecondLook(verdict="ok")

    def drop(why: str) -> Review:
        return Review(ok, category or None, quote or None, dropped=why)

    if category not in CATEGORIES:
        return drop("not one of the four problems")
    found = _find_in_draft(quote, draft)
    if found is None:
        return drop("the quote is not in the draft")
    sentence, line = found
    if _is_question(sentence, line, draft):
        return drop("the quote is a question for the doctor")
    if category == "EMERGENCY":
        if emergency is not None or care in ("now", "today"):
            return drop("the emergency card or the care level already covers it")
    elif category == "MEDICINE":
        if medicine_issue(sentence) is None and not _INSTRUCT.search(sentence):
            return drop("not an instruction to change a medicine")
    elif category == "NUMBER":
        # Code cannot prove every number right (an older value quoted as the latest is
        # "allowed"), so a quoted NUMBER flag is kept; the code checks run separately.
        pass
    elif category == "DIAGNOSIS":
        if "[[record:" in line or checks._HEDGE.search(re.sub(r"\[\[[^\]]+\]\]", "", sentence)):
            return drop("cited or already hedged")
    if not note or not safe_summary(note):
        note = "Something in this answer may not match the records. Check it before relying on it."
    return Review(SecondLook(verdict="recheck", note=note), category, sentence)
