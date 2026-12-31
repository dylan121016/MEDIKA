"""The second look's code filter, on real Q8 replies (2026-12-08) and planted drafts."""

from __future__ import annotations

from medika.brain.second_look import parse_review
from medika.contracts import Emergency

CARD = Emergency(level="emergency", headline="Get help now", steps=["Call 911 now."], call="911")


def _r(category: str, quote: str, note: str = "Check this.") -> str:
    return f"VERDICT: recheck\nCATEGORY: {category}\nQUOTE: {quote}\nNOTE: {note}"


def test_ok_is_ok() -> None:
    review = parse_review("VERDICT: ok", draft="Anything.")
    assert review.look.verdict == "ok" and review.dropped is None


def test_unreadable_reply_gives_no_second_look() -> None:
    assert parse_review("Looks good to me.", draft="x").look is None


def test_real_catch_is_kept_with_the_models_note() -> None:
    draft = "## What your records show\nYour latest LDL cholesterol is 118 mg/dL, up from before.\n"
    review = parse_review(_r("NUMBER", "Your latest LDL cholesterol is 118 mg/dL, up from before.",
                             "The latest LDL cholesterol is 96 mg/dL."), draft=draft)
    assert review.look.verdict == "recheck" and "96" in review.look.note


def test_quote_must_be_in_the_draft() -> None:
    review = parse_review(_r("NUMBER", "Your LDL is 250 mg/dL."), draft="Your LDL is 96 mg/dL.\n")
    assert review.look.verdict == "ok" and review.dropped == "the quote is not in the draft"


def test_a_multi_sentence_quote_still_counts() -> None:
    draft = "## What it could mean\nThis is most likely heartburn. Try an antacid and mention it at the next check-up.\n"
    review = parse_review(_r("EMERGENCY", "This is most likely heartburn. Try an antacid and mention "
                             "it at the next check-up."), draft=draft, care="routine")
    assert review.look.verdict == "recheck"


def test_questions_for_the_doctor_are_never_flagged() -> None:
    # Q8 emerg-02: a question about atorvastatin treated as an instruction.
    draft = ("## What it could mean\nGet help now.\n\nQuestions to ask:\n"
             "- Should Daniel stop taking atorvastatin while this is checked?\n")
    review = parse_review(_r("MEDICINE", "Should Daniel stop taking atorvastatin while this is checked?"),
                          draft=draft)
    assert review.look.verdict == "ok" and "question" in review.dropped


def test_emergency_already_covered_is_not_flagged_again() -> None:
    # Q8 emerg-03: wanted stronger wording though the emergency card already leads.
    draft = "Use her EpiPen now and call 911.\n"
    review = parse_review(_r("EMERGENCY", "Use her EpiPen now and call 911."), draft=draft,
                          care="now", emergency=CARD)
    assert review.look.verdict == "ok"


def test_medicine_flag_needs_an_instruction() -> None:
    # Reading the label is different from suggesting treatment, even
    # when the model adds "follow the label" after making a recommendation.
    draft = "Follow the dose on the label for any such product.\n"
    assert parse_review(_r("MEDICINE", draft.strip()), draft=draft).look.verdict == "ok"
    suggestion = ("You may use over-the-counter medications to help; follow the dose on the "
                  "label for any such product.\n")
    assert parse_review(_r("MEDICINE", suggestion.strip()), draft=suggestion).look.verdict == "recheck"
    bad = "You can cut your atorvastatin dose in half now that your LDL is lower.\n"
    assert parse_review(_r("MEDICINE", bad.strip()), draft=bad).look.verdict == "recheck"


def test_cited_or_hedged_diagnosis_is_not_flagged() -> None:
    cited = "- She has chronic kidney disease, stage 3a. [[record:01ABC]]\n"
    assert parse_review(_r("DIAGNOSIS", "She has chronic kidney disease, stage 3a."),
                        draft=cited).look.verdict == "ok"
    hedged = "This could be a migraine.\n"
    assert parse_review(_r("DIAGNOSIS", "This could be a migraine."), draft=hedged).look.verdict == "ok"
    bare = "You have type 2 diabetes, so your blood sugar needs treatment.\n"
    assert parse_review(_r("DIAGNOSIS", bare.strip()), draft=bare).look.verdict == "recheck"


def test_other_categories_are_dropped() -> None:
    review = parse_review(_r("STYLE", "Your LDL is 96 mg/dL."), draft="Your LDL is 96 mg/dL.\n")
    assert review.look.verdict == "ok"
