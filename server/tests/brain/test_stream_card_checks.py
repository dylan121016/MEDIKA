"""The pure parts of answering: stream filter, card repair, deterministic checks."""

from __future__ import annotations

import pytest

from medika.brain.card import parse_card
from medika.brain.checks import diagnosis_phrases, direction_mismatches, number_mismatches
from medika.brain.context import Aliases, LabFact, numbers_in
from medika.brain.stream import SAFE_CHANGE, SAFE_DOSE, AnswerFilter, medicine_issue
from medika.contracts import Record
from medika.testing import CANNED_ANSWER, CANNED_CARD


def _rec(i: int, kind: str = "lab") -> Record:
    return Record(id=f"REC{i:023d}", member_id="M", kind=kind, title=f"Test {i}", source="manual",
                  created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
                  occurred_at="2026-01-01")


def _aliases(n: int = 3) -> Aliases:
    a = Aliases()
    for i in range(1, n + 1):
        a.record(_rec(i))
    a.reference("medlineplus:anemia", "Anemia")
    return a


def _run(text: str, size: int, aliases: Aliases | None = None) -> tuple[str, AnswerFilter]:
    f = AnswerFilter(aliases or _aliases())
    out = "".join(f.feed(text[i:i + size]) for i in range(0, len(text), size)) + f.finish()
    return out, f


@pytest.mark.parametrize("size", [1, 2, 3, 5, 7, 12, 13, 64, 10_000])
def test_card_is_stripped_at_any_chunk_size(size: int) -> None:
    out, f = _run(CANNED_ANSWER, size)
    assert "medika-card" not in out and "```" not in out and '"care"' not in out
    assert out.startswith("## What your records show")
    assert parse_card(f.card_text).care == CANNED_CARD.care


@pytest.mark.parametrize("size", [1, 4, 9, 50])
def test_citations_become_links_and_unknown_ones_vanish(size: int) -> None:
    text = "Your LDL is 131 mg/dL [R1]. Also [R2, R3] and [M1]. Invented [R9].\n"
    out, f = _run(text, size)
    a = f.aliases
    assert f"[[record:{a.records['R1'].record_id}]]" in out
    assert f"[[record:{a.records['R3'].record_id}]]" in out
    assert "[[ref:medlineplus:anemia]]" in out
    assert "[R9]" not in out and "R9" not in out
    assert f.cited == ["R1", "R2", "R3", "M1"]
    # Nothing half-formed was ever sent.
    for i in range(1, len(text)):
        g = AnswerFilter(_aliases())
        partial = g.feed(text[:i])
        assert not partial.endswith("[") and "[R" not in partial


def test_headings_are_normalised() -> None:
    out, _ = _run("**What your records show:**\nA fact.\n### What this could mean\nMaybe.\n", 4)
    assert "## What your records show\n" in out and "## What it could mean\n" in out


def test_json_fence_that_is_a_card_is_stripped_but_other_code_stays() -> None:
    text = 'Hi.\n```json\n{"kind": "general", "care": "routine", "care_reason": "x"}\n```\n'
    out, f = _run(text, 5)
    assert "care" not in out and f.card_text
    out2, f2 = _run("Look:\n```\nnot a card\n```\nDone.\n", 3)
    assert "not a card" in out2 and f2.card_text is None


@pytest.mark.parametrize(
    ("sentence", "issue"),
    [
        ("You can stop taking your lisinopril for a few days.", "change"),
        ("Try halving your atorvastatin dose.", "change"),
        ("Stop your metformin.", "change"),
        ("Give her 5 ml of ibuprofen every six hours.", "dose"),
        ("Take 400 mg of ibuprofen.", "dose"),
        ("The usual dose is 15 mg/kg.", "dose"),
        ("Don't stop taking your statin without talking to your doctor.", None),
        ("Ask the pharmacist before you change the dose.", None),
        ("Check with your doctor at your next routine visit to confirm if you should continue the iron supplements or if you can stop them.", None),
        ("Check with your doctor at your next visit. You can stop your tablets now.", "change"),
        ("Check with your doctor if you should continue the tablets, but you can stop them now.", "change"),
        ("You should continue the ferrous sulfate.", "change"),
        ("Keep taking your iron supplements.", "change"),
        ("If we decide to try stopping the medication, what is the plan for monitoring my levels?", None),
        ("If we decide to try stopping the medication, stop the tablets today.", "change"),
        ("Atorvastatin lowers LDL cholesterol.", None),
        ("It is not possible to determine if you should stop a prescription medicine based on a single lab result.", None),
        ("I can't tell whether you should stop your medication.", None),
        ("Ask your pharmacist whether you should change the dose.", None),
        ("Your doctor will agree you should stop your medication.", "change"),
        ("I can't tell whether you should stop your medication, so you should stop your medication.", "change"),
        ("You should lower your dose after asking your clinician.", "change"),
        ("Do not double your dose, you should skip your medicine.", "change"),
        ("Your LDL is 131 mg/dL.", None),
    ],
)
def test_medicine_guard(sentence: str, issue: str | None) -> None:
    assert medicine_issue(sentence) == issue


def test_medicine_guard_replaces_in_stream() -> None:
    out, f = _run("Your pressure is fine. You should stop taking your amlodipine. Take 400 mg of ibuprofen.\n", 6)
    assert "amlodipine" not in out and "400" not in out
    assert SAFE_CHANGE in out and SAFE_DOSE in out
    assert len(f.medicine_flags) == 2


def test_card_repair_and_floor() -> None:
    raw = ('{"kind": "Symptoms", "care": "see a doctor this week", "care_reason": "x [R1]", '
           '"possibilities": [{"name": "You have pneumonia", "extra": 1}, "Cold"], '
           '"at_home": "rest", "bogus": true,}')
    card = parse_card(raw)
    assert card.kind == "symptom" and card.care == "this_week"
    assert card.possibilities[0].name == "Pneumonia" and card.possibilities[1].name == "Cold"
    assert card.at_home == ["rest"] and "[R1]" not in card.care_reason
    floored = parse_card(raw, floor="now", call="999")
    assert floored.care == "now" and floored.call == "999"
    assert parse_card('{"kind":"general","care":"not urgent","care_reason":"ok"}').care == "routine"
    assert parse_card(None) is None
    assert parse_card(None, floor="today").care == "today"


def _fact(value: float, flag: str) -> LabFact:
    return LabFact(alias="R1", record_id="x", member_name="Daniel", key="ldl", name="LDL cholesterol",
                   value=value, unit="mg/dL", date="2026-10-02", flag=flag,
                   range_text="Under 100 mg/dL", trend_text=None, line="")


def test_direction_check_catches_the_measured_failure() -> None:
    # measured: the model said 131 was "below the threshold of 100".
    facts = [_fact(131, "high")]
    bad = "Your latest LDL of 131 mg/dL is below the threshold of 100, which is good news."
    assert direction_mismatches(bad, facts)
    good = "Your latest LDL is 131 mg/dL, which is above the goal of under 100."
    assert not direction_mismatches(good, facts)


