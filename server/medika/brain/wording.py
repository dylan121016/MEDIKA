"""Plain words on screen, enforced in code (design §2 voice table).

Used by the stream filter on every released sentence and by the card parser on every card
string:

- ``plain(text)``: clinical stock phrases become everyday ones ("seek medical attention"
  → "see a doctor"); flag words in capitals ("HIGH") become lower case; ISO dates become
  long dates ("2026-11-20" → "November 20, 2026").
- ``plain_name(name)``: a possibility named only by its medical term gets the everyday name
  first ("Viral pharyngitis" → "Sore throat from a virus (viral pharyngitis)").
- ``soften_certainty(sentence, ...)``: "You have pneumonia." → "You may have pneumonia."
  unless the person's records list that condition, in which case it says so ("Your records
  list chronic kidney disease…"), and "You" becomes the person's name when the question is
  about someone else.
"""

from __future__ import annotations

import re

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]

_PHRASES: list[tuple[str, str]] = [
    (r"\bclinically (?:significant|relevant|important)\b", "important"),
    (r"\b(?:a )?professional (?:medical )?(?:evaluation|assessment)\b", "a check by a doctor"),
    (r"\bmedical evaluation\b", "a check by a doctor"),
    (r"\bseek (?:prompt |immediate |urgent )?medical (?:attention|advice|care|help)\b", "see a doctor"),
    # Before the "your doctor" rule: "evaluation by emergency medical professionals" became
    # "by emergency your doctor" (README shots, 2026-12-08).
    (r"\bemergency (?:medical |healthcare |health care )?(?:professionals?|providers?|practitioners?|personnel|staff|team)\b",
     "emergency staff"),
    (r"\bconsult (?:with )?(?:a |your )?(?:healthcare|health care|medical) (?:professional|provider)\b", "talk to your doctor"),
    (r"(?<!emergency )\b(?:a |your )?(?:healthcare|health care|medical) (?:professional|provider|practitioner)s?\b", "your doctor"),
    (r"\bhealthcare team\b", "care team"),
    (r"\bwarrants? (?:further )?(?:investigation|evaluation)\b", "is worth checking"),
    (r"\bfurther (?:investigation|evaluation|workup|work-up)\b", "more checks"),
    (r"\bin the context of\b", "with"),
    (r"\bmonitor(?:ing)? closely\b", "keep an eye on it"),
    (r"\bsymptomatology\b", "symptoms"),
    (r"\betiology\b", "cause"),
    (r"\bprognosis\b", "outlook"),
    (r"\bat this juncture\b", "now"),
    (r"\butilize\b", "use"),
    (r"\bpresent(?:s|ing)? with\b", "has"),
]
_PHRASES_C = [(re.compile(p, re.I), r) for p, r in _PHRASES]
_ISO_DATE = re.compile(r"(?<![\d/-])(\d{4})-(\d{2})-(\d{2})(?![\d-])")
_CAPS_FLAGS = re.compile(r"\b(VERY HIGH|VERY LOW|HIGH|LOW|NORMAL|ABNORMAL|CRITICAL)\b")


def _date(m: re.Match) -> str:
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return m.group(0)
    return f"{_MONTHS[mo - 1]} {d}, {y}"


def _match_case(src: str, rep: str) -> str:
    return rep[:1].upper() + rep[1:] if src[:1].isupper() else rep


def plain(text: str) -> str:
    for pat, rep in _PHRASES_C:
        text = pat.sub(lambda m, r=rep: _match_case(m.group(0), r), text)
    text = _ISO_DATE.sub(_date, text)
    # "prediabetes (prediabetes)": a bracket that repeats the words before it adds nothing.
    text = re.sub(r"\b([A-Za-z][\w-]*(?: [\w-]+){0,3}) \((\1)\)", r"\1", text, flags=re.I)
    text = _CAPS_FLAGS.sub(lambda m: m.group(1).lower(), text)
    # No em dashes in what people read: "describing—crushing chest pain—are signs" becomes
    # "describing, crushing chest pain, are signs". En dashes in ranges (4.8–5.6) stay.
    if "—" in text:
        text = re.sub(r"\s*—\s*", ", ", text)
        text = re.sub(r",\s*([,.;:!?])", r"\1", text)
    return text


