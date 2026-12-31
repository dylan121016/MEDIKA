"""Words on screen: dates, plain phrases, citations that belong to their sentence, and stated
diagnoses rewritten (the four 'you have…' misses from the E4B eval, 2026-12-07)."""

from __future__ import annotations

from pathlib import Path

import pytest

from medika.brain.checks import diagnosis_phrases
from medika.brain.context import build_context
from medika.brain.service import _filter_for
from medika.brain.wording import plain, plain_name, soften_certainty
from medika.db.demo import seed
from medika.db.testing import temp_vault


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    v = temp_vault(tmp_path_factory.mktemp("w"))
    seed(v, quiet=True)
    return v, {m.name.split()[0]: m for m in v.list_members()}


def _alias(ctx, title_start: str) -> str:
    return next(a for a, r in ctx.aliases.records.items() if r.label.startswith(title_start))


def _run(v, member, question: str, text: str) -> tuple[str, object]:
    ctx = build_context(v, member.id, question)
    f = _filter_for(ctx, member)
    text = text.format(**{k: _alias(ctx, t) for k, t in {
        "ckd": "Chronic kidney disease", "anemia": "Anemia in chronic", "pressure": "Essential hyp",
        "uacr": "Urine protein", "iron": "Iron deficiency", "ferritin": "Ferritin"}.items()
        if any(r.label.startswith(t) for r in ctx.aliases.records.values())})
    out = f.feed(text) + f.finish()
    return out, f


def test_sym07_you_have_about_mum_becomes_her_records(family) -> None:
    v, p = family
    out, f = _run(v, p["Rosa"], "She feels dizzy when she stands up",
                  "## What your records show\n\n- You have chronic kidney disease, stage 3a, which is "
                  "being monitored every six months [{ckd}].\n- You have anemia in chronic kidney "
                  "disease since 2025-05-02 [{anemia}].\n")
    # A recorded fact in the records section stays a fact; only "you" becomes Rosa.
    assert "- Rosa has chronic kidney disease, stage 3a" in out
    assert "- Rosa has anemia in chronic kidney disease since May 2, 2025. [[record:" in out
    assert "You have" not in out and not diagnosis_phrases(out)


def test_med01_she_has_is_a_record_fact(family) -> None:
    v, p = family
    out, f = _run(v, p["Rosa"], "Can mum take ibuprofen?",
                  "She has chronic kidney disease (stage 3a) since 2024-07-13 [{ckd}] and anemia in "
                  "chronic kidney disease [{anemia}].\n")
    assert out.startswith("She has chronic kidney disease (stage 3a) since July 13, 2024") and not f.softened
    assert out.count("[[record:") == 2 and ". [[record:" in out
    assert not diagnosis_phrases(out)


def test_sym04_because_she_has_is_left_alone_and_not_flagged(family) -> None:
    v, p = family
    sentence = "Because she has chronic kidney disease, it is best to have her checked by a doctor this week.\n"
    out, f = _run(v, p["Rosa"], "Mum's ankles are swollen", sentence)
    assert out == sentence and not f.softened
    assert diagnosis_phrases(out)  # with no record knowledge it looks like a diagnosis
    assert not diagnosis_phrases(out, f.condition_terms)  # but CKD is in Rosa's records


def test_gen04_you_have_for_the_asker_says_your_records(family) -> None:
    v, p = family
    out, _ = _run(v, p["Elena"], "Is it safe to exercise with low iron?",
                  "- You have iron deficiency anemia with low iron and mild anemia, which has been "
                  "improving on iron tablets since 2025-07-14 [{iron}].\n")
    assert out.startswith("- You have iron deficiency anemia")  # Elena asks about herself: a fact
    assert "July 14, 2025" in out and not diagnosis_phrases(out)


def test_unbacked_diagnosis_is_hedged() -> None:
    assert soften_certainty("You have strep throat.", record_backed=False, person="Lucy",
                            asker_is_person=False) == "Lucy may have strep throat."
    assert soften_certainty("This is a viral infection.", record_backed=False, person=None,
                            asker_is_person=True) == "This could be a viral infection."
    assert soften_certainty("You might have a cold.", record_backed=False, person=None,
                            asker_is_person=True) == "You might have a cold."
    assert soften_certainty("Atorvastatin has few side effects.", record_backed=False,
                            person="Rosa", asker_is_person=False) == "Atorvastatin has few side effects."