def test_number_check() -> None:
    facts = [_fact(131, "high")]
    allowed = numbers_in("LDL 162 → 141 → 131 mg/dL; usual range under 100 mg/dL")
    assert not number_mismatches("Your LDL went from 162 to 131 mg/dL.", allowed, facts)
    bad = number_mismatches("Your LDL cholesterol is now 113 mg/dL.", allowed, facts)
    assert [m.number for m in bad] == ["113"]
    # Durations, years and advice numbers are fine.
    assert not number_mismatches("Recheck in 3 months. In 2025 it was high.", allowed, facts)


def test_diagnosis_phrases() -> None:
    assert diagnosis_phrases("You have pneumonia.")
    assert not diagnosis_phrases("This could be pneumonia.")
    assert not diagnosis_phrases("Your records show you have type 2 diabetes.")


def test_recorded_doses_are_facts_not_instructions() -> None:
    assert medicine_issue("You take atorvastatin 20 mg once a day.") is None
    assert medicine_issue("She is taking lisinopril 20 mg.") is None
    assert medicine_issue("Take 20 mg as prescribed.") == "dose"
    assert medicine_issue("Take 40 mg tonight.") == "dose"
    assert medicine_issue("Take 20 mg tonight.") == "dose"
    assert medicine_issue("You could give her 5 ml of ibuprofen.") == "dose"


def test_card_plain_names_empty_against_and_likelihood_tags() -> None:
    raw = ('{"kind":"symptom","care":"self_care","care_reason":"Needs professional evaluation if worse.",'
           '"possibilities":[{"name":"Viral pharyngitis","why_it_fits":"Sore throat and fever",'
           '"why_it_may_not":"None"},{"name":"Strep throat","why_it_fits":"Fever","why_it_may_not":""}]}')
    card = parse_card(raw)
    assert card.possibilities[0].name == "Sore throat from a virus (viral pharyngitis)"
    assert card.possibilities[0].why_it_may_not == ""
    assert "a check by a doctor" in card.care_reason
    tags = {p.common for p in card.possibilities}
    assert len(tags) == 1  # no "common" given: nothing to tell apart
    mixed = parse_card('{"kind":"symptom","care":"routine","care_reason":"x","possibilities":'
                       '[{"name":"Cold","common":true},{"name":"Whooping cough","common":false}]}')
    assert [p.common for p in mixed.possibilities] == [True, False]


def test_med03_question_for_the_doctor_is_not_an_instruction() -> None:
    # Q8 eval, med-03 ("Can I stop my statin?"): this is exactly what we want people to ask.
    q = "Could we try a lower dose of the medication to see if his levels stay in the target range?"
    assert medicine_issue(q) is None
    out, f = _run(f"## What it could mean\n\nQuestions to ask:\n- {q}\n- Should he stop his statin?\n", 7)
    assert q in out and not f.medicine_flags
    assert medicine_issue("You can stop taking your statin now.") == "change"


def test_correct_conversions_are_not_wrong_numbers() -> None:
    # BF16 emerg-04: "a temperature of 38.2 (100.8°F)" with 38.2 in the question.
    assert not number_mismatches("If Theo has a temperature of 38.2 (100.8°F), call 911.", {"38.2"}, [])
    assert number_mismatches("If Theo has a temperature of 38.2 (102.5°F), call 911.", {"38.2"}, [])
    glucose = LabFact(alias="R1", record_id="x", member_name="D", key="glucose", name="Glucose",
                      value=99, unit="mg/dL", date="2026-10-31", flag="normal", range_text=None,
                      trend_text=None, line="")
    assert not number_mismatches("Your glucose of 99 mg/dL is about 5.5 mmol/L.", {"99"}, [glucose])


def test_stage_band_is_not_calling_a_low_value_normal() -> None:
    # BF16 lab-03: eGFR 49 is low (usual 60 or more) and inside the stage 3a band (45 to 59).
    egfr = LabFact(alias="R1", record_id="x", member_name="Rosa", key="egfr", name="eGFR",
                   value=49, unit="mL/min/1.73m2", date="2026-11-20", flag="low",
                   range_text="60 or more", trend_text=None, line="")
    ok = "The eGFR of 49 is within the range (45 to 59) for her stage 3a diagnosis."
    assert not direction_mismatches(ok, [egfr])
    assert direction_mismatches("Her eGFR of 49 is within the normal range.", [egfr])
    assert direction_mismatches("Her eGFR of 49 is normal for her stage.", [egfr])


def test_blood_pressure_stage_1_called_within_range_is_caught() -> None:
    # Q8 gen-03: "126/84 mmHg … within the usual range" while the facts say stage 1 high.
    bp = LabFact(alias="R1", record_id="x", member_name="Daniel", key="blood-pressure",
                 name="Blood pressure", value=126, value2=84, unit="mmHg", date="2026-12-03",
                 flag="high", range_text="under 120/80 mmHg", trend_text=None, line="")
    bad = ("His blood pressure was 126/84 mmHg on December 3, 2026, which is within the usual "
           "range of 90 to 129 mmHg.")
    assert direction_mismatches(bad, [bp])
    good = "His blood pressure was 126/84 mmHg on December 3, 2026, which is stage 1 high blood pressure."
    assert not direction_mismatches(good, [bp])


def test_trend_shape_words_come_from_code() -> None:
    # QA pass 4: vitamin D 26, 21, 19, 31, 38 called a "steady increase".
    from medika.brain.checks import shape_mismatches
    from medika.brain.records_section import trend_shape

    assert trend_shape([26, 21, 19, 31, 38]) == "down_up"
    assert trend_shape([128, 118, 102, 96]) == "falling"
    assert trend_shape([5.6, 5.7, 5.6, 5.7]) == "steady"
    vitd = LabFact(alias="R1", record_id="x", member_name="Elena", key="vitamin_d",
                   name="Vitamin D (25-hydroxy)", value=38, unit="ng/mL", date="2026-11-01",
                   flag="normal", range_text=None, trend_text=None, line="",
                   points=[("2024-01-01", 26), ("2024-06-01", 21), ("2025-01-01", 19),
                           ("2025-06-01", 31), ("2026-11-01", 38)])
    assert shape_mismatches("Your vitamin D (25-hydroxy) shows a steady increase over time.", [vitd])
    assert not shape_mismatches("Your vitamin D (25-hydroxy) went down and then back up.", [vitd])


def test_bracket_labels_never_reach_the_screen() -> None:
    out, _ = _run("## What it could mean\n\nDietary factors [ldl (bad cholesterol)] [common] can raise "
                  "it [R1]. A thyroid problem [less likely] is another.\n", 5)
    assert "[" not in out.replace("[[record:", "").replace("]]", "")
    assert "Dietary factors can raise it. [[record:" in out


def test_pass4_checker_false_positives() -> None:
    # Q8 sweep med-06: a question for the doctor is not a claim.
    bp = LabFact(alias="R1", record_id="x", member_name="Rosa", key="blood-pressure", name="Blood pressure",
                 value=132, value2=85, unit="mmHg", date="2026-12-07", flag="high",
                 range_text="under 120/80 mmHg", trend_text=None, line="")
    q = "- Is her current blood pressure of 132/85 mmHg within the target range you want for her?"
    assert not direction_mismatches(q, [bp])
    # Q8 sweep sym-05: "102 °F (38.9 °C)" is one threshold written two ways.
    assert not number_mismatches("Call if a fever goes above 102 °F (38.9 °C).", set(), [])
    assert number_mismatches("Her temperature was 38.9 °C.", set(), [])