# Medical terms that should not stand alone as a possibility's name.
_PLAIN_NAMES: dict[str, str] = {
    "viral pharyngitis": "Sore throat from a virus",
    "pharyngitis": "Sore throat",
    "streptococcal pharyngitis": "Strep throat",
    "viral gastroenteritis": "Stomach bug",
    "gastroenteritis": "Stomach bug",
    "acute otitis media": "Middle ear infection",
    "otitis media": "Middle ear infection",
    "otitis externa": "Outer ear infection",
    "conjunctivitis": "Pink eye",
    "upper respiratory tract infection": "Common cold",
    "upper respiratory infection": "Common cold",
    "viral upper respiratory infection": "Common cold",
    "urti": "Common cold",
    "uri": "Common cold",
    "acute bronchitis": "Chest cold",
    "bronchitis": "Chest cold",
    "bronchiolitis": "Chest infection in a baby",
    "sinusitis": "Sinus infection",
    "allergic rhinitis": "Hay fever",
    "rhinitis": "Runny, stuffy nose",
    "contact dermatitis": "Skin reaction to something touched",
    "atopic dermatitis": "Eczema",
    "urticaria": "Hives",
    "cellulitis": "Skin infection",
    "impetigo": "Skin infection",
    "tinea": "Fungal skin infection",
    "orthostatic hypotension": "Blood pressure dropping when standing up",
    "postural hypotension": "Blood pressure dropping when standing up",
    "hypotension": "Low blood pressure",
    "hypertension": "High blood pressure",
    "hyperlipidemia": "High cholesterol",
    "dyslipidemia": "Unhealthy cholesterol levels",
    "hypothyroidism": "Underactive thyroid",
    "hyperthyroidism": "Overactive thyroid",
    "iron deficiency anemia": "Low iron causing anemia",
    "iron deficiency anaemia": "Low iron causing anemia",
    "gerd": "Acid reflux",
    "gastroesophageal reflux disease": "Acid reflux",
    "urinary tract infection": "Bladder infection",
    "uti": "Bladder infection",
    "peripheral edema": "Fluid swelling in the legs",
    "edema": "Fluid swelling",
    "bppv": "Inner-ear dizziness",
    "benign paroxysmal positional vertigo": "Inner-ear dizziness",
    "costochondritis": "Sore chest wall",
    "musculoskeletal pain": "Muscle or joint strain",
    "tension-type headache": "Tension headache",
    "dehydration": "Not drinking enough (dehydration)",
    "pyrexia": "Fever",
    "syncope": "Fainting",
    "vasovagal syncope": "Simple faint",
    "dyspepsia": "Indigestion",
    "insomnia": "Trouble sleeping",
}


def plain_name(name: str) -> str:
    """Everyday name first, medical term in brackets; names already plain are left alone."""
    n = name.strip()
    m = re.match(r"^(?P<head>.+?)\s*\((?P<term>[^)]+)\)\s*$", n)
    if m:
        head, term = m.group("head"), m.group("term")
        if term.lower() in head.lower():  # "Asthma flare (asthma)": the bracket adds nothing
            return head
        if head.lower() in _PLAIN_NAMES:  # medical term first: put the everyday name first
            return f"{_PLAIN_NAMES[head.lower()]} ({head.lower()})"
        return n
    key = n.lower().rstrip(".")
    everyday = _PLAIN_NAMES.get(key)
    if everyday is None or everyday.lower() == key:
        return n
    if "(" in everyday:
        return everyday
    return f"{everyday} ({key})"


# ---------------------------------------------------------------- certainty

