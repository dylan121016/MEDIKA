"""The "What your records show" section, written by code the moment the facts are ready.

The family reads their own records within a second or two, before the model has said
anything; the model then writes only "What it could mean" and the card. Every number,
difference and trend word here comes from code (context.LabFact), so the model has nothing
to restate. A page attached with the question comes first, marked as not yet checked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from medika.brain.context import (Context, LabFact, change_amount, difference, long_date, mentions,
                                  month_year, with_unit)
from medika.contracts import ANSWER_SECTIONS, Member

MAX_FACTS = 4


@dataclass
class AttachedReading:
    """What MEDIKA read from a page attached with the question (not yet in the records)."""

    name: str
    value: float | None
    unit: str
    value_text: str | None = None
    flag: str | None = None
    range_text: str | None = None
    # Exactly as the page printed them, for a page that is not the asker's (no judging).
    printed_unit: str | None = None
    page_flag: str | None = None  # the page's own H/L mark, if it printed one
    printed_name: str | None = None


@dataclass
class Attached:
    label: str  # "the page you attached" / the file name
    ready: bool  # MEDIKA has finished reading it
    readings: list[AttachedReading] = field(default_factory=list)
    text: str | None = None  # the page's text, when there is no structured reading
    # Importers are asking who the page is for (Import.needs == "member"): nothing has been
    # read into results until the person answers.
    waiting: bool = False

    @property
    def stop_here(self) -> bool:
        """Nothing for the model to answer from yet: still reading, or waiting to be told
        whose page it is with no results read."""
        return not self.ready or (self.waiting and not self.readings)


def _whose(member: Member | None) -> tuple[str, str]:
    """("Your", "your") or ("Rosa's", "her")-style possessives for sentences."""
    if member is None:
        return "The family's", "their"
    rel = (member.relation or "").strip().lower()
    if rel in ("me", "self", "myself"):
        return "Your", "your"
    pron = (member.pronouns or "").lower()
    poss = "her" if pron.startswith("she") else "his" if pron.startswith("he") else "their"
    if not pron:
        poss = {"female": "her", "male": "his"}.get(member.sex or "", "their")
    return f"{member.name.split()[0]}'s", poss


SHAPES = {
    "rising": "has been going up",
    "falling": "has been coming down",
    "steady": "has stayed about the same",
    "up_down": "went up, then came down",
    "down_up": "came down, then went up",
    "mixed": "has gone up and down",
}
WIGGLE = 0.25  # a step back smaller than this share of the series' own range is noise


def _no_reversal(vals: list[float], up: bool, tol: float) -> bool:
    """True when the series never moves against ``up`` by more than ``tol`` from its best so far."""
    best = vals[0]
    for v in vals[1:]:
        if (up and best - v > tol) or (not up and v - best > tol):
            return False
        best = max(best, v) if up else min(best, v)
    return True


def _turn(vals: list[float]) -> tuple[str, int] | None:
    """("up_down", i) or ("down_up", i): one clear turn at index i, each leg moving at least
    a quarter of the range with no reversal bigger than the wiggle allowance."""
    rng = max(vals) - min(vals)
    tol = WIGGLE * rng
    for shape, i in (("up_down", vals.index(max(vals))), ("down_up", vals.index(min(vals)))):
        if i in (0, len(vals) - 1):
            continue
        first, second = vals[: i + 1], vals[i:]
        up_first = shape == "up_down"
        if (abs(vals[i] - vals[0]) >= WIGGLE * rng and abs(vals[-1] - vals[i]) >= WIGGLE * rng
                and _no_reversal(first, up_first, tol) and _no_reversal(second, not up_first, tol)):
            return shape, i
    return None


def trend_shape(values: list[float]) -> str | None:
    """The shape of a series (oldest first), in code: "rising", "falling", "steady",
    "up_down", "down_up" or "mixed". Small steps back are judged against the series' own
    range, so creatinine 1.02, 1.08, 1.12, 1.17, 1.21, 1.18, 1.22, 1.19 is rising, not
    "up and down" (QA pass 5), and 26, 21, 19, 31, 38 is down then up, not a steady rise."""
    vals = [v for v in values if v is not None]
    if len(vals) < 3:
        return None
    base = max(abs(v) for v in vals) or 1.0
    rng = max(vals) - min(vals)
    if rng / base <= 0.05:
        return "steady"
    tol = WIGGLE * rng
    net = vals[-1] - vals[0]
    if net >= rng * 0.5 and _no_reversal(vals, True, tol):
        return "rising"
    if -net >= rng * 0.5 and _no_reversal(vals, False, tol):
        return "falling"
    turn = _turn(vals)
    return turn[0] if turn else "mixed"


def trend_phrase(points: list[tuple[str, float]]) -> str | None:
    """"Since June 2023 it has been going up." / "Since June 2023 it went up until March
    2025, then came down." The words, the turn and its month all come from code."""
    vals = [v for _, v in points]
    shape = trend_shape(vals)
    if shape is None:
        return None
    since = month_year(points[0][0])
    turn = _turn(vals) if shape in ("up_down", "down_up") else None
    if turn:
        when = month_year(points[turn[1]][0])
        verb = ("went up until {w}, then came down" if shape == "up_down"
                else "came down until {w}, then went up").format(w=when)
        return f"Since {since} it {verb}."
    return f"Since {since} it {SHAPES[shape]}."