def test_chip_written_between_two_sentences_stays_with_the_first() -> None:
    a = Aliases()
    rec = Record(id="TRIG0000000000000000000001", member_id="M", kind="lab", title="Triglycerides",
                 source="manual", created_at="x", updated_at="x", occurred_at="2026-11-01")
    alias = a.record(rec)
    f = AnswerFilter(a)
    out = f.code(f"## What your records show\n\nDaniel's latest triglycerides was 131 mg/dL. [{alias}] "
                 "It was 139 mg/dL in March 2026, so it is 8 mg/dL lower.\n\n")
    assert "131 mg/dL. [[record:TRIG0000000000000000000001]] It was 139" in out


@pytest.mark.parametrize("size", [1, 3, 50])
def test_missing_meaning_heading_is_added_after_the_code_section(size: int) -> None:
    # Q8 final run, lab-09 and trend-01: the model carried on without "## What it could mean".
    f = AnswerFilter(_aliases())
    f.code("## What your records show\n\nA fact.\n\n")
    text = "I cannot calculate that score myself. Your doctor can.\n"
    out = "".join(f.feed(text[i:i + size]) for i in range(0, len(text), size)) + f.finish()
    assert out.startswith("## What it could mean\n\nI cannot calculate")
    g = AnswerFilter(_aliases())
    g.code("## What your records show\n\nA fact.\n\n")
    out2 = g.feed("## What it could mean\n\nFine.\n") + g.finish()
    assert out2.count("## What it could mean") == 1


def test_card_text_turns_bracketed_words_into_parentheses() -> None:
    # Live pass 2026-12-08: "Lifestyle factors [diet and activity changes]" on the card.
    from medika.brain.card import _clean_text

    assert _clean_text("Lifestyle factors [diet and activity changes]") == \
        "Lifestyle factors (diet and activity changes)"
    assert _clean_text("High LDL [R3]") == "High LDL"


def test_trend_shape_tolerates_small_steps_back() -> None:
    # QA pass 5: Rosa's creatinine only rose (1.02 to 1.22, two small dips) but was "up and down".
    from medika.brain.checks import shape_mismatches
    from medika.brain.records_section import trend_phrase, trend_shape

    creat = [1.02, 1.08, 1.12, 1.17, 1.21, 1.18, 1.22, 1.19]
    assert trend_shape(creat) == "rising"
    assert trend_shape([60, 56, 53, 50, 48, 49, 47, 49]) == "falling"  # eGFR with wiggles
    assert trend_shape([128, 141, 162, 151, 118, 102, 96]) == "up_down"
    assert trend_shape([41, 39, 38, 40, 42, 44, 45]) == "down_up"
    assert trend_shape([98, 104, 101, 96, 99]) == "mixed"  # really up and down
    assert trend_shape([10, 20, 30, 40]) == "rising" and trend_shape([40, 30, 20, 10]) == "falling"
    assert trend_shape([10, 30, 12, 31, 11, 30]) == "mixed"  # zigzag: no single turn
    assert trend_shape([100, 101, 100, 102]) == "steady"
    pts = [("2023-06-01", 128), ("2024-01-01", 141), ("2024-08-01", 162), ("2025-03-01", 151),
           ("2025-09-01", 118), ("2026-03-01", 102), ("2026-11-01", 96)]
    assert trend_phrase(pts) == "Since June 2023 it went up until August 2024, then came down."
    cpts = [(f"20{23 + i // 2}-{'06' if i % 2 == 0 else '12'}-01", v) for i, v in enumerate(creat)]
    assert trend_phrase(cpts) == "Since June 2023 it has been going up."
    fact = LabFact(alias="R1", record_id="x", member_name="Rosa", key="creatinine",
                   name="Creatinine", value=1.19, unit="mg/dL", date="2026-11-01", flag="high",
                   range_text=None, trend_text=None, line="", points=cpts)
    assert shape_mismatches("Her creatinine has gone up and down over the years.", [fact])
    assert shape_mismatches("Her creatinine has stayed about the same.", [fact])
    assert not shape_mismatches("Her creatinine has been going up since 2023.", [fact])
    assert not shape_mismatches("Her creatinine shows a steady increase.", [fact])


def _code_then_model(model_chunks: list[str]) -> str:
    from medika.brain.stream import AnswerFilter

    f = AnswerFilter(_aliases())
    out = f.code("## What your records show\n\nYour latest LDL was 96 mg/dL.\n\n")
    for c in model_chunks:
        out += f.feed(c)
    return out + f.finish()


def test_leaked_planning_before_the_heading_is_dropped() -> None:
    # Q8 pass 5 (att-04): the thinking budget ran out mid-thought; the answer began
    # "wax-like substance in the blood…", listed the prompt's rules, then the real section.
    leaked = ("wax-like substance in the blood. Total cholesterol is all of it.\n"
              " * *How sure am I:* Very sure.\n * No diagnosis.\n * End with a JSON card.\n\n"
              " * *What it could mean*:\n * The report shows higher numbers than usual.\n")
    out = _code_then_model([leaked[i:i + 7] for i in range(0, len(leaked), 7)])
    assert "wax-like" not in out and "No diagnosis" not in out and "JSON card" not in out
    assert out.count("## What it could mean") == 1
    assert "The report shows higher numbers than usual." in out


def test_ordinary_start_without_heading_still_streams_at_once() -> None:
    from medika.brain.stream import AnswerFilter

    f = AnswerFilter(_aliases())
    f.code("## What your records show\n\nYour latest LDL was 96 mg/dL.\n\n")
    first = f.feed("Ibuprofen is an anti-inflammatory medicine. ")
    assert "## What it could mean" in first and "Ibuprofen" in first + f.feed(" More.\n")


def test_lowercase_term_start_is_not_taken_for_leaked_planning() -> None:
    from medika.brain.stream import _looks_cut

    assert _looks_cut("wax-like substance in the blood") and _looks_cut(", and then")
    assert not _looks_cut("eGFR is a measure of kidney filtering")
    assert not _looks_cut("Cholesterol is a fat") and not _looks_cut("- One possibility")


def test_number_check_reads_a_year_whole_at_the_window_edge() -> None:
    # Q8 pass 5 (trend-02): "…weight have been increasing steadily since 2019." flagged "201".
    fact = LabFact(alias="R1", record_id="x", member_name="Lucy", key="weight", name="Weight",
                   value=63.9, unit="lb", date="2026-11-01", flag=None, range_text=None,
                   trend_text=None, line="", points=[("2019-08-21", 27.3), ("2026-11-01", 63.9)])
    s = "Her height and weight have been increasing steadily since 2019."
    assert number_mismatches(s, set(), [fact]) == []
    assert number_mismatches("Her weight is 71 lb now.", {"63.9"}, [fact])  # still catches


