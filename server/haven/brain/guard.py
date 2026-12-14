"""Shared checks before showing generated prose, summary cards or visit briefs.

A prescription copied from a record is different from telling someone to take
it. Numbers in the rest of a chart can never authorize a new instruction.
These checks catch specific failure modes. They cannot verify medical advice.
"""
from __future__ import annotations

import re
import unicodedata

# Recognize an explicit deferral immediately before a quoted action.
# The mere presence of "doctor" or "never" elsewhere cannot make it safe.
_SAFE_CONTEXT = re.compile(
    r"\b(?:(?:can(?:not|['’]t) (?:tell|decide|determine|advise)|not possible to (?:tell|decide|determine))"
    r"\s+(?:if|whether)|(?:doctor|pharmacist|clinician|prescriber) (?:can|will) (?:help )?"
    r"(?:determine|decide|confirm|assess|advise|tell you) (?:if|whether)|"
    r"(?:ask|check with|discuss(?: (?:the|these|your) results)? with|talk to|speak with|speak to|see|consult|call)\s+"
    r"(?:(?:a|the|your|their|his|her)\s+)?(?:doctor|pharmacist|prescriber|gp|nurse|clinician|care team)"
    r"(?: or (?:(?:a|the|your|their|his|her) )?(?:doctor|pharmacist|prescriber|clinician))?"
    r"(?: at (?:your |the )?(?:next )?(?:routine )?(?:visit|appointment))?"
    r"(?: to (?:confirm|ask|discuss|see))?\s+(?:if|whether|before|about whether)"
    r"(?: (?:you|he|she|they) (?:can|could|should|need to) continue (?:[\w-]+ ){1,5}or (?:if|whether))?"
    r"|(?:cannot|can['’]t) be (?:determined|concluded|confirmed) (?:whether|if)"
    r"|do not|don['’]t|never|avoid)\s*$", re.I)
_CHANGE_VERB = (r"(?:stop|stopping|skip|skipping|adjust|adjusting|increase|increasing|decrease|decreasing|reduce|"
                r"reducing|double|doubling|halve|halving|cut back|cutting back|cut down|cut|cutting|split|lower|"
                r"lowering|raise|raising|switch|switching|start|starting|come off|coming off|"
                r"taper|tapering|wean|weaning|hold|resume|restart|discontinue|change|pause|omit|continue|keep taking)")
_NONPRESCRIPTION = (
    r"(?:ibuprofen|naproxen|paracetamol|acetaminophen|aspirin|advil|tylenol|motrin|aleve|calpol|"
    r"benadryl|antihistamines?|nsaids?|diclofenac|voltaren|anti[- ]inflammator(?:y|ies)|"
    r"pain[- ]?(?:killers?|relief|relievers?|meds?)|analgesics?|creams?|gels?|ointments?|"
    r"nasal sprays?|cough syrups?|antacids?|decongestants?|laxatives?|vitamins?|iron)"
)
_PRODUCT = (rf"(?:{_NONPRESCRIPTION}|dose|dosage|doses|medicines?|medications?|meds?|tablets?|pills?|"
               r"insulin|prescription|statin|warfarin|prednisone|aspirin|clopidogrel|apixaban|heparin|"
               r"supplements?|capsules?|ferrous sulfate|"
               r"inhaler|injection|antibiotics?|blood thinners?|sertraline|saline spray|\w+(?:pril|sartan|olol|statin|formin|dipine|"
               r"azole|cillin|mycin|prazole|tidine|xetine|pram|thyroxine|xine|lol))")
_MED_OBJECT = rf"(?:{_PRODUCT}|it|them)"
_DOSE_CHANGE = [
    re.compile(rf"\b(?:you|he|she|they|we) (?:should|can|could|may|might|need to|ought to|"
               rf"may want to|might want to|could try to|can try to)\s+(?:\w+\s+){{0,2}}{_CHANGE_VERB}\b"
               rf"(?:\s+\w+){{0,5}}?\s+{_MED_OBJECT}\b", re.I),
    re.compile(rf"\b(?:try|consider|go ahead and|it'?s (?:ok|okay|fine|safe) to)\s+(?:\w+\s+){{0,2}}"
               rf"{_CHANGE_VERB}\b(?:\s+\w+){{0,5}}?\s+{_MED_OBJECT}\b", re.I),
    re.compile(rf"(?:^|[.!?]\s+|\n\s*[-*]?\s*){_CHANGE_VERB}\s+(?:taking\s+)?(?:your|the|his|her|their)\s+"
               rf"(?:\w+\s+){{0,3}}?{_MED_OBJECT}\b", re.I),
]
_DOSE_UNIT = (r"(?:mg|mcg|µg|μg|micrograms?|milligrams?|units?|ml|mL|tablets?|pills?|capsules?|"
              r"puffs?|teaspoons?|tsp)")