def fact_sentences(f: LabFact, whose: str) -> str:
    """Two short sentences about one result, numbers and words from code."""
    name = f.name if f.name[:2].isupper() else f.name[:1].lower() + f.name[1:]
    if f.value is None:
        date_label = f" on {long_date(f.date)}" if f.date else " (date unknown)"
        suffix = " " + f.comparison_note if f.comparison_note else ""
        return f"{whose} {name} was reported as “{f.shown_value}”{date_label}. [{f.alias}]{suffix}"
    s = (f"{whose} latest {name} was {f.shown_value} on {long_date(f.date)}" if f.date
         else f"{whose} {name} was {f.shown_value} (date unknown)")
    if f.note:
        s += f", {f.note[:1].lower() + f.note[1:].rstrip('.')}"
    elif f.value2 is not None and f.flag == "high":
        s += ", which is above the usual range of under 120/80 mmHg"
    elif f.flag in ("high", "low", "critical_high", "critical_low") and f.range_text:
        word = "above" if "high" in f.flag else "below"
        far = "far " if f.flag.startswith("critical") else ""
        s += f", {far}{word} the usual range of {_mid(f.range_text)}"
    elif f.flag == "normal" and f.range_text:
        s += f", within the usual range of {_mid(f.range_text)}"
    s += f". [{f.alias}]"
    if len(f.points) >= 2:
        prev_date, prev = f.points[-2]
        diff = difference(f.value, prev)
        then = long_date(prev_date) if prev_date[:7] == f.date[:7] else month_year(prev_date)
        when = ("on " if prev_date[:7] == f.date[:7] else "in ") + then
        # Blood pressure points hold the top number only: say so ("It was 128 mmHg" read as
        # the whole reading, QA pass 5).
        it, it_is = ("The top number", "the top number is") if f.value2 is not None else ("It", "it is")
        if f.previous_alias and f.value2 is None:
            # Name the test here too so the verifier can connect its earlier citation.
            it = f.name
        if not diff or (f.direction and f.direction.startswith("about the same")):
            s += f" {it} was {with_unit(prev, f.unit)} {when}, about the same."
        else:
            s += (f" {it} was {with_unit(prev, f.unit)} {when}, so {it_is} "
                  f"{change_amount(diff, f.unit)} {'higher' if diff > 0 else 'lower'}.")
        if f.value2 is not None and len(f.pressure_points) > 1 and f.pressure_points[-2][0] == prev_date:
            s += f" The bottom number was {with_unit(f.pressure_points[-2][2], f.unit)} then."
        if f.previous_alias:
            s += f" [{f.previous_alias}]"
        phrase = trend_phrase(f.points) if len(f.points) >= 3 else None
        if phrase:
            if f.value2 is not None:
                phrase = phrase.replace(" it ", " the top number ", 1)
            s += f" {phrase}"
    if f.comparison_note and (f.date or f.comparison_note != "The test date is missing."):
        s += f" {f.comparison_note}"
    return s