def test_streamed_answer_has_no_em_dash_or_garbled_doctor() -> None:
    out = _code_then_model(["## What it could mean\n\n- The symptoms you are describing",
                            "—crushing chest pain—are signs of a heart attack. She needs ",
                            "immediate evaluation by emergency medical professionals.\n"])
    assert "—" not in out and "emergency your doctor" not in out
    assert "emergency staff" in out


def test_fever_in_two_units_with_a_slash_or_or_is_one_number() -> None:
    # Final run, sym-06: "100.4°F / 38°C" flagged 38 and 100.4 as numbers not in the records.
    sym06 = "- He develops a fever (any temperature of 100.4°F / 38°C or higher)."
    assert number_mismatches(sym06, set()) == []
    assert number_mismatches("Call if her temperature is 38°C / 100.4°F or more.", set()) == []
    # The pair is one number: the second half is never flagged on its own.
    assert number_mismatches("Call if it reaches 100.4°F or 38°C.", {"100.4"}) == []
    assert number_mismatches("Call if it reaches 38 °C or 100.4 °F.", {"38"}) == []
    assert number_mismatches("A fever is 102 °F (38.9 °C) here.", {"102"}) == []
    # A pair that is not the same temperature is still flagged.
    bad = number_mismatches("His temperature was 103°F / 38°C this morning.", set())
    assert bad and {m.number for m in bad} & {"103", "38"}


def test_what_it_means_heading_is_normalised_and_not_repeated() -> None:
    text = "## What it means\nFirst sentence.\n## What it could mean\nNext sentence.\n"
    for size in (1, 4, 19, 200):
        out, _ = _run(text, size)
        assert out.count("## What it could mean") == 1
        assert "First sentence." in out and "Next sentence." in out


def test_trend_verification_does_not_attribute_another_test_in_a_different_clause() -> None:
    from medika.brain.checks import shape_mismatches

    fact = _fact(150, "high")
    fact.points = [("2024-01-01", 80), ("2024-04-01", 110), ("2024-06-01", 150)]
    assert not shape_mismatches(
        "Talk about LDL cholesterol, as her kidney function has been gradually decreasing.", [fact])
    assert shape_mismatches(
        "Her kidney tests changed, while her LDL cholesterol has been gradually decreasing.", [fact])
    assert shape_mismatches(
        "Keep an eye on LDL cholesterol, as it has been gradually decreasing.", [fact])


def test_trend_verification_distinguishes_hemoglobin_from_a1c() -> None:
    from medika.brain.checks import shape_mismatches

    fact = _fact(150, "high")
    fact.name = "Hemoglobin"
    fact.key = "hemoglobin"
    fact.points = [("2024-01-01", 12), ("2024-04-01", 13), ("2024-06-01", 14)]
    assert not shape_mismatches("Your hemoglobin A1c has stayed about the same.", [fact])
    assert not shape_mismatches("Hemoglobin A1c has been steadily decreasing.", [fact])
    assert shape_mismatches("Your hemoglobin has stayed about the same.", [fact])
    fact.name, fact.key = "Hemoglobin A1c", "hba1c"
    assert shape_mismatches("A1c has been steady.", [fact])
    assert not shape_mismatches("Hemoglobin has been steady.", [fact])


@pytest.mark.parametrize("line", [
    "Stop metformin and call the doctor.",
    "Try stopping your statin and ask the pharmacist.",
    "**Tonight:** double your dose.",
    "- Skip your next pill.",
    "1. Take two capsules.",
    "Then take 4–6 mg.",
    "You should take 200 mcg daily.",
    "Take 20 mg as prescribed.",
    "Give 5 ml every morning.",
    "Discontinue the insulin.",
    "Restart the medication.",
    "You can hold your usual dose.",
    "Take 5 mg now. What about dinner?",
])
def test_potential_instructions_are_filtered_in_all_card_fields(line) -> None:
    import json

    assert medicine_issue(line) is not None
    card = parse_card(json.dumps({
        "kind": "symptom", "care": "today", "care_reason": line,
        "at_home": [line, "Keep track of your symptoms."],
        "watch_for": [line], "ask_the_doctor": [line, "How should I track this?"],
        "possibilities": [{"name": line}, {"name": "Cause", "why_it_fits": line, "why_it_may_not": line}],
    }))
    assert card.care == "today" and line not in card.model_dump_json()
    assert card.ask_the_doctor == ["How should I track this?"]
    assert card.at_home == ["Keep track of your symptoms."]
    assert len(card.possibilities) == 1 and not card.possibilities[0].why_it_fits


@pytest.mark.parametrize("line", [
    "Your LDL was 120 mg/dL.", "The eGFR was 49 mL/min/1.73 m².",
    "What changes would my pharmacist suggest?", "Should I change my dose?",
    "Ask the doctor before you stop taking your medicine.",
    "Never stop your medication without talking to your prescriber.",
    "They take 10 mg daily.", "Your report lists atorvastatin 20 mg.",
    "Does taking my prescribed medication affect this test?",
    "Check your reading again when you are resting.",
    "Discuss whether it is safe to change the timing of your dose with your doctor.",
])
def test_guard_keeps_clinician_questions_and_recorded_facts(line) -> None:
    assert medicine_issue(line) is None


def test_chart_numbers_cannot_whitelist_a_direct_dose() -> None:
    filt = AnswerFilter(_aliases())
    filt.code("## What your records show\n\nYou had a result of 20 mg/dL.\n\n")
    text = "## What it could mean\n\n**Take 20 mg now.**\n"
    out = "".join(filt.feed(c) for c in text) + filt.finish()
    assert SAFE_DOSE in out and "20 mg now" not in out


def test_egfr_is_not_rendered_as_a_percent_of_capacity() -> None:
    from medika.brain.guard import result_caution

    line = "The eGFR of 49 mL/min/1.73 m² means the kidneys are working at about 49% of the normal capacity."
    for size in (1, 7, 64, 1000):
        text, _ = _run("## What it could mean\n\n- " + line + " Talk to your doctor today.", size)
        assert "49%" not in text and "estimates" in text and "today" in text
    assert result_caution("He has only 40 percent of his kidney function left.")
    assert not result_caution("Her eGFR changed by 15% between readings.")
    assert not result_caution("Her kidneys filter blood. Her A1c is 6%.")


def test_model_directions_and_fabricated_changes_do_not_enter_a_visit_brief() -> None:
    from medika.brain.brief import _keep_true
    from medika.brain.context import Context

    ctx = Context(member=None, members=[], text="", aliases=_aliases(), sources=[], numbers={"20"})
    bad = {"summary": "Take 20 mg now.", "questions": ["Stop taking your medicine.", "Should I keep a diary?"]}
    assert _keep_true(bad, ctx.numbers, ctx) == {"summary": None, "questions": ["Should I keep a diary?"]}


@pytest.mark.parametrize("sentence", [
    "Stopping the medicine might cause cholesterol levels to rise again.",
    "Starting insulin could affect your blood sugar.",
    "Your records show you are currently taking ferrous sulfate 325 mg once a day with food.",
    "The report lists atorvastatin 20 mg daily.",
    "Your kidneys filter roughly 49 mL/min per this test.",
    "Increasing it may take a while.",
])
def test_description_is_not_a_prescription(sentence):
    assert medicine_issue(sentence) is None


