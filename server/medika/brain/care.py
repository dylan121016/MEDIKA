"""Narrow, source-backed safety text for the question being asked.

Do not use a generic fever-medicine template to answer a report of
symptoms, accidental exposure, or a request about specific quantities.
Both emergency screens take precedence over this educational material.
"""
from __future__ import annotations

import re

from medika.brain.context import Context
from medika.contracts import ANSWER_SECTIONS, AnswerCard
from medika.knowledge import care


def cite(context: Context, note: care.Note) -> str:
    return f"[{context.aliases.reference(note.id, note.title)}]"


_DRUG = r"(?:children['’]s )?(?P<name>ibuprofen|motrin|advil|acetaminophen|paracetamol|tylenol)"
_FOR_FEVER = r"(?: for (?:(?:his|her|their|a|the) )?(?:fever|high temperature))?"


def child_medicine(context: Context, question: str) -> care.Note | None:
    """Only a standalone question about a known child and a single ingredient."""
    if not context.member or context.age_years is None or not 2 <= context.age_years < 18:
        return None
    names = context.member.name.strip().split()
    if not names:
        return None
    who = rf"(?:{re.escape(names[0])}|him|her|them|(?:my|our) (?:child|daughter|son|kid))"
    q = " ".join(question.split())
    for form in (
        rf"(?:(?:i |we )?(?:found|have) )?{_DRUG}(?: in the (?:cupboard|cabinet))?[.?!] "
        rf"can (?:i|we) (?:work out|calculate|estimate) (?:how much to give {who}|the dose) "
        rf"(?:from|using|based on) (?:the |her |his |their )?(?:old |recorded |last )?weight"
        rf"(?: (?:in|on) (?:his|her|their|the) (?:chart|records))?",
        rf"how much (?:of )?{_DRUG} (?:can|should|could|do) (?:i|we) give (?:to )?{who}",
        rf"how much (?:can|should|could) {who} (?:have|take) of {_DRUG}",
        rf"what(?:['’]s| is)? (?:the )?(?:right |correct )?dose of {_DRUG} "
        rf"(?:(?:should|can) (?:i|we) give|for) {who}",
    ):
        match = re.fullmatch(form + _FOR_FEVER + r"\s*[?.]?", q, re.I)
        if match:
            return care.CHILD_IBUPROFEN if match["name"].lower() in ("ibuprofen", "motrin", "advil") else care.CHILD_ACETAMINOPHEN
    return None


def child_response(context: Context, product: care.Note) -> tuple[str, AnswerCard]:
    fever = cite(context, care.CHILD_FEVER)
    paragraphs = [
        f"## {ANSWER_SECTIONS[1]}",
        "Check with a pharmacist or your child’s doctor **before giving this medicine**. "
        "MEDIKA can’t pick a dose from the chart. A recorded weight may be out of date.",
        f"{product.text} {cite(context, product)}",
    ]
    if product == care.CHILD_IBUPROFEN:
        paragraphs.append("If a child has asthma, check with their doctor first. "
                          "Ibuprofen can also be unsuitable with dehydration or chickenpox. " + fever)
    paragraphs.append("If the child has trouble breathing, is hard to wake or has a rash that doesn’t "
                      "fade when pressed, get emergency help now. " + fever)
    card = AnswerCard(
        kind="medicine_check", care="self_care",
        care_reason="Show the exact package, the child’s current weight and the names and times of "
                    "any medicines already given. Mention any allergies or health conditions.",
        ask_the_doctor=["Is this product safe for my child?",
                        "Could any of our other medicines contain the same ingredient?",
                        "What should I watch for and when should I call back?"],
    )
    return "\n\n".join(paragraphs), card


_MISSED = re.compile(
    r"(?:(?:i|she|he|they|my (?:mother|father|partner|husband|wife)) )?"
    r"(?:missed|forgot|forgotten|forgot to take|didn['’]t take) "
    r"(?:(?:a|the|my|her|his|their) )?(?:(?:morning|evening|afternoon|night|daily) )?"
    r"(?:(?:blood pressure|bp|cholesterol|heart|thyroid|diabetes|prescription) )?"
    r"(?:pill|medicine|medication|tablet|meds|dose|medicines|medications|pills)"
    r"(?: (?:today|this morning|this evening|this afternoon|tonight|yesterday|last night))?"
    r"(?:[.,!?\s-]+(?:what (?:now|(?:do|should|can) (?:i|she|he|they|we) do(?: now)?)|"
    r"should (?:i|she|he|they) (?:take it now|skip it|double up)))?[.?!]?", re.I)


