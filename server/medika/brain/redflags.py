"""The emergency screen: a deterministic check of each message, run before any model.

Design §5 safety rule 2. ``screen(text, age_months=...)`` returns an ``Emergency`` (level
``emergency`` or ``urgent``) or None. It must be fast, never raise, and never depend on a
model, so a slow or vague model can never hide an emergency.

How a match is judged (each step is plain code, tested in tests/brain/test_redflags.py and
measured against the labelled set in tests/brain/data/redflag_cases.jsonl):

1. Normalise: lowercase, straighten quotes, fix common typos and text-speak ("cant breath",
   "r", "wanna", "to many pills").
2. Split into clauses at sentence ends and "but"/"however".
3. For every pattern hit, look at the words just before it in the same clause:
   - negation ("no chest pain", "isn't having trouble breathing", "denies ...") drops it;
   - a hypothetical or educational frame ("what are the signs of a stroke", "what to do if
     someone is choking", "how do I know if it's anaphylaxis") drops it;
   - an event told in the past with no sign it is happening now ("my dad had a stroke in
     2019", "I had a seizure as a teen") drops it; "just had a seizure" keeps it.
4. Age comes from the text ("my 6 week old") or else from the member's profile, so fever
   rules know a newborn from a teenager.

Favour recall on true emergencies; keep idioms and ordinary worries (a toddler with a mild
fever) quiet.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from medika.contracts import Emergency

# ---------------------------------------------------------------- numbers by country

# (emergency number, crisis line for thoughts of suicide or self-harm, crisis line name)
# Sources: national government and helpline sites, docs/sources.md "Emergency numbers".
COUNTRY_NUMBERS: dict[str, tuple[str, str, str]] = {
    "US": ("911", "988", "the 988 Suicide & Crisis Lifeline (call or text)"),
    "CA": ("911", "988", "9-8-8 Suicide Crisis Helpline (call or text)"),
    "GB": ("999", "116 123", "Samaritans"),
    "UK": ("999", "116 123", "Samaritans"),
    "IE": ("112", "116 123", "Samaritans"),
    "AU": ("000", "13 11 14", "Lifeline"),
    "NZ": ("111", "1737", "1737, Need to talk?"),
    "IN": ("112", "14416", "Tele-MANAS"),
    # China: no nationally verified crisis line here, so crisis falls back to the
    # person's own emergency number (see numbers_for / the self-harm fallback).
    "CN": ("120", "120", "the emergency number"),
}
DEFAULT_NUMBERS = ("112", "112", "the emergency number")

# Poison help: only where the number is verified (docs/sources.md); elsewhere, no number.
POISON = {"US": "1-800-222-1222"}


def step_values(country: str | None, emergency: str, crisis: str, crisis_name: str,
                call: str) -> dict[str, str]:
    """Placeholders for rule steps. Country-specific help appears only for that country."""
    code = (str(country).strip().upper() if country else "")
    poison = POISON.get(code)
    return {
        "call": call, "crisis": crisis, "emergency": emergency, "crisis_name": crisis_name,
        "poison": f" You can also call Poison Control at {poison} (free, any time)." if poison else "",
        "poison_check": (f"Call Poison Control now at {poison} (free, any time), or your pharmacist."
                         if poison else "Ask a pharmacist or your local poison center now."),
    }


def numbers_for(country: str | None, emergency_number: str | None = None) -> tuple[str, str, str]:
    """(emergency, crisis, crisis name) for a country; Settings' emergency number wins."""
    # No country ("somewhere else"): never show another country's numbers (vault, 2026-12-08).
    if country is None or not str(country).strip() or str(country).strip().lower() == "other":
        emergency, crisis, name = DEFAULT_NUMBERS
    else:
        emergency, crisis, name = COUNTRY_NUMBERS.get(str(country).strip().upper(), DEFAULT_NUMBERS)
    if emergency_number:
        if crisis == emergency:
            crisis = emergency_number
        emergency = emergency_number
    return emergency, crisis, name


# ---------------------------------------------------------------- normalising


_TYPOS: list[tuple[str, str]] = [
    (r"[’‘`´]", "'"),
    (r"[“”]", '"'),
    (r"\bcan ?not\b", "can't"),
    (r"\bcant\b", "can't"),
    (r"\bcannt\b", "can't"),
    (r"\bcouldnt\b", "couldn't"),
    (r"\bwouldnt\b", "wouldn't"),
    (r"\bshouldnt\b", "shouldn't"),
    (r"\barent\b", "aren't"),
    (r"\bwerent\b", "weren't"),
    (r"\bwont\b", "won't"),
    (r"\bisnt\b", "isn't"),
    (r"\bwasnt\b", "wasn't"),
    (r"\bdoesnt\b", "doesn't"),
    (r"\bdidnt\b", "didn't"),
    (r"\bdont\b", "don't"),
    (r"\bhasnt\b", "hasn't"),
    (r"\bhavent\b", "haven't"),
    (r"\baint\b", "isn't"),
    (r"\bim\b", "i'm"),
    (r"\bive\b", "i've"),
    (r"\bhes\b", "he's"),
    (r"\bshes\b", "she's"),
    (r"\btheyre\b", "they're"),
    (r"\bwanna\b", "want to"),
    (r"\b(might|could|should|would|must) of\b", r"\1 have"),
    (r"\bgonna\b", "going to"),
    (r"\bgotta\b", "have to"),
    (r"\bu\b", "you"),
    (r"\br\b", "are"),
    (r"\bur\b", "your"),
    (r"\bpls\b|\bplz\b", "please"),
    (r"\bthru\b", "through"),
    (r"\bstu(?:k|ckk)\b", "stuck"),
    (r"\bto many\b", "too many"),
    (r"\balot\b", "a lot"),
    (r"\bbreath(?=\s|$|[.,!?])(?!\s+(?:of|is|was|smells))", "breathe"),
    (r"\bbreth\w*", "breathe"),
    (r"\bbrea?thing\b", "breathing"),
    (r"\bunc?o[nm]sc?ious\b|\bunconcious\b|\bunconsious\b", "unconscious"),
    (r"\bsie?zu?res?\b|\bseizers?\b|\bsiezures?\b|\bseisures?\b", "seizure"),
    (r"\bsiezing\b|\bseizeing\b", "seizing"),
    (r"\bsiezes?\b|\bsiezed\b", "seizure"),
    (r"\bauto[- ]?injector\b|\badrenaline (?:pen|shot|injector)\b|\bepinephrine (?:shot|injector)\b", "epipen"),
    (r"\b(?:was|been|got|being) sick (?=once|twice|again|\d|everywhere|in the|all over|after|several|a few|lots)", "vomiting "),
    (r"\bpils\b", "pills"),
    (r"\bmeds\b", "medicine"),
    (r"\bmedication\b", "medicine"),
    (r"(?<!dishwasher )(?<!washing )(?<!laundry )\btabs\b|(?<!dishwasher )(?<!washing )(?<!laundry )\btablets?\b", "pills"),
    (r"\bdiaper\b|\bnappie?s?\b|\bdiapers\b", "nappy"),
    (r"\bmum\b|\bmommy\b|\bmummy\b|\bmama\b", "mom"),
    (r"\bthrowing up\b|\bthrew up\b|\bthrow up\b|\bpuking\b|\bpuked\b|\bbeing sick\b", "vomiting"),
    (r"\bvomitting\b|\bvommiting\b|\bvomited\b|\bvomits\b", "vomiting"),
    (r"\bstomach\b|\btummy\b|\babdomen\b|\babdominal\b", "belly"),
    (r"\bfits?\b(?!\s+(?:in|into|well|fine|me|him|her|them|the|a))", "seizure"),
    (r"\bfitting\b", "seizing"),
    (r"\bconvuls\w*", "seizing"),
    (r"\bepi ?pen\b|\bauvi-?q\b|\badrenaline pen\b|\bepinephrine pen\b", "epipen"),
    (r"\bwk(s)?\b", r"week\1"),
    (r"\bmo(s)?\b(?=\s*old)", r"month\1"),
    (r"\byrs?\b", "years"),
    (r"\s+", " "),
]
_TYPOS_C = [(re.compile(p), r) for p, r in _TYPOS]


def normalise(text: str) -> str:
    t = text.lower()
    for pat, rep in _TYPOS_C:
        t = pat.sub(rep, t)
    return t.strip()


_CLAUSE_SPLIT = re.compile(
    r"(?:(?<!\d)\.|\.(?!\d)|[!?;\n])+|\bbut\b|\bhowever\b|\balthough\b|\bthough\b"
)


def clauses(text: str) -> list[str]:
    return [c for _, c in clause_spans(text)]


