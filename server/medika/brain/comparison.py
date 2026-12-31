"""Factual lab history. Only complete, unambiguous requests for known tests.

Do not interpret arbitrary questions, symptoms or advice requests here. These
answers also work before a model is installed. Every point is a real citation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from medika.brain.context import (change_amount, comparison_caution, difference, long_date,
                                  reading_snapshot, with_unit)
from medika.brain.records_section import trend_phrase
from medika.brain.selection import _label, _reading
from medika.contracts import LabPoint, LabSeries, Record, SourceRef, Vault
from medika.errors import BadRequest
from medika.knowledge import guides, labs
from medika.selected_labs import UNAVAILABLE

LIMIT = 8
SELECTED = "Compare these selected readings over time."
_PATTERNS = (
    re.compile(r"how (?:has|have|did) (?:my |the )?(.+?) chang(?:e|ed)(?: over time| together)?"),
    re.compile(r"(?:show(?: me)? |compare |chart )(?:my |the )?(.+?) (?:history|over time|trends?)"),
    re.compile(r"(?:chart|compare) (?:my |the )?(.+?)"),
    re.compile(r"(?:my )?(.+?) (?:history|trends?|over time)"),
    re.compile(r"(?:show(?: me)?|list|plot|graph) (?:my |the )?(.+?)(?: over time)?"),
    re.compile(r"what (?:was|is|were|are) my (?:last|latest|most recent) (.+?)(?: result| level)?"),
)


def _term(text: str) -> str:
    return " ".join(text.casefold().split())


def _names() -> dict[str, set[str]]:
    entries: dict[str, set[str]] = {}
    for lab in labs.LABS:
        if lab.kind != "lab":
            continue
        for name in (lab.key.replace("_", " "), lab.name, labs.display_name(lab.key), *lab.synonyms, *lab.loinc):
            if name and len(name) >= 2:
                entries.setdefault(_term(name), set()).add(lab.key)
    return entries


_NAMES = _names()


def requested(text: str) -> list[str]:
    """Match full names, common abbreviations or LOINC codes. No fuzzy matching."""
    if len(text) > 180:
        return []
    query = _term(text).removesuffix("?").removesuffix(".")
    for regex in _PATTERNS:
        if not (match := regex.fullmatch(query)):
            continue
        tests = re.split(r"\s*(?:, and |,| & | and | vs\.? )\s*", match[1])
        if not 1 <= len(tests) <= 3:
            continue
        keys = [_NAMES.get(t.removesuffix(" levels").removesuffix(" results")) for t in tests]
        if all(k and len(k) == 1 for k in keys):
            return list(dict.fromkeys(next(iter(k)) for k in keys))
    return []


@dataclass
class History:
    series: LabSeries
    points: list[LabPoint]
    caution: str | None
    limited: bool = False


def caution(s: LabSeries, points: list[LabPoint]) -> str | None:
    if any(p.revision for p in points):
        return "Check the latest version of each report before comparing these results."
    if any(not p.date for p in points):
        return "A test date is missing."
    if any(p.value is None for p in points):
        return "A result is in words or includes a limit. It cannot be plotted as an exact number."
    if not s.unit:
        return "The unit is missing."
    if len(points) < 2:
        return "Only one reading is available here."
    _, reason = _comparable_tail(s.model_copy(update={"points": points, "latest": points[-1]}))
    return reason


def evidence(s: LabSeries, p: LabPoint, *, comparable: bool, calculated: bool = False) -> LabEvidence:
    return LabEvidence(
        key=s.key, title=s.title, value=p.value, text=p.text, unit=s.unit if p.value is not None else p.original_unit,
        flag=p.flag, ref_low=p.ref_low, ref_high=p.ref_high, ref_text=p.ref_text, range_source=p.range_source,
        revision=p.revision, comparable=comparable, calculated=calculated,
    )


def _histories(vault: Vault, mid: str, keys: list[str], ids: set[str]) -> list[History]:
    groups = []
    for s in vault.lab_series(mid):
        points = [p for p in s.points if p.record_id in ids] if ids else s.points
        if not points or (not ids and s.key.split("--", 1)[0] not in keys):
            continue
        if any(not p.record_id for p in points):
            raise BadRequest(UNAVAILABLE)
        shown = points[-LIMIT:]
        reason = comparison_caution(s, shown)
        if len(points) > LIMIT and points[-LIMIT - 1].date == shown[0].date:
            reason = "A date has additional results. Open Health to check them together."
        groups.append(History(s, shown, reason, len(shown) != len(points)))
    if ids:
        if {p.record_id for h in groups for p in h.points} != ids:
            raise BadRequest(UNAVAILABLE)
        return groups
    # Don't guess which unit series the question names, or silently omit a test.
    matches = [[h for h in groups if h.series.key.split("--", 1)[0] == k] for k in keys]
    return [m[0] for m in matches] if all(len(m) == 1 for m in matches) else []


def _summary(h: History, *, joint_shape: bool = False) -> str:
    start, end = h.points[0], h.points[-1]
    title, unit = _label(h.series.title), _label(h.series.unit or "")
    name = f"**{title}**"
    chip = f"[[record:{end.record_id}]]"
    limit = f" Showing the last {LIMIT} readings only." if h.limited else ""
    if h.caution:
        if len(h.points) == 1:
            return f"{name} · {_reading(end, unit)}. {h.caution} {chip}"
        return f"{name}. {h.caution}{limit} {chip}"
    prev = h.points[-2]
    diff = difference(end.value, prev.value)
    if diff:
        amount = f"{change_amount(diff, unit)} {'higher' if diff > 0 else 'lower'}"
        change = (f"{name} was {with_unit(end.value, unit)} on {long_date(end.date)}. "
                  f"That’s {amount} than on {long_date(prev.date)} ({with_unit(prev.value, unit)}).")
    else:
        change = (f"{name} was {with_unit(end.value, unit)} on both {long_date(prev.date)} "
                  f"and {long_date(end.date)}.")
    if len(h.points) > 2 and not joint_shape:
        phrase = trend_phrase([(p.date, p.value) for p in h.points])
        if phrase:
            change += " " + phrase
        if start.value == end.value:
            change += " The first and last values shown are equal."
    return change + limit + " " + chip


def _shared_turn(histories: list[History]) -> str:
    """A shared low or high needs the same dates and one unambiguous turn for both."""
    if len(histories) != 2 or any(h.caution for h in histories):
        return ""
    a, b = histories
    if a.series.key.split("--", 1)[0] == b.series.key.split("--", 1)[0]:
        return ""
    if [p.date for p in a.points] != [p.date for p in b.points]:
        return ""
    steps = [(p.value - prev.value, q.value - last.value) for prev, p, last, q in
             zip(a.points, a.points[1:], b.points, b.points[1:])]
    if not steps or any(x * y <= 0 for x, y in steps):
        return ""
    turns = [i for i in range(1, len(steps)) if (steps[i][0] > 0) != (steps[i-1][0] > 0)]
    if len(turns) != 1:
        return ""
    day = long_date(a.points[turns[0]].date)
    if steps[0][0] < 0:
        return f"Both readings fell to their lowest values shown on {day}, then rose."
    return f"Both readings rose to their highest values shown on {day}, then fell."


def _together(a: History, b: History) -> str:
    if a.series.key.split("--", 1)[0] == b.series.key.split("--", 1)[0]:
        return "These units can’t be compared directly. Check the reports with your care team."
    if a.caution or b.caution:
        return ""
    first, second = [{p.date: p.value for p in h.points} for h in (a, b)]
    common = sorted(first.keys() & second.keys())
    if len(common) < 2:
        return "These tests have fewer than two dates in common. I can’t compare their changes over the same dates."
    earlier, later = common[-2:]
    diffs = [difference(numbers[later], numbers[earlier]) for numbers in (first, second)]
    if min(diffs) > 0:
        words = "both numbers rose"
    elif max(diffs) < 0:
        words = "both numbers fell"
    elif all(d == 0 for d in diffs):
        words = "neither number changed"
    elif 0 in diffs:
        words = "one number changed and the other stayed the same"
    else:
        words = "the two numbers moved in opposite directions"
    shared = "" if first.keys() == second.keys() else " Those are the last two shared dates."
    return (f"From {long_date(earlier)} to {long_date(later)}, {words}.{shared} "
            "The numbers alone can’t explain why.")


def compare(vault: Vault, mid: str, question: str, selected: list[Record] | None) -> tuple[str, list[SourceRef]] | None:
    keys = requested(question) if not selected else []
    ids = {r.id for r in selected} if selected and question == SELECTED else set()
    if not keys and not ids:
        return None
    histories = _histories(vault, mid, keys, ids)
    if not histories:
        return ("## What your records show\n\nI couldn’t find one matching set of readings for each test. "
                "Open Health to check the test names and units, then choose the readings you want to compare."), []
    paragraphs = ["## What your records show"]
    sources = []
    questions = []
    turn = _shared_turn(histories)
    if turn:
        paragraphs.append(f"{turn} The numbers alone can’t explain why.")
    elif len(histories) == 2 and (joint := _together(*histories)):
        paragraphs.append(joint)
    for h in histories:
        s = h.series
        for p in h.points:
            sources.append(SourceRef(
                record_id=p.record_id, date=p.date or None, label=s.title, kind="lab",
                reading=reading_snapshot(s, p, comparable=not h.caution, calculated=True),
            ))
        paragraphs.append(_summary(h, joint_shape=bool(turn)))
        guide = guides.BY_KEY.get(s.key.split("--", 1)[0])
        if guide and not any(r.reference_id == guide.id for r in sources) and len(questions) < 2:
            sources.append(SourceRef(reference_id=guide.id, label=guide.title, kind="reference",
                                     visit_question=guide.question))
            questions.append(f"{guide.question} [[ref:{guide.id}]]")
    if any((p.flag or "").startswith("critical") for h in histories for p in h.points):
        paragraphs.insert(1, "**A result is marked critical.** Check the test date and the report. "
                             "If this is a new result, contact your care team promptly.")
    if questions:
        paragraphs.extend(["**Questions for your visit**", *questions])
    return "\n\n".join(paragraphs), sources