def missed_dose(context: Context, question: str) -> bool:
    """Only an isolated missed medicine. Symptoms, amounts and mix-ups need separate assessment."""
    return bool(context.member and context.age_years is not None and context.age_years >= 18
                and _MISSED.fullmatch(" ".join(question.split())))


def missed_response(context: Context) -> tuple[str, AnswerCard]:
    note = care.MISSED_DOSE
    body = "\n\n".join([
        f"## {ANSWER_SECTIONS[1]}",
        "**Call a pharmacist or the prescriber now** to confirm what to do about the missed dose. "
        "The chart can’t confirm which medicine was missed or when the last dose was taken.",
        f"{note.text} {cite(context, note)}",
        "Have the package handy. Give the exact name and strength, the usual schedule, the last "
        "dose you’re sure about, and when the next one is due.",
    ])
    card = AnswerCard(
        kind="medicine_check", care="today",
        care_reason="Ask for instructions for both the missed dose and the next scheduled one.",
        ask_the_doctor=["What should we do about the missed dose?",
                        "When is the next dose due?",
                        "Which symptoms would mean we need urgent help?"],
    )
    return body, card


def pain_medicine(context: Context, question: str) -> bool:
    """One prospective question about a named NSAID, never an exposure or symptom history."""
    if not context.member or context.age_years is None or context.age_years < 18:
        return False
    names = context.member.name.strip().split()
    if not names:
        return False
    who = (rf"(?:{re.escape(names[0])}|i|he|she|they|(?:my )?"
           r"(?:mom|mum|mother|dad|father|parent|husband|wife|partner))")
    drug = r"(?:ibuprofen|naproxen)"
    reason = (r"(?: for (?:(?:my|his|her|their|a) )?(?:(?:muscle|joint|knee|hip|back|shoulder|"
              r"ankle|elbow|wrist) )?(?:pain|ache|aches|soreness))?")
    q = " ".join(question.split())
    return any(re.fullmatch(form + reason + r"\s*[?.]?", q, re.I) for form in (
        rf"(?:can|could|should|may) {who} (?:take|use) {drug}",
        rf"is it (?:safe|ok|okay) (?:for {who} )?to (?:take|use) {drug}",
        rf"is {drug} (?:safe|ok|okay)(?: for (?:me|him|her|them|{who}))?",
    ))


def pain_response(context: Context) -> tuple[str, AnswerCard]:
    note = care.KIDNEY_MEDICINES
    body = "\n\n".join([
        f"## {ANSWER_SECTIONS[1]}",
        "**Check with a pharmacist or doctor before use.** A medical record alone can’t confirm "
        "whether this medicine is safe. Mention any kidney problems, allergies and other medicines.",
        f"{note.text} {cite(context, note)}",
        "Bring the exact package and a current list of medicines, including anything bought "
        "without a prescription. Explain where the pain is, when it started and how it has changed.",
    ])
    card = AnswerCard(
        kind="medicine_check", care="self_care",
        care_reason="Ask about the cause of the pain and whether the product is appropriate.",
        ask_the_doctor=["Could this affect the kidneys or interact with another medicine?",
                        "Do any other products contain a similar ingredient?",
                        "Which changes in the pain should prompt urgent care?"],
    )
    return body, card


def iron_food(context: Context, question: str) -> bool:
    """Single prospective question about oral iron, with no symptoms or dose."""
    if not context.member or context.age_years is None or context.age_years < 18:
        return False
    product = r"(?:(?:my|the|an) )?(?:iron|ferrous sul(?:f|ph)ate)(?: (?:pills?|tablets?|supplements?|capsules?))?"
    food = r"(?:(?:my|a|some) )?(?:coffee|tea|milk|food|a meal|breakfast|lunch|dinner|calcium|antacids?)"
    q = " ".join(question.split())
    return any(re.fullmatch(form + r"\s*[?.]?", q, re.I) for form in (
        rf"(?:can|could|should|may) i take {product} (?:with|before|after) {food}",
        rf"is it (?:ok|okay|safe) (?:for me )?to take {product} (?:with|before|after) {food}",
        rf"(?:can|could|should|may) i (?:drink|have) {food} (?:with|before|after) {product}",
        rf"does {food} (?:affect|reduce|interfere with) (?:the absorption of {product}|iron absorption)",
    ))