_DIAG_NOUNS = (
    r"infection|disease|syndrome|disorder|cancer|tumou?r|pneumonia|appendicitis|meningitis|"
    r"diabetes|prediabetes|anaemia|anemia|bronchitis|flu|influenza|covid(?:-19)?|strep(?: throat)?|asthma|"
    r"migraine|stroke|heart attack|fracture|concussion|eczema|psoriasis|hypothyroidism|"
    r"hyperthyroidism|sepsis|gastroenteritis|uti|hypertension|deficiency|arthritis|reflux|"
    r"sinusitis|pharyngitis|tonsillitis|otitis|conjunctivitis|dermatitis|cellulitis|"
    r"hypotension|vertigo|kidney stones?|gallstones?|ulcer|colitis|virus|allergy"
)
_STATED = re.compile(
    r"^(?P<lead>\s*(?:[-*]\s+|\d+\.\s+)?(?:\*\*[^*]+\*\*:?\s*)?)"
    r"(?P<subj>[Yy]ou|[Hh]e|[Ss]he|[Tt]hey|[A-Z][a-z]+)\s+"
    r"(?P<verb>definitely have|definitely has|clearly have|clearly has|have got|has got|'ve got|"
    r"have|has|are suffering from|is suffering from)\s+"
    r"(?P<rest>(?:an?\s+)?(?:[\w'-]+\s+){0,4}?(?:" + _DIAG_NOUNS + r")\b.*)$",
    re.S,
)
_THIS_IS = re.compile(
    r"\b(?P<this>[Tt]his|[Tt]hat|[Ii]t)(?: is|'s) (?P<rest>(?:definitely |clearly |most likely )?"
    r"(?:an? )?(?:[\w'-]+ ){0,3}?(?:" + _DIAG_NOUNS + r")\b)"
)
# Case-sensitive on purpose: "May 2, 2025" is a date, not a hedge.
_HEDGED = re.compile(r"\b(?:[Mm]ight|may|[Cc]ould|[Pp]ossibl\w*|[Ll]ikely|[Pp]erhaps|[Mm]aybe|"
                     r"[Uu]nlikely|[Ii]f|[Ww]hether|[Oo]ften|[Uu]sually|[Ss]ometimes|[Cc]ommonly|"
                     r"[Pp]robably|[Tt]ypically|[Oo]ne possibility)\b")


def fix_person(sentence: str, *, person: str | None, asker_is_person: bool) -> str:
    """"You have X" when the question is about someone else: use their name. Nothing else
    changes (a recorded fact stated plainly is fine)."""
    if asker_is_person or not person:
        return sentence
    return re.sub(r"^(\s*(?:[-*]\s+|\d+\.\s+)?)You (have|had|are|were|take|took)\b",
                  lambda m: f"{m.group(1)}{person} " + {"have": "has", "are": "is", "were": "was",
                                                        "take": "takes"}.get(m.group(2), m.group(2)),
                  sentence)


def soften_certainty(sentence: str, *, record_backed: bool, person: str | None,
                     asker_is_person: bool) -> str:
    """Rewrite a stated diagnosis.

    ``record_backed``: the sentence cites (or names) a condition from the person's records,
    so it is a fact: say it comes from the records, and use the person's name when the
    question is about someone else. Otherwise, hedge it ("may have", "could be").
    """
    m = _STATED.match(sentence)
    if m and not _HEDGED.search(m.group("rest").split(",")[0]):
        lead, subj, rest = m.group("lead"), m.group("subj"), m.group("rest")
        if subj.lower() not in ("you", "he", "she", "they") and subj != person:
            return sentence
        subj_is_you = subj.lower() == "you"
        if record_backed:
            if subj_is_you and not asker_is_person and person:
                whose = f"{person}'s"
            elif subj_is_you:
                whose = "Your"
            elif subj.lower() in ("he", "she", "they") and person:
                whose = f"{person}'s"
            elif subj.lower() in ("he", "she", "they"):
                whose = "The"
            else:
                whose = f"{subj}'s"
            rest = re.sub(r"^(?:an?\s+)?(?:(?:past |medical )?history of\s+)?(?:an?\s+)?", "", rest)
            return f"{lead}{whose} records list {rest}"
        if subj_is_you and not asker_is_person and person:
            subj = person
        verb = "may have"
        return f"{lead}{subj} {verb} {rest}"
    t = _THIS_IS.search(sentence)
    if t and not record_backed and not _HEDGED.search(sentence[: t.end()]):
        rest = re.sub(r"^(?:definitely |clearly |most likely )", "", t.group("rest"))
        return sentence[: t.start()] + f"{t.group('this')} could be {rest}" + sentence[t.end():]
    return sentence