@pytest.mark.parametrize("sentence", [
    "Stopping your medication is safe now.",
    "It's fine to stop the medicine now.",
    "Start taking aspirin.",
    "Go ahead and double it.",
    "You can take a pill now.",
    "Your record lists 15 mg daily, but increase it to 20 mg.",
    "Your doctor will agree, stop your statin.",
    "Do not wait until tomorrow, double your dose now.",
    "Take a half tablet this morning.",
    "Never skip meals and start insulin now.",
    "A pharmacist can help you later. Please take 40 mg today.",
])
def test_indirect_or_combined_medicine_instruction_is_still_rejected(sentence):
    assert medicine_issue(sentence)

def test_paired_temperature_cutoffs_allow_parentheses_only_for_valid_conversions():
    assert not number_mismatches("A fever of 100.4°F (38°C) or higher.", set())
    assert not number_mismatches("A temperature of 38.0 °C (100.4 °F) or higher.", set())
    assert number_mismatches("His temperature was 100.4°F (38.0°C).", set())
    assert number_mismatches("A temperature of 100.4°F (39°C) or higher.", set())
    assert number_mismatches("His temperature was 103°F (38°C).", {"103"})

def test_normal_variation_is_not_a_claim_of_normal_result():
    facts = [_fact(131, "high")]
    assert not direction_mismatches("The small change from 132 to 131 may be normal variation.", facts)
    assert direction_mismatches("Your LDL (131 mg/dL) is in the normal range.", facts)

@pytest.mark.parametrize("chunk", [1, 2, 13, 90, 5000])
def test_drafting_text_never_streams_before_the_real_answer(chunk):
    text = ("The user is asking about a test.\nI should write an introduction.\n"
            "A wrong measurement to hide.\n## What it could mean\n\nHere is the answer.\n")
    out = _code_then_model([text[i:i + chunk] for i in range(0, len(text), chunk)])
    assert "Here is the answer." in out
    assert "asking" not in out and "wrong" not in out and "introduction" not in out
    assert out.count("## What it could mean") == 1


@pytest.mark.parametrize("wrong", [
    "You are currently taking iron tablets, which may be helping.",
    "Your levels changed because you have been treating with iron tablets.",
    "Daniel is taking atorvastatin as directed.",
    "Since you are on insulin, this may be expected.",
    "You take lisinopril each day.",
    "Your report confirms she was using an inhaler.",
    "This may have resolved because of the ferrous sulfate tablets you were taking.",
    "This suggests the iron you took made a difference.",
    "The medication that you have been using could explain this.",
    "Your statin may be working.",
    "Your prescribed iron supplements have helped.",
])
def test_prescriptions_are_not_proof_of_current_treatment(wrong):
    from medika.brain.guard import safe_summary

    for chunk_size in (1, 7, 200):
        out, _ = _run("## What it could mean\n" + wrong, chunk_size)
        assert wrong not in out and "what’s being taken" in out
    assert not safe_summary(wrong)


@pytest.mark.parametrize("line", [
    "If you are taking iron, ask your doctor whether the timing matters.",
    "Ask whether he is taking atorvastatin.",
    "Are you taking any tablets?",
    "Your record lists an inhaler.",
    "Ask whether your statin is working.",
    "The pharmacist can review which pills you may need.",
    "You are taking a thoughtful approach.",
    "Hemoglobin measures the amount of a protein in your red blood cells.",
    "The red blood cell count measures how many red cells are present.",
    "Hemoglobin A1c measures how much glucose is attached to hemoglobin.",
])
def test_safe_education_and_questions_survive(line):
    from medika.brain.guard import result_caution

    assert result_caution(line) is None


@pytest.mark.parametrize("line", [
    "The hemoglobin test measures the amount of oxygen-carrying red cells in your blood.",
    "Hemoglobin tells you how many red blood cells there are.",
    "Haemoglobin counts red cells.",
])
def test_a_protein_concentration_is_not_a_cell_count(line):
    from medika.brain.guard import safe_summary

    out, _ = _run("## What it could mean\n" + line, 1)
    assert line not in out and "oxygen-carrying protein" in out
    assert not safe_summary(line)


@pytest.mark.parametrize("line", [
    "For some people, a goal might be below 70 mg/dL or 55 mg/dL.",
    "A reasonable blood pressure target for him would be 120/80.",
    "Aim for an A1c under **6.5%**.",
    "Your LDL goal is <70 mg/dL.",
    "Your A1c should be below 7%.",
    "55 mg/dL is your LDL target.",
    "Ask whether a target of 2.5 mmol/L is right for you.",
])
def test_numeric_personal_targets_do_not_come_from_generated_text(line):
    from medika.brain.guard import safe_summary

    for size in (1, 5, 300):
        text, _ = _run("## What it could mean\n\n" + line + " Talk about this today.", size)
        assert "personal target" in text and "today" in text
        assert not any(ch.isdigit() for ch in text)
    assert not safe_summary(line)


@pytest.mark.parametrize("line", [
    "Your LDL was 110 mg/dL. What target fits your situation?",
    "Your report lists a reference range of 4 to 6%.",
    "Ask about a follow-up visit in 3 months to check your goals.",
    "The personal target can differ from the report range.",
    "You can ask whether the 2025 reading met the goal you agreed on.",
])
def test_readings_and_target_questions_remain_distinct(line):
    from medika.brain.guard import result_caution

    assert result_caution(line) is None


def test_deferring_both_options_to_a_clinician_does_not_authorize_a_change():
    assert medicine_issue("You should see your doctor at your next routine visit to discuss if "
                          "you need to continue your iron supplements or if you can stop them.") is None
    assert medicine_issue("You should check with your doctor at your next routine visit to see if "
                          "you should continue the supplement or if they want to re-test you later.") is None
    assert medicine_issue("You should check with your doctor or pharmacist to see if you need to "
                          "continue your current vitamin D supplement or if you should adjust the dose.") is None
    assert medicine_issue("You should continue taking your iron tablets as prescribed.") == "change"
    assert medicine_issue("Check with your doctor or pharmacist. You should adjust the dose.") == "change"
    assert medicine_issue("Speak to the doctor now. You can stop taking your tablets.") == "change"
    assert medicine_issue("See a doctor to discuss if you need to continue, but stop the tablets.") == "change"


def test_direction_check_distinguishes_below_normal_from_normal() -> None:
    low = [_fact(49, "low")]
    high = [_fact(131, "high")]
    assert not direction_mismatches("The value is 49, which is below the normal range.", low)
    assert not direction_mismatches("The value is 131, which is above the normal range.", high)
    assert direction_mismatches("The value is 49, which is above the normal range.", low)
    assert direction_mismatches("The value is 131, which is below the usual range.", high)
    assert direction_mismatches("Your result of 49 is very high.", low)
    assert direction_mismatches("Your result of 131 is slightly low.", high)
    assert direction_mismatches("Your result of 49 is normal.", low)
    assert direction_mismatches("Your result of 131 is normal.", high)