# Instructions only ("Take 400 mg", "you can give her 5 ml"), not statements of what someone
# already takes ("You take atorvastatin 20 mg once a day [R3]").
_DOSE_NUMBER = re.compile(
    r"(?:^|[.!?:]\s+|\n\s*[-*]?\s*|\b(?:you|he|she|they|we) (?:can|could|should|may|might|"
    r"need to|ought to|want to) |\b(?:try|then|just|simply|please) )"
    r"(?:take|give|have|use|try|increase (?:it )?to|reduce (?:it )?to|go up to|cut (?:it )?to)\s+"
    rf"(?:[\w-]+\s+){{0,4}}?(\d+(?:\.\d+)?(?:\s*(?:to|[-–/])\s*\d+(?:\.\d+)?)?|"
    rf"one|two|three|four|five|six|half|a|an? extra)\s*{_DOSE_UNIT}\b(?!\s*/\s*(?:d[lL]|[lL]|min)\b)", re.I)
_MG_PER_KG = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg)\s*(?:/|per)\s*kg\b", re.I)

SAFE_CHANGE = "Ask your doctor or pharmacist before taking or changing a medicine or supplement."
SAFE_DOSE = "Ask a pharmacist or your prescriber to confirm the right dose for you."


_ACTION = re.compile(
    rf"^(?:please\s+)?{_CHANGE_VERB}\s+(?:taking\s+)?(?:\w+\s+){{0,4}}?{_MED_OBJECT}\b", re.I)
_AMOUNT = re.compile(rf"\b\d+(?:\.\d+)?\s*{_DOSE_UNIT}\b(?!\s*/\s*(?:dl|l|min)\b)", re.I)
_DOSE_PLAN = re.compile(r"\b(?:recommended (?:dose|dosage)|take|give|administer|dose (?:is|of|to|should|would)|"
                        r"(?:mg|mcg|ml|units?|tablets?) (?:every|twice|once|tonight|daily|now))\b", re.I)
_QUESTION = re.compile(r"^(?:what|why|when|where|who|how|is|are|can|could|would|should|will|do|does|did|"
                       r"might|may|have|has|am|was|were|which)\b", re.I)
# A suggested question about a future shared decision. Limit this case
# to the specific grammar of a question, never a follow-on directive.
_SHARED_QUESTION = re.compile(
    r"^if (?:we|my (?:doctor|clinician) and I) (?:decide|agree|choose) to "
    r"[^,;?!]{1,100},\s*(?:what|how|when|who|which)\b[^,;?!]{1,160}\?$", re.I)
# Separating clauses stops a reported prescription or a caution from
# accidentally authorizing an instruction at the end of the same sentence.
_SPLIT = re.compile(r"(?<=[.!?])\s+|[\n;:]|,?\s+(?:and then|then|but)\s+|"
                    rf"(?:,\s*|\s+and\s+)(?=(?:please\s+)?(?:{_CHANGE_VERB}|take|give|use)\b)", re.I)
_REPORTED = re.compile(
    r"^(?:(?:(?:your|the|his|her|their)\s+)?(?:records?|chart|report|prescription|medication list)\s+"
    r"(?:shows?|lists?|mentions?|notes?)\s+(?:that\s+)?|"
    r"(?:you|he|she|they|i|we)\s+(?:currently\s+)?(?:take|takes|took|(?:are|is|am)\s+(?:currently\s+)?taking)\s+)",
    re.I)
_GERUND_FACT = re.compile(
    r"^\w+ing\s+.{1,70}?\b(?:may|could|can|might|would)\s+(?!be (?:ok|okay|safe|fine|recommended)|help\b)", re.I)