_TOPIC_WORDS = {  # everyday question words → the results that answer them
    "iron": {"ferritin", "iron", "hemoglobin", "transferrin", "tibc", "saturation"},
    "anemia": {"hemoglobin", "ferritin", "iron", "hematocrit"}, "anaemia": {"hemoglobin", "ferritin", "iron"},
    "kidney": {"egfr", "creatinine", "uacr", "albumin", "bun"}, "kidneys": {"egfr", "creatinine", "uacr"},
    "cholesterol": {"ldl", "hdl", "cholesterol", "triglycerides"}, "sugar": {"a1c", "hba1c", "glucose"},
    "diabetes": {"a1c", "hba1c", "glucose"}, "thyroid": {"tsh", "t4", "t3"},
    "liver": {"alt", "ast", "alkaline", "bilirubin", "ggt"}, "pressure": {"pressure", "systolic"},
    "heart": {"pressure", "cholesterol", "ldl"}, "weight": {"weight", "bmi"},
    "grow": {"height", "weight", "bmi"}, "growing": {"height", "weight", "bmi"},
    "growth": {"height", "weight", "bmi"}, "tall": {"height"}, "height": {"height"},
}


ACUTE = {"temperature", "heart_rate", "respiratory_rate", "spo2"}  # readings of the moment
ACUTE_DAYS = 14


def stale(f: LabFact, today: date | None = None) -> bool:
    """A reading of the moment (a fever, a fast pulse) from weeks ago is not something to
    discuss now (QA pass 5: Lucy's fever from May in a whole-family list). Lab results stay:
    a high result nobody has rechecked is still open."""
    if f.key not in ACUTE or not f.date:
        return False
    try:
        when = date.fromisoformat(f.date[:10])
    except ValueError:
        return False
    return ((today or date.today()) - when).days > ACUTE_DAYS


def _relevant_facts(context: Context, question: str) -> list[LabFact]:
    q = question.lower()
    extra: set[str] = set()
    for word, linked in _TOPIC_WORDS.items():
        if re.search(rf"\b{word}\b", q):
            extra |= linked
    picked = []
    for f in context.facts:
        terms = context.aliases.terms.get(f.alias, set())
        if (terms and (mentions(q, terms) or (extra and terms & extra))) or f.name.lower() in q:
            picked.append(f)
    return picked


def with_guides(context: Context, section: str) -> str:
    """Give both the person and the model a source for the chosen results.

    Use only tests cited in this section. A second A1c from a different
    date should cite the same background once. References are general,
    never an extra personal finding or a link chosen by generated text.
    """
    from medika.knowledge import guides

    chosen = context.selected_facts or context.facts
    keys = {f.alias: f.key.split("--", 1)[0] for f in chosen}
    seen = set()
    notes = []
    for alias in re.findall(r"\[(R\d+)\]", section):
        guide = guides.BY_KEY.get(keys.get(alias, ""))
        if guide is None or guide.id in seen:
            continue
        seen.add(guide.id)
        ref = context.aliases.reference(guide.id, guide.title)
        notes.append(f"{guide.insight} [{ref}]")
        background = (f"GENERAL BACKGROUND ONLY [{ref}] {guide.title}. {guide.insight} "
                      f"{guide.detail} Possible question for the clinician: {guide.question}")
        context.background.append(background)
        context.text += "\n" + background
        if len(notes) == 2:
            break
    if notes:
        section += "**Reading guide**\n\n" + "\n\n".join(notes) + "\n\n"
    return section


def for_explanation(context: Context, section: str | None, kind: str, *, selected: bool = False) -> str:
    """Keep the explanation on the same evidence as the first section.

    Supplying an entire panel and months of wearable data for a new symptom
    invites spurious associations. For selected dates, even the latest result
    for that same test can be the wrong one. Preserve the rest of the profile,
    critical flags, and the ability to look up further results with tools.
    """
    if not section:
        return context.text
    if selected and kind == "result" and context.selected_facts:
        # An older pair of readings says nothing about the treatment being
        # used on those dates. Do not mix current prescriptions, diagnoses,
        # notes, other lab panels or a planned future visit into the answer.
        lines = ["RESULTS SELECTED BY THE PERSON. Only these readings are in scope."]
        if context.age_months is not None:
            age = (f"{context.age_months} months" if context.age_months < 24 else f"{context.age_years} years")
            lines.append(f"Age today: {age}. Do not infer age at collection.")
        lines.extend(f"- [{f.alias}] {f.name}: {f.line}" for f in context.selected_facts)
        lines.extend(context.background)
        return "\n".join(lines)
    cited = set(re.findall(r"\[(R\d+)\]", section))
    # Questions about one known test benefit from that test's history,
    # without inviting a detour through other numbers in the chart.
    targeted = kind == "result" and any(f.alias in cited for f in context.facts)
    focus = selected or targeted or kind in ("symptom", "image", "medicine") or context.member is None
    remove = set()
    for fact in context.facts:
        if (focus and (selected or fact.alias not in cited)
                and fact.flag not in ("critical_high", "critical_low")):
            remove.add("- " + fact.line)
    if targeted:
        # Do not turn an upcoming visit into advice to wait for that date.
        remove.update(line for line in context.text.splitlines() if line.startswith("NEXT VISIT:"))
    text = "\n".join(line for line in context.text.splitlines() if line not in remove)
    # A context can contain both the lab and vital sections, with no remaining
    # lines in one or both. Skip their headings too.
    text = re.sub(r"^(?:RESULTS \([^\n]*\):|MEASUREMENTS:)\n(?!- \[R\d+\])", "", text + "\n", flags=re.M).rstrip()
    if remove:
        text += ("\nOnly selected or relevant measurements are shown. Do not assume any "
                 "other result is normal, absent, current or the cause of a symptom.")
    return text