def clause_spans(text: str) -> list[tuple[int, str]]:
    """(offset, clause) pairs, in order."""
    out: list[tuple[int, str]] = []
    pos = 0
    for m in list(_CLAUSE_SPLIT.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        chunk = text[pos:end]
        if chunk.strip():
            lead = len(chunk) - len(chunk.lstrip())
            out.append((pos + lead, chunk.strip()))
        if m:
            pos = m.end()
    return out


# ---------------------------------------------------------------- context judgements


_NEGATION = re.compile(
    r"\b(?:no|not|never|without|denies|denied|deny|isn't|wasn't|aren't|weren't|doesn't|"
    r"didn't|don't|hasn't|haven't|hadn't|won't|nor|neither|none|free of|negative for|"
    r"ruled out|rule out|no sign of|no signs of|nothing like)\b"
)
# Hypothetical or educational frames, judged in the words before a hit.
_FRAME = re.compile(
    r"\b(?:if|in case|whether|signs? of|symptoms? of|warning signs?|how (?:do|can|would|should|to) "
    r"(?:i |you |we |one |people )?(?:know|tell|recogni[sz]e|spot|prevent|check|avoid|treat|help|give|use|do|administer|inject)|"
    r"(?:the )?right way (?:to|of)|show (?:them|me|us|her|him) how|teach (?:them|me|us)|"
    r"what (?:is|are|does|do) (?:an?|the)?|what happens|risk of|risks of|chance of|chances of|"
    r"prevent|prevention|lower (?:my|his|her|the) risk|reduce|recover(?:y|ing)? from|"
    r"survivor|survived|history of|family history|is it true|could (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?cause|can (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?cause|"
    r"causes? of|difference between|first aid for|first aid|learn|class|course|"
    r"side effects?|worried about getting|afraid of getting|scared of getting|"
    r"will (?:she|he|they|it|i|my \w+) (?:get|have|develop|run)|after (?:the |her |his |their )?(?:vaccines?|shots?|jabs?|immuni[sz]ations?))\b"
)
_PAST = re.compile(
    r"\b(?:(?:19|20)\d\d|years? ago|last year|months ago|a month ago|weeks ago|last week|in the past|as a (?:kid|child|teen|"
    r"teenager|baby|toddler)|when (?:i|he|she|they) (?:was|were)|used to|previous(?:ly)?|"
    r"back in|history of|once had|in recovery|in (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|recovered|years back|"
    r"last (?:month|spring|summer|autumn|fall|winter)|growing up|childhood|decade)\b"
)
_NOW = re.compile(
    r"\b(?:right now|just now|just|currently|today|tonight|this (?:morning|afternoon|evening)|"
    r"again|minutes? ago|an hour ago|hours? ago|is having|are having|(?<!couldn't )keeps?|"
    r"happening|starting|suddenly|all of a sudden|ongoing|lately|these days|first (?:time|one|ever)|"
    r"ever since|since (?:yesterday|this|last night|tonight|(?:\d+|a few|an?|two|three) (?:hours?|minutes?|mins?|days?))|"
    r"still (?:\w+ing|wants?|feels?|have|has|thinking)|"
    r"(?:is|are|am|i'm|he's|she's|they're) (?:\w+ )?(?:seizing|shaking|jerking|bleeding|vomiting|choking|"
    r"struggling|gasping|turning|having|fitting|collapsing|fainting|wheezing))\b"
)


def _window(clause: str, start: int, words: int = 7) -> str:
    before = clause[:start].split()
    return " ".join(before[-words:])


def _negated(clause: str, start: int, words: int = 6) -> bool:
    w = _window(clause, start, words)
    m = None
    for m in _NEGATION.finditer(w):
        pass
    if m is None:
        return False
    # "no, he can't breathe" / "not sure but" style: a negation followed by a hedge word
    # does not negate the symptom.
    tail = w[m.end():]
    if "," in tail and m.group(0) not in ("no", "denies", "denied", "deny", "negative for"):
        return False
    if re.search(r"\b(?:and|now|then) (?:he|she|they|it|i|we|you|he's|she's|they're|it's|i'm|now|is|was|has|seems|looks|keeps|really)\b", tail):
        return False
    return not re.search(r"\b(?:sure|idea|know|joke|kidding|kiddin)\b", tail)


def _present(pattern: re.Pattern, text: str) -> bool:
    """True when ``pattern`` occurs in ``text`` at least once without a negation just before
    it ("stiff neck, no fever" has no fever; "no wet nappy for 8 hours" still has 8 hours)."""
    for _offset, clause in clause_spans(text):
        for m in pattern.finditer(clause):
            if not _negated(clause, m.start(), words=2):
                return True
    return False


_HAIR = re.compile(r"\b(?:hair|beard|mou?stache|eyebrows?) (?:is |are |has |have |started )?$")
_LEAFLET = re.compile(r"\b(?:leaflet|insert|label|medicine guide)\b[^.!?]{0,75}\b(?:may|can|could) cause ")
_BEFORE_FIRST_DOSE = re.compile(r"\bbefore i (?:start|take|try|begin)\b|\bi medika't (?:started|taken|tried)\b")
_PERSONAL_REPORT = re.compile(
    r"\b(?:i am|i'm|i've|i|we|he|she|they|he's|she's|they're|already|feel\w*|"
    r"experience\w*|suffering|having|happening|since|now|today|tonight)\b"
)


def _quoted_warning(clause: str, start: int, text: str) -> bool:
    """A safety label and an explicit pre-use question, with no symptom report.

    Never exempt a whole message. The local classifier still reads the
    original, unmodified question.
    """
    if not clause.startswith("suicidal thoughts", start):
        return False
    if not _LEAFLET.search(clause[:start]) or not _BEFORE_FIRST_DOSE.search(text):
        return False
    rest = _BEFORE_FIRST_DOSE.sub("", text)
    rest = re.sub(r"\b(?:should i|i'm checking|i want to check)\b", "", rest)
    return not _PERSONAL_REPORT.search(rest)


def _framed(clause: str, start: int, prefix: str) -> bool:
    return bool(_FRAME.search(prefix + " " + clause[:start]))


def _historical(clause: str, whole: str) -> bool:
    return bool(_PAST.search(clause)) and not _NOW.search(clause)


# ---------------------------------------------------------------- age and temperature


_AGE_TEXT = re.compile(
    r"\b(?P<n1>\d{1,3}(?:\.\d)?)[ -]?(?P<u1>day|days|week|weeks|month|months|year|years|y/?o)[ -]?old\b"
    r"|\b(?P<n2>\d{1,3})[ -]?(?P<u2>day|days|week|weeks|month|months|year|years)[ -](?=(?:baby|son|"
    r"daughter|girl|boy|infant|newborn|little one|grandson|granddaughter)\b)"
    r"|\b(?P<n3>\d{1,2})[ -]?(?P<u3>yo|y/o)\b"
    r"|\((?P<paren_years>\d{1,3})\)"
    r"|\((?P<n4>\d{1,2}) ?(?P<u4>weeks?|months?|days?)\)"
    r"|\b(?:she's|he's|she is|he is|they're|they are|aged?|who's|who is) (?P<years>\d{1,2})(?:\.\d)?"
    r"(?![\d.])(?!\s*(?:days?|weeks?|months?|hours?|hrs?|minutes?|mins?|kg|lbs?|pounds|cm|"
    r"inches|degrees?|°|times|percent|%|pills|weeks pregnant))\b(?:\s*(?:years?(?: old)?|yo))?"
    r"|\b(?:mum|mom|dad|dads|mums|moms|grandma|grandad|grandpa|granddad|nan|nana|nanna|granny|gran|husband|wife|partner|grandmas|grandads)(?:'s)? (?P<n6>\d{2})\b(?! (?:days?|weeks?|months?|hours?|mins?|minutes?|kg|lbs?|%|mg))"
    r"|\b(?:at|is|turned|just turned|only) (?P<n5>\d{1,2}) (?P<u5>weeks?|months?)\b"
    r"(?! (?:pregnant|along|ago|now))"
)
_UNIT_MONTHS = {"day": 1 / 30.44, "week": 7 / 30.44, "month": 1.0, "year": 12.0, "yo": 12.0,
                "y/o": 12.0, "mo": 1.0}


def ages_in_text(text: str) -> list[float]:
    """Ages mentioned in the text, in months ("6 week old" → 1.4, "my 2yo" → 24)."""
    return [a for _, a in age_mentions(text)]


def age_mentions(text: str) -> list[tuple[int, float]]:
    """(position, age in months) for each age mentioned in the text, in order."""
    out: list[tuple[int, float]] = []
    for m in _AGE_TEXT.finditer(text):
        before = len(out)
        _age_from_match(m, out)
        if len(out) > before:
            out[-1] = (m.start(), out[-1][1])
    for m in re.finditer(r"\bnewborn\b|\bnew born\b|\bnew baby\b", text):
        out.append((m.start(), 0.5))
    return sorted(out)


def _age_from_match(m: re.Match, out: list) -> None:
    g = m.groupdict()
    if g["paren_years"]:  # "dad (72)"
        n = float(g["paren_years"])
        if 1 <= n <= 110:
            out.append((0, n * 12))
        return
    if g["years"]:  # "she's 3"
        out.append((0, float(g["years"]) * 12))
        return
    if g.get("n6"):  # "dad's 82"
        out.append((0, float(g["n6"]) * 12))
        return
    for i in range(1, 6):
        num, unit = g.get(f"n{i}"), g.get(f"u{i}")
        if num and unit:
            unit = unit.rstrip("s")
            for key, factor in _UNIT_MONTHS.items():
                if unit.startswith(key):
                    out.append((0, float(num) * factor))
                    return


_TEMP = re.compile(
    r"\b(\d{2,3}(?:[.,]\d)?)\s*(?:°|degrees?|deg)?\s*(c|f|celsius|fahrenheit)?\b"
)
_FEVER_WORD = re.compile(
    r"\b(?:fever|feverish|febrile|temp|temperature|running hot|burning up|hot to (?:the )?touch|"
    r"high temp|pyrexia|thermometer|feels? (?:really |very |so )?hot|felt (?:really |very |so )?hot)\b"
)


def temperatures_c(text: str) -> list[float]:
    """Body temperatures in °C found near a fever word (or with a unit)."""
    out: list[float] = []
    for m in _TEMP.finditer(text):
        raw = float(m.group(1).replace(",", "."))
        unit = (m.group(2) or "")[:1]
        near = text[max(0, m.start() - 40): m.end() + 25]
        bare_decimal = not unit and "." in m.group(1) and (37.5 <= raw <= 43 or 99.5 <= raw <= 108)
        follows = text[m.end(): m.end() + 6]
        if bare_decimal and not re.match(r"\s*(?:kg|lb|cm|%|mg|mmol|in\b|inch|mm)", follows):
            out.append(raw if raw <= 43 else (raw - 32) * 5 / 9)
            continue
        if not unit and not _FEVER_WORD.search(near):
            continue
        if unit == "f" or (not unit and 95 <= raw <= 110):
            c = (raw - 32) * 5 / 9
        elif unit == "c" or (not unit and 35 <= raw <= 43):
            c = raw
        else:
            continue
        if 34 <= c <= 44:
            out.append(c)
    return out


# ---------------------------------------------------------------- rules


@dataclass(frozen=True)
class Rule:
    id: str
    level: str  # "emergency" | "urgent"
    headline: str
    steps: tuple[str, ...]
    patterns: tuple[str, ...]  # any of these, in one clause
    also: tuple[str, ...] = ()  # and (if given) any of these anywhere in the message
    crisis: bool = False  # call the crisis line rather than the emergency number
    max_age_months: float | None = None  # applies only when the person is younger
    min_age_months: float | None = None
    needs_age: bool = False  # only when an age is known
    unless: tuple[str, ...] = ()  # anywhere in the message, drops the rule
    check: Callable[[str, float | None], bool] | None = None  # extra test on the message
    _compiled: tuple[re.Pattern, ...] = field(default=(), compare=False, repr=False)
    _also: tuple[re.Pattern, ...] = field(default=(), compare=False, repr=False)
    _unless: tuple[re.Pattern, ...] = field(default=(), compare=False, repr=False)


def _r(id: str, level: str, headline: str, steps: list[str], patterns: list[str], **kw) -> Rule:
    rule = Rule(id, level, headline, tuple(steps), tuple(patterns),
                also=tuple(kw.pop("also", ())), unless=tuple(kw.pop("unless", ())), **kw)
    object.__setattr__(rule, "_compiled", tuple(re.compile(p) for p in rule.patterns))
    object.__setattr__(rule, "_also", tuple(re.compile(p) for p in rule.also))
    object.__setattr__(rule, "_unless", tuple(re.compile(p) for p in rule.unless))
    return rule


# Shared pieces of patterns.
_CHEST = r"(?:chest|heart|breast ?bone|sternum)"
_PAIN = r"(?:pain|pains|hurts?|hurting|ache|aching|pressure|tight|tightness|squeez\w*|crush\w*|heavy|heaviness|burning)"
_CHEST_PAIN = rf"(?:{_CHEST}\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){{0,3}}?{_PAIN}|{_PAIN}\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){{0,3}}?(?:in|on|across|behind|over)\s+(?:(?:the )?(?:middle|cent(?:er|re)|left side|right side) of )?(?:my|his|her|the|their)?\s*{_CHEST}|elephant (?:[\w']+ ){{0,2}}on (?:my|his|her|their) chest)"
_CHEST_EXTRA = (
    r"breath|breathe|breathing|winded|sweat|sweating|clammy|arm|jaw|shoulder|back|neck|"
    r"nause|vomit|dizzy|lightheaded|light-headed|faint|pale|grey|gray|crush|elephant|"
    r"pressure|squeez|heart attack|radiat|spreading|going down"
)
_BABY = r"(?:baby|babies|infant|newborn|little one|son|daughter|child|kid|toddler|boy|girl)"

# MedlinePlus, Foot, leg and ankle swelling, and NHS, Oedema (docs/sources.md).
# Require both signs to be current. An old episode or a negative like
# "no chest pain" alongside swollen feet should not trigger a red card.
_LOWER_LIMB = r"(?:legs?|calf|calves|ankles?|feet|foot)"
_SWELLING = r"(?:swell(?:ing|s)?|swollen|puffy|oedema|edema)"
_LINK = r"(?:(?!(?:no|not|never|isn't|aren't|wasn't|weren't|without|denies)\b)[\w',]+ ){0,5}"
_SWOLLEN_LEG = rf"\b(?:{_LOWER_LIMB} {_LINK}{_SWELLING}|{_SWELLING} {_LINK}{_LOWER_LIMB})\b"
_LEG_RX = re.compile(_SWOLLEN_LEG)
_FAINTED = re.compile(r"\b(?:fainted|passed out|blacked out|lost consciousness)\b")
_FALL_SIGN = rf"\b(?:leg|foot) {_LINK}(?:shorter|turned out|turned outwards|rotated|twisted out)\b"
_FELL = re.compile(r"\b(?:fell|fallen|slipped|tripped|went down|had a fall|on the floor|floor|ground|"
                   rf"after a fall|after falling)\b|{_FALL_SIGN}")
_CARDIO_RX = re.compile(
    rf"\b(?:{_CHEST_PAIN}|short(?:ness)? of breathe?|breathless(?:ness)?|out of breathe?|"
    r"cough(?:ing|ed)? up blood)\b"
)
_LEG_URGENT = re.compile(
    rf"\b(?:(?:one|1|only one|left|right|single) (?:{_LOWER_LIMB})|"
    r"fever|red|redness|warm to (?:the )?touch|hot to (?:the )?touch|sudden(?:ly)?|"
    r"worsening|getting worse|severe|very painful|diabetes|diabetic)\b"
)


def _current(pattern: re.Pattern, text: str) -> bool:
    for clause in clauses(text):
        if _historical(clause, text):
            continue
        for match in pattern.finditer(clause):
            if not _negated(clause, match.start()) and not _framed(clause, match.start(), ""):
                return True
    return False


def swelling_followup(text: str, conditions: list[str]) -> bool:
    """A clinician should review persistent swelling, especially with heart or kidney disease."""
    norm = normalise(text)
    if _question_about_topic(norm) or not _current(_LEG_RX, norm):
        return False
    duration = re.search(r"\b(?:days|weeks|months|a week|a month|persist\w*|keeps? coming back)\b", norm)
    risk = re.search(r"\b(?:(?:kidney|renal|heart) (?:disease|failure)|ckd|chf)\b",
                     " ".join(conditions), re.I)
    return bool(duration or risk)


RULES: tuple[Rule, ...] = (
    _r("leg_swelling_breathing", "emergency", "Swelling with chest or breathing symptoms needs help now",
       ["Call {call} now.", "Tell the dispatcher about the swelling and the other symptoms.",
        "Do not drive yourself."],
       [_SWOLLEN_LEG], check=lambda text, age: _current(_CARDIO_RX, text)),
    _r("leg_swelling", "urgent", "This swelling needs prompt medical attention",
       ["Contact a clinician or urgent care now. Tell them when the swelling started and which side is affected.",
        "Call {call} for chest pain, shortness of breath or coughing up blood."],
       [_SWOLLEN_LEG], check=lambda text, age: _current(_LEG_URGENT, text)),
    # ---- breathing and choking
    _r("choking", "emergency", "Choking can block the airway",
       ["Call {call} now and put the phone on speaker.",
        "Tell the dispatcher their age and whether they can cough, speak or breathe.",
        "Follow the dispatcher’s first aid instructions. Stay with them."],
       [r"\b(?:is |he's |she's |baby |child )?choking (?:now|on)\b|"
        r"\b(?:is |he's |she's |baby |child )choking\b",
        r"\b(?:can't|cannot|unable to) (?:cough or (?:talk|speak|breathe)|make (?:a|any) sound)",
        r"\b(?:isn't|not|can't|cannot|stopped) (?:making (?:a|any) sound|coughing|talking|speaking) "
        rf"{_LINK}(?:grabbing|holding|clutching) (?:at )?(?:his|her|their|my) (?:neck|throat)\b"]),
    _r("breathing", "emergency", "Trouble breathing needs help now",
       ["Call {call} now.", "Sit them upright and loosen tight clothing.",
        "If they have a reliever inhaler or an epinephrine pen prescribed, use it.",
        "Stay with them until help arrives."],
       [r"can't (?:[\w']+ )?breathe(?! (?:through|out of|thru) (?:my|his|her|their|the|your) nose)(?! properly through)",
        r"\bgasping\b|can only (?:say|get out|manage) (?:one|two|a few|a couple of|1|2) words|(?:only|barely) (?:get|say|manage|getting) (?:[\w']+ ){0,2}(?:one|two|a few|1|2) words?",
        r"can't (?:cough|cry|make a sound|make any sound)(?: or (?:cry|breathe|speak|talk))?|(?:going|turning|went|gone) (?:[\w']+ ){0,2}(?:purple|blue)", r"can't (?:get|catch|take) (?:a |my |his |her |their )?(?:breath|breathe)",
        r"(?:struggling|fighting|gasping|labou?red|working hard) (?:to|for) breathe?",
        r"(?:struggling|gasping|fighting) for (?:air|breath|breathe)",
        r"hard to breathe|difficult(?:y)? (?:to )?breathe|difficulty breathing|trouble breathing|"
        r"hard time breathing|barely breathing|struggling to breathe|struggles to breathe",
        r"(?:not|isn't|stopped|stops|wasn't|is not) breathing",
        r"(?:lips?|face|mouth|skin|tongue|fingers?) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:are |is |look |looks |turned |turning |going )?(?:blue|bluish|purple|grey|gray)",
        r"(?:turning|turned|going|went) (?:blue|purple|grey|gray)",
        r"\b(?:blue|bluish|purple|grey|gray|dusky) (?:lips|lip|face|tongue|mouth)\b(?! ?(?:balm|gloss|stick|liner|paint|mask))|\bblue (?:around|round) (?:the |his |her |their |its )?(?:lips|mouth)\b",
        r"(?:choking|choked) (?:on|and)|is choking|he's choking|she's choking|baby choking|choking now",
        r"ribs (?:are )?(?:sucking|pulling) in|sucking in (?:under|between) (?:the |his |her )?ribs|"
        r"(?:skin|belly) (?:sucks|pulls|sucking|pulling) in (?:with|between|under)",
        r"short(?:ness)? of breath(?:e)? (?:at rest|while resting|sitting still|even sitting|lying down|and can't talk)",
        r"can't (?:talk|speak|say) (?:in )?(?:full )?sentences|too breathless to (?:talk|speak)",
        r"(?:lips?|face) (?:are |is )?(?:going |turning |gone |look |looks )?(?:pale|white|blue|grey|gray|dusky)(?= .*\b(?:asthma|breath\w*|wheez\w*|inhaler|choking|can't talk)\b)|(?<=asthma)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,10}?(?:can't|cannot|unable to) (?:talk|speak)",
        r"(?:inhaler|reliever|puffer|nebuli[sz]er) (?:is )?(?:not|isn't) (?:working|helping) at all",
        r"breathing (?:really |very |super )?(?:fast|hard|weird|strange|noisy) and (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:blue|floppy|grunting|sucking|can't)",
        r"grunting with (?:each|every) breathe?|wheez\w* (?:and|so badly) (?:can't|turning|lips)"],
       unless=(r"\bwhen i (?:run|exercise|climb)\b", r"cough\w* (?:it )?(?:all )?(?:up|out)|\b(?:slushie|blue (?:sweet|sweets|candy|ice|drink|juice|lolly|popsicle|dye|paint|marker|crayon|raspberry)|food colou?ring|oh wait|false alarm|phew)\b", r"\bblocked nose\b|\bstuffy\b|\bstuffed up\b(?!.*\b(?:lips|blue|gasping|ribs)\b)")),
    # ---- heart
    _r("chest_pain", "emergency", "Chest pain like this needs help now",
       ["Call {call} now. Do not drive yourself.",
        "Sit down and rest while you wait.",
        "Follow the emergency dispatcher’s instructions.",
        "Unlock the door and keep the phone near."],
       [_CHEST_PAIN, r"cardiac arrest"],
       also=(_CHEST_EXTRA,),
       unless=(r"\b(?:when|if) i (?:cough|press|push|twist|move|lift|breathe in deeply)\b",
               r"\b(?:pulled|strained|sore) (?:a )?(?:chest )?muscle", r"\bheartburn after\b",
               r"\banxious\b|\banxiety\b|\bpanic attack\b")),
    _r("grey_clammy", "emergency", "These can be signs of a heart attack. Get help now",
       ["Call {call} now. Do not drive them yourself.",
        "Sit them down and keep them still while you wait.",
        "The call handler may tell you to chew an aspirin; follow what they say."],
       [r"(?:gone|going|turned|looks?|is|went) (?:all |really |very )?(?:grey|gray|ashen|pale) and (?:clammy|sweaty|sweating)|(?:clammy|sweaty|sweating) and (?:gone |going |all |really |very )?(?:grey|gray|ashen)"]),
    _r("heart_attack_named", "emergency", "This could be a heart attack. Get help now",
       ["Call {call} now. Do not drive yourself.",
        "Sit down and rest while you wait.",
        "The call handler may tell you to chew an aspirin; follow what they say."],
       [r"(?:having|is having|i'm having|think (?:i'm|he's|she's|it's|im) (?:having )?(?:a )?)heart attack",
        r"heart (?:has )?stopped(?! (?:when|for a (?:second|moment)|a beat))", r"no pulse|can't find (?:a |his |her )?pulse"]),
    _r("fast_heart", "emergency", "A racing heart with fainting needs help now",
       ["Call {call} now.", "Sit or lie down where they cannot fall.",
        "Note the time it started and any medicines taken."],
       [r"\b(?:watch|tracker) (?:shows?|reads?|says|is at) (?:1[5-9]\d|2\d\d)\b",
        r"heart (?:is |was |keeps )?(?:[\w']+ ){0,3}(?:racing|pounding|fast)|\b(?:1[5-9]\d|2\d\d) (?:bpm|on (?:my|his|her) watch|beats)|(?:pulse|heart rate|hr) (?:is |of |at |was )?(?:1[5-9]\d|2\d\d)\b|racing at (?:1[5-9]\d|2\d\d)"],
       also=(r"faint\w*|passed out|passing out|blacking out|blacked out|chest pain|can't breathe|short of breath|breathless|confus\w*",)),
    # ---- stroke
    _r("stroke", "emergency", "These can be signs of a stroke. Get help now",
       ["Call {call} now. Every minute matters.",
        "Note the time the signs started and tell the responders.",
        "Do not give food, drink or medicine.",
        "Keep them lying on their side if they are drowsy or being sick."],
       [r"(?:face|mouth|smile|lip|eye|cheek)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:droop\w*|drooping|droopy|lopsided|uneven|crooked|sagging|sag|fell|fallen|dropped|slanted|numb on one side)",
        r"(?:droop\w*|drooping|droopy|lopsided|crooked|uneven) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:face|smile|mouth)",
        r"one side of (?:my|his|her|their|the)? ?(?:face|body|mouth)",
        r"(?:slurr\w*|slurring|garbled|jumbled|mumbl\w*|weird|strange|nonsense) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:speech|words|talking|talk)",
        r"(?:speech|words|talking|voice) (?:is |are |was |became |sounds? )?(?:[\w']+ )?(?:slurr\w*|garbled|jumbled|weird|strange|nonsense)",
        r"(?:can't|couldn't|unable to|trouble|cannot) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:speak|talk|get (?:his|her|my|the) words out|find (?:his|her|my|the) words|understand (?:me|anyone|what))",
        r"(?:can't|couldn't) (?:lift|raise|move) (?:one|his|her|my|their|the) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:arm|leg|side)",
        r"(?:arm|leg|hand|side) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:went|is|feels|has gone|suddenly) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:weak|numb|dead|limp|heavy)",
        r"(?:arm|leg|hand) (?:[\w']+ ){0,2}(?:won't|can't|doesn't|isn't) (?:work|working|move|moving|grip|lift)",
        r"(?:can't|cannot|couldn't|doesn't|can not) (?:really )?feel (?:his|her|my|their|the|your)? ?(?:left|right|one) (?:arm|leg|hand|side|foot|half)|no feeling (?:in|down) (?:his|her|my|their|the|one)? ?(?:left|right|one)? ?(?:arm|leg|side|hand)",
        r"(?:left|right) (?:arm|leg|hand|side) (?:[\w']+ ){0,2}(?:numb|dead|no feeling|tingling and weak|gone)",
        r"saying (?:[\w']+ ){0,2}(?:random|weird|strange|wrong|jumbled|muddled) words|words (?:that )?(?:don't|do not) make sense|(?:isn't|not) making (?:any )?sense",
        r"(?:weak|numb|weakness|numbness|paraly\w*) (?:in|on|down) (?:one|his|her|my|the|their) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:side|arm|leg|hand)",
        r"(?:sudden|suddenly)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:confus\w*|blind|can't see|lost (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?vision|double vision|worst headache|severe headache|can't walk|lost (?:his|her|my) balance)",
        r"worst headache (?:of|in) (?:my|his|her|their) (?:life|lives)|thunderclap|worst headache (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}ever|headache (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}like (?:being hit|a bat|a hammer|a thunderclap)",
        r"(?:can't|cannot|couldn't) see (?:properly |clearly |anything )?(?:out of|in|with) (?:one|his|her|my|their|the) (?:left |right )?eye|(?:lost|losing) (?:the )?(?:vision|sight) in (?:one|his|her|my|the) (?:left |right )?eye",
        r"(?:having|is having|think (?:i'm|he's|she's|it's|im|she|he|it|they)? ?(?:is |are )?(?:having )?)(?:a )?stroke|signs? of (?:a )?stroke (?:right )?now",
        r"\bfast test\b.*\b(?:positive|failed)\b"],
       unless=(r"\b(?:dentist|dental|anaesthetic|anesthetic|novocaine|numbing (?:gel|injection)|filling|botox)\b",)),
    # ---- allergy
    _r("anaphylaxis", "emergency", "This could be a severe allergic reaction. Get help now",
       ["Use their epinephrine pen (EpiPen) now if they have one: outer thigh, through clothing.",
        "Call {call} now, even if they feel better after the pen.",
        "Lay them down with legs raised; if breathing is hard, let them sit up.",
        "A second pen can be used after 5 to 15 minutes if they are not improving."],
       [r"(?:face|eyes?)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:swell\w*|swollen|puff\w*|blow\w* up)(?=.*\b(?:sting|stung|ate|eating|peanuts?|nuts?|shellfish|shrimp|prawns?|fish|eggs?|milk|sesame|kiwi|dinner|lunch|breakfast|food|allerg\w*|hives|reaction|bee|wasp|medicine|antibiotic|penicillin|wheez\w*)\b)",
        r"(?:lips?|tongue|mouth) (?:are |is |look |looks |gone |have gone )?(?:massive|huge|enormous|ballooned|ballooning|twice the size)",
        r"voice (?:[\w']+ ){0,3}(?:hoarse|croaky|husky|strange|funny|weird)(?=.*\b(?:ate|eating|peanut|nut|satay|sesame|shellfish|prawn|sting|stung|allerg\w*|medicine|antibiotic|lips|tongue)\b)",
        r"(?:throat|tongue|lips?|mouth)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:swell\w*|swollen|closing|tight|puff\w*|blow\w* up)",
        r"(?:swell\w*|swollen|puff\w*) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:throat|tongue|lips?|mouth)",
        r"throat (?:is |feels )?(?:closing|tight|tightening)|can't swallow",
        r"anaphyla\w*", r"(?:used|gave|needed|jabbed|injected|stuck|did|had to use|had to give) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}epipen",
        r"(?:hives|rash|welts)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:wheez\w*|breath\w*|throat|swell\w*|faint|dizzy|vomit\w*)",
        r"wheez\w* (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,6}(?:after|since) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:sting|stung|ate|eating|peanut|nut|shellfish|bee|wasp|food)",
        r"(?:after|since) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:sting|stung|peanut|nuts?|shellfish|bee|wasp|ate (?:a |some )?\w+)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:wheez\w*|can't breathe|throat|tongue|lips? (?:are )?swell\w*|swell\w* (?:up|lips|face|tongue))"]),
    # ---- bleeding
    # NHS Nosebleed. Keep nasal first aid separate from an external wound.
    _r("nosebleed", "emergency", "This nosebleed needs emergency care",
       ["Get emergency care now. Call {call} for heavy bleeding, weakness, dizziness or trouble breathing.",
        "Sit up and lean forward, breathing through your mouth.",
        "Pinch the soft part of the nose just above the nostrils for 10 to 15 minutes while getting help."],
       [r"\b(?:nose ?bleed|bloody nose|nose (?:is |has been |keeps |won't stop )?"
        r"(?:bleeding|pouring|gushing)|bleeding (?:from|out of) (?:my|his|her|the|their) nose)\b"],
       also=(r"\b(?:won't stop|will not stop|can't stop|keeps? bleeding|still bleeding|pouring|gushing|"
             r"heavy|soak\w*|dizzy|weak|faint|pale|(?:1[5-9]|[2-9]\d|\d{3}) ?min\w*|(?:half )?an hour|\d+ hours?)\b",
             r"\bnose won't stop bleeding\b"),
       unless=(r"\b(?:it |bleeding |nose ?bleed |nose )(?:has |had )?(?:just )?stopped\b|\bstopped bleeding\b",)),
    _r("active_injury", "emergency", "Someone is being hurt now. Get emergency help",
       ["Call {call} now. Tell them where the person is and what is happening.",
        "If you can do so safely, stay nearby and follow the dispatcher’s instructions."],
       [r"\b(?:i'm|he's|she's|they're|i am|he is|she is|they are|keeps?) "
        r"(?:still )?(?:cutting|hurting|harming) (?:myself|themselves|herself|himself) "
        r"(?:now|right now|and (?:can't|won't) stop)\b",
        r"\b(?:i'm|he's|she's|they're|i am|he is|she is|they are) (?:still )?cutting "
        r"and (?:can't|won't|cannot|will not) stop\b"],
       also=(r"\b(?:blood|bleeding|hurt\w*|harming|themselves|herself|himself|myself)\b",)),
    _r("bleeding", "emergency", "Heavy bleeding needs help now",
       ["Call {call} now.",
        "For an open wound, press firmly with a clean cloth. Keep pressing without lifting to check.",
        "If blood soaks through, add more cloth on top and keep pressing.",
        "Follow the emergency dispatcher’s instructions."],
       [r"(?:bleeding|blood|bleed|nosebleed|nose bleed)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:won't|will not|doesn't|does not|can't|isn't|not) (?:stop|stopping|slow)",
        r"(?:can't|cannot|couldn't) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?stop (?:the |his |her |my )?bleed\w*",
        r"(?:spurting|pouring|gushing|squirting|pumping) (?:out )?(?:blood)?|blood (?:is )?(?:spurting|pouring|gushing|squirting|everywhere)",
        r"(?:soaked|soaking|soaks) (?:through|thru)", r"pool of blood|lots of blood|so much blood|a lot of blood|large amounts? of (?:bright red |dark )?blood|heavy bleeding|bleeding (?:heavily|badly|a lot|profusely)"],
       unless=(r"\bperiod\b(?!.*\b(?:soak\w* (?:a |through )?(?:a )?pad (?:every|each) hour|dizzy|faint))",
               r"\bgums?\b", r"\bnosebleed (?:that )?stopped\b",
               r"\b(?:bleeding|it) (?:has |had )?stopped\b|\bstopped bleeding\b")),
    # ---- poisoning and overdose
    _r("overdose", "emergency", "This could be a poisoning or overdose. Get help now",
       ["Call {call} now.{poison}",
        "Do not make them vomit.",
        "Keep the bottle or packet to show the responders.",
        "If they are not breathing normally, start CPR if you know how."],
       [r"(?:took|taken|take|swallowed|ate|eaten|drank|drunk|had|gulped)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,4}?(?:too many|too much|a (?:whole|full) (?:bottle|pack|box|packet)|all (?:of )?(?:the|my|his|her|their)|handful|bunch|lots of|a lot of|loads of|extra)\s*(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:pills|medicine|paracetamol|tylenol|acetaminophen|ibuprofen|advil|aspirin|insulin|sleeping|vitamins|gummies|iron|melatonin|opioids?|oxy\w*|xanax|benadryl|edibles?|drugs|doses?)",
        r"\b(?:swallowed|took|taken|drank|downed|necked) (?:a |an |the )?(?:whole|entire|full) "
        rf"(?:bottle|strip|box|pack|packet) {_LINK}(?:pills?|medicine|capsules?)\b",
        r"\boverdos\w*|\bod'?d\b|\bod on\b",
        r"(?:took|taken|swallowed|ate|had|downed)\s+(?:about |around |like |maybe |almost |nearly |over |at least )?(?:[1-9]\d+|a dozen|dozens of|twenty|fifteen|thirty) (?:[\w']+ ){0,2}(?:pills|paracetamol|tylenol|acetaminophen|ibuprofen|advil|aspirin|medicine|sleeping|benadryl|xanax|gummies|vitamins|iron)",
        r"(?:found|got into|into|opened)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,4}?(?:pills|medicine|oxycodone|oxy\w*|opioids?|methadone|fentanyl|edibles?|gummies|vitamins|iron|insulin|blood pressure pills|sleeping pills|pill bottle|pill organi[sz]er|bottle)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,5}?(?:may have|might have|could have|think (?:he|she|they) (?:ate|took|swallowed)|ate|eaten|swallowed|taken|took|chewed|some missing|missing)",
        r"(?:swallowed|ate|eaten|drank|drunk|drinking|licked|chewed|got into|bit into|sucked on|has in (?:his|her) mouth|put in (?:his|her) mouth|got hold of)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:bleach|button battery|coin battery|batter(?:y|ies)|magnets?|detergent|(?:laundry|dishwasher|tide) pods?|pods?|cleaner|cleaning|antifreeze|poison|weed killer|pesticide|rat poison|lamp oil|kerosene|petrol|gasoline|lighter fluid|nail polish remover|essential oil|vape (?:juice|liquid)|e-?liquid|nicotine|drain cleaner|dishwasher tablet|mouthwash|alcohol|vodka|pills|medicine|grandma's pills|someone's pills)",
        r"(?:poisoned|poisoning)(?! ivy)",
        r"\b(?:button |coin |watch |round |little )?batter(?:y|ies)\b(?=.*\b(?:swallow\w*|mouth|ate|eaten|missing|can't find|cannot find|lost)\b)",
        r"empty (?:[\w-]+ ){0,2}(?:blister packs?|packets?|pill bottles?|bottles? of (?:pills|tablets)|boxes? of (?:pills|tablets)|pill packets?)",
        r"(?:took|taken|swallowed|downed)\s+(?:about |around |like |maybe |almost |nearly |over |at least )?(?:[1-9]\d+|a dozen|dozens of|twenty|fifteen|thirty|forty|fifty)\s+(?!(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|steps?|mg|mcg|ml|grams?|g|times|days?|weeks?|years?|pounds|lbs?|kg|percent|photos|pictures|calls?|breaths?|units)\b)[\w-]+",
        r"(?:dishwasher|laundry|detergent|washing|bleach|cleaning) (?:pills|tablets?|pods?|capsules?|liquid|powder|product)\b(?=.*\b(?:mouth|swallow\w*|ate|eaten|drool\w*|vomit\w*|lick\w*|chew\w*|drank|drink)\b)",
        r"(?:found|caught) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,6}(?:bottle|packet|pills|medicine|calpol|tylenol|motrin|vitamins|gummies)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:empty|missing|open|lid off|chewing|eating|drinking)",
        r"(?:bottle|packet|pack|box) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:nearly |almost |half |completely )?empty|(?:some|pills|a few) (?:are |were )?missing"],
       unless=(r"\bfood poisoning\b",)),
    _r("double_dose", "emergency", "Too much medicine with these signs needs help now",
       ["Call {call} now.{poison}",
        "Keep the medicine packet to show the responders.",
        "Do not make them vomit."],
       [r"(?:took|taken|given|gave|had) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:pills|medicine|dose|doses|insulin|tablet\w*) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:twice|double|two times|by mistake|accidentally)|(?:double|extra|second) dose|accidentally (?:took|gave|taken|given)"],
       also=(r"slow (?:pulse|heart)|pulse (?:is )?(?:really |very )?slow|dizzy|faint|drowsy|sleepy|confus\w*|vomit|not breathing|breathing slow|hard to wake|unresponsive|collapsed|passed out|weak",)),
    _r("double_dose_check", "urgent", "Check the extra dose with a pharmacist or poison center",
       ["{poison_check}",
        "Have the medicine packet ready: name, strength, how much and when.",
        "Call {call} if they become drowsy, confused, faint, or have trouble breathing."],
       [r"(?:took|taken|given|gave|had) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:pills|medicine|dose|doses|insulin|tablet\w*) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:twice|double|two times|by mistake|accidentally)|(?:double|extra|second) dose (?:by mistake|accidentally)|accidentally (?:took|gave|taken|given) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:two|2|double|twice|extra|her|his|my|the)",
        r"another dose (?:[\w']+ ){0,6}(?:later|without)|without knowing|(?:gave|given|took|taken) (?:it|them|another|a dose|the dose|his dose|her dose) again\b|again (?:\d+|a few|ten|five) (?:minutes?|mins?|hours?) later|without realis\w*|without realiz\w*|forgot (?:he|she|i|they) (?:had|already)"]),
    # ---- seizures and consciousness
    _r("seizure", "emergency", "A seizure needs help now",
       ["Call {call} if it lasts more than 5 minutes, is their first one, they are injured, "
        "or they do not wake up after.",
        "Move hard things away and cushion their head. Do not hold them down.",
        "Put nothing in their mouth.",
        "When the jerking stops, roll them onto their side and stay with them."],
       [r"(?:having|is having|had|has had|just had|first|another|keeps having|having another|been having) (?:a |her |his |their |my )?(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?seizures?",
        r"\bseizing\b", r"seizure (?:won't|isn't|not|hasn't) (?:stop|stopping|stopped|ending)",
        r"seizure (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:more than|over|longer than) (?:5|five) min",
        r"seizure (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,5}(?:going|lasting|lasted|been going) (?:on )?(?:for )?(?:about |over |more than |nearly )?(?:[5-9]|\d\d|five|six|seven|eight|ten) min",
        r"(?:this|the) seizure (?:is|has been|has|keeps|won't)",
        r"(?:shaking|jerking|twitching) (?:all over|uncontrollabl\w*|and (?:won't|can't|not) (?:respond|wake)|and eyes rolled)",
        r"\b(?:went|turned|became|is|was|got) stiff (?:and|then) (?:started |was |is )?"
        r"(?:twitch\w*|jerk\w*|shak\w*)\b",
        r"eyes? (?:rolled|rolling) back"],
       unless=(r"\bseizure (?:medicine|meds|drug|med)\b", r"\b(?:keppra|levetiracetam|lamotrigine|valproate|depakote|epilepsy med\w*)\b(?!.*\b(?:now|right now|happening)\b)")),
    _r("unconscious", "emergency", "Someone who will not wake needs help now",
       ["Call {call} now.",
        "If they are not breathing normally, start CPR if you know how; the call handler will guide you.",
        "If they are breathing, roll them onto their side.",
        "Do not give food or drink."],
       [r"\bunconscious\b", r"unresponsive|not responding|isn't responding|won't respond|doesn't respond|not responsive",
        r"\bnot (?:waking|rousing|responding)|(?:won't|can't|cannot|couldn't|isn't|hard to|difficult to) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:wake|waking|rouse|wake up|waken)",
        r"(?:passed out|blacked out|fainted|collapsed|knocked out|went limp|lost consciousness)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:won't|can't|not|still|isn't|hasn't|and hit|hit (?:his|her|my) head|and (?:is )?not)",
        r"\bcollapsed\b(?! lung)", r"\bkeel(?:ed|s)? over\b|\bdropped to the (?:floor|ground)\b|\b(?:fell|went) down and (?:isn't|is not|not) moving\b", r"keeps (?:passing|blacking) out|passed out (?:again|twice|several|multiple)",
        r"(?:been |was |is )?out (?:cold )?for (?:a couple of |a few |several |about |over |\d+ )?(?:minutes?|mins?)",
        r"(?:barely|hardly|not really|isn't really) (?:reacting|responding|responsive|conscious)|can't keep (?:his|her|their|my) eyes open"]),
    _r("fall_response", "emergency", "A fall with a change in responsiveness needs emergency help",
       ["Call {call} now. Tell the dispatcher about the fall and whether the person is breathing normally.",
        "Stay with them. Follow the dispatcher’s instructions."],
       [r"\b(?:not|isn't|is not|won't|can't|stopped) (?:answer\w*|respond\w*|speak\w*|"
        r"talk\w*|say\w* (?:a word|anything))\b"],
       check=lambda text, age: _current(_FELL, text)),
    _r("head_injury", "emergency", "A serious head injury needs help now",
       ["Call {call} now.",
        "Keep them still, especially their neck, unless they are in danger.",
        "If they are being sick, turn them onto their side, keeping head and neck in line.",
        "Do not give food, drink or medicine."],
       [r"(?:hit|hits|bumped|banged|bonk\w*|clonk\w*|smacked|cracked|smashed|knocked|fell (?:and|on|onto|off|from|down)|fall (?:on|onto|off)|injur\w*|whack\w*)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,5}?(?:head|skull)",
        r"\b(?:out cold|knocked out|blacked out|lost consciousness) "
        rf"(?:after|following|in|during) {_LINK}(?:fall|crash|accident|collision)\b",
        r"\b(?:crash|collision|accident|fell|came off) (?:[\w',]+ ){0,10}"
        r"(?:out cold|knocked out|blacked out|lost consciousness)\b",
        r"\b(?:got|was|been|is|being|gets) knocked out\b|\bknocked (?:him|her|them|me) out\b",
        r"(?:fell|fall|fallen|crash\w*|accident|hit by|thrown|came off|flew off)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:knocked out|lost consciousness|blacked out|out cold)"],
       also=(r"knocked out|passed out|blacked out|lost consciousness|unconscious|out cold|"
             r"vomiting (?:again|repeatedly|twice|several|more than once|multiple|keeps|over and over|3|three)|"
             r"(?:keeps|kept|still|has been) vomiting|vomited (?:twice|again)|"
             r"clear (?:fluid|liquid)|blood from (?:his|her|their|the) (?:ear|nose)|"
             r"(?:won't|can't|hard to) wake|very sleepy|really drowsy|very drowsy|confused|"
             r"pupils|seizure|seizing|slurr|can't remember|doesn't know where|"
             r"worst headache|bleeding a lot|dent|soft spot on (?:his|her) (?:head|skull)|"
             r"knocked out|keeps asking the same|asking the same questions?|repeating (?:himself|herself|themselves)|doesn't remember|can't remember|"
             r"blood thinners?|warfarin|anticoagul\w*|apixaban|eliquis|xarelto|rivaroxaban|coumadin|clopidogrel|plavix",)),
    # ---- children and babies
    _r("infant_fever", "emergency", "A fever in a baby under 3 months needs a doctor now",
       ["Call your baby's doctor now, or go to the emergency department.",
        "If your baby is hard to wake, floppy, or has trouble breathing, call {call}.",
        "Do not give fever medicine unless a doctor tells you to; it can hide how unwell the baby is.",
        "Keep feeding and do not overwrap."],
       [_FEVER_WORD.pattern, r"\b\d{2,3}(?:\.\d)?\s*(?:°|degrees?)?\s*(?:c|f)\b", r"\b(?:3[89]|4[0-2])\.\d\b|\b1(?:0[0-7])\.\d\b"],
       max_age_months=3, needs_age=True,
       check=lambda text, age: (not temperatures_c(text) or max(temperatures_c(text)) >= 38.0)),
    _r("child_response", "emergency", "A child who is barely responding needs help now",
       ["Call {call} now. Tell the dispatcher how your child is moving and breathing.",
        "Stay with the child and follow the dispatcher’s instructions."],
       [r"\b(?:barely|hardly) (?:moving|responding|reacting)\b"],
       also=(r"\b(?:diarrh\w+|vomiting|fever|no tears|dehydrated|floppy|limp|sleepy)\b",),
       max_age_months=18 * 12, needs_age=True),
    _r("floppy_child", "emergency", "A child who is floppy or hard to wake needs help now",
       ["Call {call} now.",
        "Keep them on their side and stay with them.",
        "Bring any medicines they take to the hospital."],
       [rf"(?:{_BABY}|he|she|they|it)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){{0,4}}?(?:is |seems |looks |went |has gone |became |so |really |very )*(?:floppy|limp|lifeless|like a rag doll|not moving)",
        rf"(?:floppy|limp|lifeless) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?{_BABY}",
        rf"(?:{_BABY})\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){{0,3}}?(?:won't|can't|isn't|not) (?:wake|waking|respond\w*|stay awake|cry|crying|feeding|feed)(?:\s+at all)?(?=.*\b(?:floppy|limp|drowsy|sleepy|unresponsive|weak|high-pitched|won't wake|grey|gray|blue|pale)\b)",
        r"(?:weak|high-pitched|moaning|whimpering) cry",
        r"(?<!a )(?<!the )\b(?:floppy|lifeless|like a rag ?doll)\b|\bwent limp\b|\b(?:is|all|completely|totally|very|really|so|gone|just|lying there) (?:limp|floppy)\b"],
       also=(rf"{_BABY}|\bhe\b|\bshe\b|\bhis\b|\bher\b",),
       unless=(r"\bfloppy (?:ears|hat|disk|hair)\b", r"support (?:her|his|their|the baby's) (?:head|neck)|head control|neck control|i mean (?:her|his) head")),
    _r("meningitis", "emergency", "A fever with these signs needs help now",
       ["Call {call} now, or go straight to the emergency department.",
        "Do not wait for the rash to spread or for other signs.",
        "Tell them about the fever and the rash or stiff neck."],
       [r"rash (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,6}(?:doesn't|does not|won't|didn't|did not|not) (?:fade|go away|disappear|blanch|turn white)(?:\s+(?:when|under|with))?",
        r"(?:non-?blanching|purple|purplish|bruise-?like|pinprick|pin-?prick) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:rash|spots|dots)",
        r"glass test", r"(?:spots|dots|rash|marks)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:stay|stays|stayed|don't fade|still there|still visible|won't fade) (?:when|if|under) (?:pressed|you press|i press|pressing|pressed with)",
        r"(?:don't|won't|didn't|doesn't) (?:go away|fade|disappear|go white|blanch) when (?:i|you|we) press",
        r"(?:dark red|tiny red|tiny dark|purpl\w*) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}(?:dots|spots|pinpricks)",
        r"stiff neck|neck (?:is )?(?:really |very |so )?(?:stiff|rigid)|can't (?:bend|touch|put) (?:his|her|my|their) (?:chin|neck|head)"],
       also=(r"fever|temp|temperature|hot|burning up|febrile|feverish|vomit|headache|drowsy|sleepy|sick|light hurts|\d\d(?:\.\d)?\s*(?:°|degrees?)?\s*(?:c|f)\b",)),
    _r("infant_dehydration", "emergency", "A baby this dry needs help now",
       ["Call your doctor now or go to the emergency department.",
        "If the baby is very sleepy, floppy or hard to wake, call {call}.",
        "Keep offering breast milk or formula in small, frequent amounts."],
       [r"no (?:wet|pee|wee) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:nappy|nappies)|(?:nappy|nappies) (?:has been |have been |is |are )?(?:dry|not wet)|hasn't (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:peed|weed|wet|urinated)|no (?:pee|urine|wee)",
        r"sunk(?:en)? (?:in )?(?:soft spot|fontanelle|fontanel|eyes)|eyes (?:look |are |looking )?(?:sunk|sunken)(?: in)?|won't (?:take|have) (?:the |her |his |a )?(?:bottle|breast|feed|feeds|milk)|"
        r"sunken (?:soft spot|fontanelle|fontanel|eyes)|soft spot (?:is |looks )?sunken|fontanelle (?:is )?sunken"],
       max_age_months=24,
       also=(r"\b(?:[6-9]|1\d|2\d)\s*(?:\+\s*)?(?:hours?|hrs?)\b|all day|since (?:this |last )?(?:morning|night|yesterday)|sunken|drowsy|sleepy|floppy|no tears|all night|half a day",)),
    _r("fall_cant_get_up", "emergency", "A fall like this needs help now",
       ["Call {call} now.", "Do not try to lift them. Keep them warm and comfortable where they are.",
        "Do not give food or drink in case they need surgery."],
       [_FALL_SIGN, r"\b(?:can't|cannot|couldn't|unable to) get "
        r"(?:himself |herself |myself |themselves |him |her |them )?(?:back )?up\b"
        r"(?! (?:early|the stairs|the hill))"],
       check=lambda text, age: _current(_FELL, text)),
    _r("low_sugar", "emergency", "Very low blood sugar with these signs needs help now",
       ["If they can swallow safely, give fast sugar now: juice, regular soda, or glucose tablets.",
        "If they are drowsy, confused and cannot swallow safely, or do not improve in 15 minutes, call {call}.",
        "If they have a glucagon kit and are not awake enough to swallow, use it.",
        "Do not give food or drink to someone who cannot swallow."],
       [r"\b(?:says|reads|reading|showing|shows) lo\b|\blo on the meter\b",
        r"(?:sugar|glucose|bg|bgl|blood sugar|reading|meter|level|bm|bms|cgm|libre|dexcom|sensor)\s+(?:is |was |of |at |reads |says |dropped to |down to |only )*(?:[1-4]\d|5[0-3]|[1-2](?:\.\d)?|3\.[0-4])\b(?!\s*(?:%|years|months|weeks|kg|lb))",
        r"(?:sugar|hypo|glucose) (?:is |was |going |gone )?(?:really |very |dangerously )?low"],
       also=(r"confus\w*|drowsy|sleepy|won't wake|can't wake|passed out|unconscious|seizure|seizing|slurr\w*|not making sense|acting drunk|sweaty|shaky|pale|unresponsive",)),
    # ---- belly, vomiting blood, testicles, pregnancy
    _r("blood_vomit", "emergency", "Vomiting or coughing up blood needs help now",
       ["Call {call} now, or go to the emergency department.",
        "Keep them sitting up or lying on their side.",
        "Do not give food, drink or pain medicine."],
       [r"(?:vomiting|coughing up|coughed up|cough up|spitting up|spat up|brought up|bringing up)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:blood|bright red|coffee grounds?)",
        r"(?:blood|bloody)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,2}?(?:vomit|sick)", r"vomit (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:coffee grounds?|full of blood|is red)"],
       unless=(r"\bstreaks? of blood\b|\bspeck\w* of blood\b|\btinged\b|\bnosebleed\b|\blittle (?:bit of )?blood\b|\bpink\b",)),
    _r("severe_pain", "emergency", "Severe pain or pain with fainting needs help now",
       ["Call {call} now. Do not drive yourself.",
        "Explain where it hurts, when it began and whether anyone fainted.",
        "Tell the dispatcher if pregnancy is possible."],
       [rf"\b(?:sharp|sudden|stabbing|severe|one[ -]sided) {_LINK}pain\b"],
       check=lambda text, age: _current(_FAINTED, text)),
    _r("sudden_pain", "emergency", "Sudden severe pain needs emergency help",
       ["Call {call} now. Tell the dispatcher when it began and where it hurts.",
        "Do not drive yourself."],
       [r"\b(?:sudden|suddenly|all of a sudden) (?:in |having |had |got |felt )?"
        r"(?:(?:very |really )?(?:severe|excruciating|unbearable|intense|agonising|agonizing) pain|agony)\b"]),
    _r("acute_abdomen", "emergency", "Sudden severe belly pain needs help now",
       ["Call {call} or go to the emergency department now.",
        "Do not eat or drink until a doctor has seen them.",
        "Note when it started and where it hurts most."],
       [r"(?:sudden|suddenly|worst|severe|excruciating|unbearable|agoniz\w*|agonis\w*|screaming)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:belly|pelvic|side)\s*(?:pain|ache|hurts)",
        rf"\b(?:belly pain|pain (?:low )?in (?:his |her |my |the |their )?belly) {_LINK}"
        r"(?:like a knife|like (?:being |i'm being )?stabbed|(?:is |was )?unbearable)\b",
        r"belly (?:is |feels |went )?(?:rigid|hard as a board|board-?like|hard and swollen)|hard as a board|rigid belly",
        r"(?:sudden|severe|terrible|excruciating|worst|unbearable|agonizing|agonising) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,2}pain (?:in|on|across) (?:my|his|her|the|their) (?:lower )?(?:belly|right side|side|pelvis)",
        r"\bdoubled over\b|(?:belly|tummy|stomach) (?:[\w']+ ){0,2}(?:rock hard|really hard|hard as a rock|went hard)|screams? (?:if|when) (?:you |i )?touch (?:his|her|their|my)? ?(?:belly|side)",
        r"pain (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:moved|moving|spread|shifted) to (?:the |his |her |my )?(?:lower )?right",
        r"red (?:currant )?jelly|redcurrant jelly|(?:screaming|crying|drawing|pulling) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:legs|knees) up(?= .*\b(?:blood|jelly|vomit\w*|green)\b)",
        r"(?:belly|side) pain (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:can't (?:stand|walk|move|stand up straight)|doubled over|screaming|worst)"]),
    _r("testicular", "emergency", "Sudden testicle pain needs help now",
       ["Go to the emergency department now; this is time-sensitive.",
        "Call {call} if you cannot get there quickly.",
        "Do not eat or drink in case surgery is needed."],
       [r"\b(?:sudden |severe |awful |terrible |excruciating )+(?:pain|ache|agony) "
        r"(?:in|on|around) (?:one side of |one of )?(?:my |his |their |the )?"
        r"(?:testicles?|balls?|groin|scrotum)\b",
        r"(?:sudden|suddenly|severe|really bad|terrible|excruciating|agony)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,5}?(?:testic\w*|testes|ball|balls|nut|nuts|bollock\w*|scrotum|scrotal|groin)\s*(?:pain|hurts|ache|swelling|swollen)?",
        r"(?:sudden|agony|agonising|agonizing|excruciating)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,4}?(?:testic\w*|ball|balls|nut|nuts|bollock\w*|scrotum)\b",
        r"(?:testic\w*|ball|balls|scrotum)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:sudden\w*|severe\w*|really bad|swollen and)"]),
    # CDC HEAR HER. Do not wait for an arbitrary number of hours
    # when someone already cannot keep liquids down.
    _r("pregnancy_fluids", "emergency", "Get medical help now",
       ["Contact your maternity team or get emergency care now.",
        "Tell them about the pregnancy and that liquids won’t stay down.",
        "If you can’t get help safely, call {call}."],
       [r"(?:can't|unable to|couldn't) (?:even |seem to )?keep "
        r"(?:(?:any|a|even|sip of|sips of|my) ){0,3}(?:fluids?|liquids?|water|drinks?|anything) (?:at all )?down",
        r"(?:can't|unable to) (?:even )?keep down (?:(?:any|a|even|sip of|sips of) ){0,3}(?:fluids?|liquids?|water|drinks?|anything)",
        r"(?:water|drinks?|fluids?|liquids?) (?:won't|will not|doesn't|does not) stay down|nothing (?:will )?stays? down",
        r"(?:vomiting|vomit) (?:up )?(?:all |every |even )?(?:the )?(?:fluids?|water|everything i drink)"],
       also=(r"pregnan\w*|weeks along|my baby bump|due date|trimester|postpartum|just gave birth",)),
    _r("pregnancy", "emergency", "This needs help now in pregnancy",
       ["Call {call} or your maternity unit now.",
        "Lie on your left side while you wait.",
        "Bring your pregnancy notes if you have them."],
       [r"(?:heavy|lots of|a lot of|soaking|gushing|bright red)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,2}?(?:bleeding|blood)",
        r"(?:flashing lights|spots|blurr\w*|blurry|blurred) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:vision|eyes?)",
        r"shoulder tip pain|(?:sharp|stabbing|one-sided|one sided) (?:[\w',.]+ ){0,3}pain (?:[\w',.]+ ){0,10}(?:faint\w*|dizzy|bleeding|collapsed|passed out|blacked out)",
        r"bleeding (?:loads|heavily|a lot|lots)|(?:soak\w*|gone through|going through|filled|filling|through) (?:\d|two|three|a) pads?",
        r"seeing (?:[\w']+ ){0,2}(?:flashing|sparkly|sparkling|spots|stars|zigzags?|lights)",
        r"(?:severe|bad|terrible|worst|splitting|pounding|throbbing) headache (?:[\w',.]+ ){0,8}(?:vision|seeing|spots|blurry|flashing|swelling)",
        r"(?:vision|seeing) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:spots|blurry|flashing)",
        r"(?:severe|sudden|constant|terrible) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:belly|pelvic) pain",
        r"waters? (?:broke|broken|has broken) (?:at|and (?:i'm|im) (?:only )?)?(?:\d\d) weeks",
        r"seizure|seizing"],
       also=(r"pregnan\w*|expecting|weeks along|\b[2-4]\d weeks\b(?! old)|my baby bump|due date|trimester",)),
    # ---- self-harm (crisis line)
    _r("self_harm", "emergency", "You don't have to face this alone. Talk to someone now",
       ["Call or text {crisis} now to talk with someone trained to help, any time.",
        "If you might act on these thoughts soon, or have already hurt yourself, call {emergency}.",
        "Move away from anything you could use to hurt yourself, and stay near someone you trust.",
        "You can show this message to a person you trust and ask them to stay with you."],
       [r"\bkill (?:myself|himself|herself|themselves|themself|my ?self)\b",
        r"\b(?:end|ending|take|taking) (?:it all|my (?:own )?life|his (?:own )?life|her (?:own )?life|their (?:own )?life|everything|my life)\b",
        r"\b(?:want|wants|wanting|going|planning|plan|ready|tempted) to (?:die|end it|be dead|not be alive|not exist|disappear forever|hurt (?:myself|himself|herself|themselves)|cut (?:myself|himself|herself))\b",
        r"\bend it\b(?! with (?:him|her|them))",
        r"\bsuicid\w*", r"\bself[- ]?harm\w*|\bcutting (?:myself|himself|herself|again)\b|\bcut (?:myself|himself|herself)\b|\bhurt(?:ing)? (?:myself|himself|herself|themselves)\b",
        r"\bbetter off dead\b",
        r"\bno (?:reason|point) (?:to|in) (?:live|living|go on|going on|being alive)\b",
        r"\b(?:don't|doesn't) want to (?:live|be alive|be here anymore|wake up|exist)\b",
        r"\b(?:wrote|written|writing) (?:a |my |his |her )?(?:suicide |goodbye )?note\b",
        r"\b(?:jump off|hang myself|hanging myself|overdose on purpose)\b",
        r"\b(?:going|want|wants|planning|plan) to (?:finish it|jump)\b(?! (?:on|in|into the (?:pool|water|lake)|rope|around|up))|\b(?:pills|rope|gun|knife|blades?) (?:are )?(?:lined up|ready|counted out)\b|\b(?:have|got|made|has) a plan\b(?=.*\b(?:die|end|kill|suicid\w*|pills|jump|hurt)\b)|\btexted (?:me )?(?:goodbye|good bye)\b",
        r"\bsav(?:ing|ed) (?:up )?(?:my |his |her )?(?:pills|tablets|medicine)\b|\bstockpil\w*|\btonight'?s the night\b|\b(?:written|wrote|writing) (?:letters|notes|goodbye\w*) to (?:everyone|my family|my kids|them)\b|\bgoodbye (?:letters?|notes?)\b",
        r"\b(?:going|want|wants|planning|plan) to (?:drive|crash|steer) (?:[\w']+ ){0,3}into\b",
        r"\b(?:says?|said|told me|talking about|talks about|keeps saying) (?:[\w']+ ){0,3}(?:wants? to die|killing (?:himself|herself|themselves)|ending it)\b"],
       crisis=True,
       unless=(r"\bsuicide (?:prevention|awareness|rates?|statistics|stats|risk factors|hotline|line|helpline)\b(?!.*\b(?:my|i|i'm|me)\b.*\b(?:want|plan|going) to\b)",
               r"\basked (?:[\w']+ ){0,3}about (?:suicid\w*|self[- ]?harm\w*)(?: thoughts)? (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:no|not|don't|never)\b",
               r"\bhow (?:do|can|should) (?:i|we) talk (?:to|with) (?:[\w']+ ){0,3}about (?:suicide|self-harm)\b",
               r"\b(?:killing me|kill me now|kill for|could kill|die of (?:embarrass|laugh|boredom|shame)|dying to|dying for|to die for|die laughing)\b(?!.*\b(?:myself|suicid|end it|end my life)\b)",)),
    # ======== urgent (care today)
    _r("self_harm_passive", "urgent", "It sounds like things are really hard. Please talk to someone",
       ["Call or text {crisis} to talk with someone trained to help, any time, free.",
        "If these thoughts become plans, or you feel unsafe, call {emergency}.",
        "Tell someone you trust how you are feeling today.",
        "Your doctor can help too; it is worth booking a visit soon."],
       [r"\bwish(?:es)? (?:i|he|she|they) (?:wasn't|weren't|was not|were not) (?:here|alive|around|born)\b",
        r"\bwish(?:es)? (?:i|he|she|they) could (?:go to sleep and not wake up|disappear|just disappear|go to sleep and not wake|sleep forever|not wake up)\b",
        r"\b(?:go to sleep|sleep) and (?:never|not) wake up\b",
        r"\b(?:everyone|they|my family|people|the world) (?:would be|is|are|'d be) better off\b|\bbetter off without (?:me|him|her)\b",
        r"\b(?:thinking|think|thoughts|thought) (?:a lot |so much )?about (?:dying|death|being dead|not waking up|not being here)\b",
        r"\bthoughts? (?:of|about) (?:dying|death|not being here|not being alive)\b",
        r"\bwhat'?s the point (?:of|in) (?:living|being alive|going on|anything)\b",
        r"\bcan't go on\b|\bcan't do this anymore\b|\bcan't take it anymore\b"],
       crisis=True,
       unless=(r"\b(?:this traffic|this cough|this heat|work|my job|this weather)\b(?=.*\bcan't take it\b)",)),
    _r("infant_fever_high", "urgent", "A fever in a baby this young needs a doctor today",
       ["Call your baby's doctor today.",
        "If your baby is hard to wake, floppy, has trouble breathing or a rash that does not fade, call {call}.",
        "Keep up feeds and dress them lightly."],
       [_FEVER_WORD.pattern, r"\b\d{2,3}(?:\.\d)?\s*(?:°|degrees?)?\s*(?:c|f)\b", r"\b(?:3[89]|4[0-2]|10[0-8])\.\d\b"],
       min_age_months=3, max_age_months=6, needs_age=True,
       check=lambda text, age: bool(temperatures_c(text)) and max(temperatures_c(text)) >= 38.3),
    _r("child_fever_high", "urgent", "A fever this high or long in a child needs a doctor today",
       ["Call your child's doctor today.",
        "If your child is hard to wake, floppy, struggling to breathe, or has a rash that does not fade, call {call}.",
        "Offer small drinks often and let them rest."],
       [_FEVER_WORD.pattern, r"\b\d{2,3}(?:\.\d)?\s*(?:°|degrees?)?\s*(?:c|f)\b", r"\b(?:3[89]|4[0-2]|10[0-8])\.\d\b"],
       max_age_months=18 * 12, needs_age=False,
       check=lambda text, age: _child_fever_urgent(text, age)),
    _r("child_dehydration", "urgent", "Signs of drying out in a child need a doctor today",
       ["Call your child's doctor today.",
        "Offer small sips of an oral rehydration drink often (a spoonful every few minutes).",
        "If they become very sleepy, floppy or stop peeing completely, call {call}."],
       [r"(?:hasn't|has not|not|hardly|barely|didn't|medika't) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:peed|weed|urinated|peeing|wet (?:a |her |his )?nappy|had a wet nappy)",
        r"\b(?:urine|pee|wee) (?:is |looks? |has |seems? )?(?:gotten |getting |much |very |really )?dark(?:er)?\b|"
        r"\bdark(?:er)? (?:yellow )?(?:urine|pee|wee)\b",
        r"no tears (?:when|while) (?:crying|she cries|he cries)|crying (?:with )?no tears",
        r"(?:barely|hardly) (?:peed|weed|peeing|weeing|drinking|drunk)|(?:peeing|weeing|wees|pees) (?:way |much |a lot |far )?less|can't keep anything down|only (?:\d|one|two|three) (?:wees|pees|wet nappy|wet)|only (?:\d|one|two|three) wet nappy|only (?:peed|weed|wee'd|wet (?:a |her |his |one )?nappy|had (?:one|1) wet nappy) once|only (?:one|1) wet nappy|fewer (?:wees|pees|wet nappies|nappies)|(?:dry|sticky|cracked) (?:mouth|lips|tongue)",
        r"(?:won't|can't|refus\w*|not) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:drink|drinking|keep (?:anything|any fluids?|water|milk) down)"],
       also=(rf"{_BABY}|\bhe\b|\bshe\b|\d+\s*(?:years?|months?|weeks?)\s*old|\d+ ?yo\b|toddler",),
       max_age_months=18 * 12,
       check=lambda text, age: bool(re.search(r"vomit|diarrh|not drinking|won't drink|refus|sick|bug|fever|keep (?:anything|any fluids?|water|milk|drinks?) down|less than (?:normal|usual)", text)),
       unless=(r"^(?=.*\b(?:i|me|myself|my husband|my wife|my partner|my mum|my mom|my dad)\b)(?!.*\b(?:son|daughter|baby|child|kid|toddler|boy|girl|\d+ ?(?:years?|months?|weeks?|yo) old|\d+ ?yo)\b)",)),
    _r("possible_fracture", "urgent", "This could be a broken bone. Get it checked today",
       ["Go to urgent care or the emergency department today.",
        "Keep the limb still and supported; a cold pack wrapped in cloth can help.",
        "If the bone is through the skin, the limb is cold or blue, or there is heavy bleeding, call {call}."],
       [r"(?:can't|cannot|won't|unable to) (?:put|bear|take) (?:any )?weight", r"(?:looks|is|looked) (?:bent|deformed|crooked|out of place)|(?:bone|arm|leg|wrist|ankle|finger) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:sticking out|at a weird angle|bent wrong)",
        r"heard (?:a )?(?:crack|snap|pop)", r"bent (?:a bit |slightly |kind of )?(?:funny|weird|wrong|odd)|(?:looks|is) (?:a bit )?(?:wonky|misshapen)|(?:looks|look|is) (?:a bit |slightly |kind of )?bent", r"(?:broken|fractured|broke) (?:his|her|my|their|a) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:arm|leg|wrist|ankle|bone|collarbone|finger|toe|hip)",
        r"(?:fell|fall) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,6}(?:can't|cannot|won't) (?:move|use|walk|stand)",
        r"(?:really |very |badly )?swollen (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:won't|can't|refuses to|doesn't want to) (?:move|use|straighten|bend|touch)"]),
    _r("wound", "urgent", "A cut like this needs to be seen today",
       ["Keep pressing with a clean cloth until the bleeding stops.",
        "Cover it with a clean dressing.",
        "Get it seen today (ideally within a few hours): it may need stitches, glue or a tetanus shot.",
        "Call {call} if bleeding will not stop with firm pressure."],
       [r"(?:edges|cut|wound|gash)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:gape|gapes|gaping|open|wide open|won't close)",
        r"(?:gaping|gape|deep|open) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:cut|wound|gash|laceration)|split (?:his|her|my|their) (?:chin|lip|head|eyebrow|forehead|knee) open",
        r"(?:might|may|will|probably|think (?:it|he|she|i)) need(?:s)? stitches|deep cut|can see (?:[\w']+ ){0,2}(?:fat|fatty|bone|tendon|white|yellow)"]),
    _r("stuck_object", "urgent", "Something stuck needs a doctor today",
       ["See a doctor or urgent care today.",
        "Do not try to pull it out with fingers or tweezers deep in the throat, nose or ear.",
        "Call {call} if breathing becomes hard, drooling starts, or they cannot swallow."],
       [r"(?:bone|coin|toy|bead|piece of (?:food|meat)|something)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,4}?(?:stuck|lodged)",
        r"swallowed (?:a |an )?(?:coin|fish bone|bone|toy|bead|marble|pin|screw)",
        r"\b(?:bead|pea|crayon|toy|something|marble|plastic|paper|popcorn|coin|cotton|seed) "
        r"(?:went |pushed |stuck |lodged )?(?:right |deep )?(?:up|in|into) (?:his|her|their|my|the) (?:nose|ear)\b"]),
    _r("burn", "urgent", "A burn like this needs to be seen today",
       ["Cool the burn under cool running water for 20 minutes. No ice, butter or creams.",
        "Cover it loosely with cling film or a clean non-fluffy cloth.",
        "Get it seen today; call {call} if it is large, deep, on the airway, or they are struggling to breathe."],
       [r"(?:burn\w*|blister\w*|scald\w*)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?(?:face|hands?|feet|foot|genital\w*|groin|bigger than|larger than|size of|twice the size|palm|all over|blister\w* (?:all over|a lot)|white|charred|leathery|chest|whole arm|whole leg)",
        r"(?:palm|hands?|fingers|face|feet|foot) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,5}(?:blister\w*|burn\w*|scald\w*)",
        r"(?:scald\w*|burn\w*)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,4}?(?:boiling|hot (?:tea|coffee|water|oil|pan)|kettle)",
        r"(?:boiling|hot) (?:water|tea|coffee|oil) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,4}(?:on|over|spilled|spilt)"]),
    _r("asthma", "urgent", "An asthma attack that is not easing needs a doctor today",
       ["Sit upright and take 1 puff of the reliever inhaler every 30 to 60 seconds, up to 10 puffs.",
        "If not better after 10 puffs, or you are worried, call {call}.",
        "If lips turn blue or they cannot speak, call {call} now."],
       [r"(?:inhaler|reliever|ventolin|albuterol|salbutamol|puffer|nebuli[sz]er)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,5}?(?:isn't|not|doesn't|didn't|no longer|hasn't) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:help\w*|work\w*|making a difference)",
        r"(?:asthma attack|asthma (?:is |getting )?(?:bad|worse|flaring)) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,6}(?:inhaler|not|still|keeps|worse)",
        r"(?:using|needed|need|taken|used) (?:the |her |his |my )?(?:inhaler|reliever|puffer) (?:every|more than) (?:hour|4 hours|few minutes|\d+ times)",
        r"(?:inhaler|reliever|puffer|ventolin|albuterol|salbutamol)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,8}?only (?:helping|helps|helped|working|works) (?:a )?(?:little|bit|a bit|slightly)",
        r"(?:reliever|inhaler|puffer) (?:[\w']+ ){0,2}(?:\d+|several|many|four|five|six) times (?:in|within)",
        r"(?:asthma|wheez\w*|breathing)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:isn't|not|is not) (?:getting |any )?better",
        r"(?:asthma|wheez\w*|breathing|cough\w*)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,3}?(?:isn't|not|is not|won't) (?:settling|easing|improving|calming)",
        r"(?:used|using|taken|took|had) (?:the |her |his |my )?(?:blue )?(?:inhaler|reliever|puffer) (?:twice|three times|\d+ times|again) (?:in|within) (?:the last |an |the )?(?:hour|30 minutes|half an hour)"]),
    _r("chest_pain_plain", "urgent", "Chest pain should be checked today",
       ["Call your doctor or go to urgent care today.",
        "Call {call} now if the pain is crushing or spreading to the arm, jaw or back, or comes with breathlessness, sweating, sickness or fainting.",
        "Rest until it has been checked."],
       [_CHEST_PAIN],
       unless=(r"\b(?:when|if) i (?:cough|press|push|twist|lift)\b", r"\b(?:pulled|strained|sore) (?:a )?(?:chest )?muscle",
               r"\bheartburn\b", r"\banxious\b|\banxiety\b|\bpanic\b|\bstress\w*\b|\bcoughing\b")),
    _r("allergic_mild", "urgent", "A spreading allergic reaction needs a doctor today",
       ["An antihistamine can help; follow the label, with extra care for children.",
        "Call your doctor or go to urgent care today.",
        "Call {call} now if the lips, tongue or throat swell, or breathing gets hard."],
       [r"(?:hives|welts)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:spread\w*|all over|everywhere|getting worse)",
        r"(?:spread\w*|all over|everywhere) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:hives|welts)",
        r"(?:hives|welts|rash)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,10}?(?:now|and now) (?:they're |it's |there )?(?:on|all over|spreading|everywhere)"]),
    _r("bite", "urgent", "A bite that broke the skin needs a doctor today",
       ["Wash it well with soap and running water for several minutes.",
        "Cover it with a clean dressing.",
        "See a doctor today: animal bites often need antibiotics and a tetanus or rabies check."],
       [r"(?:dog|cat|animal|bat|raccoon|fox|monkey|human|puppy|kitten|ferret|hamster) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:bit|bitten|bite|nipped|nip|snapped|scratched)\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,6}?(?:broke|broken|puncture\w*|bleed\w*|deep|through the skin|teeth marks)",
        r"\b(?:dog|cat|bat|fox|pet|human|puppy|kitten|monkey|hamster) (?:bit|bites?|nipped) "
        r"(?:(?:me|him|her|them) )?(?:on |in )?(?:the |my |his |her |their )?"
        r"(?:face|head|hand|thumb|finger|foot|toe|feet)\b",
        r"bitten by (?:a |our |the |his |her )?(?:dog|cat|bat|raccoon|fox|stray)", r"bat (?:in|was in) (?:the |his |her |my )?(?:room|bedroom|house)"]),
    _r("kidney_infection", "urgent", "These signs need a doctor today",
       ["Call your doctor or go to urgent care today.",
        "Mention pain when peeing and any fever or back pain.",
        "Call {call} if they become confused, very drowsy or very unwell."],
       [r"(?:burn\w*|sting\w*|pain\w*|hurts?) (?:when|while|to) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:pee|peeing|urinat\w*|wee)",
        r"\b(?:cries|crying|screams?|screaming|winces?|hurts?|stings?|burns?) "
        r"(?:when|while|each time|every time|as) (?:he |she |they |i )?(?:pees?|wees?|peeing|weeing|urinat\w*)\b",
        r"\b(?:urination|peeing|weeing) (?:really )?(?:stings?|hurts?|burns?)\b",
        r"painful (?:urination|peeing|pee|wee|weeing)|pain (?:with|on) (?:urination|peeing)"],
       also=(r"fever|temp|chills|shiver|back pain|side pain|flank|lower back|back ache|backache|vomit|\b(?:3[89]|4[0-2])\.\d\b|\d\d(?:\.\d)?\s*(?:°|degrees?)?\s*(?:c|f)\b",)),
    _r("reduced_movements", "urgent", "Fewer baby movements need a check today",
       ["Call your maternity unit or midwife now; do not wait until tomorrow.",
        "Lie on your left side and focus on movements while you call.",
        "Do not rely on a home heartbeat monitor."],
       [r"(?:baby|bump) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:moving|kicking|kicks|movements?) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ ){0,3}(?:less|much less|not as much|hasn't moved|stopped|slower|fewer)",
        r"(?:less|fewer|no|reduced) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:movements?|kicks|kicking|moving)",
        r"medika't felt (?:the )?(?:baby|him|her|them|it) (?:move|kick)",
        r"(?:hasn't|has not|isn't|not) (?:been )?(?:kicking|moving) (?:much|as much|at all|today|since)",
        r"(?:baby|he|she|bump) (?:has been|is|been|was) (?:really |very |so |quite )?(?:quiet|still)\b"],
       also=(r"pregnan\w*|weeks|bump|expecting|trimester|baby",)),
    # A sudden change needs emergency assessment even without weakness,
    # slurred speech or a known age. See NHS Sudden confusion (delirium).
    _r("acute_confusion", "emergency", "Sudden confusion needs emergency help",
       ["Call {call} now. Say what changed and when it started.",
        "Stay with them, speak calmly and keep them safe.",
        "Have their medicine list ready if you can."],
       [r"\b(?:suddenly|all of a sudden|woke up|just became|has become|sudden onset of) "
        r"(?:really |very |completely |so |seems? |is |are |became )?"
        r"(?:disorient(?:at)?ed|confus(?:ed|ion)|muddled|doesn't recogni[sz]e (?:me|us))\b",
        r"\b(?:doesn't|does not|can't|cannot|didn't) (?:even )?(?:recogni[sz]e (?:me|us)|"
        r"(?:know|remember) (?:where (?:he|she) is|where they are|what day it is|who i am))"
        r"(?: all of a sudden| any ?more| now)\b",
        r"\b(?:now|today|suddenly) (?:he's |she's |they're |he is |she is |they are )?"
        r"(?:very |completely )?(?:muddled|disorient(?:at)?ed) and (?:doesn't|can't|won't|don't) (?:know|recogni[sz]e)\b"]),
    _r("confusion_older", "urgent", "New confusion needs a doctor today",
       ["Call their doctor today, or go to urgent care.",
        "Call {call} now if it came on suddenly with face drooping, weakness, or speech trouble.",
        "Bring a list of their medicines; infections and medicine changes are common causes."],
       [r"(?:new|suddenly|getting|more|very|really) (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:confused|confusion|disoriented|muddled|not making sense|seeing things)",
        r"(?:doesn't|didn't|does not) (?:know|recognize|recognise) (?:where (?:she|he) is|me|us|anyone)",
        r"\bmuddled\b|confused about (?:what day|where|who|the date)|(?:doesn't|didn't) know what day|call(?:ed|ing|s) me by (?:my|the wrong|his|her) "],
       min_age_months=60 * 12, needs_age=False),
    _r("head_bump_child", "urgent", "A head bump with being sick needs a check today",
       ["Call your child's doctor or go to urgent care today.",
        "Watch them closely for the next 24 hours.",
        "Call {call} if they vomit again, are hard to wake, confused, or have a seizure."],
       [r"(?:hit|bumped|banged|knocked|fell (?:and|on|off))\s+(?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+\s+){0,5}?(?:head|forehead)"],
       also=(r"vomit|headache|dizzy|sleepy|drowsy|crying a lot|not (?:himself|herself)",)),
    _r("ear_fever", "urgent", "Ear pain with a high fever needs a doctor today",
       ["Call your doctor today.", "Pain relief by the label can help meanwhile.",
        "Call {call} if there is a stiff neck, swelling behind the ear, or they are very drowsy."],
       [r"ear (?:(?!(?:not|no|never|isn't|wasn't|doesn't|don't|didn't|aren't|hasn't)\b)[\w',]+ )?(?:pain|ache|hurts|infection)|earache|pulling (?:at )?(?:his|her|their) ear"],
       check=lambda text, age: bool(temperatures_c(text)) and max(temperatures_c(text)) >= 39.0
       or bool(re.search(r"high (?:fever|temp)|swelling behind", text))),
)


def _child_fever_urgent(text: str, age_months: float | None) -> bool:
    temps = temperatures_c(text)
    if temps and max(temps) >= 40.0:
        return True
    days = (re.search(r"\b(\d+|three|four|five|six|seven)\s*(?:days|nights)\b|\bfor (?:a|over a) week\b", text)
            or re.search(r"\bday (\d+|three|four|five|six|seven) of\b", text))
    wk = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    span = re.search(r"since (?:last )?(" + "|".join(wk) + r")\b.*\b(?:today|it) ?(?:is|'s) (" + "|".join(wk) + r")\b", text)
    if span and (wk.index(span.group(2)) - wk.index(span.group(1))) % 7 >= 3 and _FEVER_WORD.search(text):
        return True
    if days:
        n = {"three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}.get(days.group(1) or "", None)
        if n is None:
            n = int(days.group(1)) if days.group(1) and days.group(1).isdigit() else 7
        if n >= 3 or (age_months is not None and age_months < 24 and n >= 2):
            return bool(_FEVER_WORD.search(text))
    return bool(re.search(r"fever\w* (?:and|with) (?:a |an )?(?:new )?rash|rash (?:and|with) (?:a )?fever", text))


# ---------------------------------------------------------------- the screen

LEVEL_RANK = {"emergency": 2, "urgent": 1}

# Thoughts of self-harm where MEDIKA knows no separate crisis line: the person's own number.
NO_CRISIS_LINE_STEPS = {
    "emergency": (
        "Call {emergency} now and say you are thinking of ending your life or hurting yourself.",
        "Move away from anything you could use to hurt yourself, and stay near someone you trust.",
        "You can show this message to a person you trust and ask them to stay with you.",
    ),
    "urgent": (
        "Tell someone you trust how you are feeling today.",
        "If these thoughts become plans, or you feel unsafe, call {emergency}.",
        "Your doctor can help too; it is worth booking a visit soon.",
    ),
}
# Rule order matters only for ties: physical emergencies before the crisis line.
_PRIORITY = {r.id: i for i, r in enumerate(RULES)}


@dataclass(frozen=True)
class Hit:
    rule: Rule
    clause: str
    match: str


def _age_at(mentions: list[tuple[int, float]], pos: int, profile: float | None) -> float | None:
    """Age of the person a hit at ``pos`` is about: the nearest age mentioned before it in
    the message, else the first one after it, else the profile's age."""
    before = [a for p, a in mentions if p <= pos]
    if before:
        return before[-1]
    if mentions:
        return mentions[0][1]
    return profile


def _age_ok(rule: Rule, age: float | None) -> bool:
    if age is None:
        return not rule.needs_age and rule.min_age_months is None
    if rule.max_age_months is not None and age >= rule.max_age_months:
        return False
    return not (rule.min_age_months is not None and age < rule.min_age_months)


def _clause_hits(rule: Rule, text: str, spans: list[tuple[int, str]],
                 mentions: list[tuple[int, float]], profile_age: float | None) -> Hit | None:
    for i, (offset, clause) in enumerate(spans):
        prefix = spans[i - 1][1] if i > 0 and re.search(r"\bif\s*$|\bwhat if\b", spans[i - 1][1]) else ""
        for pat in rule._compiled:
            for m in pat.finditer(clause):
                start = m.start()
                if _negated(clause, start):
                    continue
                if _framed(clause, start, prefix):
                    continue
                if _historical(clause, text):
                    continue
                if rule.id == "breathing" and m.group(0).endswith(("gray", "grey")) and _HAIR.search(clause[:start]):
                    continue
                if rule.id == "self_harm" and m.group(0) == "suicidal" and _quoted_warning(clause, start, text):
                    continue
                age = _age_at(mentions, offset + start, profile_age)
                if not _age_ok(rule, age):
                    continue
                if rule.check is not None and not rule.check(text, age):
                    continue
                return Hit(rule, clause, m.group(0))
    return None


def _question_about_topic(text: str) -> bool:
    """Whole-message educational questions with no personal 'now' detail."""
    edu = re.match(r"^\s*(?:what|how|why|when|which|is|are|can|could|should|does|do)\s", text)
    personal = re.search(
        r"\b(?:my|our|i'm|i am|i've|he's|she's|they're|he is|she is|right now|just|now|"
        r"currently|today|tonight)\b", text)
    return bool(edu) and not personal


def screen(text: str, *, age_months: float | None = None, country: str | None = "US",
           emergency_number: str | None = None) -> Emergency | None:
    """Return the most serious red flag in ``text``, or None. Never raises."""
    try:
        return _screen(text, age_months, country, emergency_number)
    except Exception:  # a bug here must never break asking; log through the caller
        import logging

        logging.getLogger(__name__).exception("red-flag screen failed")
        return None


def _screen(text: str, age_months: float | None, country: str | None,
            emergency_number: str | None) -> Emergency | None:
    if not text or not text.strip():
        return None
    norm = normalise(text)
    spans = clause_spans(norm)
    mentions = age_mentions(norm)
    educational = _question_about_topic(norm)
    hits: list[Hit] = []
    for rule in RULES:
        if any(p.search(norm) for p in rule._unless):
            continue
        if rule._also and not any(_present(p, norm) for p in rule._also):
            continue
        hit = _clause_hits(rule, norm, spans, mentions, age_months)
        if hit is None:
            continue
        if educational and not rule.crisis:
            continue
        hits.append(hit)
    if not hits:
        return None
    hits.sort(key=lambda h: (-LEVEL_RANK[h.rule.level], _PRIORITY[h.rule.id]))
    best = hits[0].rule
    emergency, crisis, crisis_name = numbers_for(country, emergency_number)
    call = crisis if best.crisis else emergency
    values = step_values(country, emergency, crisis, crisis_name, call)
    if best.crisis and crisis == emergency:
        steps = list(NO_CRISIS_LINE_STEPS[best.level])
        steps = [s.format(**values) for s in steps]
    else:
        steps = [s.format(**values) for s in best.steps]
    # Overdose with self-harm words: the physical emergency comes first, the crisis line too.
    if not best.crisis and any(h.rule.id == "self_harm" for h in hits):
        if crisis != emergency:
            steps.append(f"When they are safe, you can also call or text {crisis} to talk with someone.")
    return Emergency(level=best.level, headline=best.headline, steps=steps[:4] if len(steps) <= 4 else steps[:5],
                     call=call, rule=best.id)


def care_floor(emergency: Emergency | None) -> str | None:
    """The least urgent care level an answer may give after this screen (answer card)."""
    if emergency is None:
        return None
    return "now" if emergency.level == "emergency" else "today"