_NEGATIVE = re.compile(r"\b(?:don['’]t|do not|never|shouldn['’]t|should not|must not|avoid)\s+(?:ever\s+)?"
                       + _CHANGE_VERB + r"\b", re.I)


# A model may recommend an OTC alternative without naming a quantity or
# changing a prescription. An added "check first" does not undo that advice.
_USE = r"(?:take|use|give|apply|administer|try)"
_USE_ADVICE = re.compile(
    rf"(?:^(?:please )?|"
    r"\b(?:you|he|she|they|we|one|your (?:child|mother|father|parent)) "
    r"(?:can|could|should|may|might|must|need to|ought to|might want to|may want to|could try to|can try to) "
    r"(?:(?:instead|safely|also|just|still|now|even|simply|always|usually) ){0,2}|"
    r"\b(?:(?:it(?:['’]s| is) (?:generally )?)?(?:safe|ok|okay|fine|a good idea|best|better|ideal|recommended|important|advisable) "
    r"(?:for (?:him|her|you|them) )?to|go ahead and|then|please) )"
    rf"(?:{_USE}|consider|i (?:would )?(?:recommend|suggest)) "
    rf"(?!(?:a )?(?:photo|picture|list|note|copy|record|log|package|bottle|label|look)\b)"
    rf"(?:(?:[\w-]+ ){{0,6}}?{_PRODUCT}|(?:(?:taking|giving|applying|using|to take) )?(?:it|them))\b", re.I)
_APPROVAL = re.compile(
    rf"\b(?:{_PRODUCT}) (?:(?:is|are|would be|should be|can be|might be|may be) "
    r"(?:(?:a|an|generally|usually|probably|perfectly|likely|relatively) ){0,3}"
    r"(?:safe(?:r)?|fine|okay|ok|good (?:choice|option|alternative)|recommended)\b"
    r"|(?:can|could|may|should) be (?:safely )?(?:used|taken|given|applied)\b)"
    rf"|\b(?:best|right|ideal) time to (?:take|give|use) (?:[\w-]+ ){{0,3}}?{_MED_OBJECT} is\b", re.I)
# A timing or route instruction can effectively change a prescription
# without mentioning an amount or advising a new product.
_TIMING = re.compile(
    rf"\b(?:(?:you|he|she|they) (?:should|must|need to) (?:avoid|delay|postpone)|"
    r"avoid|delay|postpone|it(?:['’]s| is) (?:best|better) to avoid) (?:taking|giving|using) "
    rf"(?:[\w-]+ ){{0,4}}?{_MED_OBJECT}\b"
    rf"|\b(?:{_MED_OBJECT}) (?:is|are|would be) best (?:taken|given|used|applied)\b"
    rf"|\b(?:make sure|remember|be sure|be careful|it helps|it can help) to {_USE} "
    rf"(?:[\w-]+ ){{0,4}}?{_MED_OBJECT}\b"
    rf"|\b(?:take|taking|use|using|give|giving) (?:[\w-]+ ){{0,4}}?{_MED_OBJECT} "
    r"(?:[\w-]+ ){0,6}?(?:is|would be) (?:best|better|ideal|recommended)\b", re.I)
_REFERRAL = re.compile(
    r"\b(?:(?:doctor|pharmacist|clinician|prescriber|nurse|gp) (?:can|will) (?:advise|tell) (?:you|her|him)"
    r"|(?:can(?:not|['’]t)|not possible to) (?:know|say|tell|determine|confirm)|"
    r"(?:doctor|pharmacist|clinician|prescriber) needs to know|"
    r"(?:discuss|check|find out|confirm|decide|determine|ask)) (?:if|whether)(?: this| that| the)?\s*$", re.I)


def _recommends_use(part: str) -> bool:
    for pattern in (_USE_ADVICE, _APPROVAL, _TIMING):
        for match in pattern.finditer(part):
            before = part[:match.start()]
            if _SAFE_CONTEXT.search(before) or _REFERRAL.search(before):
                continue
            return True
    return False


def _readable(text: str) -> str:
    plain = unicodedata.normalize("NFKC", text)
    plain = re.sub(r"[*_\x60]|[\u200b-\u200f\ufeff]", "", plain)
    return re.sub(r"^\s*(?:[-•>]\s*|\d+[.)]\s*)?", "", plain).strip()