def _relevant_records(context: Context, question: str, kinds: tuple[str, ...]) -> list[str]:
    out = []
    for alias, ref in context.aliases.records.items():
        if ref.kind not in kinds:
            continue
        terms = context.aliases.terms.get(alias, set())
        if terms and mentions(question.lower(), terms):
            out.append(alias)
    return out


def _topic_words(question: str) -> set[str]:
    q = question.lower()
    out = {w for w in re.findall(r"[a-z0-9]{3,}", q)}
    for word, linked in _TOPIC_WORDS.items():
        if re.search(rf"\b{word}\b", q):
            out |= linked
    return out


def _rank_readings(readings: list[AttachedReading], question: str) -> list[AttachedReading]:
    """The readings the question is about first, then the flagged ones, then the rest."""
    words = _topic_words(question)

    def key(r: AttachedReading) -> tuple[int, int]:
        name_words = set(re.findall(r"[a-z0-9]{3,}", r.name.lower()))
        relevant = bool(name_words & words)
        flagged = r.flag not in (None, "normal")
        return (0 if relevant else 1, 0 if flagged else 1)

    return sorted(readings, key=key)  # stable: page order within each group


def _reading_bits(readings: list[AttachedReading], question: str) -> tuple[list[str], int]:
    """Up to six readings as "TSH is 6.1 mIU/L, above the usual range of …", the ones the
    question names first; and how many more the page has."""
    ranked = _rank_readings(list(readings), question)
    bits = []
    for r in ranked[:6]:
        nm = r.name if r.name[:2].isupper() else r.name[:1].lower() + r.name[1:]
        if r.value is None:
            bits.append(f"{nm} is {r.value_text}")
            continue
        s = f"{nm} is {with_unit(r.value, r.unit)}"
        if r.flag in ("high", "low", "critical_high", "critical_low") and r.range_text:
            s += f", {'above' if 'high' in r.flag else 'below'} the usual range of {_mid(r.range_text)}"
        elif r.flag == "normal" and r.range_text:
            s += f", within the usual range of {_mid(r.range_text)}"
        bits.append(s)
    return bits, max(0, len(ranked) - 6)


_PAGE_FLAGS = {"high": "marked high on the page", "critical_high": "marked high on the page",
               "low": "marked low on the page", "critical_low": "marked low on the page",
               "abnormal": "marked abnormal on the page"}


def _printed_bits(readings: list[AttachedReading], question: str) -> tuple[list[str], int]:
    """Someone else's page as it was printed: name, value and unit exactly as read, and the
    page's own H/L mark. Never judged against a range, and no range shown: MEDIKA does not
    know whose ranges apply, and a wrong "within the usual range" is worse than none (QA
    re-check: a glucose of 6.8 mmol/L called within 3 to 9). Rows whose value cannot be
    right for the unit read (hemoglobin 128 g/dL) are left out."""
    ranked = [r for r in _rank_readings(list(readings), question) if not _implausible(r)]
    bits = []
    for r in ranked[:6]:
        name = r.printed_name or r.name
        value = r.value_text if r.value is None else _num(r.value)
        unit = (r.printed_unit or "").strip()
        s = f"{name} {value}" + (f" {unit}" if unit else "")
        if r.page_flag in _PAGE_FLAGS:
            s += f" ({_PAGE_FLAGS[r.page_flag]})"
        bits.append(s)
    return bits, max(0, len(ranked) - 6)


