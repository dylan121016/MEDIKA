"""The answer card (design §9): parse, repair and make safe what the model wrote.

The model's card is a suggestion. Code decides the parts that matter for safety:

- ``care`` is never less urgent than the red-flag screen's floor (an emergency is ``now``,
  an urgent hit at least ``today``), so a model cannot talk an emergency down;
- ``call`` is always the configured emergency number when ``care == "now"``;
- unknown keys are dropped, synonyms coerced ("urgent" → "today", "see a doctor this week"
  → "this_week"), lists trimmed, and every string stripped of citation markers;
- possibility names that read as a diagnosis of the person ("You have …") are softened.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from medika.brain.guard import safe_summary
from medika.contracts import AnswerCard, Possibility

CARE_ORDER = ["self_care", "routine", "this_week", "today", "now"]

_CARE_SYNONYMS = {
    "now": "now", "emergency": "now", "immediately": "now", "call 911": "now", "emergency room": "now",
    "today": "today", "urgent": "today", "same day": "today", "same_day": "today",
    "within 24 hours": "today", "24 hours": "today", "urgent care": "today",
    "this week": "this_week", "this_week": "this_week", "soon": "this_week",
    "within a week": "this_week", "few days": "this_week",
    "routine": "routine", "next visit": "routine", "non-urgent": "routine",
    "not urgent": "routine", "when convenient": "routine",
    "self care": "self_care", "self_care": "self_care", "self-care": "self_care",
    "home": "self_care", "home care": "self_care", "none": "self_care",
}
_KIND_SYNONYMS = {
    "symptom": "symptom", "symptoms": "symptom", "result": "result", "results": "result",
    "lab": "result", "labs": "result", "test": "result", "general": "general",
    "medicine": "general", "medication": "general", "image": "symptom", "photo": "symptom",
}
_LISTS = ("at_home", "watch_for", "ask_the_doctor")
_CITES = re.compile(r"\s*\[\[?(?:record:|ref:)?[RM]?[\w:-]*\]?\]")


def _clean_text(value: Any, max_len: int = 400) -> str:
    from medika.brain.wording import plain

    text = "" if value is None else str(value)
    text = _CITES.sub("", text)
    text = re.sub(r"\[([^\[\]]{2,80})\]", r"(\1)", text)  # "Lifestyle [diet]" → "Lifestyle (diet)"
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower() in ("none", "n/a", "na", "nothing", "-", "nothing specific", "none known"):
        return ""
    cleaned = plain(text).replace("—", ",")
    if not safe_summary(cleaned):
        return ""
    return cleaned[:max_len]


def _care(value: Any) -> str | None:
    if value is None:
        return None
    v = str(value).strip().lower().replace("-", " ").strip(". ")
    if v in CARE_ORDER:
        return v
    if v.replace(" ", "_") in CARE_ORDER:
        return v.replace(" ", "_")
    if v in _CARE_SYNONYMS:
        return _CARE_SYNONYMS[v]
    for key in sorted(_CARE_SYNONYMS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", v):
            return _CARE_SYNONYMS[key]
    return None


def _soften(name: str) -> str:
    return re.sub(r"^(?:you|he|she|they) (?:have|has|are having|is having)\s+(?:an?\s+)?", "",
                  name, flags=re.I).strip().capitalize() if name else name


def extract_json(text: str) -> dict[str, Any] | None:
    """The first JSON object in ``text``, tolerating trailing commas, comments and prose."""
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    end = None
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    blob = text[start:end] if end else text[start:] + "}" * max(depth, 0)
    for attempt in (blob, re.sub(r",\s*([}\]])", r"\1", re.sub(r"//[^\n]*", "", blob))):
        try:
            data = json.loads(attempt)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            continue
    return None


def parse_card(text: str | None, *, floor: str | None = None, call: str = "911",
               default_kind: str = "general") -> AnswerCard | None:
    """Validate and repair a card. Returns None when there is nothing usable (and no floor)."""
    data = extract_json(text or "") or {}
    if not data and floor is None:
        return None
    kind = _KIND_SYNONYMS.get(str(data.get("kind", "")).strip().lower(), default_kind)
    care = _care(data.get("care")) or _care(data.get("urgency")) or ("routine" if floor is None else floor)
    reason = _clean_text(data.get("care_reason") or data.get("reason") or "", 300)
    if floor is not None and CARE_ORDER.index(care) < CARE_ORDER.index(floor):
        # An explanation for a lower level ("wait for your next visit")
        # contradicts the action on a card escalated by the safety screen.
        care, reason = floor, ""
    if not reason:
        reason = {
            "now": "Some of what you describe needs help right away.",
            "today": "This should be checked by a doctor today.",
            "this_week": "Worth seeing a doctor in the next few days.",
            "routine": "Worth mentioning at your next check-up.",
            "self_care": "This can usually be looked after at home.",
        }[care]
    possibilities: list[Possibility] = []
    given: list[Any] = []
    raw_poss = data.get("possibilities") or []
    if isinstance(raw_poss, list):
        for p in raw_poss[:5]:
            if isinstance(p, str):
                p = {"name": p}
            if not isinstance(p, dict):
                continue
            from medika.brain.wording import plain_name

            name = plain_name(_soften(_clean_text(p.get("name") or p.get("title"), 120)))
            if not name:
                continue
            common = p.get("common")
            if isinstance(common, str):
                common = common.strip().lower() not in ("false", "no", "rare", "less common")
            possibilities.append(Possibility(
                name=name,
                why_it_fits=_clean_text(p.get("why_it_fits") or p.get("for") or p.get("supports"), 300),
                why_it_may_not=_clean_text(p.get("why_it_may_not") or p.get("against"), 300),
                common=True if common is None else bool(common),
            ))
            given.append(common)
    possibilities = _likelihood_tags(possibilities, given)
    lists: dict[str, list[str]] = {}
    for key in _LISTS:
        raw = data.get(key) or []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list):
            raw = []
        lists[key] = [t for t in (_clean_text(x, 240) for x in raw if x) if t][:6]
    return AnswerCard(
        kind=kind, care=care, care_reason=reason, possibilities=possibilities,
        call=call if care == "now" else None, **lists,
    )


def _likelihood_tags(possibilities: list[Possibility], given: list[Any]) -> list[Possibility]:
    """Tag "common" only when the possibilities differ; when they are all the same, or the
    model left it out, there is nothing to tell apart (``common = None`` once the contract
    allows it; until then True, which the interface shows for every one)."""
    differ = len({g for g in given if g is not None}) > 1
    out = []
    for p, g in zip(possibilities, given):
        value = bool(g) if differ else None
        try:
            out.append(Possibility(name=p.name, why_it_fits=p.why_it_fits,
                                   why_it_may_not=p.why_it_may_not, common=value))
        except Exception:  # contract still says bool
            out.append(Possibility(name=p.name, why_it_fits=p.why_it_fits,
                                   why_it_may_not=p.why_it_may_not,
                                   common=True if value is None else value))
    return out


_TEXT_CARE = [
    ("now", r"\b(?:call (?:911|999|112|000|111|an ambulance)|right now|emergency (?:department|room)|go to (?:the )?(?:er|a&e))\b"),
    ("today", r"\b(?:today|same day|within (?:a few|24) hours|urgent care|this evening|tonight)\b"),
    ("this_week", r"\b(?:this week|in the next few days|within a few days|within a week|in a few days)\b"),
    ("routine", r"\b(?:next (?:routine |regular )?(?:visit|check-?up|appointment)|routine)\b"),
    ("self_care", r"\b(?:at home|home care|look(?:ed)? after at home|rest and fluids)\b"),
]


def card_from_text(answer: str, *, floor: str | None, call: str, kind: str) -> AnswerCard:
    """A minimal card built in code from what the answer itself says about care (used only
    when the model wrote no card twice). The most urgent level the text names wins."""
    low = answer.lower()
    care = None
    for level, pat in _TEXT_CARE:
        if re.search(pat, low):
            care = level
            break
    care = more_urgent(care or "routine", floor) or "routine"
    reasons = {
        "now": "Some of what is described needs help right away.",
        "today": "The answer above suggests a doctor should see this today.",
        "this_week": "The answer above suggests seeing a doctor in the next few days.",
        "routine": "Worth mentioning at the next check-up.",
        "self_care": "This can usually be looked after at home; see the answer above for what to watch for.",
    }
    questions = [q.strip(" -*") for q in re.findall(r"^\s*(?:[-*]|\d+\.)\s+(.+\?)\s*$", answer, re.M)][:4]
    return AnswerCard(kind=kind if kind in ("symptom", "result", "general") else "general",
                      care=care, care_reason=reasons[care], ask_the_doctor=questions,
                      call=call if care == "now" else None)


def more_urgent(a: str | None, b: str | None) -> str | None:
    if a is None:
        return b
    if b is None:
        return a
    return a if CARE_ORDER.index(a) >= CARE_ORDER.index(b) else b


def check_readings(card: AnswerCard, keep: Callable[[str], bool], *, result: bool = False) -> AnswerCard:
    """Filter secondary text, never suppress a call number or urgency level."""
    edits = {k: [s for s in getattr(card, k) if keep(s)] for k in _LISTS}
    possibilities = []
    for p in card.possibilities:
        if keep(p.name):
            possibilities.append(p.model_copy(update={
                k: s if keep(s) else "" for k, s in (
                    ("why_it_fits", p.why_it_fits), ("why_it_may_not", p.why_it_may_not))
            }))
    reason = card.care_reason if keep(card.care_reason) else "Check the original results with a clinician."
    if result:
        edits["kind"] = "result"
        if card.care in ("routine", "self_care"):
            # A question about a test does not call for a list of diagnoses or
            # reassurance that it is safe to wait. Preserve every escalation.
            possibilities = []
            edits["at_home"] = []
            reason = ("Check the date, units and reference range on the report. Ask how the result "
                      "fits with symptoms and earlier tests.")
    return card.model_copy(update={**edits, "possibilities": possibilities, "care_reason": reason})