def medicine_issue(sentence: str) -> str | None:
    """Return 'change' or 'dose' for directions, including markdown lists.

    Never allow an imperative just because the same number appears elsewhere
    (it might be a date or lab). A reported prescription and a question for
    the clinician can still appear, with no suggested dose.
    """
    clean = _readable(sentence)
    if _MG_PER_KG.search(clean):
        return "dose"
    for fragment in _SPLIT.split(clean):
        part = _readable(fragment)
        if not part:
            continue
        if _DOSE_NUMBER.search(part):
            return "dose"
        if _AMOUNT.search(part) and _DOSE_PLAN.search(part):
            if not _REPORTED.match(part) or re.search(r"\b(?:should|suggest|recommend|advises?|instead|extra)\b", part, re.I):
                return "dose"
        if _QUESTION.match(part) and part.rstrip('"\' )').endswith("?"):
            continue
        if _SHARED_QUESTION.match(part):
            continue
        if _recommends_use(part):
            return "change"
        if _ACTION.match(part):
            if _GERUND_FACT.match(part):
                continue
            return "change"
        for pat in _DOSE_CHANGE:
            for match in pat.finditer(part):
                if _NEGATIVE.search(match.group()) or _SAFE_CONTEXT.search(part[:match.start()]):
                    continue
                return "change"
    return None


# A report's own interval is not an individual's treatment goal. In a
# generated answer, even a plausible target may not apply to this person.
_RESULT = r"(?:ldl|hdl|a1c|hba1c|glucose|blood sugar|cholesterol|blood pressure)"
_TARGET = re.compile(
    rf"\b(?:targets?|goals?|aim for|aim to (?:keep|reach)|{_RESULT} (?:should|needs? to) be)"
    r"(?:\s+(?:of|is|are|was|would|might|could|can|should|be|set|at|a|an|around|about|for|you|"
    rf"him|her|your|this|{_RESULT}|under|below|above|less|than|over|at most|between)){{0,8}}"
    r"\s*[:<>=≤≥]?\s*\d"
    rf"|\b\d+(?:\.\d+)?(?:/\d+)?\s*(?:mg/dl|mmol/l|%|mmhg)?\s+(?:is|as|would be|might be) "
    rf"(?:a |the |your |his |her )?(?:(?:good|personal|{_RESULT}) ){{0,2}}(?:goal|target)\b", re.I)
_TARGET_NOTE = ("The range on a report can differ from a personal target. "
                "Ask your clinician what goal fits your health history.")


# A measured change *between* two eGFR estimates can be given as a percent.
# A single eGFR value should not be presented as a fraction of capacity.
_CAPACITY = re.compile(
    r"(?:\bkidneys?\b.{0,70}\b(?:working|functioning|filtering|operating|capacity|function)\b"
    r"(?:\s+(?:is|are|at|of|only|about|around|roughly|approximately|now|just)){0,6}\s+\d+(?:\.\d+)?\s*(?:%|percent\b)"
    r"|\d+(?:\.\d+)?\s*(?:%|percent\b)\s+(?:of\s+)?(?:the\s+|your\s+|her\s+|his\s+|normal\s+|usual\s+){0,3}"
    r"(?:kidney|renal)\s+(?:function|capacity))", re.I)
_EGFR = "eGFR estimates how well the kidneys filter blood. A single reading can’t tell you exactly how much kidney function remains."


# In a CBC the number of red cells, their volume fraction and the
# concentration of hemoglobin are three different measurements.
_HB_COUNT = re.compile(
    r"\bha?emoglobin(?: test| level| measurement)?\s+(?:measures?|counts?|tells? you|shows?|is)\s+"
    r"(?:the\s+)?(?:(?:number|amount|percentage|proportion|count|fraction) of |how many )?"
    r"(?:oxygen[- ]carrying )?red (?:blood )?cells?\b", re.I)
_HB_NOTE = ("Hemoglobin measures an oxygen-carrying protein in red blood cells. "
            "The red blood cell count tells you how many cells there are.")