def _num(v: float) -> str:
    return str(int(v)) if v == int(v) else f"{v:.3f}".rstrip("0").rstrip(".")


def _implausible(r: AttachedReading) -> bool:
    """A value that cannot be right in the unit read: more than four times past either end
    of the usual adult range for that test in that unit (a misread row or unit)."""
    if r.value is None or not r.printed_unit:
        return False
    from medika.knowledge import labs

    try:
        from medika.importers.common import implausible

        if implausible(r.printed_name or r.name, r.value, r.printed_unit):
            return True
    except Exception:
        pass
    d = labs.canonical(r.printed_name or r.name, None, r.printed_unit)
    if d is None or labs.normalise_unit(r.printed_unit) != labs.normalise_unit(d.unit):
        return False
    rr = labs.reference_range(d.key, None, None)
    lo, hi = (getattr(rr, "low", None), getattr(rr, "high", None)) if rr else (None, None)
    return bool((hi and r.value > 4 * hi) or (lo and lo > 0 and r.value < lo / 4))


def _mid(text: str) -> str:
    """A range note set inside a sentence: "Under 100.4 °F" → "under 100.4 °F"."""
    return text[:1].lower() + text[1:] if text[:1].isupper() and not text[:2].isupper() else text


def other_person_part(att: Attached, owner, asked_first: str | None, question: str,
                      page_alias: str | None = None) -> str:
    """The whole answer when the attached page is someone else's: who it is for, what it
    shows in the third person, and what to do. No care level, no advice for the person
    being asked about, and none of their own results beside it (QA pass 5)."""
    cite = f" [{page_alias}]" if page_alias else ""
    who = owner.name or "someone else"
    first = owner.first if owner.first and len(owner.first) > 1 else None
    their = f"{first}'s" if first else (f"{owner.name}'s" if owner.name else None)
    if not owner.name and asked_first:
        # Text on the page, but no name MEDIKA could read with certainty (QA on 0ad5c65).
        lead = (f"MEDIKA could not read whose name is on the page you attached, so it is not "
                f"reading it as {asked_first}'s.{cite}")
    elif not owner.name:
        lead = f"MEDIKA could not read whose name is on the page you attached.{cite}"
    elif owner.kind == "unsure" and asked_first:
        lead = (f"The page you attached names {who}, and MEDIKA cannot be sure that is "
                f"{asked_first}, so it is not reading it as {asked_first}'s.{cite}")
    elif asked_first:
        lead = f"The page you attached is for {who}, not {asked_first}.{cite}"
    else:
        lead = f"The page you attached is for {who}, who is not in the family on MEDIKA.{cite}"
    parts = [lead]
    if not att.ready:
        parts.append("MEDIKA is still reading it.")
    elif att.waiting and not att.readings:
        parts.append("MEDIKA has not read the results on it yet: it is waiting for you to say "
                     "who the page is for, in Add a record.")
    elif att.readings:
        bits, more = _printed_bits(att.readings, question)
        if bits:
            body = (f"On {their} page, as printed: " if their else "On the page, as printed: ") + "; ".join(bits) + "."
            if more:
                body += f" The page has {more} more results."
            parts.append(body + " MEDIKA has not checked these.")
        else:
            parts.append(f"MEDIKA read the words on {their or 'the'} page but no results it could list.")
    elif att.text:
        parts.append(f"MEDIKA read the words on {their or 'the'} page but no results it could list.")
    else:
        parts.append(f"MEDIKA could not read any results from {their or 'the'} page.")
    mine = f" with {asked_first}'s" if asked_first else ""
    if owner.kind == "unsure" and asked_first:
        todo = (f"If it is {asked_first}'s, add it to {asked_first}'s records in Add a record, "
                "then ask again. If it is someone else's in the family, add it for them.")
    else:
        todo = "If it belongs to someone in the family, add it for them in Add a record, then ask about them."
    parts.append(f"MEDIKA has not added it to anyone's records and has not compared it{mine}. {todo}")
    return "\n\n".join(parts)