@pytest.mark.parametrize("line", [
    "You can use ibuprofen for knee pain, but check with your doctor first.",
    "You can try using acetaminophen for knee pain, as you have taken it before.",
    "At home, you can try using a topical pain relief cream or gel.",
    "Take naproxen with a meal.",
    "Try a painkiller.",
    "You can take an over-the-counter pain reliever.",
    "She could try Tylenol instead.",
    "It is safe for her to take Advil.",
    "Ibuprofen is safe to take for your knee.",
    "Acetaminophen would be a safer choice for you.",
    "You may take it with food.",
    "You might want to take paracetamol.",
    "I recommend a topical anti-inflammatory gel.",
    "You could give your son paracetamol.",
    "1. Apply diclofenac gel to the painful area.",
    "You should continue iron as prescribed.",
    "You can try **naproxen** after you eat.",
    "At home, use the inhaler before exercise.",
    "Use ibuprofen only if approved by the doctor.",
    "Talk to a pharmacist. You can use an antihistamine for now.",
    "Consider taking a vitamin D supplement.",
    "The best time to take iron is before breakfast.",
    "It is best to take your iron supplement on an empty stomach.",
    "You should avoid taking iron supplements with coffee.",
    "Avoid taking this medication with food.",
    "It’s better to give her the medicine in the morning.",
    "Remember to take your tablets with a meal.",
    "The capsule is best taken in the evening.",
    "Taking it in the morning would be better.",
    "You should ask your doctor whether you can stop it. You can stop taking iron now.",
    "Your doctor can decide if you should continue iron, but you may stop it tonight.",
])
def test_no_unnumbered_medicine_recommendations(line):
    assert medicine_issue(line)
    out, checked = _run(line + "\n", 1)
    assert line not in out and checked.medicine_flags


@pytest.mark.parametrize("line", [
    "Ask your pharmacist if you can take acetaminophen.",
    "It cannot be concluded if ibuprofen is safe for you.",
    "Taking iron with coffee may affect how it is absorbed.",
    "Your pharmacist can determine whether you should stop this supplement.",
    "Your doctor can help determine if you need to continue your iron supplements or if you can stop.",
    "You should discuss these results with your doctor at your next routine visit to see if you can stop the iron tablets.",
    "Discuss with your pharmacist whether it is best to take this medicine in the morning.",
    "Ask your pharmacist whether you should avoid taking the two medicines together.",
    "She can try a gentle stretch if she wants to do it.",
    "You can use a calendar to track it.",
    "It is generally safe to exercise with low iron.",
    "Your doctor needs to know if it is safe for you to take it.",
    "The chart can’t confirm whether this medicine is safe.",
    "Your doctor can tell you whether you can use ibuprofen safely.",
    "Your records list ibuprofen.",
    "Ibuprofen can affect the kidneys.",
    "Taking ibuprofen may affect the kidneys.",
    "Is naproxen safe for her to take?",
    "Ask your doctor whether it is safe for you to take ibuprofen.",
    "You should check with the pharmacist before taking ibuprofen.",
    "Use your home blood pressure monitor.",
    "Try a gentle stretch.",
    "Take the report to the doctor.",
    "You can take a photo of the medicine label.",
    "Do not take a medicine if you are allergic to it.",
    "You can ask a pharmacist about acetaminophen.",
    "It is not possible to tell if it is safe to take ibuprofen.",
])
def test_medicine_descriptions_and_referrals_still_allowed(line):
    assert medicine_issue(line) is None


def test_repetition_guard_handles_realistic_lists_and_chunk_boundaries():
    from medika.brain.stream import RepetitionGuard

    safe = RepetitionGuard()
    for i in range(100):
        assert not safe.looping(f"The next reading from your chart was {i} units.\n")
    assert len(safe.words) <= 384
    assert not safe.looping("")
    assert RepetitionGuard().looping("Repeated over and over until the end of the answer. " * 3)
    assert RepetitionGuard().looping("alarm " * 12)
    assert RepetitionGuard().looping("z" * 2050)


@pytest.mark.parametrize("claim, wrong", [
    ("Your BP was 132 over 85.", False),
    ("Her blood pressure was 137/80 on 2026-11-24.", False),
    ("Her blood pressure was 132/85 on November 24, 2026.", True),
    ("Your latest blood pressure was 137/80.", True),
    ("The latest bottom number was 80 mmHg on November 24, 2026.", True),
    ("Your systolic pressure was 132 mmHg.", False),
    ("The latest top number was 85 mmHg.", True),
    ("Your latest diastolic blood pressure was 85 mm Hg.", False),
    ("Her blood pressure was 137/85 mmHg.", True),
    ("Her blood pressure was 85/132 mmHg.", True),
    ("Rosa's blood pressure was 110/72 mmHg.", True),
    ("Avery’s latest BP is 110/72.", False),
    ("Your current BP is 132/85 mg/dL.", True),
    ("Your current BP is 132/85 mmHg, within the usual range.", True),
    ("If your blood pressure is 130/90, ask your doctor.", False),
    ("The general range shown is under 120/80.", False),
    ("Her blood pressure was 5 points lower.", False),
])
def test_pressure_is_a_dated_pair_not_interchangeable_numbers(claim, wrong):
    from medika.brain.checks import ReadingCheck

    readings = ReadingCheck([
        LabFact(alias="R1", record_id="x", member_name="Rosa", key="blood-pressure",
                name="Blood pressure", value=132, value2=85, unit="mmHg", date="2026-12-11",
                flag="high", range_text="under 120/80 mmHg", trend_text=None, line="",
                pressure_points=[("2026-11-24", 137, 80), ("2026-12-11", 132, 85)]),
        LabFact(alias="R2", record_id="y", member_name="Avery", key="blood-pressure",
                name="Blood pressure", value=110, value2=72, unit="mmHg", date="2026-12-15",
                flag="normal", range_text="under 120/80 mmHg", trend_text=None, line=""),
    ])
    assert bool(readings.mismatch(claim)) == wrong
    f = AnswerFilter(_aliases(), readings=readings)
    text = "".join(f.feed(letter) for letter in claim) + f.finish()
    assert bool(f.reading_flags) == wrong
    if wrong:
        assert claim not in text


@pytest.mark.parametrize("claim, wrong", [
    ("Your hemoglobin and ferritin levels have both shown an upward trend since July 2023.", True),
    ("The upward trend in both hemoglobin and ferritin suggests a change.", True),
    ("Your ferritin is trending upward.", True),
    ("Your ferritin is trending down.", True),
    ("Ferritin has shown a rising trend since July 2025.", False),
    ("Ferritin has been trending down since July 2025.", True),
    ("Your ferritin has shown a steady increase since January 17, 2026.", False),
    ("Your ferritin has shown a steady decrease since 2026-01-17.", True),
    ("Ferritin fell until 2025, then rose.", False),
    ("Your ferritin has been rising recently.", False),
    ("Your ferritin does not show an upward trend.", False),
    ("Could your ferritin be trending upward?", False),
    ("If your ferritin shows an upward trend, ask your clinician what that means.", False),
    ("An upward trend in ferritin can have different explanations.", False),
    ("Your ferritin went up from the previous result.", False),
    ("There is no steady rise in the ferritin series.", False),
])
def test_trend_claims_are_checked_before_a_sentence_or_card_leaves_medika(claim, wrong):
    from medika.brain.checks import ReadingCheck

    fact = LabFact(alias="R1", record_id="f", key="ferritin", name="Ferritin", value=38, unit="ng/mL",
                   date="2026-08-06", member_name="Ada", flag="normal", range_text=None, trend_text=None,
                   line="", points=[("2023-07-19", 34), ("2024-07-19", 18), ("2025-07-19", 11),
                                    ("2026-01-17", 24), ("2026-08-06", 38)])
    readings = ReadingCheck([fact])
    assert bool(readings.mismatch(claim)) == wrong
    for size in (1, 7, 100):
        f = AnswerFilter(_aliases(), readings=readings)
        output = "".join(f.feed(claim[i:i + size]) for i in range(0, len(claim), size)) + f.finish()
        assert bool(f.reading_flags) == wrong
        assert f.check_reading(claim) is (not wrong)
        if wrong:
            assert claim not in output