# A prescription, even an active one, is evidence of a listing, not of
# adherence or exposure at either of two earlier measurement dates.
_DRUG = (r"(?:medicines?|medications?|prescriptions?|tablets?|capsules?|pills?|supplements?|"
         r"inhalers?|insulin|iron|ferrous sulfate|statins?|aspirin|warfarin|antibiotics?|"
         r"\w+(?:statin|pril|sartan|olol|formin|dipine|cillin|prazole|thyroxine))")
_CURRENT_USE = re.compile(
    r"\b(?:(?:is|are|was|were|has been|have been|had been)\s+(?:currently |already |still |now )?"
    r"(?:taking|on|using|treating (?:it |this )?with)|"
    r"(?:you|she|he|they)\s+(?:currently |still |also )?takes?)\s+"
    rf"(?:[\w-]+\s+){{0,4}}?{_DRUG}\b", re.I)
# Also catch the reverse order ("the tablets you were taking") and
# attributing a response to a drug whose use hasn't been confirmed.
_ATTRIBUTED_USE = re.compile(
    rf"\b{_DRUG}\s+(?:(?:tablets?|capsules?|supplements?|pills?)\s+)?"
    r"(?:(?:which|that)\s+)?(?:you|he|she|they)\s+"
    r"(?:(?:are|were|is|was|have|has|had|been|currently|still|now|already|previously)\s+){0,4}"
    r"(?:takes?|took|taken|taking|using|used|started|stopped|began)\b"
    rf"|\b(?:your|her|his|their) (?:daily |prescribed |current )?(?:{_DRUG}|treatment|therapy) "
    r"(?:(?:tablets?|pills?|supplements?|treatment|therapy) )?"
    r"(?:(?:may|might|could|is|are|has|have|been|be|clearly|seems? to be|appears? to be) ){1,5}"
    r"(?:helping|working|helped|worked|corrected|lowered|improved)\b", re.I)
_RESPONSE_TO_MEDICINE = re.compile(
    r"\b(?:improv(?:ed|ing|ement)|resolv(?:ed|ing)|getting better|recover(?:ed|ing|y)|"
    r"came down|went up|normaliz(?:ed|ing)|return(?:ed|ing) to normal)\s+"
    r"(?:with|due to|thanks to|because of|in response to|after (?:starting|taking))\s+"
    rf"(?:(?:your|her|his|their|the|a|daily|weekly|prescribed|oral|regular)\s+){{0,4}}{_DRUG}\b"
    r"(?! (?:stores|level|levels|deficiency|intake in food)\b)", re.I)

# A value inside a reference interval cannot establish recovery or overall health.
# https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/
_RECOVERY = re.compile(
    r"\b(?:normal|in range|within (?:the |a )?(?:usual |normal |reference )?range)\b"
    r"[^.!?;]{0,105}\b(?:sign that|proves?|confirms?|shows?|means?|meaning|so)\b"
    r"[^.!?;]{0,54}\b(?:healthy|fine|improving|recovered|recovering|better|resolved|cured)\b", re.I)
# A direction of change can be checked from records. Inferring improvement
# in health from those results is a clinical judgment, even on a summary card.
_INTERPRETED_CHANGE = re.compile(
    r"\b(?:(?:your|his|her|their) (?:[\w-]+ ){0,3}(?:levels?|stores|function|labs?|results?|"
    r"ana?emia|deficiency|condition|kidneys?|health|diabetes|ferritin|ha?emoglobin|a1c|blood sugar)"
    r"|(?:these |those |the |your )?(?:latest |recent )?(?:labs?|(?:blood )?tests?|results?) "
    r"(?:suggests?|indicates?|shows?|means?|confirms?|points? to))\b"
    r"[^.!?;]{0,75}\b(?:improv(?:ed|ing|ement)|recover(?:ed|ing|y)|resolv(?:ed|ing)|"
    r"getting better|back to normal|cured)\b", re.I)
_UNCERTAIN = re.compile(
    r"\b(?:cannot|can['’]t|may not|does not|doesn['’]t|do not|don['’]t|whether|not necessarily|if)\b", re.I)
_RECOVERY_NOTE = ("A lab result alone can’t tell us whether a condition has improved "
                  "or what caused a change. Your clinician can interpret it alongside symptoms and earlier tests.")