def attached_part(att: Attached, whose_lower: str, question: str = "", owner=None,
                  subject_first: str | None = None) -> str:
    if not att.ready:
        return ("MEDIKA is still reading the page you attached. Once it is ready, ask again and "
                "the answer will be about that page.")
    if att.waiting and not att.readings:
        return ("MEDIKA has not read the results on the page you attached yet: it is waiting for "
                "you to say who the page is for. Answer that in Add a record, then ask again.")
    if not att.readings:
        if att.text:
            return ("Here is what the page you attached says, as MEDIKA read it (not yet checked "
                    "or added to the records).")
        return "MEDIKA could not read any results from the page you attached."
    bits, more = _reading_bits(att.readings, question)
    lead = "On the page you attached, " + "; ".join(bits) + "."
    if more:
        lead += f" The page has {more} more results."
    lead += " MEDIKA has not added these to the records yet: check them in Add a record."
    # Whose records the page is set beside, said plainly (QA pass 5).
    if owner is not None and owner.kind == "confirmed" and owner.name and subject_first:
        lead += (f" The page names {owner.name}; you said it is {subject_first}'s, so the results "
                 f"below are {subject_first}'s earlier ones, for comparison.")
    elif owner is not None and owner.kind in ("match", "family") and owner.name and subject_first:
        lead += (f" The page names {owner.name}, so the results below are {subject_first}'s "
                 "earlier ones, for comparison.")
    elif subject_first:
        lead += (f" The page has no name on it that MEDIKA could read, so it is compared with "
                 f"{subject_first}'s records below.")
    else:
        lead += " The results below are older ones, for comparison."
    return lead


def build(context: Context, question: str, member: Member | None, kind: str, *,
          attached: Attached | None = None, owner=None, picture_owner=None,
          child_medicine: bool = False, missed_dose: bool = False, pain_check: bool = False,
          iron_food: bool = False) -> str:
    """Markdown for "What your records show", with [R…] citations (the filter makes chips)."""
    whose, _poss = _whose(member)
    lines = [f"## {ANSWER_SECTIONS[0]}", ""]
    if attached is not None:
        lines += [attached_part(attached, whose.lower(), question, owner,
                                member.name.split()[0] if member else None), ""]
    elif picture_owner is not None:
        # A picture of a page attached with "+": say whose records it is set beside.
        theirs = f"{member.name.split()[0]}'s records" if member else "the family's records"
        if picture_owner.name and picture_owner.kind in ("match", "confirmed", "family"):
            lines += [f"The page you attached names {picture_owner.name}, so it is compared with "
                      f"{theirs} below.", ""]
        else:
            lines += [f"The page you attached has no name on it that MEDIKA could read, so it is "
                      f"compared with {theirs} below.", ""]
    not_ready = attached is not None and attached.stop_here
    # A lab or vital cannot determine a dosing schedule.
    facts = [] if not_ready or missed_dose or iron_food else _relevant_facts(context, question)
    if not facts and not not_ready and attached is None and (kind == "result" or member is None):
        facts = [f for f in context.facts if f.flag not in (None, "normal") and not stale(f)]
    facts = facts[:MAX_FACTS]
    items = []
    for f in facts:
        owner = whose if member is not None else f"{f.member_name.split()[0]}'s"
        items.append(fact_sentences(f, owner))
    kinds = ("condition", "medication", "allergy") if kind == "medicine" else ("condition", "medication")
    if re.search(r"\b(?:vaccin\w*|immuni[sz]\w*|shots?|jabs?|booster)\b", question, re.I):
        kinds = kinds + ("immunization",)
    picked = [] if not_ready else _relevant_records(context, question, kinds)
    if missed_dose:
        picked = [a for a in picked if context.aliases.records[a].kind == "medication"]
    if iron_food and not not_ready:
        picked = [a for a, ref in context.aliases.records.items() if ref.kind == "medication"
                  and re.search(r"\b(?:iron|ferrous|ferric)\b", ref.label, re.I)]
    if pain_check and not not_ready:
        risks = [a for a, ref in context.aliases.records.items() if ref.kind == "condition"
                 and re.search(r"\b(?:kidneys?|renal|ckd|hypertension|high blood pressure|diabetes)\b", ref.label, re.I)]
        picked = risks + [a for a in picked if a not in risks]
    if child_medicine and not not_ready:
        picked += [a for a, ref in context.aliases.records.items()
                   if a not in picked and ref.kind == "condition"
                   and re.search(r"\b(asthma|kidney|renal|liver|chickenpox|dehydration)\b", ref.label, re.I)]
    if not picked and not not_ready and kind in ("symptom", "image"):
        # A symptom: the person's ongoing conditions are always relevant background.
        picked = [a for a, r in context.aliases.records.items() if r.kind == "condition"][:3]
    if "immunization" in kinds and not not_ready:
        vacc = [a for a, r in context.aliases.records.items() if r.kind == "immunization"]
        picked += [a for a in vacc if a not in picked]
    vaccines: list[str] = []
    first_names = {m.id: m.name.split()[0] for m in context.members}
    for alias in picked[:3] if "immunization" not in kinds else picked[:12]:
        ref = context.aliases.records[alias]
        if member is None:
            # Whole family: whose record it is, by name ("The family's records list
            # hyperlipidemia" said nothing about who has it, live check 2026-12-08).
            owner = first_names.get(context.aliases.owner.get(alias, ""))
            whose = f"{owner}'s" if owner else "The family's"
        label = re.sub(r",\s*[A-Z][a-z]+ \d{1,2}, \d{4}$", "", ref.label)
        what = {"condition": "lists", "medication": "list", "allergy": "list an allergy to"}.get(ref.kind, "list")
        if ref.kind == "condition":
            label = label if label[:2].isupper() else label[:1].lower() + label[1:]
            items.append(f"{whose} records list {label}. [{alias}]")
        elif ref.kind == "immunization":
            when = f" on {long_date(ref.date)}" if ref.date else ""
            vaccines.append(f"- {label}{when}. [{alias}]")
        elif ref.kind == "medication":
            if missed_dose or pain_check or iron_food:
                label = " ".join(_STRENGTH.sub(" ", label).split())
                if not label:
                    continue
            status, ended = context.aliases.status.get(alias, (None, None))
            if status in ("stopped", "completed", "resolved"):
                when = f" on {long_date(ended)}" if ended else ""
                items.append(f"{whose} records show {label} was stopped{when}. [{alias}]")
            else:
                items.append(f"{whose} records list {label}. [{alias}]")
        else:
            items.append(f"{whose} records {what} {label}. [{alias}]")
    if vaccines:
        items.append(f"{whose} vaccines on record:\n" + "\n".join(vaccines))
    if kind == "medicine":
        allergies = [a for a, r in context.aliases.records.items() if r.kind == "allergy"]
        if allergies and not any(context.aliases.records[a].kind == "allergy" for a in
                                 _relevant_records(context, question, ("allergy",))):
            names = ", ".join(context.aliases.records[a].label for a in allergies[:3])
            items.append(f"Allergies on record: {names}. " + "".join(f"[{a}]" for a in allergies[:3]))
    if not items and attached is None:
        who = "your" if whose == "Your" else whose
        if missed_dose:
            items.append("The chart alone can’t identify which medicine was missed.")
        elif iron_food:
            items.append("Check the exact iron product on the package. A lab result can’t tell us when to take it.")
        elif pain_check:
            items.append("The chart can’t confirm which pain medicine is suitable.")
        elif child_medicine:
            items.append("A record alone can’t confirm which product is safe for this child.")
        else:
            items.append(f"Nothing in {who} records is about this yet.")
    lines.append("\n\n".join(items))
    return "\n".join(lines).rstrip() + "\n\n"