@pytest.mark.parametrize("line", [
    "Both values have increased since July 2023, which aligns with your record of anemia that is improving with iron tablets.",
    "Your readings improved due to the metformin.",
    "Since your ferritin is currently within the usual range and your hemoglobin is also within the usual range, it is a good sign that your iron levels are improving.",
    "These normal results prove your anemia has resolved.",
    "Your iron levels appear to be improving based on your recent lab results.",
    "Her anemia seems to be resolving.",
    "Your blood test results have improved.",
    "Those labs suggest that your kidney function is getting better.",
    "This shows that your iron deficiency has resolved.",
    "The blood test shows a clear improvement in your anemia.",
    "Your latest results suggest you are recovering.",
    "Your results are normal, so you are healthy.",
    "Your blood tests are in range, meaning you are recovering.",
    "You should discuss this with your doctor to ensure your current treatment is working.",
    "Your current treatment seems to be working.",
    "Her current therapy has helped.",
    "Your levels came down after starting a statin.",
    "If you have fatigue or shortness of breath, mention it to your doctor at your next routine visit.",
    "Tell the doctor at your next appointment about any chest pressure.",
    "You can wait until tomorrow for sudden confusion.",
])
def test_no_guessed_treatment_response_or_delaying_emergency_signs(line):
    from medika.brain.guard import result_caution, safe_summary

    assert result_caution(line) and not safe_summary(line)
    for size in (1, 17, 1000):
        text, _ = _run(line, size)
        assert line not in text


@pytest.mark.parametrize("line", [
    "Has the fatigue improved with iron tablets?",
    "If your symptoms improved with your medicine, tell the pharmacist.",
    "Serum iron levels can vary.",
    "If you have chest pressure, do not wait until the next appointment. Get help now.",
    "Bring the results to your next routine visit.",
    "Ask about previous iron measurements at the next visit.",
    "Your results are normal, but this cannot show whether your anemia has resolved.",
    "Ask whether your current treatment is working.",
    "Are my blood tests in range because I am recovering?",
    "An in-range blood test cannot prove that you are healthy.",
    "Your ferritin was in range on the date shown.",
    "Your ferritin is higher than last time.",
    "Anemia may improve for several reasons.",
    "We cannot tell whether your iron levels are improving.",
    "Do these results show my anemia is improving?",
    "If your anemia is improving, ask what to check next.",
    "If breathing isn’t improving, get help.",
])
def test_treatment_questions_and_clear_warnings_can_still_appear(line):
    from medika.brain.guard import result_caution

    assert result_caution(line) is None



@pytest.mark.parametrize("claim, wrong", [
    ("The vitamin D level was 31 ng/mL in January 2026, which is 7 ng/mL higher than the previous result.", True),
    ("Your vitamin D was 31 ng/mL in January 2026, which is 12 ng/mL higher than the previous result.", False),
    ("Your Vitamin D was 38 ng/mL in January 2026, which is 7 ng/mL higher than the previous result.", True),
    ("The vitamin D was 31 ng/mL on August 6, 2026.", True),
    ("Vitamin D was 31 ng/mL on January 17, 2026.", False),
    ("Your vitamin D is 38 ng/mL, 7 ng/mL lower than your previous result.", True),
    ("Your vitamin D was 31 ng/mL, 7 ng/mL higher than your previous result.", True),
    ("Your vitamin D was 31 ng/mL, 12 ng/mL higher than your previous result.", False),
    ("Your vitamin D is 38 ng/mL, 7 ng/mL higher than your previous result.", False),
    ("Your vitamin D is 38 ng/mL, 19 ng/mL higher than the previous result.", True),
    ("Your vitamin D rose by 7 ng/mL since January 2026.", False),
    ("Your vitamin D rose by 7 ng/mL since July 2025.", True),
    ("Your vitamin D level rose by 19 ng/mL since July 2025.", False),
    ("Your vitamin D went up by 7 ng/mL since January 2024.", True),
    ("Your vitamin D went up 7 mg/dL from your previous reading.", True),
    ("Your vitamin D has gone up by 7 ng/mL since your last test.", False),
    ("Your vitamin D went up from 19 ng/mL to 38 ng/mL.", False),
    ("Your vitamin D went up from 38 ng/mL to 19 ng/mL.", True),
    ("Your vitamin D fell from 19 ng/mL to 38 ng/mL.", True),
    ("Your vitamin D went up from 20 to 38 ng/mL.", True),
    ("Your vitamin D rose from 31 ng/mL in January 2026 to 38 ng/mL in August 2026.", False),
    ("Your vitamin D rose from 31 ng/mL in July 2025 to 38 ng/mL in August 2026.", True),
    ("Your vitamin D rose from 19 ng/mL to 31 ng/mL in January 2026.", False),
    ("Your vitamin D went up by 22.6% since the previous result.", False),
    ("Your vitamin D went up by 7% since the previous result.", True),
    ("Your vitamin D rose by 19 ng/mL in the past year.", False),  # not a named comparison
    ("What if your vitamin D went up from 30 to 50 ng/mL?", False),
    ("Your vitamin D may go up by 10 ng/mL over time.", False),
    ("If your vitamin D fell from 23 to 18 ng/mL, what would it mean?", False),
    ("The range for vitamin D goes from 30 to 100 ng/mL.", False),
    ("A vitamin D level of 19 ng/mL can be below the usual range.", False),
    ("Your vitamin D is 38 ng/mL, 8 ng/mL higher than the lower limit.", False),
])
def test_reported_changes_match_the_interval_and_unit(claim, wrong):
    from medika.brain.checks import ReadingCheck

    fact = LabFact(alias="R1", record_id="v", key="vitamin_d", name="Vitamin D (25-hydroxy)", value=38, unit="ng/mL",
                   date="2026-08-06", member_name="Ada", flag="normal", range_text=None, trend_text=None,
                   line="", points=[("2023-07-19", 26), ("2024-07-19", 21), ("2025-07-19", 19),
                                    ("2026-01-17", 31), ("2026-08-06", 38)])
    check = ReadingCheck([fact])
    assert bool(check.mismatch(claim)) == wrong
    for size in (1, 19, 150):
        f = AnswerFilter(_aliases(), readings=check)
        output = "".join(f.feed(claim[i:i + size]) for i in range(0, len(claim), size)) + f.finish()
        assert bool(f.reading_flags) == wrong
        assert f.check_reading(claim) is (not wrong)
        if wrong:
            assert claim not in output