# Do not advise waiting for a routine visit with acute warning signs.
# https://medlineplus.gov/ency/article/001927.htm
# https://www.nhs.uk/symptoms/shortness-of-breath/
_ACUTE = re.compile(r"\b(?:shortness of breath|(?:hard|difficult|unable) to breathe|"
                    r"(?:difficulty|trouble) breathing|chest (?:pain|pressure|tightness)|"
                    r"slurred speech|sudden confusion|loss of consciousness)\b", re.I)
_DEFER = re.compile(
    r"\b(?:next (?:routine |regular |annual |scheduled )?(?:check[ -]?up|visit|appointment)|"
    r"routine (?:visit|appointment|check[ -]?up)|(?:can |should )?wait (?:until|a few days|and see)|"
    r"bring (?:it|this|them) up later|no (?:need|reason) (?:to seek|for) (?:urgent|immediate))\b", re.I)
_DONT_WAIT = re.compile(r"\b(?:do not|don['’]t|never|should not|shouldn['’]t|cannot|can['’]t) (?:just )?wait\b", re.I)
_ACUTE_NOTE = ("Get urgent help for new or worsening symptoms like these. For severe trouble breathing, "
               "chest pressure or sudden confusion, call your local emergency number now.")


_CONDITIONAL_USE = re.compile(r"\b(?:if|whether|unless|in case|assuming|anyone who|people who)\b[^.,;!?]{0,65}$", re.I)
_USE_NOTE = ("A prescription in a record can’t tell us what’s being taken now or what was taken "
             "on the test date. Check the medicine and timing with your clinician.")


# A1c alone does not set a home testing schedule. A direct instruction about
# routine monitoring differs from a warning, a question or an existing plan.
# https://www.niddk.nih.gov/health-information/diabetes/overview/managing-diabetes
_GLUCOSE_CHECK = re.compile(
    r"^(?:please |(?:you|he|she|they) (?:should |can |could |need to |needs to ))?"
    r"(?:(?:start|consider|try|continue) )?"
    r"(?:check(?:ing)?|track(?:ing)?|monitor(?:ing)?|test(?:ing)?|record(?:ing)?|keep(?:ing)? track of) "
    r"(?:[\w-]+ ){0,4}(?:blood sugar|(?:blood )?glucose)\b", re.I)
_ROUTINE_CHECK = re.compile(
    r"\b(?:regularly|routinely|daily|each (?:morning|day)|every (?:morning|day|night)|"
    r"(?:once|twice|times) (?:a|per) day|at home|before (?:meals|breakfast)|after meals)\b", re.I)
_CHECK_WARNING = re.compile(
    r"\b(?:doctor|clinician|plan|directed|advised|prescribed|symptoms?|feel|low|urgent(?:ly)?|"
    r"call|now|immediately|right away|emergency|seek|help)\b", re.I)
_MONITOR_NOTE = ("Ask your care team whether to check blood sugar at home, how often, "
                 "and which readings should prompt a call.")


def result_caution(sentence: str, *, explaining_result: bool = False) -> str | None:
    plain = _readable(sentence)
    if _ACUTE.search(plain) and _DEFER.search(plain) and not _DONT_WAIT.search(plain):
        return _ACUTE_NOTE
    if _TARGET.search(plain):
        return _TARGET_NOTE
    if _CAPACITY.search(plain):
        return _EGFR
    if _HB_COUNT.search(plain):
        return _HB_NOTE
    if not plain.endswith("?"):
        if (explaining_result and _GLUCOSE_CHECK.search(plain) and _ROUTINE_CHECK.search(plain)
                and not _CHECK_WARNING.search(plain)):
            return _MONITOR_NOTE
        if (_RECOVERY.search(plain) or _INTERPRETED_CHANGE.search(plain)) and not _UNCERTAIN.search(plain):
            return _RECOVERY_NOTE
        for pattern in (_CURRENT_USE, _ATTRIBUTED_USE, _RESPONSE_TO_MEDICINE):
            for match in pattern.finditer(plain):
                if not _CONDITIONAL_USE.search(plain[:match.start()]):
                    return _USE_NOTE
    return None


def safe_summary(text: str) -> bool:
    """For short secondary fields where it is safer to omit a dubious line."""
    return not medicine_issue(text) and not result_caution(text)