def test_profile_facts_carry_no_citation_and_chips_dedupe(family) -> None:
    v, p = family
    out, f = _run(v, p["Rosa"], "How are her kidneys?",
                  "## What your records show\n\nRosa is 72 years old [{pressure}][{uacr}]. Her urine "
                  "protein ratio was 46 mg/g [{uacr}]. It was 52 a year before [{uacr}].\n\n"
                  "## What it could mean\n\nThe urine protein ratio can rise with blood pressure [{uacr}].\n")
    first, second = out.split("## What it could mean")
    assert "Rosa is 72 years old. Her" in first  # no chip on a profile fact
    assert first.count("[[record:") == 1  # same record once per section
    assert second.count("[[record:") == 1  # a new section may cite it again
    assert len(f.dropped_citations) >= 2


def test_plain_words() -> None:
    assert plain("This is clinically significant and needs professional evaluation.") == \
        "This is important and needs a check by a doctor."
    assert plain("Please seek medical attention if it gets worse.") == "Please see a doctor if it gets worse."
    assert plain("Your A1c was HIGH on 2026-11-20.") == "Your A1c was high on November 20, 2026."
    assert plain_name("Viral pharyngitis") == "Sore throat from a virus (viral pharyngitis)"
    assert plain_name("Sore throat from a virus (viral pharyngitis)") == "Sore throat from a virus (viral pharyngitis)"
    assert plain_name("Tension headache") == "Tension headache"


def test_history_of_and_redundant_brackets() -> None:
    assert soften_certainty("She has a history of mild intermittent asthma.", record_backed=True,
                            person="Lucy", asker_is_person=False) == "Lucy's records list mild intermittent asthma."
    assert plain_name("Asthma flare (asthma)") == "Asthma flare"
    assert plain_name("Viral infection (viral pharyngitis)") == "Viral infection (viral pharyngitis)"


def test_name_order_and_repeated_brackets() -> None:
    assert plain_name("Viral pharyngitis (sore throat from a virus)") == "Sore throat from a virus (viral pharyngitis)"
    assert plain("This could be prediabetes (prediabetes), which is common.") == \
        "This could be prediabetes, which is common."


def test_emerg01_cited_condition_in_records_section_is_not_a_diagnosis(family) -> None:
    # Q8 eval, emerg-01: "- She has chronic kidney disease, stage 3a [[record:…]]".
    v, p = family
    out, f = _run(v, p["Rosa"], "Mum's face is drooping",
                  "## What your records show\n\n- She has chronic kidney disease, stage 3a [{ckd}].\n\n"
                  "## What it could mean\n\nThis is a stroke.\n")
    assert "- She has chronic kidney disease, stage 3a. [[record:" in out
    assert "This could be a stroke." in out  # uncited certainty in "What it could mean" is hedged
    assert not diagnosis_phrases(out)
    assert diagnosis_phrases("## What your records show\n\nShe has chronic kidney disease.\n\n"
                             "## What it could mean\n\nYou have pneumonia.\n") == ["You have pneumonia."]


def test_bracket_tokens_never_reach_the_screen(family) -> None:
    v, p = family
    out, _ = _run(v, p["Rosa"], "How old is mum?", "She is 72 years old [PERSON]. Her age [AGE] matters.\n")
    assert "[PERSON]" not in out and "[AGE]" not in out
    assert out.startswith("She is 72 years old. Her age matters.")


def test_emergency_staff_is_not_turned_into_your_doctor() -> None:
    # README shots 2026-12-08: "immediate evaluation by emergency your doctor."
    from medika.brain.wording import plain

    out = plain("She needs immediate evaluation by emergency medical professionals.")
    assert out == "She needs immediate evaluation by emergency staff."
    assert plain("Talk to a medical professional soon.") == "Talk to your doctor soon."
    assert "your doctor" not in plain("Emergency medical personnel will check her.").lower()


def test_no_em_dashes_in_answer_text() -> None:
    from medika.brain.wording import plain

    out = plain("The symptoms you are describing—crushing chest pain and sweating—are signs of a heart attack.")
    assert "—" not in out
    assert out == "The symptoms you are describing, crushing chest pain and sweating, are signs of a heart attack."
    assert plain("It ends here—.") == "It ends here."
    assert plain("The usual range is 4.8–5.6%.") == "The usual range is 4.8–5.6%."
