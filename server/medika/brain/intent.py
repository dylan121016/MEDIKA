"""What kind of question this is, decided in code (it shapes the prompt and the card).

``symptom`` · ``result`` · ``medicine`` · ``general`` · ``image`` · ``casual`` (not about
health: a greeting, thanks, small talk; answered briefly with no card).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from medika.knowledge import labs

_SYMPTOM = re.compile(
    r"\b(?:pain|painful|ache|aches|aching|hurts?|hurting|sore|fever|temperature|temp|cough\w*|"
    r"rash|itch\w*|vomit\w*|throw(?:ing)? up|sick|queasy|queasiness|nause\w*|diarrh\w*|constipat\w*|dizz\w*|"
    r"faint\w*|tired|fatigue|exhausted|swell\w*|swollen|lump|bump|bleed\w*|blood in|headache|"
    r"migraine|breath\w*|wheez\w*|cold|flu|sneez\w*|runny|congest\w*|numb\w*|tingl\w*|"
    r"burn\w*|cramp\w*|insomnia|can't sleep|trouble sleeping|anxious|anxiety|low mood|"
    r"depress\w*|weight loss|losing weight|bruis\w*|spots?|blister\w*|sting|bite|bitten|"
    r"ear\w*|eye|vision|stiff|weak\w*|shak\w*|tremor|palpitation\w*|racing heart|"
    r"symptom\w*|feel(?:s|ing)? (?:awful|unwell|ill|off|bad|weird)|not feeling well)\b", re.I)
_RESULT = re.compile(
    r"\b(?:result|results|test|tests|level|levels|lab|labs|blood work|bloodwork|blood test|"
    r"panel|range|reading|readings|trend|scan|x-?ray|mri|ultrasound|report|mean|means|"
    r"high|low|elevated|normal|flagged|out of range|numbers?)\b", re.I)
_MEDICINE = re.compile(
    r"\b(?:medicine|medicines|medication|medications|meds|pill|pills|tablet|tablets|dose|"
    r"dosage|prescription|prescribed|side effects?|interaction\w*|take (?:it|them) with|"
    r"pharmacist|antibiotic\w*|ibuprofen|paracetamol|acetaminophen|tylenol|advil|motrin|"
    r"aspirin|naproxen|aleve|calpol|benadryl|antihistamine\w*|inhaler|insulin|statin\w*|"
    r"\w+(?:pril|sartan|olol|statin|formin|dipine|cillin|mycin|prazole|xetine|tidine|zepam|"
    r"pam|done|line|xine))\b", re.I)
_GREETING = (r"(?:hi|hello|hey|thanks|thank you|thanks a lot|thank you so much|thx|ty|"
             r"good (?:morning|night|evening|afternoon)|ok|okay|cool|great|bye|goodbye)")
_ABOUT_MEDIKA = r"(?:who are you|what are you|what can you do|how are you|what do you do)"
_CASUAL = re.compile(
    rf"^\s*(?:{_GREETING}(?:[\s,!.]+{_ABOUT_MEDIKA})?|{_ABOUT_MEDIKA})[\s!.?]*$", re.I)
def classify(text: str, *, has_image: bool = False, medicine_names: Sequence[str] = ()) -> str:
    t = text.strip()
    if has_image:
        return "image"
    if _CASUAL.match(t):
        return "casual"
    meds = [m for m in medicine_names if m and len(m) > 3]
    names_a_med = bool(meds) and re.search(
        r"\b(?:" + "|".join(re.escape(m.split()[0].lower()) for m in meds) + r")\b", t.lower())
    if _MEDICINE.search(t) or names_a_med:
        if not _SYMPTOM.search(t) or re.search(r"\bside effects?\b|\bcaus\w+\b", t, re.I):
            return "medicine"
    # "Is feeling sick at 10 weeks normal?" and "A cough for 3 days, is
    # that normal?" contain numbers, not test results. A named lab or
    # an explicit result still takes precedence over a general symptom.
    symptom = _SYMPTOM.search(t)
    if _names_lab(t) or (_RESULT.search(t) and re.search(r"\d", t)
                         and (not symptom or re.search(
                            r"\b(?:results?|test|labs?|report|range|level|reading|blood work|bloodwork|panel)\b", t, re.I))):
        return "result"
    if symptom:
        return "symptom"
    if _RESULT.search(t) and re.search(r"\b(?:result|test|level|lab|blood work|panel)\b", t, re.I):
        return "result"
    # Anything that is not plainly a greeting or thanks is treated as possibly about health:
    # "grandad just keeled over" has no health keyword but must get the safety checks.
    return "general"


def _names_lab(text: str) -> bool:
    low = text.lower()
    tokens = re.findall(r"[a-z0-9]+", low)
    for n in (3, 2, 1):
        for i in range(len(tokens) - n + 1):
            phrase = " ".join(tokens[i: i + n])
            if len(phrase) < 2:
                continue
            d = labs.canonical(phrase)
            if d is not None and d.kind == "lab" and phrase not in {"iron", "sugar", "protein"}:
                return True
    return False