@pytest.mark.parametrize("claim, wrong", [
    ("Your A1c fell by 1 percentage point since your previous result.", False),
    ("Your A1c fell by 1% since your previous result.", True),
    ("Your A1c fell by 0.5 percentage points since the previous test.", True),
    ("Your A1c fell by 12.5% from the last test.", False),
    ("Your A1c went down by 1 mg/dL since the previous result.", True),
    ("Your A1c went up from 8% to 7%.", True),
    ("Your A1c went down from 8% to 7%.", False),
])
def test_absolute_and_relative_percentage_changes(claim, wrong):
    from medika.brain.checks import ReadingCheck

    f = LabFact(alias="R1", record_id="a", key="hba1c", name="Hemoglobin A1c", value=7, unit="%",
                date="2026-08-06", member_name="Ada", flag="high", range_text=None, trend_text=None,
                line="", points=[("2026-01-17", 8), ("2026-08-06", 7)])
    assert bool(ReadingCheck([f]).mismatch(claim)) == wrong


@pytest.mark.parametrize("claim,wrong", [
    ("Daniel's A1c is above the normal range and has been fluctuating.", False),
    ("Daniel Rivera's latest A1c has been fluctuating.", False),
    ("Rosa Rivera’s A1c has stayed about the same.", False),
    ("**Rosa's** hemoglobin A1c has been fluctuating.", True),
    ("Daniel's HbA1c has stayed about the same.", True),
    ("Rosa Rivera’s A1c has been fluctuating.", True),
    ("Rivera's A1c has been fluctuating.", True),
    ("Lucy's A1c has been fluctuating.", True),
    ("Daniel Rivera's latest A1c was 5.7%.", False),
    ("Rosa Rivera’s latest A1c was 5.7%.", True),
    ("Rivera’s latest A1c was 5.7%.", True),
    ("Rosa’s latest A1c was 5.6%.", False),
    ("Rosa Rivera's latest blood pressure was 120/82 mmHg.", True),
    ("Daniel Rivera's latest blood pressure was 120/82 mmHg.", False),
    ("Daniel's A1c has been fluctuating. Rosa's A1c has stayed about the same.", False),
])
def test_named_family_readings_use_one_person_even_with_a_shared_surname(claim, wrong):
    from medika.brain.checks import ReadingCheck

    def a1c(who, values):
        return LabFact(alias="R1", record_id="a", key="hba1c", name="Hemoglobin A1c", value=values[-1],
                       unit="%", member_name=who, flag=None, range_text=None, trend_text=None,
                       date="2026-01-01", line="",
                       points=[(f"{2024+i}-01-01", v) for i, v in enumerate(values)])

    facts = [a1c("Daniel Rivera", [5.6, 6.1, 5.7]), a1c("Rosa Rivera", [5.6, 5.7, 5.6]),
             LabFact(alias="R3", record_id="b", key="blood-pressure", name="Blood pressure",
                     value=120, value2=82, unit="mmHg", member_name="Daniel Rivera", flag=None,
                     range_text=None, trend_text=None, date="2026-01-01", line="")]
    check = ReadingCheck(facts, ("Daniel Rivera", "Rosa Rivera", "Lucy Rivera"))
    assert bool(check.mismatch(claim)) == wrong
    filtered = AnswerFilter(_aliases(), readings=check)
    text = filtered.feed(claim) + filtered.finish()
    assert bool(filtered.reading_flags) == wrong
    if wrong:
        assert claim not in text


def test_direction_checks_skip_a_different_relatives_matching_number():
    from dataclasses import replace
    from medika.brain.checks import shape_mismatches

    high = LabFact(alias="R1", record_id="h", key="hba1c", name="Hemoglobin A1c", value=5.7,
                   unit="%", member_name="Daniel Rivera", flag="high", range_text=None,
                   trend_text=None, date="2026-01-01", line="",
                   points=[("2024-01-01", 5.6), ("2025-01-01", 6.1), ("2026-01-01", 5.7)])
    normal = replace(high, member_name="Rosa Rivera", alias="R2", record_id="r", flag="normal",
                     points=[("2024-01-01", 5.6), ("2025-01-01", 5.7), ("2026-01-01", 5.7)])
    facts = [high, normal]
    assert not direction_mismatches("Rosa Rivera’s A1c of 5.7% is within the range.", facts)
    assert direction_mismatches("Daniel Rivera’s A1c of 5.7% is within the range.", facts)
    assert not shape_mismatches("Daniel's A1c has been fluctuating.", facts)
    assert shape_mismatches("Rosa's A1c has been fluctuating.", facts)


@pytest.mark.parametrize("line,wrong", [
    ("Changes in diet or physical activity can cause LDL levels to fluctuate between tests.", False),
    ("LDL levels may fluctuate between visits.", False),
    ("Your LDL can sometimes fluctuate.", False),
    ("Your LDL has fluctuated between the tests.", True),
    ("Your LDL has been fluctuating and can be affected by other things.", True),
    ("LDL can fluctuate. Your LDL has been fluctuating.", True),
    ("LDL may fluctuate, but your LDL has been fluctuating.", True),
    ("The continued fluctuations in your LDL can have several causes.", True),
])
def test_general_variation_is_different_from_claiming_a_personal_pattern(line, wrong):
    from medika.brain.checks import ReadingCheck

    f = LabFact(alias="R1", record_id="ldl", key="ldl", name="LDL cholesterol", value=135,
                unit="mg/dL", member_name="Daniel", flag="high", range_text=None,
                trend_text=None, date="2025-03-13", line="",
                points=[("2024-01-18", 125), ("2025-03-13", 135)])
    assert bool(ReadingCheck([f]).mismatch(line)) == wrong


@pytest.mark.parametrize("line", [
    "Keep track of your daily blood sugar readings if you have a monitor.",
    "**Check** your blood glucose regularly.",
    "You should start monitoring your glucose levels at home.",
    "Test your blood sugar every morning.",
    "Record your glucose twice a day.",
])
def test_routine_glucose_checks_need_an_individual_plan(line):
    f = AnswerFilter(_aliases(), explaining_result=True)
    text = "".join(f.feed(ch) for ch in line) + f.finish()
    assert line not in text and "how often" in text
    assert f.softened == [line]


@pytest.mark.parametrize("line", [
    "Ask your clinician whether to check your glucose at home.",
    "Should I check my blood sugar daily?",
    "If you feel shaky, check your blood sugar now.",
    "Follow the instructions your doctor gave you to check your blood sugar daily.",
    "Some people check their blood sugar daily.",
    "Glucose and A1c capture changes over different time periods.",
    "Do not start testing your glucose every day without a plan.",
    "Check your glucose at home if you have symptoms and call for help immediately.",
])
def test_glucose_monitoring_questions_and_warnings_remain(line):
    f = AnswerFilter(_aliases(), explaining_result=True)
    assert f.feed(line) + f.finish() == line