_STRENGTH = re.compile(
    r"(?<!\w)\d+(?:[.,]\d+)?(?:\s*[-/]\s*\d+(?:[.,]\d+)?)?\s*"
    r"(?:mcg|μg|µg|mg|milligrams?|micrograms?|grams?|g|units?|ml|iu)\b"
    r"(?:\s*/\s*(?:\d+\s*)?(?:ml|g|dose))?", re.I)


def medicine_overview(context: Context, evidence: str, section: str | None) -> tuple[str, str | None]:
    """Separate a medicine explanation from a copy of a prescription.

    The family sees the exact label in the code-written section. Keep names,
    formulations and status in the prompt, excluding instructions or amounts
    the model can mistake for current treatment.
    """
    labels = {}
    for alias, ref in context.aliases.records.items():
        if ref.kind != "medication":
            continue
        name = " ".join(_STRENGTH.sub(" ", ref.label).split())
        if not name:
            name = "Medicine with no readable name"
        if section:
            section = section.replace(ref.label, name)
        status, _ = context.aliases.status.get(alias, (None, None))
        when = f" Recorded {ref.date}." if ref.date else ""
        state = f" Status in chart: {status}." if status else ""
        labels[alias] = f"- [{alias}] {name}.{when}{state}"
    lines = []
    for line in evidence.splitlines():
        match = re.match(r"^- \[(R\d+)\]", line)
        lines.append(labels.get(match[1], line) if match else line)
    return "\n".join(lines), section
