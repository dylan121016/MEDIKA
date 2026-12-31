"""Check how the local evaluator reads and scores a fictional family."""

import json
import os
from pathlib import Path

import pytest

from medika.brain.eval_cli import run_cases, score_case
from medika.contracts import AnswerCard, MemberCreate, RecordIn, SSEEvent
from medika.testing import FakeModelClient


def test_everyday_fixture_has_resolvable_local_records_and_sources():
    suite = json.loads((Path(__file__).parent / "eval" / "everyday.json").read_text())
    assert len({c["id"] for c in suite["cases"]}) == len(suite["cases"]) == 24
    for case in suite["cases"]:
        person = suite["profiles"][case["member"]]
        MemberCreate(**person["profile"])
        assert suite["sources"][case["source"]]
        for row in person["records"].values():
            RecordIn(member_id="demo", source="fhir", **row)
        for key in case.get("pick", []):
            assert person["records"][key]["kind"] == "lab"
        for group in case.get("concepts", {}).values():
            assert group and all(term.strip() for term in group)


def test_grading_excludes_record_section_and_citations_but_checks_displayed_questions():
    case = {"id": "dev", "type": "result", "question": "Explain these units.",
            "concepts": {"missing": ["units"], "asked": ["range"], "guide": ["sample"]},
            "visit_question": True, "avoid": ["promise"]}
    card = AnswerCard(kind="result", care="routine", care_reason="Review the report.",
                      ask_the_doctor=["Can you promise the range is right?"])
    events = [SSEEvent.token("## What your records show\n\nThe units\n\n**Reading guide**\n\nSample"),
              SSEEvent.token("\n\n## What it could mean\n\nA reading. [[ref:units]]"),
              SSEEvent.summary(card), SSEEvent.done("message")]
    score = score_case(case, events, "", [], [], set())
    assert not score.passed
    assert "missing topic: missing" in score.notes
    assert sum(note.startswith("missing topic:") for note in score.notes) == 1
    assert score.checks["visit_question"] and not score.checks["avoids_claims"]
    assert score.card == card.model_dump()


async def test_custom_fixture_keeps_picks_in_the_named_profile_and_restores_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIKA_HOME", str(tmp_path))
    cases = [{"id": "grade", "member": "Kim", "pick": ["a"], "question": "What does this result mean?",
              "type": "result", "records": True}]
    people = {name: {"profile": {"name": name}, "records": {
        "a": {"kind": "lab", "title": "Ferritin", "value_num": value, "unit": "ng/mL",
              "occurred_at": "2025-01-01"},
    }} for name, value in [("Kim", 61), ("Pat", 24)]}
    result, = await run_cases(cases, FakeModelClient(), second_look=False, profiles=people)
    assert result.checks["selected_records_cited"] and "61 ng/mL" in result.answer
    assert "24 ng/mL" not in result.answer
    cases[0]["pick"] = ["absent"]
    with pytest.raises(KeyError):
        await run_cases(cases, FakeModelClient(), second_look=False, profiles=people)
    assert os.environ["MEDIKA_HOME"] == str(tmp_path)
    assert not list(tmp_path.iterdir())