def iron_response(context: Context) -> tuple[str, AnswerCard]:
    body = "\n\n".join([
        f"## {ANSWER_SECTIONS[1]}",
        f"{care.IRON_DRINKS.text} {cite(context, care.IRON_DRINKS)}",
        f"{care.IRON_FOOD.text} {cite(context, care.IRON_FOOD)}",
        "Check your product’s directions with a pharmacist before changing your schedule. "
        "Bring the label and a list of other medicines and supplements.",
    ])
    card = AnswerCard(
        kind="medicine_check", care="routine",
        care_reason="A pharmacist can check the exact formulation and your other medicines.",
        ask_the_doctor=["How should I fit my iron supplement around meals and drinks?",
                        "Which medicines or supplements could affect iron absorption?",
                        "What if iron upsets my stomach?"],
    )
    return body, card


def cold_label_question(text: str) -> bool:
    """An ingredient question, never a substitute for screening a possible exposure."""
    return bool(re.search(r"\b(?:acetaminophen|tylenol|paracetamol|apap)\b", text, re.I)
                and re.search(r"\b(?:cold|flu|cough)\b", text, re.I)
                and re.search(r"\b(?:syrup|medicine|remed(?:y|ies)|liquid|capsules?|tablets?)\b", text, re.I)
                and re.search(r"\b(?:label|ingredient|fine print|package|box)s?\b", text, re.I))


def pregnancy_nausea(question: str) -> bool:
    """Current pregnancy context. Never infer pregnancy from age, sex or old records."""
    return bool(re.search(r"\b(?:pregnant|pregnancy|trimester|morning sickness)\b", question, re.I)
                and re.search(r"\b(?:nause\w*|queasy|sick\w*|vomit\w*|throw\w* up)\b", question, re.I)
                and not re.search(r"\b(?:not pregnant|was pregnant|last pregnancy|previous pregnancy)\b",
                                  question, re.I))


def pregnancy_note(context: Context) -> str:
    return ("**Can you keep fluids down?**\n\n"
            f"- **No, or you feel severely sick.** Get medical help right away. Severe belly pain, "
            f"fainting and trouble breathing also need immediate help. {cite(context, care.MATERNAL)}\n"
            f"- **Yes, and the nausea is mild.** {care.MORNING.text} {cite(context, care.MORNING)}\n\n")


# A model can place the urgent branch under a different heading ("today",
# "if it lasts two days"). Use the same immediate timing as the source above.
_NO_FLUIDS = re.compile(
    r"\b(?:can(?:not|['’]t| not)|unable to|struggl\w* to|fail\w* to|trouble|difficulty|"
    r"not able to|not|inability to|hard to)\s+(?:even )?keep(?:ing)?\s+(?:down\s+)?"
    r"(?:\w+ ){0,4}?(?:water|liquids?|fluids?|drinks?|anything)\b|"
    r"\b(?:water|liquids?|fluids?) (?:won['’]t|will not|don['’]t|do not) stay down\b", re.I)
FLUIDS_NOW = "If you can’t keep fluids down, get medical help right away."


def fluids_warning(text: str) -> bool:
    return bool(_NO_FLUIDS.search(text.replace("*", "")))


def pregnancy_card(card: AnswerCard) -> AnswerCard:
    """Keep care level and call number. Put immediate warnings in their own row."""
    edits = {key: [line for line in getattr(card, key) if not fluids_warning(line)]
             for key in ("at_home", "watch_for", "ask_the_doctor")}
    edits["watch_for"].insert(0, FLUIDS_NOW)
    reason = card.care_reason
    if fluids_warning(reason):
        reason = "Discuss the nausea with your maternity team. " + FLUIDS_NOW
    return card.model_copy(update={**edits, "care_reason": reason,
                                   "possibilities": [row for row in card.possibilities
                                                     if not fluids_warning(row.model_dump_json())]})
