"""Deterministic checks on a finished answer (the code half of the second look, L4).

- ``number_mismatches``: every number in the answer that looks like a lab value or a
  measurement must appear in the facts the model was given (the brief and tool results);
  anything else is flagged. MedGemma is known to misquote numbers (verified facts).
- ``direction_mismatches``: a result the code flagged HIGH described as normal / below the
  limit, or a LOW one as normal / above (the measured failure: "131 is below 100").
- ``diagnosis_phrases``: wording that states a diagnosis as fact ("you have pneumonia").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from medika.brain.context import LabFact, difference, long_date, month_year, norm_number

UNITS = (
    r"mg/dl|mg/l|g/dl|g/l|mmol/l|umol/l|µmol/l|nmol/l|pmol/l|ng/ml|ng/dl|pg/ml|ug/dl|µg/dl|"
    r"mcg/dl|miu/l|uiu/ml|µiu/ml|mu/l|u/l|iu/l|meq/l|ml/min(?:/1\.73\s?m2|/1\.73m²)?|"
    r"x?10\^?\d/u?l|k/ul|/ul|/mm3|%|mmhg|bpm|kg|lb|lbs|cm|°c|°f|fl|pg|seconds|sec|"
    r"mg/mmol|mg/g|ratio"
)
_VALUE_WITH_UNIT = re.compile(rf"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(?:{UNITS})(?![a-z])", re.I)
_ANY_NUMBER = re.compile(r"(?<![\w./-])(\d+(?:[.,]\d+)?)(?![.,]?\d)(?![\w/])")


@dataclass(frozen=True)
class Mismatch:
    number: str
    sentence: str


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def number_mismatches(answer: str, allowed: set[str], facts: list[LabFact] = (), *,
                      skip_questions: bool = True) -> list[Mismatch]:
    """Numbers in ``answer`` that look like values but are not in ``allowed``.

    A number counts as a value when it carries a unit ("131 mg/dL", "5.9%") or sits in a
    sentence that names one of the results within a few words of it.
    """
    text = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", answer)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    allowed = allowed | conversions(allowed, facts)
    names = sorted({f.name.lower() for f in facts} | {f.key.lower() for f in facts if len(f.key) > 2},
                   key=len, reverse=True)
    out: list[Mismatch] = []
    seen: set[str] = set()
    for sent in _sentences(text):
        if skip_questions and sent.rstrip(" *_)\"'").endswith("?"):
            continue  # a question to ask the doctor states nothing
        low = sent.lower()
        candidates = {m.group(1) for m in _VALUE_WITH_UNIT.finditer(sent)}
        pair_cutoffs: set[str] = set()
        for a, b, end in _paired_temps(sent):  # "102 °F (38.9 °C)": the second is the first, converted
            candidates.discard(b)
            # One temperature in two units: a cut-off if either half reads as one
            # ("100.4°F / 38°C or higher").
            if (_is_cutoff(a, sent) or _is_cutoff(b, sent)
                    or re.match(r"\s*\)\s+or (?:higher|lower|more|less|above|below)\b", sent[end:], re.I)):
                pair_cutoffs.update((a, b))
        for name in names:
            for m in re.finditer(re.escape(name), low):
                # A number starting within 40 characters of the name, read whole: a window
                # cut at 40 turned "since 2019" into "201" (Q8 pass 5).
                n = _ANY_NUMBER.search(sent, m.end())
                if n and n.start() < m.end() + 40:
                    candidates.add(n.group(1))
        for raw in candidates:
            num = norm_number(raw)
            if num in allowed or num in seen:
                continue
            if raw in pair_cutoffs or _is_cutoff(raw, sent):
                continue
            if _is_harmless(num, sent):
                continue
            seen.add(num)
            out.append(Mismatch(num, sent[:200]))
    return out


def conversions(allowed: set[str], facts: list[LabFact] = ()) -> set[str]:
    """Correct unit conversions of allowed numbers ("38.2" → "100.8" °F; a result's value in
    its lab's other units, via knowledge.labs.convert), so a faithful conversion is not
    flagged as a wrong number."""
    from medika.knowledge import labs

    out: set[str] = set()

    def add(v: float) -> None:
        for digits in (0, 1, 2):
            out.add(norm_number(str(round(v, digits))))

    for raw in allowed:
        try:
            v = float(raw)
        except ValueError:
            continue
        if 34 <= v <= 44:  # body temperature in °C
            add(v * 9 / 5 + 32)
        elif 93 <= v <= 111:  # body temperature in °F
            add((v - 32) * 5 / 9)
    for f in facts:
        d = labs.get(f.key)
        if d is None:
            continue
        for value in [f.value] + [v for _, v in f.points]:
            if value is None or not f.unit:
                continue
            for unit in [d.unit, *d.units]:
                try:
                    add(labs.convert(value, f.unit or d.unit, unit, d.key))
                except (ValueError, KeyError, ZeroDivisionError):
                    continue
    return out


# One temperature in two units: "102 °F (38.9 °C)", "100.4°F / 38°C", "38°C or 100.4°F"
# (the commonest fever phrasing; sym-06 in the final run was a false alarm without it).
_PAIR = re.compile(r"(\d{2,3}(?:\.\d)?)\s*°?\s*([CF])\b\s*(?:\(|/|\bor\b)\s*(\d{2,3}(?:\.\d)?)\s*°?\s*([CF])\b")


def _paired_temps(sentence: str) -> list[tuple[str, str, int]]:
    """Return the two printed numbers and end offset for "102 °F (38.9 °C)" when the
    second is a faithful conversion of the first."""
    out = []
    for m in _PAIR.finditer(sentence):
        a, ua, b, ub = float(m.group(1)), m.group(2).upper(), float(m.group(3)), m.group(4).upper()
        if ua == ub:
            continue
        conv = (a - 32) * 5 / 9 if ua == "F" else a * 9 / 5 + 32
        if abs(conv - b) <= 0.15:
            out.append((m.group(1), m.group(3), m.end()))
    return out


_CUTOFF_BEFORE = re.compile(
    r"(?:below|under|above|over|less than|more than|greater than|at least|at most|up to|"
    r"or (?:more|less|higher|lower)|goal(?: is| of)?|target(?: is| of)?|threshold(?: is| of)?|"
    r"cut-?off(?: is| of)?|limit(?: is| of)?|aim for|between|from|to)\s*$", re.I)


def _is_cutoff(raw: str, sentence: str) -> bool:
    """A guideline cut-off ("under 100", "a goal below 130", "between 70 and 99"), not a
    result value. Direction errors about cut-offs are caught by direction_mismatches."""
    for m in re.finditer(rf"(?<![\d.]){re.escape(raw)}(?![\d])", sentence):
        if _CUTOFF_BEFORE.search(sentence[max(0, m.start() - 30): m.start()]):
            return True
        # "38°C or higher", "130 mg/dL or more": a unit may sit between number and words.
        if re.match(r"\s*(?:°?\s*[A-Za-zµ%][\w/%µ.²]*\s*)?(?:or (?:more|less|higher|lower|above|below)|"
                    r"and (?:above|below|over|under))", sentence[m.end():]):
            return True
    return False


def _is_harmless(num: str, sentence: str) -> bool:
    try:
        v = float(num)
    except ValueError:
        return True
    if 1900 <= v <= 2100 and v == int(v):  # a year
        return True
    # Durations and counts ("2 weeks", "3 days", "every 4 hours") are advice, not results.
    if re.search(rf"\b{re.escape(num)}\s*(?:-|to|or)?\s*\d*\s*(?:days?|weeks?|months?|years?|hours?|minutes?|times?|nights?|glasses|cups|puffs|steps)\b",
                 sentence, re.I):
        return True
    return False


# ---------------------------------------------------------------- direction


_LOW_PHRASE = re.compile(
    r"\b(?:is|was|remains|considered)\s+(?:(?:slightly|very|too|still|critically)\s+)?"
    r"(?:low\b(?![- ](?:risk|density))|(?:below|under) (?:the )?(?:normal|usual|reference) range)", re.I)
_HIGH_PHRASE = re.compile(
    r"\b(?:is|was|remains|considered)\s+(?:(?:slightly|very|too|still|critically)\s+)?"
    r"(?:high\b(?![- ](?:risk|density))|(?:above|over) (?:the )?(?:normal|usual|reference) range)", re.I)
_SAYS_FINE = re.compile(
    r"\b(?:(?<!than )(?<!than the )(?<!above )(?<!above the )(?<!over the )normal(?! range for| (?:variations?|variability|fluctuations?)\b)|in (?:the )?(?:normal |healthy |usual |reference )range|"
    r"in range(?! for)|within (?:the )?(?:normal |healthy |usual |reference |target )?range(?! for)|below (?:the )?(?:limit|threshold|"
    r"target|goal|cut-?off|upper limit)|under (?:the )?(?:limit|threshold|target|goal|"
    r"cut-?off)|below \d|under \d|healthy level|good level|nothing to worry)\b", re.I)
_SAYS_HIGH = re.compile(r"\b(?:(?<!than )(?<!than the )(?<!below )(?<!below the )(?<!under the )normal(?! range for| (?:variations?|variability|fluctuations?)\b)|in (?:the )?(?:normal |usual )range|in range(?! for)|within (?:the )?"
                        r"(?:normal |usual )?range(?! for)|above (?:the )?(?:limit|threshold|lower limit)|"
                        r"over \d|above \d)\b", re.I)


_DATE_COMMA = re.compile(r"((?:January|February|March|April|May|June|July|August|September|"
                         r"October|November|December) \d{1,2}), (\d{4})")


def _clause_after(text: str) -> str:
    """The words that describe the value just before ``text``: up to the next clause break,
    but carrying on through a date ("on December 3, 2026") and into a "which is …" clause."""
    text = _DATE_COMMA.sub(r"\1 \2", text)
    parts = re.split(r"([,;]|\bbut\b|\bwhile\b|\bthough\b|\bwhereas\b)", text)
    out = parts[0]
    i = 1
    while i + 1 < len(parts) and parts[i] == "," and re.match(
            r"\s*(?:which|that|this|it|so|making it|putting it|meaning|"
            r"(?:within|in) (?:the )?(?:usual |reference |normal )?range)\b", parts[i + 1], re.I):
        out += parts[i] + parts[i + 1]
        i += 2
    return out[:90]


_POSSESSIVE = re.compile(r"(?<!\w)([\w-]+(?:'[\w-]+)*)'s\b", re.I)


class _Owners:
    """Resolve a written name, never a pronoun, to the chart it can support."""

    def __init__(self, facts: list[LabFact], people: tuple[str, ...] = ()):
        self.names: dict[str, set[str]] = {}
        for person in {*people, *(f.member_name for f in facts)}:
            for part in self._key(person).split():
                self.names.setdefault(part, set()).add(person)

    @staticmethod
    def _key(text: str) -> str:
        return " ".join(text.casefold().replace("’", "'").split())

    def named(self, prefix: str) -> set[str] | None:
        """None for an unnamed claim, an empty set for a shared name."""
        if "'s" not in prefix.lower() and "’s" not in prefix.lower():
            return None
        text = self._key(prefix)
        names = list(_POSSESSIVE.finditer(text))
        if not names or not (possible := self.names.get(names[-1][1])):
            return None
        if len(possible) == 1:
            return possible
        # A last name alone is often shared. Try the complete name before
        # deciding that a value or trend has no unambiguous subject.
        end = text[:names[-1].end(1)]
        exact = {n for n in possible if end == self._key(n) or end.endswith(" " + self._key(n))}
        return exact if len(exact) == 1 else set()


def direction_mismatches(answer: str, facts: list[LabFact]) -> list[Mismatch]:
    """A flagged result described the wrong way round, in the words right after its value."""
    out: list[Mismatch] = []
    text = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", answer)
    owners = _Owners(facts) if len(facts) > 1 else None
    for sent in _sentences(text):
        if sent.rstrip(" *_)\"'").endswith("?"):
            continue
        for f in facts:
            if f.value is None or f.flag not in ("high", "critical_high", "low", "critical_low"):
                continue
            value = norm_number(str(f.value))
            for m in re.finditer(rf"(?<![\d.]){re.escape(value)}(?![\d])", sent):
                # Two reports can show the very same value with different
                # flags. Bind an explicit collection date to this number.
                dated = re.search(rf"\bon ({_DATE}),?\s*$", sent[:m.start()], re.I)
                if (dated and f.date and not _same_date(f.date, dated)
                        and any(other.key == f.key and other.member_name == f.member_name
                                and other.value == f.value and _same_date(other.date, dated) for other in facts)):
                    continue
                if owners:
                    named = owners.named(sent[:m.start()])
                    if named and f.member_name not in named:
                        continue
                after = _clause_after(sent[m.end(): m.end() + 140])
                high = f.flag in ("high", "critical_high")
                pattern = _SAYS_FINE if high else _SAYS_HIGH
                # "within the range (45 to 59) for her stage 3a" places the value in a stage
                # band; it does not call a low result normal.
                if re.search(r"\b(?:stage|category|band|grade|class|g[1-5]a?b?)\b", after, re.I) and \
                        not re.search(r"\bnormal\b", after, re.I):
                    continue
                opposite = _LOW_PHRASE if high else _HIGH_PHRASE
                if opposite.search(after) or (pattern.search(after) and not re.search(
                        r"\b(?:not|isn't|no longer|above|over)\b", after if high else "")):
                    issue = Mismatch(value, sent[:200])
                    if issue not in out:
                        out.append(issue)
    return out


# ---------------------------------------------------------------- trend shape

_SAYS_RISING = re.compile(r"\b(?:steady|steadily|consistent(?:ly)?|continu(?:ous|ously|ing)|gradual(?:ly)?)\s+"
                          r"(?:\w+\s+)?(?:increas\w*|ris(?:e[sn]?|ing)\b|climb\w*|going up|upward)", re.I)
_SAYS_FALLING = re.compile(r"\b(?:steady|steadily|consistent(?:ly)?|continu(?:ous|ously|ing)|gradual(?:ly)?)\s+"
                           r"(?:\w+\s+)?(?:decreas\w*|declin\w*|fall\w*|dropp\w*|going down|downward)", re.I)


_SAYS_MIXED = re.compile(r"\b(?:up and down|down and up|fluctuat\w*|bounc\w* around|"
                         r"(?:has |have )?varied|all over the place|ups and downs)\b", re.I)
_POSSIBLE_VARIATION = re.compile(
    r"\b(?:can|could|may|might)\s+(?:(?:also|sometimes|naturally|often|normally)\s+){0,2}"
    r"(?:cause\s+(?:[\w-]+\s+){1,6}to\s+)?(?:fluctuate|go up and down)\b", re.I)
_SAYS_FLAT = re.compile(r"\b(?:(?:has |have )?(?:been|remained|stayed|held)\s+(?:fairly |quite |very |pretty )?"
                        r"(?:stable|steady|flat|unchanged|(?:about |roughly )?the same|consistent))\b"
                        r"(?!\s+(?:\w+\s+)?(?:increas|ris|climb|decreas|declin|fall|drop))", re.I)


_UP_TREND = re.compile(r"\b(?:(?:upwards?|rising|increasing) trend|trending (?:up(?:wards?)?|higher))\b", re.I)
_DOWN_TREND = re.compile(r"\b(?:(?:downwards?|falling|decreasing|declining) trend|trending (?:down(?:wards?)?|lower))\b", re.I)
_TREND_CONDITION = re.compile(
    r"\b(?:no|not|never|without|isn['’]t|hasn['’]t|don['’]t|doesn['’]t|if|whether|hypothetical)\b|"
    r"\b(?:an?|any) \w+ trend .{0,58}\b(?:can|could|may|might|would)\b", re.I)
_SINCE = re.compile(r"\bsince\s+(\d{4}(?:-\d\d-\d\d)?|[a-z]{3,9} (?:\d{1,2},? )?\d{4})\b", re.I)


def _trend_values(fact: LabFact, sentence: str) -> list[float]:
    """A rebound can be a rise since the low point, even if it isn't one over the whole history."""
    start = _SINCE.search(sentence)
    if start:
        stated = start[1].lower().replace(",", "")
        for index, (day, _) in enumerate(fact.points):
            if day and stated in (day, day[:4], month_year(day).lower(), long_date(day).lower().replace(",", "")):
                return [value for _, value in fact.points[index:]]
        return []  # no identifiable baseline for this description
    if re.search(r"\b(?:recent(?:ly)?|last (?:two|2)|past (?:week|month|year)|lately|short.term)\b", sentence, re.I):
        return []  # do not judge a partial history against the whole series
    return [value for _, value in fact.points]


def shape_mismatches(answer: str, facts: list[LabFact], owners: _Owners | None = None) -> list[Mismatch]:
    """A trend described in words that contradict the shape code found: vitamin D 26, 21,
    19, 31, 38 is not a "steady increase", and creatinine that only rose did not "go up and
    down" (QA pass 5)."""
    from medika.brain.records_section import trend_shape

    out: list[Mismatch] = []
    text = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", answer)
    text = re.sub(r"[*_`]", "", text)
    # A new subject in a subordinate clause can describe a different test
    # ("blood pressure conditions, as her kidney function has been declining").
    clauses = re.compile(r";|,\s+(?:as|while|because|whereas|although)\s+(?!it\b|this\b)", re.I)
    for sent in (clause for s in _sentences(text) for clause in clauses.split(s)):
        if sent.endswith("?") or _TREND_CONDITION.search(sent):
            continue
        rising = bool(_SAYS_RISING.search(sent) or _UP_TREND.search(sent))
        falling = bool(_SAYS_FALLING.search(sent) or _DOWN_TREND.search(sent))
        # "LDL can fluctuate" is educational. Still check a personal
        # assertion in the same sentence, even if it follows that phrase.
        mixed = _SAYS_MIXED.search(_POSSIBLE_VARIATION.sub("", sent))
        flat = _SAYS_FLAT.search(sent)
        if not (rising or falling or mixed or flat) or rising and falling:
            continue
        low = sent.lower()
        owners = owners or _Owners(facts)
        for f in facts:
            if len(f.points) < 2:
                continue
            names = {f.name.lower(), f.key.replace("_", " ").lower()}
            if f.key == "hba1c":
                names.add("a1c")
            # "hemoglobin A1c" is not a result for "hemoglobin". Match terms
            # as complete words ("iron" in "environment" isn't a test either).
            labels = [re.escape(n) + (r"(?![\s-]+a1c\b)" if n == "hemoglobin" else "")
                      for n in names if n]
            label = re.search(r"(?<!\w)(?:" + "|".join(labels) + r")(?!\w)", low) if labels else None
            if not label:
                continue
            named = owners.named(sent[:label.start()])
            if named is not None and f.member_name not in named:
                if not any(other.key == f.key and other.member_name in named and len(other.points) >= 2
                           for other in facts):
                    out.append(Mismatch(f.name, sent[:200]))
                continue
            values = _trend_values(f, sent)
            if len(values) < 2:
                continue
            if len(values) == 2:
                shape = "rising" if values[1] > values[0] else "falling" if values[1] < values[0] else "steady"
            else:
                shape = trend_shape(values)
            if ((rising and shape != "rising") or (falling and shape != "falling")
                    or (mixed and shape in ("rising", "falling", "steady"))
                    or (flat and shape in ("rising", "falling", "up_down", "down_up"))):
                out.append(Mismatch(f.name, sent[:200]))
    return out


# ---------------------------------------------------------------- diagnosis wording

_DIAGNOSIS = re.compile(
    r"\b(?:you|he|she|they|your (?:son|daughter|child|baby|husband|wife|partner|mom|mum|dad))\s+"
    r"(?:definitely |certainly |clearly )?(?:have|has|are suffering from|is suffering from|'ve got|"
    r"have got|has got)\s+(?:an?\s+)?(?:[\w-]+\s+){0,3}?(?:infection|disease|syndrome|disorder|"
    r"cancer|tumou?r|pneumonia|appendicitis|meningitis|diabetes|anaemia|anemia|bronchitis|"
    r"flu|covid|strep|asthma|migraine|stroke|heart attack|fracture|concussion|eczema|"
    r"psoriasis|hypothyroidism|hyperthyroidism|sepsis|gastroenteritis|uti)\b",
    re.I,
)
_HEDGE = re.compile(r"\b(?:might|may|could|possibl\w*|likely|perhaps|maybe|unlikely|if|whether|"
                    r"records? (?:show|list)s?|already|diagnosed|history of|known)\b|\[\[record:", re.I)


def diagnosis_phrases(answer: str, known_terms: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Sentences that state a diagnosis as fact, with no hedge and no record behind it.
    ``known_terms``: words of the person's recorded conditions (a stated fact, not a guess)."""
    from medika.brain.context import mentions

    # Only "What it could mean" counts: the records section states recorded facts.
    meaning = answer.split("## What it could mean", 1)
    text = meaning[1] if len(meaning) == 2 else ("" if "## What your records show" in answer else answer)
    # A chip after the full stop belongs to the sentence before it.
    text = re.sub(r"([.!?])\s*((?:\[\[(?:record|ref):[^\]]+\]\])+)", r" \2\1", text)
    out = []
    for sent in _sentences(text):
        if "[[record:" in sent:
            continue
        if known_terms and mentions(sent, set(known_terms)):
            continue
        if _DIAGNOSIS.search(sent) and not _HEDGE.search(sent):
            out.append(sent[:200])
    return out


# Only a direct claim about a person's result is compared. General educational
# cutoffs, changes, goals and hypothetical questions are different statements.
_PERSONAL = re.compile(
    r"\b(?:your|his|her|their|my|the patient['’]s|[\w-]+['’]s|the latest|the current|the most recent)\s+"
    r"(?:(?:latest|current|most recent|last|previous|earlier|new|recorded|reported|blood|serum)\s+){0,3}$", re.I)
_MEASURED = re.compile(
    r"(?:\s+(?:test|reading|result|value|measurement|level)){0,2}"
    r"(?:\s+(?:is|was|of|at|measures?|measured|came (?:back|in) at|reads?)\s+|\s*[:=(]\s*)"
    r"(?:(?:around|about|approximately|now|at|exactly)\s+){0,2}"
    rf"(?P<value>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d/-]|[.,]\d)"
    rf"\s*(?P<unit>{UNITS})?(?![a-z])", re.I)
_LATEST = re.compile(r"\b(?:latest|current|most recent|last|now|new)\b", re.I)
_HYPOTHETICAL = re.compile(r"\b(?:if|suppose|assuming|imagine|unless|when)\b", re.I)


_PRESSURE = re.compile(
    r"\b(?:(?P<part>top number|bottom number|systolic|diastolic)(?: (?:blood )?(?:pressure|bp))?|"
    r"blood pressure|bp)(?: reading| measurement| result)?"
    r"(?:\s+(?:is|was|of|at|measured|reads?)\s+|\s*[:=(]\s*)"
    r"(?:(?:now|at|about|around|approximately)\s+){0,2}"
    r"(?P<first>\d{2,3}(?:\.\d+)?)(?:\s*(?:/|over)\s*(?P<second>\d{2,3}(?:\.\d+)?))?(?!\d)"
    rf"\s*(?P<unit>mm\s*hg|{UNITS})?\b", re.I)
_DATE = (r"\d{4}-\d{2}-\d{2}|(?:January|February|March|April|May|June|July|"
         r"August|September|October|November|December)\s+(?:\d{1,2},?\s+)?\d{4}")
_WHEN = re.compile(rf"^\s*(?:on|in|from)\s+({_DATE})\b", re.I)


def _same_date(iso: str, stated: re.Match[str] | str | None) -> bool:
    if not stated:
        return True
    words = stated if isinstance(stated, str) else stated[1]
    text = " ".join(words.lower().replace(",", "").split())
    return text in (iso, long_date(iso).lower().replace(",", ""), month_year(iso).lower())


# Scope a difference to its own interval. A model can quote a perfectly valid
# number from the latest pair while attaching it to an earlier result.
_CHANGE_HEAD = (r"\s+(?:(?:test|reading|result|value|level)\s+){0,2}"
                r"(?:(?:has|had|have)\s+)?(?P<verb>rose|risen|increased|climbed|went up|gone up|"
                r"fell|fallen|decreased|dropped|went down|gone down|changed)\s+")
_QUANTITY = r"\d+(?:,\d{3})*(?:\.\d+)?"
_EXPLICIT_CHANGE = re.compile(
    rf"{_CHANGE_HEAD}from\s+(?P<old>{_QUANTITY})(?:\s*(?P<old_unit>{UNITS}))?"
    rf"(?:\s+(?:on|in)\s+(?P<first>{_DATE}))?\s+to\s+(?P<new>{_QUANTITY})(?![\d.,]\d)"
    rf"(?:\s*(?P<new_unit>{UNITS})(?![a-z]))?(?:\s+(?:on|in)\s+(?P<last>{_DATE}))?", re.I)
_AMOUNT = rf"(?P<amount>{_QUANTITY})(?:\s*(?P<units>percentage points?|points?|{UNITS}))?"
_BASELINE = (rf"\s+(?:than|since|from|compared (?:to|with))\s+(?:(?P<day>{_DATE})|"
             r"(?:(?:the|your|his|her|their|our|its|my)\s+)?(?:last|previous|prior|preceding)"
             r"\s+(?:result|measurement|level|reading|value|test|check))\b")
_MOVED = re.compile(rf"{_CHANGE_HEAD}(?:by\s+)?{_AMOUNT}{_BASELINE}", re.I)
_RELATIVE = re.compile(rf"^\s*,?\s*(?:which (?:is|was) |that's |that is |a difference of )?"
                       rf"{_AMOUNT}\s+(?P<verb>higher|lower|more|less){_BASELINE}", re.I)
_FALL = {"fell", "fallen", "decreased", "dropped", "went down", "gone down", "lower", "less"}


def _direction_fits(verb: str, delta: float) -> bool:
    if verb.casefold() == "changed":
        return delta != 0
    return delta < 0 if verb.casefold() in _FALL else delta > 0


def _pair_fits(f: LabFact, claim: re.Match[str]) -> bool:
    """Both endpoints must belong to this series in the stated chronological order."""
    from medika.knowledge import labs

    before = claim["old_unit"] or claim["new_unit"] or ""
    after = claim["new_unit"] or claim["old_unit"] or ""
    if any(u and labs.normalise_unit(u) != labs.normalise_unit(f.unit) for u in (before, after)):
        return False
    old, new = (float(claim[k].replace(",", "")) for k in ("old", "new"))
    if not _direction_fits(claim["verb"], new - old):
        return False
    first = None
    for day, value in f.points:
        if first and first < day and value == new and _same_date(day, claim["last"]):
            return True
        if day and value == old and _same_date(day, claim["first"]):
            first = day
    return False


def _change_fits(f: LabFact, claim: re.Match[str], end: re.Match[str] | None = None,
                 endpoint: float | None = None) -> bool:
    """An explicit previous result is the one immediately before the named measurement."""
    from medika.knowledge import labs

    if len(f.points) < 2:
        return False
    if end or endpoint is not None:
        ends = [i for i, (d, v) in enumerate(f.points)
                if _same_date(d, end) and (endpoint is None or endpoint == v)]
    else:
        ends = [len(f.points) - 1]
    if len(ends) != 1 or ends[0] == 0:
        return False
    i = ends[0]
    starts = [j for j, (d, _) in enumerate(f.points[:i]) if _same_date(d, claim["day"])] if claim["day"] else [i - 1]
    if len(starts) != 1:
        return False
    j = starts[0]
    day, new = f.points[i]
    earlier, old = f.points[j]
    if not earlier or earlier >= day:
        return False
    delta = difference(new, old)
    if not _direction_fits(claim["verb"], delta):
        return False
    unit = (claim["units"] or "").lower()
    raw = claim["amount"].replace(",", "")
    if unit == "%":
        return bool(old) and round(100 * abs(delta / old), len(raw.partition(".")[2])) == float(raw)
    if unit.startswith("percentage point"):
        if f.unit != "%":
            return False
    elif unit and unit not in {"point", "points"} and labs.normalise_unit(unit) != labs.normalise_unit(f.unit):
        return False
    return abs(delta) == float(raw)


# A censoring bound gives no measurement resolution. For example <12
# doesn't say that 11.9 was the largest possible result.
_INVENTED_BOUND = re.compile(
    r"\b(?:actual |true |first |earlier |previous |reported )?(?:amount|level|reading|result|value)"
    r"\s+(?:was|is|could be|could have been|may be|must be|might be)\s+(?:somewhere |anywhere )?"
    r"(?:between (?:zero|\d+(?:\.\d+)?) and \d|as high as \d|at most \d)", re.I)
_EXACT_DELTA = re.compile(
    r"\b(?:(?:difference|increase|decrease|change|drop|rise|gap)\b[^.!?]{0,64}\b(?:is|of|was|equals|would be)"
    r"|(?:rose|fell|increased|decreased|changed|dropped|went up|went down) by)"
    r"\s+(?:(?:about|approximately|exactly|only|roughly)\s+)?(?:\d+|one|two|three|four|five|six|"
    r"seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|a hundred)\b", re.I)


class _SelectedPair:
    """In one pair, 'the second reading' has an unambiguous meaning.

    An earlier reading can be higher than a later one, but it can't have
    *increased* without a baseline. Check the premise of a visit question
    too. Do not apply this shorthand to several tests or a whole chart.
    """

    _comparison = re.compile(
        r"@(first|second) (?:is|was) (?:slightly |a little |much )?(higher|lower) than @(first|second)\b")
    _change = re.compile(
        r"(?:\b(increase|rise|drop|fall|decrease|decline) in @(first|second)|"
        r"@(first|second) (?:has )?(rose|risen|increase[ds]?|went up|fell|fallen|"
        r"drop(?:ped)?|decrease[ds]?|declined?|went down))\b")
    _conditional = re.compile(r"\b(?:if|whether|suppose|imagine|not|didn['’]t|never)\b")

    def __init__(self, fact: LabFact):
        self.fact = fact
        (first, old), (last, new) = fact.points
        self.delta = new - old

        def labels(date: str) -> set[str]:
            month = month_year(date)
            return {date, long_date(date), month, month.split()[0], date[:4]}

        # Omit shared labels (for example, two visits in March).
        earlier, later = labels(first), labels(last)
        self.names = {"first": "first", "earlier": "first", "second": "second", "later": "second",
                      **{k.lower(): "first" for k in earlier - later},
                      **{k.lower(): "second" for k in later - earlier}}
        names = "|".join(map(re.escape, sorted(self.names, key=len, reverse=True)))
        noun = r"(?:reading|result|value|test|one)"
        self.label = re.compile(
            rf"\b(?:the )?(?:({names}) {noun}|{noun} (?:in|from|on) ({names})(?![ ,]+\d)|"
            rf"(?<=than )in ({names})(?![ ,]+\d))\b")

    def mismatch(self, sentence: str) -> Mismatch | None:
        def replace(m: re.Match[str]) -> str:
            return "@" + self.names[m[1] or m[2] or m[3]]

        text = self.label.sub(replace, sentence.lower())
        for claim in self._comparison.finditer(text):
            if self._conditional.search(text[:claim.start()]):
                continue
            a, direction, b = claim.groups()
            delta = self.delta if a == "second" else -self.delta
            if a == b or not (delta > 0 if direction == "higher" else delta < 0):
                return Mismatch(self.fact.name, sentence[:200])
        for claim in self._change.finditer(text):
            if self._conditional.search(text[:claim.start()]):
                continue
            noun, target, subject, verb = claim.groups()
            up = (noun or verb).startswith(("increas", "ris", "ros", "went up"))
            if (target or subject) == "first" or not (self.delta > 0 if up else self.delta < 0):
                return Mismatch(self.fact.name, sentence[:200])
        return None


class ReadingCheck:
    """Match an explicit result to its own test and unit before displaying it.

    The ordinary number check cannot tell if a number came from a different
    test, a date, a reference interval or an earlier result. Check only
    direct claims with known test names. Never infer values from inequalities.
    """

    def __init__(self, facts: list[LabFact], people: tuple[str, ...] = (), *, selected: bool = False):
        from medika.knowledge import labs

        # A named claim in a family answer must match that person's own
        # chart. Do not assign pronouns on the basis of sex or a name.
        self.owners = _Owners(facts, people)
        self.by_name: dict[str, list[LabFact]] = {}
        self.pressures = [f for f in facts if f.value2 is not None]
        self.trends = [f for f in facts if f.value2 is None and len(f.points) >= 2]
        self.limited = (facts[0].name if selected and len(facts) >= 2
                        and len({(f.member_name, f.key) for f in facts}) == 1
                        and any(f.value is None for f in facts) else None)
        self.pair = None
        if (selected and len(facts) == 2 and len(self.trends) == 1 and len(self.trends[0].points) == 2
                and len({(f.member_name, f.key) for f in facts}) == 1 and all(f.date for f in facts)):
            self.pair = _SelectedPair(self.trends[0])
        for fact in facts:
            if fact.value2 is not None:  # paired pressures have their own syntax
                continue
            entry = labs.get(fact.key)
            names = {fact.key.replace("_", " "), fact.name}
            if entry:
                names.update(entry.synonyms)
            for name in {n.casefold() for n in names if 2 <= len(n) <= 100}:
                self.by_name.setdefault(name, []).append(fact)
        labels = sorted(self.by_name, key=lambda s: (-len(s), s))
        self.pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, labels)) + r")(?!\w)", re.I) if labels else None

    def _pressure_mismatch(self, sentence: str) -> Mismatch | None:
        for match in _PRESSURE.finditer(sentence):
            prefix = sentence[max(0, match.start() - 72):match.start()]
            subject = _PERSONAL.search(prefix)
            if not subject or _HYPOTHETICAL.search(prefix):
                continue
            part = (match["part"] or "").lower()
            if not part and not match["second"]:
                continue  # e.g. "your blood pressure was 5 points higher"
            facts = self.pressures
            if (owners := self.owners.named(prefix)) is not None:
                facts = [f for f in facts if f.member_name in owners]
            latest = bool(_LATEST.search(subject.group() + match.group()))
            when = _WHEN.match(sentence[match.end():])
            pair = match["first"] + ("/" + match["second"] if match["second"] else "")
            if match["unit"] and "".join(match["unit"].lower().split()) != "mmhg":
                return Mismatch(pair, sentence[:200])
            supported = False
            for fact in facts:
                points = [(fact.date, fact.value, fact.value2)]
                if not latest:
                    points.extend(fact.pressure_points)
                for day, top, bottom in points:
                    if not _same_date(day, when):
                        continue
                    if part:
                        value = bottom if part in ("bottom number", "diastolic") else top
                        if not match["second"] and value == float(match["first"]):
                            supported = True
                    elif top == float(match["first"]) and bottom == float(match["second"]):
                        if (day, top, bottom) != (fact.date, fact.value, fact.value2) or not direction_mismatches(
                                sentence, [fact]):
                            supported = True
                    if supported:
                        break
                if supported:
                    break
            if not supported:
                return Mismatch(pair, sentence[:200])
        return None

    def mismatch(self, text: str) -> Mismatch | None:
        if self.trends and (issues := shape_mismatches(text, self.trends, self.owners)):
            return issues[0]
        if self.limited:
            plain = re.sub(r"[*_`]", "", text)
            if _EXACT_DELTA.search(plain) or _INVENTED_BOUND.search(plain):
                return Mismatch(self.limited, text[:200])
        if self.pair:
            for sentence in _sentences(re.sub(r"[*_`]", "", text)):
                if issue := self.pair.mismatch(sentence):
                    return issue
        if (self.pattern is None and not self.pressures) or not re.search(r"\d", text):
            return None
        text = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]|[*_\x60]", "", text)
        for sentence in _sentences(text):
            if self.pressures and (issue := self._pressure_mismatch(sentence)):
                return issue
            if self.pattern is None:
                continue
            for name in self.pattern.finditer(sentence):
                prefix = sentence[max(0, name.start() - 72):name.start()]
                subject = _PERSONAL.search(prefix)
                match = _MEASURED.match(sentence, name.end())
                if _HYPOTHETICAL.search(prefix):
                    continue
                tail = sentence[match.end():] if match else ""
                date = _WHEN.match(tail)
                if not subject and not date:
                    continue
                facts = self.by_name.get(name.group().casefold(), [])
                if subject and (owners := self.owners.named(prefix)) is not None:
                    facts = [f for f in facts if f.member_name in owners]
                if not match:
                    if not sentence.endswith("?"):
                        change = _MOVED.match(sentence, name.end())
                        pair = _EXPLICIT_CHANGE.match(sentence, name.end())
                        if change and not any(_change_fits(f, change) for f in facts):
                            return Mismatch(change["amount"], sentence[:200])
                        if pair and not any(_pair_fits(f, pair) for f in facts):
                            return Mismatch(pair["new"], sentence[:200])
                    continue
                if re.match(r"\s*(?:to\s+\d|or (?:higher|lower|more|less)|years?|days?|weeks?|months?)\b", tail, re.I):
                    continue
                value, unit = match.group("value"), match.group("unit") or ""
                latest = bool(_LATEST.search((subject.group() if subject else "") + match.group()))
                if latest and facts and all(f.date for f in facts):
                    newest: dict[str, str] = {}
                    for f in facts:
                        newest[f.member_name] = max(f.date, newest.get(f.member_name, ""))
                    facts = [f for f in facts if f.date == newest[f.member_name]]
                supported = [f for f in facts if self._matches(f, value, unit, latest, date)]
                if not supported:
                    return Mismatch(value, sentence[:200])
                relative = _RELATIVE.match(tail[date.end():] if date else tail)
                if relative and not any(_change_fits(f, relative, date, float(value.replace(",", "")))
                                        for f in supported):
                    return Mismatch(relative["amount"], sentence[:200])
                # Compare directions only against this test, not another result
                # with the same numeric value and an unrelated flag.
                if all(direction_mismatches(sentence[name.start():], [f]) for f in supported):
                    return Mismatch(value, sentence[:200])
        return None

    @staticmethod
    def _matches(fact: LabFact, raw: str, unit: str, latest: bool, date: re.Match[str] | None = None) -> bool:
        from medika.knowledge import labs

        values = [fact.value] if fact.value is not None and _same_date(fact.date, date) else []
        if not latest:
            values.extend(v for day, v in fact.points if _same_date(day, date))
        actual = float(raw.replace(",", ""))
        for value in values:
            if not unit or labs.normalise_unit(unit) == labs.normalise_unit(fact.unit):
                if actual == value:
                    return True
            elif fact.unit:
                # E.g. a displayed glucose of 5.6 mmol/L for 101 mg/dL.
                try:
                    converted = labs.convert(value, fact.unit, unit, fact.key)
                except (ValueError, KeyError):
                    continue
                if round(converted, len(raw.partition(".")[2])) == actual:
                    return True
        return False
