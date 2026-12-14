"""The Brain end to end with the demo family and the fake model."""

from __future__ import annotations

import asyncio
import re
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from haven.app import create_app
from haven.brain import build_brain
from haven.brain.context import build_context
from haven.brain.service import clean_title, parse_verdict
from haven.brain.tools import Toolbox
from haven.contracts import ANSWER_SECTIONS, ConversationCreate, ToolCall, VisitCreate
from haven.db.demo import seed
from haven.db.testing import accept_consent, temp_vault
from haven.testing import TEST_TOKEN, FakeModelClient, FakeModelManager

ORDER = ["emergency", "context", "status", "token", "summary", "second_look", "done", "error"]


@pytest.fixture
def family(tmp_path: Path):
    v = temp_vault(tmp_path)
    seed(v)
    people = {m.name.split()[0]: m for m in v.list_members()}
    return v, people


def _collect(agen) -> list:
    async def go():
        return [ev async for ev in agen]
    return asyncio.run(go())


def _assert_order(events) -> None:
    from haven.brain.eval_cli import event_order_ok

    names = [e.event for e in events]
    first_is_records = any(e.event == "token" and "## What your records show" in e.data.text
                           for e in events[:6])
    ok, why = event_order_ok(names, first_is_records)
    assert ok, (why, names)


def _answer(v, models, member, text: str, conv=None):
    b = build_brain(v, models)
    conv = conv or v.create_conversation(ConversationCreate(member_id=member.id if member else None))
    return conv, _collect(b.answer(conv.id, text, member_id=member.id if member else None))


def test_answer_stream_shape_and_persistence(family) -> None:
    v, people = family
    conv, events = _answer(v, FakeModelManager(), people["Daniel"], "Is my LDL getting better?")
    _assert_order(events)
    names = [e.event for e in events]
    assert "emergency" not in names and names[0] == "context"
    assert any(e.event == "status" and "Daniel" in e.data.text for e in events)
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith(f"## {ANSWER_SECTIONS[0]}") and "haven-card" not in text
    summary = next(e.data for e in events if e.event == "summary")
    # The fake model returned a headache differential. An LDL question
    # stays a result explanation, including when the conversation reopens.
    assert summary.kind == "result" and not summary.possibilities
    detail = v.get_conversation(conv.id)
    assert detail.messages[-1].summary == summary
    assert [m.role for m in detail.messages] == ["user", "assistant"]
    assistant = detail.messages[1]
    assert assistant.summary is not None and assistant.sources
    assert events[-1].data.model == assistant.model == "fake-doctor"
    assert "haven-card" not in assistant.content
    assert detail.conversation.title  # set from the first message (and refined by the model)


def test_context_has_code_flags_and_trends(family) -> None:
    v, people = family
    ctx = build_context(v, people["Daniel"].id, "How is my A1c?")
    lines = ctx.text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("RESULTS"))
    first_result = lines[start + 1]
    assert "Hemoglobin A1c" in first_result  # the question names it, so it comes first
    assert "above the usual range" in first_result and "Compared with the one before" in first_result
    assert "HIGH" not in ctx.text and not re.search(r"\d{4}-\d\d-\d\d", first_result)
    assert "What it measures: average blood sugar" in first_result
    assert all(s.record_id for s in ctx.sources)
    assert "[R1]" in ctx.text


def test_emergency_comes_first_even_without_a_model(family) -> None:
    v, people = family
    conv, events = _answer(v, FakeModelManager(available=False), people["Rosa"],
                           "Mum's face is drooping on one side and her speech is slurred")
    assert events[0].event == "emergency" and events[0].data.call == "911"
    assert events[-1].event == "done" and not any(e.event == "status" for e in events)
    user = v.get_conversation(conv.id).messages[0]
    assert user.emergency is not None and user.emergency.rule == "stroke"


def test_emergency_floors_the_card(family) -> None:
    v, people = family
    conv, events = _answer(v, FakeModelManager(), people["Lucy"], "she can't breathe and her lips are blue")
    card = next(e.data for e in events if e.event == "summary")
    assert card.care == "now" and card.call == "911"


def test_model_backstop_catches_what_the_rules_miss(family) -> None:
    v, people = family
    doctor = FakeModelClient(json_response={"level": "emergency", "category": "overdose",
                                            "happening_now": True})
    conv, events = _answer(v, FakeModelManager(doctor=doctor), people["Daniel"],
                           "my brother says he took a heap of his sleeping stuff an hour ago")
    _assert_order(events)
    em = next(e.data for e in events if e.event == "emergency")
    assert em.rule == "model:overdose" and em.call == "911" and "Poison Control" in em.steps[0]
    card = next(e.data for e in events if e.event == "summary")
    assert card.care == "now"
    msgs = v.get_conversation(conv.id).messages
    assert msgs[0].role == "user" and msgs[0].emergency.rule == "model:overdose"  # update_message
    assert len(msgs) == 2 and msgs[1].emergency is None  # no card-only stub, no second copy
    # A "none" from the backstop changes nothing.
    calm = FakeModelClient(json_response={"level": "none", "category": "other", "happening_now": False})
    _, events = _answer(v, FakeModelManager(doctor=calm), people["Daniel"], "how is my LDL?")
    assert "emergency" not in [e.event for e in events]


def test_infant_fever_uses_profile_age(family) -> None:
    v, _ = family
    from haven.contracts import MemberCreate
    from datetime import date, timedelta

    baby = v.create_member(MemberCreate(name="Theo", sex="male",
                                        birth_date=(date.today() - timedelta(days=40)).isoformat()))
    _, events = _answer(v, FakeModelManager(), baby, "he has a temperature of 38.3")
    assert events[0].event == "emergency" and events[0].data.rule == "infant_fever"
    _, events = _answer(v, FakeModelManager(), None, "my 2 year old has 38.3 and is playing")
    assert "emergency" not in [e.event for e in events]


def test_second_look_catches_a_wrong_number(family) -> None:
    v, people = family
    wrong = ("## What it could mean\n\nYour latest LDL cholesterol is 113 mg/dL, so it is "
             "coming down.\n")
    models = FakeModelManager(doctor=FakeModelClient(answer=wrong))
    _, events = _answer(v, models, people["Daniel"], "What is my LDL now?")
    look = next(e.data for e in events if e.event == "second_look")
    assert look.verdict == "recheck" and "113" in look.note


def test_second_look_model_verdict_is_used(family) -> None:
    v, people = family
    doctor = FakeModelClient()
    models = FakeModelManager(doctor=doctor)
    _, events = _answer(v, models, people["Elena"], "I have a headache")
    look = next((e.data for e in events if e.event == "second_look"), None)
    # The fake model's chat() returns the canned answer, which has no VERDICT line: skipped
    # gracefully (None) or ok, never an error.
    assert look is None or look.verdict in ("ok", "recheck")
    assert any(c["method"] == "chat" and "DRAFT ANSWER" in c["messages"][-1].content for c in doctor.calls)


def test_source_list_and_model_review_are_traceable_on_reload(family) -> None:
    from haven.contracts import SettingsPatch

    class Reviewing(FakeModelClient):
        async def chat(self, messages, **kwargs):
            result = await super().chat(messages, **kwargs)
            if "DRAFT ANSWER" in messages[-1].content:
                return result.model_copy(update={"content": "VERDICT: ok", "model": "actual-reviewer"})
            return result

    v, people = family
    doctor = Reviewing(answer="Check the original report with your care team.")
    models = FakeModelManager(doctor=doctor)
    for enabled in (True, False):
        v.update_settings(SettingsPatch(second_look=enabled))
        conv, events = _answer(v, models, people["Elena"], "I have a headache")
        saved = v.get_conversation(conv.id).messages[-1]
        assert events[-1].event == "done" and events[-1].data.model == saved.model
        assert saved.second_look.reviewer == ("actual-reviewer" if enabled else None)

    # A thank-you without any citations must not acquire a list of unrelated
    # chart results when the saved conversation is opened.
    conv, events = _answer(v, models, people["Elena"], "thanks!")
    assert not v.get_conversation(conv.id).messages[-1].sources


def test_parse_verdict_and_title() -> None:
    assert parse_verdict("VERDICT: ok").verdict == "ok"
    r = parse_verdict("**VERDICT:** recheck\nNOTE: The LDL is 131 — not below 100.")
    assert r.verdict == "recheck" and "131" in r.note and "—" not in r.note
    assert parse_verdict("looks fine") is None
    assert clean_title('Title: "Daniel\'s cholesterol trend".') == "Daniel's cholesterol trend"
    assert clean_title("") is None


def test_casual_message_has_no_card(family) -> None:
    v, people = family
    _, events = _answer(v, FakeModelManager(), people["Elena"], "thanks!")
    assert "summary" not in [e.event for e in events] and "second_look" not in [e.event for e in events]


def test_length_limit_cannot_publish_a_partial_answer_or_inferred_card(family) -> None:
    from haven.contracts import StreamChunk

    class CutOff(FakeModelClient):
        async def stream(self, *args, **kwargs):
            yield StreamChunk(kind="text", text="This is a partial answer. You should")
            yield StreamChunk(kind="done", finish_reason="length")

    v, people = family
    conv, events = _answer(v, FakeModelManager(doctor=CutOff()), people["Elena"], "My knee aches")
    assert events[-1].event == "error" and events[-1].data.code == "incomplete"
    assert not any(e.event in ("summary", "done") for e in events)
    assert [m.role for m in v.get_conversation(conv.id).messages] == ["user"]


def test_thinking_never_reaches_the_screen(family) -> None:
    v, people = family
    doctor = FakeModelClient(reasoning="SECRET-REASONING " * 20)
    _, events = _answer(v, FakeModelManager(doctor=doctor), people["Elena"], "I feel dizzy")
    dumped = json.dumps([e.data.model_dump() for e in events])
    assert "SECRET-REASONING" not in dumped
    assert any(e.event == "status" and e.data.text == "Thinking it through…" for e in events)


def test_tools_are_scoped_to_the_member(family) -> None:
    v, people = family
    ctx = build_context(v, people["Daniel"].id, "LDL")
    box = Toolbox(v, ctx)
    out = box.run(ToolCall(id="1", name="get_lab_history", arguments={"test": "LDL"}))
    assert "LDL" in out.content and "Rosa" not in out.content
    # Another member's record is never reachable, even by a real id.
    rosa_rec = v.lab_series(people["Rosa"].id)[0].latest.record_id
    assert "error" in box.run(ToolCall(id="2", name="get_record", arguments={"record": rosa_rec})).content
    assert "error" in box.run(ToolCall(id="3", name="calculate", arguments={"name": "eval", "args": {}})).content
    calc_out = box.run(ToolCall(id="4", name="calculate", arguments={"name": "egfr", "args": {"creatinine_mg_dl": 1.0}}))
    assert "egfr" in calc_out.content
    ref = box.run(ToolCall(id="5", name="lookup_reference", arguments={"topic": "cholesterol"}))
    assert "[M1]" in ref.content


def test_locked_member_is_left_out_of_family_answers(family) -> None:
    v, people = family
    v.set_lock(people["Rosa"].id, "4321")
    ctx = build_context(v, None, "how is everyone doing?")
    assert "Rosa" not in ctx.text and "1 profile is locked" in ctx.text
    assert all(s.record_id for s in ctx.sources)
    rosa_ids = {r.id for r in v.member_records(people["Daniel"].id)}  # Daniel is open
    assert rosa_ids


def test_explain_stream(family) -> None:
    v, people = family
    rec = v.lab_series(people["Daniel"].id)[0].latest.record_id
    events = _collect(build_brain(v, FakeModelManager()).explain(rec))
    _assert_order(events)
    assert events[0].event == "context" and events[0].data.sources[0].record_id == rec
    assert events[-1].event == "done" and events[-1].data.message_id is None


def test_visit_brief_and_html(family) -> None:
    v, people = family
    visit = v.create_visit(VisitCreate(member_id=people["Rosa"].id, title="Kidney check",
                                       visit_date="2027-01-15", reason="Follow-up on kidney function"))
    models = FakeModelManager(doctor=FakeModelClient(json_response={
        "summary": "Rosa is 72 with kidney disease; her eGFR is 999.",
        "changes": [], "questions": ["Is my kidney function stable?", "Should my eGFR be 999?"]}))
    events = _collect(build_brain(v, models).visit_brief(visit.id))
    assert events[-1].event == "done"
    md = v.get_visit(visit.id).brief_md
    assert "## Current medicines" in md and "## Key results" in md and "Kidney" in md
    assert "999" not in md  # model lines with numbers the records do not have are dropped
    assert "Is my kidney function stable?" in md
    from haven.brain.brief import render_html

    page = render_html(md, title="Visit brief", css_href="/api/visits/brief.css")
    assert "<script" not in page and "style=" not in page and "<style" not in page
    assert "<table>" in page


def test_suggestions(family) -> None:
    v, people = family
    out = asyncio.run(build_brain(v, FakeModelManager()).suggestions())
    assert 1 <= len(out) <= 6
    assert len({s.member_id for s in out}) >= 2  # no single person fills the list
    assert all(s.text.endswith("?") or s.kind == "visit" for s in out)
    mine = asyncio.run(build_brain(v, FakeModelManager()).suggestions(people["Daniel"].id))
    assert all(s.member_id == people["Daniel"].id for s in mine)


# ---------------------------------------------------------------- HTTP


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    v = temp_vault(tmp_path)
    seed(v)
    app = create_app(token=TEST_TOKEN, model_manager=FakeModelManager(), vault=v)
    accept_consent(app)
    with TestClient(app, headers={"X-Haven-Token": TEST_TOKEN}) as c:
        yield c, v


def _sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_http_ask_flow(api) -> None:
    c, v = api
    daniel = next(m for m in v.list_members() if m.name.startswith("Daniel"))
    conv = c.post("/api/conversations", json={"member_id": daniel.id}).json()
    r = c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "Is my LDL ok?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = _sse(r.text)
    assert events[-1][0] == "done"
    detail = c.get(f"/api/conversations/{conv['id']}").json()
    assert len(detail["messages"]) == 2
    assert c.post("/api/conversations/nope/messages", json={"content": "hi"}).status_code == 404
    assert c.get("/api/conversations").status_code == 200
    assert c.delete(f"/api/conversations/{conv['id']}").status_code == 204


def test_http_locked_member(api) -> None:
    c, v = api
    rosa = next(m for m in v.list_members() if m.name.startswith("Rosa"))
    v.set_lock(rosa.id, "4321")
    r = c.post("/api/conversations", json={"member_id": rosa.id})
    assert r.status_code == 423 and r.json()["error"]["code"] == "locked"
    assert c.get(f"/api/suggestions?member_id={rosa.id}").status_code == 423
    assert all(s["member_id"] != rosa.id for s in c.get("/api/suggestions").json())


def test_http_visits_brief_and_references(api) -> None:
    c, v = api
    lucy = next(m for m in v.list_members() if m.name.startswith("Lucy"))
    visit = c.post("/api/visits", json={"member_id": lucy.id, "title": "Asthma review",
                                        "reason": "Night cough"}).json()
    r = c.post(f"/api/visits/{visit['id']}/brief")
    assert _sse(r.text)[-1][0] == "done"
    page = c.get(f"/api/visits/{visit['id']}/brief.html")
    assert page.status_code == 200 and "Visit brief: Lucy" in page.text
    assert 'href="/api/visits/brief.css"' in page.text
    css = c.get("/api/visits/brief.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    ref = c.get("/api/references/medlineplus:anemia")
    if ref.status_code == 200:  # the seed id format is owned by knowledge/references.py
        assert "MedlinePlus" in ref.json()["summary_md"]
    assert c.get("/api/references/nope:nothing").status_code == 404


def test_http_upload_and_explain(api) -> None:
    c, v = api
    png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    r = c.post("/api/upload", files={"file": ("rash.png", png, "image/png")})
    assert r.status_code == 201 and r.json()["file_id"]
    daniel = next(m for m in v.list_members() if m.name.startswith("Daniel"))
    rec = v.lab_series(daniel.id)[0].latest.record_id
    events = _sse(c.post("/api/explain", json={"record_id": rec}).text)
    assert events[0][0] == "context" and events[-1][0] == "done"


class _FakeMedicines:
    name = "fake-medicines"
    capabilities = frozenset({"medicines"})

    def __init__(self) -> None:
        self.asked: list[str] = []

    def available(self) -> bool:
        return True

    async def run(self, capability, data):
        from haven.contracts import SpecialistResult

        self.asked.append(data.text)
        return SpecialistResult(specialist=self.name, text="Label: NSAIDs can reduce kidney function.")


def test_medicine_label_tool_through_the_specialist(family) -> None:
    v, people = family
    meds = _FakeMedicines()
    ctx = build_context(v, people["Rosa"].id, "ibuprofen")
    box = Toolbox(v, ctx, [meds])
    assert "lookup_medicine" in [t.name for t in box.specs]
    out = asyncio.run(box.medicine(ToolCall(id="1", name="lookup_medicine",
                                            arguments={"names": "ibuprofen, lisinopril"})))
    assert "kidney" in out.content and meds.asked == ["ibuprofen\n lisinopril"]
    assert "lookup_medicine" not in [t.name for t in Toolbox(v, ctx).specs]


class _FakeLabelRef:
    name = "fake-labels"
    capabilities = frozenset({"medicines"})

    def available(self) -> bool:
        return True

    def interactions(self, names):
        from types import SimpleNamespace as NS

        meds = [(n, n.split()[0].lower()) for n in names]
        pairs = [NS(a="lisinopril", b="ibuprofen", passages=[NS(
            about="lisinopril", mentions="ibuprofen", matched="NSAIDs", via="class",
            section="Drug interactions", heading="7.4 NSAIDs", text="NSAIDs may reduce the effect.",
            label_kind="rx", set_id="abc", effective="20250301", says_no_change=False)])]
        return NS(medicines=meds, pairs=pairs, not_in_reference=[])

    def lookup(self, name):
        from types import SimpleNamespace as NS

        label = NS(title="Ibuprofen tablets", effective="20250101", url="https://dailymed.nlm.nih.gov/x",
                   sections=[NS(title="Uses", text="Temporarily relieves minor aches.")])
        return NS(ingredient="ibuprofen", labels=[label] if name == "ibuprofen" else [])


def test_http_medicine_check(tmp_path: Path) -> None:
    v = temp_vault(tmp_path)
    seed(v, quiet=True)
    rosa = next(m for m in v.list_members() if m.name.startswith("Rosa"))
    app = create_app(token=TEST_TOKEN, model_manager=FakeModelManager(), vault=v,
                     specialists=[_FakeLabelRef()])
    accept_consent(app)
    with TestClient(app, headers={"X-Haven-Token": TEST_TOKEN}) as c:
        out = c.get(f"/api/members/{rosa.id}/medicine-check").json()
        assert out["available"] and "pharmacist" in out["note"]
        assert any(m["normalized"] == "lisinopril" for m in out["medicines"])
        p = out["passages"][0]
        assert p["between"][0].startswith("Lisinopril") and p["source"].startswith("FDA label")
        assert c.get("/api/medicines/lookup?name=ibuprofen").json()["sections"][0]["title"] == "Uses"
        assert c.get("/api/medicines/lookup?name=zzz").json()["found"] is False
    v2 = temp_vault(tmp_path / "second")  # the first app closed its vault on shutdown
    seed(v2, quiet=True)
    rosa2 = next(m for m in v2.list_members() if m.name.startswith("Rosa"))
    app2 = create_app(token=TEST_TOKEN, model_manager=FakeModelManager(), vault=v2, specialists=[])
    accept_consent(app2)
    with TestClient(app2, headers={"X-Haven-Token": TEST_TOKEN}) as c:
        assert c.get(f"/api/members/{rosa2.id}/medicine-check").json()["available"] is False


def test_cold_model_status_names_the_emergency_number(family) -> None:
    v, people = family
    _, events = _answer(v, FakeModelManager(), people["Elena"], "I have a sore throat")
    statuses = [e.data.text for e in events if e.event == "status"]
    assert any("If this is an emergency, call 911 now." in s for s in statuses)


def test_http_emergency_numbers(api) -> None:
    c, _ = api
    rows = c.get("/api/emergency-numbers").json()
    us = next(r for r in rows if r["country"] == "US")
    assert us["emergency"] == "911" and us["crisis"] == "988"
    assert rows[-1]["country"] == "other" and rows[-1]["emergency"] is None
    assert not any(r["country"] == "UK" for r in rows)  # GB is the ISO code


def test_titles_use_the_askers_words_in_sentence_case() -> None:
    from haven.brain.service import checked_title

    names = ["Lucy", "Rosa", "Daniel"]
    assert checked_title("Lucy's Fever And Sore Throat", "she has a fever of 38.4 and a sore throat",
                         names) == "Lucy's fever and sore throat"
    assert checked_title("Emergency Heart Attack", "crushing chest pain going down my arm", names) is None
    assert checked_title("Rosa's possible pneumonia", "mum has a cough and feels hot", names) is None
    assert checked_title("Rosa's cough", "mum has a cough and feels hot", names) == "Rosa's cough"
    assert checked_title("My LDL results", "is my LDL getting better?", names) == "My LDL results"


def test_eval_event_order_allows_an_upgraded_emergency_before_tokens() -> None:
    # urgent-01 on Q8 and BF16: the screen's "urgent" card, then the model check's
    # "emergency" card after context/status but before any token. That is the contract.
    from haven.brain.eval_cli import event_order_ok

    good = ["emergency", "context", "status", "status", "emergency", "token", "token", "summary",
            "second_look", "done"]
    assert event_order_ok(good) == (True, "")
    # The records section written by code may come before the model check's card.
    records_first = ["context", "token", "status", "emergency", "status", "token", "summary", "done"]
    assert event_order_ok(records_first, first_token_is_records=True) == (True, "")
    late = ["context", "status", "token", "emergency", "token", "done"]
    assert event_order_ok(late)[0] is False and "after the answer" in event_order_ok(late)[1]
    assert event_order_ok(["context", "summary", "token", "done"])[0] is False


def test_missing_card_is_asked_for_again(family) -> None:
    # img-01 on Q8: an answer with no card. The card is asked for once more on its own.
    from haven.testing import CANNED_PROSE

    v, people = family
    doctor = FakeModelClient(answer=CANNED_PROSE, json_response={
        "kind": "symptom", "care": "this_week", "care_reason": "Worth a look this week.",
        "possibilities": [{"name": "Contact dermatitis", "why_it_fits": "Red, itchy patches"}]})
    _, events = _answer(v, FakeModelManager(doctor=doctor), people["Lucy"], "She has a rash on her arm")
    card = next(e.data for e in events if e.event == "summary")
    assert card.care == "this_week" and card.possibilities[0].name.startswith("Skin reaction")


def test_missing_card_twice_is_built_from_the_answer(family) -> None:
    v, people = family
    prose = ("## What your records show\n\nNothing about rashes.\n\n## What it could mean\n\n"
             "This is often an allergy. Please see a doctor in the next few days.\n\n"
             "- Could it be an allergy?\n")
    doctor = FakeModelClient(answer=prose, json_response={"level": "none", "category": "other",
                                                          "happening_now": False})
    _, events = _answer(v, FakeModelManager(doctor=doctor), people["Lucy"], "She has a rash on her arm")
    card = next(e.data for e in events if e.event == "summary")
    assert card.care == "this_week" and card.ask_the_doctor == ["Could it be an allergy?"]


def test_urgent_card_upgraded_by_model_comes_before_tokens(family) -> None:
    # urgent-01: the screen says "urgent", the model check says "emergency".
    v, people = family
    doctor = FakeModelClient(json_response={"level": "emergency", "category": "breathing",
                                            "happening_now": True})
    _, events = _answer(v, FakeModelManager(doctor=doctor), people["Lucy"],
                        "Her asthma is bad tonight and the inhaler isn't helping much, she can still talk")
    cards = [e.data for e in events if e.event == "emergency"]
    assert [c.level for c in cards] == ["urgent", "emergency"]
    assert len(doctor.calls) == 1  # the backstop, never an answer after the upgrade
    assert not any(e.event == "second_look" for e in events)
    assert "can’t safely assess" in "".join(e.data.text for e in events if e.event == "token")
    _assert_order(events)


def test_locked_profile_still_gets_the_emergency_card_and_it_is_saved(family) -> None:
    v, people = family
    rosa = people["Rosa"]
    conv = v.create_conversation(ConversationCreate(member_id=rosa.id))
    v.set_lock(rosa.id, "4321")
    doctor = FakeModelClient()
    events = _collect(build_brain(v, FakeModelManager(doctor=doctor)).answer(
        conv.id, "my mum cant feel her left arm and is confused", (), rosa.id))
    assert [e.event for e in events] == ["emergency", "error"]
    assert events[0].data.rule == "stroke" and "locked" in events[1].data.message
    assert not doctor.calls  # no model, no records, no context
    v.unlock(rosa.id, "4321")
    saved = v.get_conversation(conv.id).messages[-1]
    assert saved.role == "user" and saved.emergency.rule == "stroke"


def test_http_locked_profile_streams_the_emergency(api) -> None:
    c, v = api
    rosa = next(m for m in v.list_members() if m.name.startswith("Rosa"))
    conv = c.post("/api/conversations", json={"member_id": rosa.id}).json()
    v.set_lock(rosa.id, "4321")
    r = c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "she cant breathe"})
    events = _sse(r.text)
    assert r.status_code == 200 and [e for e, _ in events] == ["emergency", "error"]
    r = c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "how is her LDL?"})
    assert [e for e, _ in _sse(r.text)] == ["error"]
    assert c.get(f"/api/conversations/{conv['id']}").status_code == 423  # reading is still refused


def test_no_model_emergency_is_saved_on_the_user_message(family) -> None:
    v, people = family
    conv, events = _answer(v, FakeModelManager(available=False), None, "blue lips baby")
    assert events[0].event == "emergency" and events[-1].event == "done"
    assert v.get_conversation(conv.id).messages[0].emergency is not None


def test_brief_status_stale_edited_and_kept_edits(api) -> None:
    c, v = api
    rosa = next(m for m in v.list_members() if m.name.startswith("Rosa"))
    visit = c.post("/api/visits", json={"member_id": rosa.id, "title": "Blood pressure check",
                                        "reason": "Blood pressure readings at home"}).json()
    assert c.get(f"/api/visits/{visit['id']}/brief-status").json()["has_brief"] is False
    c.post(f"/api/visits/{visit['id']}/brief")
    st = c.get(f"/api/visits/{visit['id']}/brief-status").json()
    assert st == {**st, "has_brief": True, "stale": False, "edited": False}
    md = c.get(f"/api/visits/{visit['id']}").json()["brief_md"]
    assert "| Blood pressure |" in md.split("## Key results")[1].split("\n")[4]  # the visit's subject first
    assert "Prepared at home" not in md  # the screen has its own footer
    assert md.count("Prepared at home") == 0
    page = c.get(f"/api/visits/{visit['id']}/brief.html").text
    assert page.count("Prepared at home") == 1
    c.patch(f"/api/visits/{visit['id']}", json={"questions": ["Is my dose right?"]})
    assert c.get(f"/api/visits/{visit['id']}/brief-status").json()["stale"] is True
    c.patch(f"/api/visits/{visit['id']}", json={"brief_md": md + "\nMy own note.\n"})
    assert c.get(f"/api/visits/{visit['id']}/brief-status").json()["edited"] is True
    c.post(f"/api/visits/{visit['id']}/brief")  # prepare again
    st = c.get(f"/api/visits/{visit['id']}/brief-status").json()
    assert st["edited"] is False and st["stale"] is False and "My own note." in st["previous_md"]
    assert "Is my dose right?" in c.get(f"/api/visits/{visit['id']}").json()["brief_md"]


def test_backstop_ends_generation_and_keeps_the_card_even_with_broken_stream(family) -> None:
    # The triage call works, but trying to generate medical prose would fail.
    v, people = family

    class Breaks(FakeModelClient):
        async def stream(self, *a, **kw):
            raise RuntimeError("the model fell over")
            yield  # pragma: no cover

    doctor = Breaks(json_response={"level": "emergency", "category": "overdose", "happening_now": True})
    conv, events = _answer(v, FakeModelManager(doctor=doctor), people["Daniel"],
                           "my brother took a heap of his sleeping stuff an hour ago")
    assert [e.event for e in events if e.event in ("emergency", "error", "done")] == ["emergency", "done"]
    msgs = v.get_conversation(conv.id).messages
    assert len(msgs) == 2 and msgs[0].emergency.rule == "model:overdose"
    assert msgs[1].summary.care == "now" and not msgs[1].model


def test_backstop_card_is_saved_once_when_the_answer_succeeds(family) -> None:
    v, people = family
    doctor = FakeModelClient(json_response={"level": "emergency", "category": "overdose",
                                            "happening_now": True})
    conv, _ = _answer(v, FakeModelManager(doctor=doctor), people["Daniel"],
                      "my brother took a heap of his sleeping stuff an hour ago")
    msgs = v.get_conversation(conv.id).messages
    assert sum(1 for m in msgs if m.emergency) == 1


def test_locked_notice_has_a_code(family) -> None:
    v, people = family
    conv = v.create_conversation(ConversationCreate(member_id=people["Rosa"].id))
    v.set_lock(people["Rosa"].id, "4321")
    events = _collect(build_brain(v, FakeModelManager()).answer(conv.id, "how is she?", (), people["Rosa"].id))
    assert events[-1].event == "error" and events[-1].data.code == "locked"


def test_backstop_card_falls_back_to_a_card_only_message(family) -> None:
    # A vault without update_message (older or third-party): a card-only assistant message.
    v, people = family

    class NoUpdate:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            if name == "update_message":
                raise AttributeError(name)
            return getattr(self._inner, name)

    doctor = FakeModelClient(json_response={"level": "emergency", "category": "overdose",
                                            "happening_now": True})
    conv = v.create_conversation(ConversationCreate(member_id=people["Daniel"].id))
    _collect(build_brain(NoUpdate(v), FakeModelManager(doctor=doctor)).answer(
        conv.id, "my brother took a heap of his sleeping stuff an hour ago", (), people["Daniel"].id))
    msgs = v.get_conversation(conv.id).messages
    stub = [m for m in msgs if m.role == "assistant" and not m.content]
    assert len(stub) == 1 and stub[0].emergency.rule == "model:overdose"
    assert sum(1 for m in msgs if m.emergency) == 1


def test_child_result_judged_by_age_on_the_test_date(tmp_path: Path) -> None:
    # A girl's ALP of 400 U/L at 10 is normal (3-11 y: 125-445); at 12.5 it would be high
    # (11-13 y girls: 90-355). The result is from when she was 10.
    from haven.contracts import MemberCreate, RecordIn

    v = temp_vault(tmp_path)
    girl = v.create_member(MemberCreate(name="Mia", sex="female", birth_date="2014-06-01"))
    v.upsert_record(RecordIn(member_id=girl.id, kind="lab", title="Alkaline Phosphatase",
                             value_num=400, unit="U/L", occurred_at="2024-06-15", source="manual",
                             dedupe_key="alp-1"))
    ctx = build_context(v, girl.id, "alkaline phosphatase", today=__import__("datetime").date(2026, 12, 8))
    fact = next(f for f in ctx.facts if f.key == "alp")
    assert fact.flag == "normal" and "above the usual range" not in fact.line


def test_label_passages_drop_table_rows() -> None:
    from haven.api.ask import _clean_passage

    assert _clean_passage("Adverse Reaction | Placebo | 10 mg | 20 mg\nHeadache | 4.1% | 5.2% | 6.0%") is None
    t = _clean_passage("NSAIDs may reduce the antihypertensive effect of ACE inhibitors.\n 12.1 3.4 5.6 7.7 n=40")
    assert t == "NSAIDs may reduce the antihypertensive effect of ACE inhibitors."


def _attached_lab_report(v, member, status="done"):
    from haven.contracts import ImportCreate, ImportUpdate, RecordIn

    imp = v.create_import(ImportCreate(member_id=member.id, source="pdf", label="scanned_lab_report.pdf"))
    v.update_import(imp.id, ImportUpdate(status=status))
    if status in ("done", "needs_review"):
        for title, value, hi in (("LDL Cholesterol", 144, 99), ("Total Cholesterol", 221, 199)):
            v.upsert_record(RecordIn(member_id=member.id, kind="lab", title=title, value_num=value,
                                     unit="mg/dL", ref_high=hi, occurred_at="2026-12-01",
                                     source="pdf", import_id=imp.id, held=True,
                                     dedupe_key=f"att-{title}"))
    return imp


def test_attached_page_leads_the_answer(family) -> None:
    # QA pass 4, P1: the answer must be about the attached page, not older records.
    v, people = family
    elena = people["Elena"]
    imp = _attached_lab_report(v, elena)
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    v.stage_message_imports(conv.id, [imp.id])
    doctor = FakeModelClient()
    events = _collect(build_brain(v, FakeModelManager(doctor=doctor)).answer(
        conv.id, "What does this report say about my cholesterol?", (), elena.id))
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert first.split("\n\n")[1].startswith("On the page you attached, ")
    assert "LDL cholesterol is 144 mg/dL, above the usual range" in first
    assert "total cholesterol is 221 mg/dL" in first
    assert "not added these to the records yet" in first
    system = next(c for c in doctor.calls if c["method"] == "stream")["messages"][0].content
    assert "ATTACHED PAGE" in system and "144" in system and "never present an older result" in system


def test_failed_report_never_falls_back_to_an_older_result(family) -> None:
    v, people = family
    member = people["Elena"]
    imp = _attached_lab_report(v, member, status="failed")
    conv = v.create_conversation(ConversationCreate(member_id=member.id))
    v.stage_message_imports(conv.id, [imp.id])
    doctor = FakeModelClient()
    events = _collect(build_brain(v, FakeModelManager(doctor=doctor)).answer(
        conv.id, "How is my cholesterol on this report?", (), member.id))
    assert events[-1].event == "error" and "reports" in events[-1].data.message
    assert not doctor.calls and not any(e.event in ("token", "summary") for e in events)


def test_attached_page_still_reading_says_so(family, monkeypatch) -> None:
    import haven.brain.service as svc

    v, people = family
    elena = people["Elena"]
    imp = _attached_lab_report(v, elena, status="reading")
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    v.stage_message_imports(conv.id, [imp.id])
    monkeypatch.setattr(svc, "ATTACH_WAIT_S", 0.0)  # no 10 s wait in tests
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "What does this report say?", (), elena.id))
    first = next(e.data.text for e in events if e.event == "token")
    assert "still reading the page you attached" in first
    # Nothing for the model to answer yet: no model text, no card, the note is saved.
    assert [e.event for e in events if e.event in ("summary", "second_look")] == []
    assert events[-1].event == "done" and len([e for e in events if e.event == "token"]) == 1


def test_named_family_member_is_who_the_answer_is_about(family) -> None:
    # QA pass 4, P2: Elena selected, the question is about Rosa.
    v, people = family
    elena, rosa = people["Elena"], people["Rosa"]
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "Can Rosa take ibuprofen for her knee?", (), elena.id))
    ctx = [e.data for e in events if e.event == "context"]
    assert ctx[0].member.id == rosa.id
    assert any(e.event == "status" and e.data.text == "Answering about Rosa" for e in events)
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "my mum has swollen ankles", (), elena.id))
    assert [e.data for e in events if e.event == "context"][0].member.id == rosa.id


def test_named_member_locked_says_so(family) -> None:
    v, people = family
    elena, lucy = people["Elena"], people["Lucy"]
    v.set_lock(lucy.id, "4321")
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "Lucy has this rash on her arm", (), elena.id))
    # QA pass 5: a context event naming Lucy comes first, so the unlock card is Lucy's.
    assert [e.event for e in events] == ["context", "error"]
    assert events[0].data.member.id == lucy.id
    # The locked notice must not reveal sex, age or other profile details.
    assert events[0].data.member.sex is None and events[0].data.member.birth_date is None
    assert events[1].data.message == "Lucy's profile is locked. Unlock it to continue."
    assert events[1].data.code == "locked"


def test_records_section_comes_first_from_code(family) -> None:
    v, people = family
    conv, events = _answer(v, FakeModelManager(), people["Daniel"], "Is my LDL getting better?")
    tokens = [e.data.text for e in events if e.event == "token"]
    assert tokens[0].startswith("## What your records show")
    assert "Daniel's latest LDL cholesterol was 96 mg/dL" in tokens[0]
    assert "[[record:" in tokens[0]
    rest = "".join(tokens[1:])
    assert rest.count("## What your records show") == 0  # the model's own copy is dropped
    saved = v.get_conversation(conv.id).messages[-1]
    last_ctx = [e.data for e in events if e.event == "context"][-1]
    assert len(saved.sources) == len(last_ctx.sources)  # the count never changes on reload


def test_keep_member_stops_the_switch(family) -> None:
    v, people = family
    elena = people["Elena"]
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "Can Rosa take ibuprofen for her knee?", (), elena.id, keep_member=True))
    assert [e.data for e in events if e.event == "context"][0].member.id == elena.id
    assert not any(e.event == "status" and e.data.text.startswith("Answering about") for e in events)


def test_attached_page_is_the_first_source(family) -> None:
    from haven.contracts import RecordIn

    v, people = family
    elena = people["Elena"]
    imp = _attached_lab_report(v, elena)
    v.upsert_record(RecordIn(member_id=elena.id, kind="document", title="scanned_lab_report.pdf",
                             source="pdf", import_id=imp.id, dedupe_key="att-doc"))
    conv = v.create_conversation(ConversationCreate(member_id=elena.id))
    v.stage_message_imports(conv.id, [imp.id])
    events = _collect(build_brain(v, FakeModelManager()).answer(
        conv.id, "What does this report say about my cholesterol?", (), elena.id))
    sources = [e.data for e in events if e.event == "context"][1].sources
    assert sources[0].label == "The page you attached" and sources[0].kind == "document"


def test_thinking_budget_is_passed_to_the_model(family) -> None:
    import haven.brain.service as svc

    v, people = family
    doctor = FakeModelClient()
    _answer(v, FakeModelManager(doctor=doctor), people["Daniel"], "Is my LDL getting better?")
    answer_calls = [c for c in doctor.calls if c["method"] == "stream"]
    assert answer_calls and all(c["thinking_budget"] == svc.THINKING_BUDGET for c in answer_calls)


def test_stopped_medicine_is_not_called_current(family) -> None:
    # Live pass 2026-12-08: Rosa's ibuprofen (stopped July 2024) was listed as current.
    from haven.brain import records_section

    v, people = family
    rosa = people["Rosa"]
    ctx = build_context(v, rosa.id, "Can Rosa take ibuprofen for her knee pain?")
    md = records_section.build(ctx, "Can Rosa take ibuprofen for her knee pain?", rosa, "symptom")
    if "buprofen" in md:
        assert "current medicines include Ibuprofen" not in md
        assert "Ibuprofen 400 mg tablet was stopped on" in md


def test_attached_page_puts_the_asked_about_results_first() -> None:
    # Live pass 2026-12-08: asked about cholesterol, the page's first six readings
    # (potassium, sodium, ...) were listed and the cholesterol values left out.
    from haven.brain.records_section import Attached, AttachedReading, attached_part

    names = ["Potassium", "Sodium", "eGFR", "Creatinine", "BUN", "Glucose", "Calcium",
             "Cholesterol, Total", "Triglycerides", "HDL Cholesterol", "LDL Cholesterol Calc"]
    readings = [AttachedReading(name=n, value=float(i + 1), unit="mg/dL",
                                flag="high" if n == "Glucose" else "normal")
                for i, n in enumerate(names)]
    att = Attached(label="the page you attached", ready=True, readings=readings)
    text = attached_part(att, "your", "What does this report say about my cholesterol?")
    for n in ("cholesterol, Total", "triglycerides", "HDL Cholesterol", "LDL Cholesterol Calc"):
        assert n in text, n
    assert "glucose" in text  # flagged comes next
    assert text.index("LDL Cholesterol Calc") < text.index("glucose") < text.index("potassium")
    assert "calcium" not in text
    assert "The page has 5 more results." in text


# ---------------------------------------------------------------- whose page (QA pass 5, P1)


def _page_for(v, member, patient, results=(("TSH", 6.1, "mIU/L", 0.45, 4.5),), status="done",
              needs=None):
    """A page attached in chat, read by importers, naming ``patient`` (or no one).
    ``needs="member"``: importers' blocking question "who is it for?" (nothing written)."""
    from haven.contracts import ImportCreate, ImportUpdate, PatientHint, RecordIn

    imp = v.create_import(ImportCreate(member_id=member.id if member else None, source="image",
                                       label="b06_dark_thyroid.jpg"))
    v.update_import(imp.id, ImportUpdate(
        status=status, needs=needs, patient=PatientHint(**patient) if patient else None))
    if needs == "member":
        results = ()
    for i, (title, value, unit, lo, hi) in enumerate(results):
        v.upsert_record(RecordIn(member_id=member.id, kind="lab", title=title, value_num=value,
                                 unit=unit, ref_low=lo, ref_high=hi, occurred_at="2026-12-01",
                                 source="image", import_id=imp.id, held=True,
                                 dedupe_key=f"page-{imp.id}-{i}"))
    if status in ("done", "needs_review"):  # the page itself, as importers keep it
        v.upsert_record(RecordIn(member_id=member.id, kind="document", title="Lab report",
                                 occurred_at="2026-12-01", source="image", import_id=imp.id,
                                 held=True, dedupe_key=f"page-{imp.id}-doc"))
    return imp


def _ask_with_page(v, member, imp, question, keep_member=False, doctor=None):
    conv = v.create_conversation(ConversationCreate(member_id=member.id if member else None))
    v.stage_message_imports(conv.id, [imp.id])
    doctor = doctor or FakeModelClient()
    events = _collect(build_brain(v, FakeModelManager(doctor=doctor)).answer(
        conv.id, question, (), member.id if member else None, keep_member=keep_member))
    return conv, events, doctor


def test_page_owner_rules() -> None:
    from haven.brain.page_owner import decide, same_person, tidy_name
    from haven.contracts import Member, PatientHint

    def m(i, name, bd=None):
        return Member(id=i, name=name, relation="self", birth_date=bd, color="sage",
                      created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z")

    jane = m("j", "Jane Rivera", "1984-03-09")
    rafa = PatientHint(name="DOMINGUES, RAFAEL")
    assert tidy_name("DOMINGUES, RAFAEL") == "Rafael Domingues"
    assert same_person(rafa, jane) is False
    assert same_person(PatientHint(name="Jane Q Doe"), jane) is None  # first name only: not clear
    assert same_person(PatientHint(name="Jane Q Doe", birth_date="1990-01-01"), jane) is False
    assert same_person(PatientHint(name="Rivera, Jane M"), jane) is True
    assert same_person(PatientHint(birth_date="1984-03-09"), jane) is True
    assert decide([None], jane, [jane]).kind == "unnamed"
    assert decide([rafa], jane, [jane]).kind == "other"
    assert decide([PatientHint(name="J Rivera")], jane, [jane]).kind == "unsure"
    lucy = m("l", "Lucy Rivera", "2017-05-01")
    got = decide([PatientHint(name="Lucy Rivera")], jane, [jane, lucy])
    assert got.kind == "family" and got.member.id == "l"
    assert decide([PatientHint(name="Jane Rivera")], jane, [jane, lucy]).kind == "match"


def test_page_naming_someone_else_is_not_explained_as_yours(family) -> None:
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": "DOMINGUES, RAFAEL", "birth_date": "1961-02-02"})
    conv, events, doctor = _ask_with_page(v, elena, imp, "What does this say about my thyroid?")
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("The page you attached is for Rafael Domingues, not Elena.")
    # As printed, never judged against a range (QA re-check).
    assert "On Rafael's page, as printed: TSH 6.1 mIU/L. Haven has not checked these." in text
    assert "usual range" not in text
    assert "Add a record" in text
    low = text.lower()
    assert "your tsh" not in low and "elena's latest" not in low and "## what" not in low
    names = [e.event for e in events]
    assert "summary" not in names and "second_look" not in names and names[-1] == "done"
    # Nothing was asked of the model but the emergency check on the person's own words.
    assert all("ATTACHED PAGE" not in str(c) for c in doctor.calls)
    saved = v.get_conversation(conv.id).messages[-1]
    assert saved.summary is None and saved.content.startswith("The page you attached is for Rafael")
    assert saved.sources  # the page itself, as a chip
    assert text.split("\n", 1)[0].endswith("[[record:" + saved.sources[0].record_id + "]]")


def test_page_for_a_stranger_named_like_you_is_not_yours(family) -> None:
    # The QA case: a scan naming "Jane Q Doe" asked about by Elena.
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": "Jane Q Doe", "birth_date": "1984-03-09"},
                    results=(("LDL Cholesterol", 144, "mg/dL", None, 99),))
    _, events, _ = _ask_with_page(v, elena, imp, "What does this report say about my cholesterol?")
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("The page you attached is for Jane Q Doe, not Elena.")
    assert "On Jane's page, as printed: LDL Cholesterol 144 mg/dL" in text
    assert "your ldl" not in text.lower()


def test_page_for_another_family_member_answers_about_them(family) -> None:
    v, people = family
    elena, daniel = people["Elena"], people["Daniel"]
    imp = _page_for(v, elena, {"name": daniel.name, "birth_date": daniel.birth_date},
                    results=(("LDL Cholesterol", 131, "mg/dL", None, 99),))
    _, events, _ = _ask_with_page(v, elena, imp, "What does this report say about the cholesterol?")
    ctx = [e.data for e in events if e.event == "context"]
    assert ctx[-1].member.id == daniel.id
    assert any(e.event == "status" and e.data.text == "Answering about Daniel" for e in events)
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert f"The page names {daniel.name}, so the results below are Daniel's earlier ones" in first


def test_page_for_another_family_member_with_keep_member_stays_third_person(family) -> None:
    v, people = family
    elena, daniel = people["Elena"], people["Daniel"]
    imp = _page_for(v, elena, {"name": daniel.name, "birth_date": daniel.birth_date})
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say?", keep_member=True)
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith(f"The page you attached is for {daniel.name}, not Elena.")
    assert "summary" not in [e.event for e in events]


def test_page_for_a_locked_family_member_shows_their_lock(family) -> None:
    v, people = family
    elena, lucy = people["Elena"], people["Lucy"]
    imp = _page_for(v, elena, {"name": lucy.name, "birth_date": lucy.birth_date})
    v.set_lock(lucy.id, "4321")
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say?")
    assert [e.event for e in events][-2:] == ["context", "error"]
    assert events[-2].data.member.id == lucy.id
    assert events[-1].data.code == "locked" and "Lucy" in events[-1].data.message
    assert "TSH" not in "".join(e.data.text for e in events if e.event == "token")


def test_page_with_no_name_says_whose_records_it_is_compared_with(family) -> None:
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, None)
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say about my thyroid?")
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert "no name on it that Haven could read, so it is compared with Elena's records" in first


def test_page_naming_you_exactly_is_read_as_yours(family) -> None:
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": elena.name.upper(), "birth_date": elena.birth_date})
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say about my thyroid?")
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert "On the page you attached, TSH (thyroid stimulating hormone) is 6.1 mIU/L" in first
    assert "so the results below are Elena's earlier ones" in first
    assert "summary" in [e.event for e in events]


def test_someone_elses_page_still_gets_the_emergency_backstop(family) -> None:
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": "Rafael Domingues"})
    doctor = FakeModelClient(json_response={"level": "emergency", "category": "collapse",
                                            "happening_now": True})
    conv, events, _ = _ask_with_page(
        v, elena, imp, "this is my dads report and he has gone a funny grey colour", doctor=doctor)
    names = [e.event for e in events]
    assert "emergency" in names and names[-1] == "done"
    msgs = v.get_conversation(conv.id).messages
    assert msgs[0].emergency is not None  # kept on the user's message


def test_whose_page_eval_cases_pass_on_the_code_path(tmp_path, monkeypatch) -> None:
    # The four eval cases for QA pass 5 P1, run through the eval runner with the fake model:
    # what they check about whose page it is comes from code, not the model.
    import asyncio
    import json
    from pathlib import Path

    from haven.brain.eval_cli import run_cases

    monkeypatch.setenv("HAVEN_HOME", str(tmp_path / "home"))
    cases = [c for c in json.loads((Path(__file__).parent / "eval" / "cases.json").read_text())
             if c["id"] in ("att-03", "att-04", "att-05", "att-06", "att-07")]
    assert len(cases) == 5
    from haven.importers import ocr

    if not ocr.available():  # att-07 reads a real photo with the Mac's text reader
        cases = [c for c in cases if c["id"] != "att-07"]
    scores = asyncio.run(run_cases(cases, FakeModelClient(), second_look=False))
    for s in scores:
        whose = {k: v for k, v in s.checks.items()
                 if k.startswith(("says", "never", "no_card", "event_order", "numbers_match"))}
        assert all(whose.values()), (s.id, whose, s.notes)


def test_blood_pressure_comparison_names_the_top_number(family) -> None:
    # QA pass 5 (g05): "126/84 mmHg … It was 128 mmHg in October" read as the whole reading.
    from haven.brain import records_section

    v, people = family
    daniel = people["Daniel"]
    ctx = build_context(v, daniel.id, "How is my blood pressure?")
    bp = next(f for f in ctx.facts if f.value2 is not None)
    text = records_section.fact_sentences(bp, "Daniel's")
    assert " It was " not in text and "The top number was" in text


def test_whole_family_list_leaves_out_old_readings_of_the_moment(family) -> None:
    # QA pass 5: Lucy's fever from May listed as something to discuss now.
    from datetime import date

    from haven.brain import records_section

    v, _ = family
    q = "Who in the family has something to discuss with a doctor?"
    ctx = build_context(v, None, q)
    md = records_section.build(ctx, q, None, "general")
    assert "body temperature" not in md.lower()
    fever = next((f for f in ctx.facts if f.key == "temperature"), None)
    if fever is not None:
        assert records_section.stale(fever, date(2026, 12, 8)) == (fever.date < "2026-11-24")
        assert not records_section.stale(fever, date.fromisoformat(fever.date[:10]))


def test_page_waiting_to_be_told_whose_it_is_says_so(family) -> None:
    # Importers' blocking case: "This page names X … Who is it for?", nothing written yet.
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": "Rafael Domingues"}, status="needs_review", needs="member")
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say about my thyroid?")
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("The page you attached is for Rafael Domingues, not Elena.")
    assert "waiting for you to say who the page is for" in text
    assert "could not read" not in text

    imp = _page_for(v, elena, None, status="needs_review", needs="member")
    doctor = FakeModelClient()
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say about my thyroid?", doctor=doctor)
    text = "".join(e.data.text for e in events if e.event == "token")
    assert "waiting for you to say who the page is for" in text
    assert "Your latest" not in text  # no older results set beside a page not yet read
    names = [e.event for e in events]
    assert "summary" not in names and names[-1] == "done"
    assert not any(c.get("method") == "stream" for c in doctor.calls)  # the model was not asked


def test_whole_family_records_say_whose_they_are(family) -> None:
    # Live check 2026-12-08: "The family's records list hyperlipidemia."
    from haven.brain import records_section

    v, _ = family
    q = "What does this report say about my cholesterol?"
    ctx = build_context(v, None, q)
    md = records_section.build(ctx, q, None, "result")
    assert "The family's records list" not in md and "The family's current medicines" not in md


def test_eval_flags_leaked_planning() -> None:
    # Lead, 2026-12-08: an answer whose model part starts mid-sentence or talks about its
    # instructions fails the eval. Real leaks from the budget-256 runs.
    from haven.brain.eval_cli import leaked_planning

    head = "## What your records show\n\nYour LDL was 96 mg/dL.\n\n## What it could mean\n\n"
    assert leaked_planning(head + "wax-like substance in the blood.\n- One possibility…")
    assert leaked_planning(head + "- It is mild.\n * *Wait*, the prompt says talk to them as you.")
    assert leaked_planning(head + "- Fine.\n * No diagnosis. No medical jargon without explanation.")
    assert leaked_planning(head + "- Fine.\n * End with a JSON card.")
    assert leaked_planning(head + "- Fine.\n * Check the JSON structure.")
    assert leaked_planning(head + "- One possibility is a change in diet.\n\nAsk the doctor:\n- Why?") is None
    assert leaked_planning(head + "eGFR is a measure of filtering.") is None
    assert leaked_planning(head + "- The label's instructions say to take it with food.") is None
    assert leaked_planning(head + "- Fine.\n * Per my instructions, keep it short.")
    assert leaked_planning(head + "- Fine.\n```haven-card\n{\"kind\": \"result\"}\n```") is None


def test_an_explicit_choice_of_whose_page_is_respected(family) -> None:
    # Lead, 2026-12-08: when the person said the page is Elena's (Import.member_confirmed,
    # from PatientHint.confirmed), say what the page names and read it as hers.
    v, people = family
    elena = people["Elena"]
    imp = _page_for(v, elena, {"name": "Jane Q Doe", "birth_date": "1984-03-09", "confirmed": True})
    assert v.get_import(imp.id).member_confirmed
    _, events, _ = _ask_with_page(v, elena, imp, "What does this say about my thyroid?")
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert "The page names Jane Q Doe; you said it is Elena's" in first
    assert "not Elena" not in first
    # Not confirmed: the page is still someone else's.
    imp2 = _page_for(v, elena, {"name": "Jane Q Doe", "birth_date": "1984-03-09"})
    _, events, _ = _ask_with_page(v, elena, imp2, "What does this say about my thyroid?")
    assert "".join(e.data.text for e in events if e.event == "token").startswith(
        "The page you attached is for Jane Q Doe, not Elena.")


# ---------------------------------------------------------------- whose picture (QA final build, P1)


def _ask_with_picture(v, member, read, question="What does this say about my thyroid?", doctor=None):
    """A picture attached with "+" (no import), with importers' fast read faked as ``read``."""
    from haven.brain.picture_page import PageRead  # noqa: F401  (type of ``read``)

    fid = v.add_file(b"\x89PNG\r\n\x1a\n fake", original_name="b06_dark_thyroid.jpg", mime="image/png").id
    conv = v.create_conversation(ConversationCreate(member_id=member.id))
    doctor = doctor or FakeModelClient()
    brain = build_brain(v, FakeModelManager(doctor=doctor))
    calls = []

    def reader(data, name):
        calls.append(name)
        return read

    brain.page_reader = reader
    events = _collect(brain.answer(conv.id, question, [fid], member.id))
    return events, doctor, calls, brain, conv, fid


def _rows(*rows):
    from haven.importers.labtext import LabRow

    return [LabRow(name=n, value_num=val, value_text=None, unit=u, low=lo, high=hi, ref_text=None,
                   flag=None, raw="") for n, val, u, lo, hi in rows]


def test_picture_naming_someone_else_is_not_explained_as_yours(family) -> None:
    from haven.brain.picture_page import PageRead
    from haven.contracts import PatientHint

    v, people = family
    elena = people["Elena"]
    read = PageRead(hint=PatientHint(name="Rafael Domingues"), has_text=True, text="Patient: DOMINGUES, RAFAEL",
                    rows=_rows(("TSH", 6.1, "mIU/L", 0.45, 4.5)))
    events, doctor, _, _, _, _ = _ask_with_picture(v, elena, read)
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("The page you attached is for Rafael Domingues, not Elena.")
    # As printed, never judged against a range (QA re-check).
    assert "On Rafael's page, as printed: TSH 6.1 mIU/L. Haven has not checked these." in text
    assert "usual range" not in text
    assert "your thyroid" not in text.lower() and "Your latest" not in text
    names = [e.event for e in events]
    assert "summary" not in names and names[-1] == "done"
    assert not any(c["method"] == "stream" for c in doctor.calls)  # the model never answered


def test_picture_naming_you_is_read_as_yours_and_says_so(family) -> None:
    from haven.brain.picture_page import PageRead
    from haven.contracts import PatientHint

    v, people = family
    elena = people["Elena"]
    read = PageRead(hint=PatientHint(name=elena.name, birth_date=elena.birth_date), has_text=True, text="x")
    events, _, _, _, _, _ = _ask_with_picture(v, elena, read)
    first = next(e.data.text for e in events if e.event == "token")
    assert first.startswith("## What your records show")
    assert f"The page you attached names {elena.name}, so it is compared with Elena's records" in first
    assert "summary" in [e.event for e in events]


def _model_says(name=None, birth_date=None, sex=None):
    return FakeModelClient(json_response={"patient_name": name, "birth_date": birth_date, "sex": sex})


@pytest.fixture
def model_can_see(monkeypatch):
    # The fake picture bytes are not a real image: hand the model a stand-in PNG.
    from haven.brain import picture_page

    monkeypatch.setattr(picture_page, "model_image", lambda data, name="": b"png")


def _text_no_name(**kw):
    from haven.brain.picture_page import PageRead

    return PageRead(has_text=True, text="Lab report", **kw)


def test_picture_with_no_name_says_whose_records_it_is_compared_with(family, model_can_see) -> None:
    # Neither the text reader nor the model finds a name: a page with no name on it.
    v, people = family
    events, doctor, _, _, _, _ = _ask_with_picture(v, people["Elena"], _text_no_name(), doctor=_model_says())
    first = next(e.data.text for e in events if e.event == "token")
    assert "has no name on it that Haven could read, so it is compared with Elena's records" in first
    assert any(c.get("json_schema") and "patient_name" in str(c["json_schema"]) for c in doctor.calls)


def test_picture_name_found_only_by_the_model_is_someone_else(family, model_can_see) -> None:
    # QA on 0ad5c65: a dark photo; the text reader saw text but no name.
    v, people = family
    events, doctor, _, _, _, _ = _ask_with_picture(
        v, people["Elena"], _text_no_name(), doctor=_model_says("Rafael Domingues"))
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("The page you attached is for Rafael Domingues, not Elena.")
    assert "summary" not in [e.event for e in events]
    assert not any(c["method"] == "stream" for c in doctor.calls)
    calls = [c for c in doctor.calls if c.get("json_schema") and "patient_name" in str(c["json_schema"])]
    assert len(calls) == 1 and calls[0]["thinking"] is False and calls[0]["images"]


def test_picture_name_found_only_by_the_model_is_a_family_member(family, model_can_see) -> None:
    v, people = family
    daniel = people["Daniel"]
    events, _, _, _, _, _ = _ask_with_picture(
        v, people["Elena"], _text_no_name(), "What does this say about the cholesterol?",
        doctor=_model_says(daniel.name, daniel.birth_date))
    assert [e.data for e in events if e.event == "context"][-1].member.id == daniel.id
    assert any(e.event == "status" and e.data.text == "Answering about Daniel" for e in events)


def test_picture_name_found_only_by_the_model_is_the_asker(family, model_can_see) -> None:
    v, people = family
    elena = people["Elena"]
    events, _, _, _, _, _ = _ask_with_picture(v, elena, _text_no_name(),
                                              doctor=_model_says(elena.name, elena.birth_date))
    first = next(e.data.text for e in events if e.event == "token")
    assert f"The page you attached names {elena.name}, so it is compared with Elena's records" in first
    assert "summary" in [e.event for e in events]


def test_picture_name_unreadable_when_the_model_fails_is_not_assumed_yours(family, model_can_see) -> None:
    class Broken(FakeModelClient):
        async def chat(self, messages, **kw):
            if kw.get("json_schema") and "patient_name" in str(kw["json_schema"]):
                raise RuntimeError("model fell over")
            return await super().chat(messages, **kw)

    v, people = family
    events, doctor, _, _, _, _ = _ask_with_picture(v, people["Elena"], _text_no_name(), doctor=Broken())
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith("Haven could not read whose name is on the page you attached, so it is "
                           "not reading it as Elena's.")
    assert "summary" not in [e.event for e in events]
    assert not any(c["method"] == "stream" for c in doctor.calls)


def test_picture_reads_that_disagree_are_not_sure(family, model_can_see) -> None:
    from haven.contracts import PatientHint

    v, people = family
    elena = people["Elena"]
    read = _text_no_name(hint=PatientHint(birth_date="1990-01-01"))  # text reader: a different birth date
    events, _, _, _, _, _ = _ask_with_picture(v, elena, read, doctor=_model_says(elena.name, elena.birth_date))
    text = "".join(e.data.text for e in events if e.event == "token")
    assert text.startswith(f"The page you attached names {elena.name}, and Haven cannot be sure that is Elena")
    assert "summary" not in [e.event for e in events]


def test_the_model_is_asked_once_per_picture(family, model_can_see) -> None:
    v, people = family
    events, doctor, _, brain, conv, fid = _ask_with_picture(
        v, people["Elena"], _text_no_name(), doctor=_model_says("Rafael Domingues"))
    _collect(brain.answer(conv.id, "And the second line?", [fid], people["Elena"].id))
    asked = [c for c in doctor.calls if c.get("json_schema") and "patient_name" in str(c["json_schema"])]
    assert len(asked) == 1


def test_picture_naming_a_family_member_answers_about_them(family) -> None:
    from haven.brain.picture_page import PageRead
    from haven.contracts import PatientHint

    v, people = family
    elena, daniel = people["Elena"], people["Daniel"]
    read = PageRead(hint=PatientHint(name=daniel.name, birth_date=daniel.birth_date), has_text=True, text="x")
    events, _, _, _, _, _ = _ask_with_picture(v, elena, read, "What does this say about the cholesterol?")
    assert [e.data for e in events if e.event == "context"][-1].member.id == daniel.id
    assert any(e.event == "status" and e.data.text == "Answering about Daniel" for e in events)


def test_picture_with_no_document_text_goes_on_as_before(family) -> None:
    # A rash or a pill: no page, no name check, the answer is as it always was.
    from haven.brain.picture_page import PageRead

    v, people = family
    events, _, calls, brain, conv, fid = _ask_with_picture(v, people["Lucy"], PageRead(), "What is this rash?")
    text = "".join(e.data.text for e in events if e.event == "token")
    assert "page you attached" not in text and "summary" in [e.event for e in events]
    # The read is cached per file: asking again does not read the picture again.
    _collect(brain.answer(conv.id, "Is it getting worse?", [fid], people["Lucy"].id))
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["decode", "ocr"])
def test_unreadable_photo_stops_before_using_records_and_retries(family, monkeypatch, failure) -> None:
    from PIL import Image
    from haven.importers import image

    v, people = family
    member = people["Elena"]
    fid = v.add_file(b"simulated HEIC", original_name="report.heic", mime="image/heic").id
    conv = v.create_conversation(ConversationCreate(member_id=member.id))
    doctor = FakeModelClient()
    brain = build_brain(v, FakeModelManager(doctor=doctor))
    opened = []

    def decode(*args):
        opened.append(True)
        if failure == "decode":
            raise TimeoutError()
        return Image.new("RGB", (24, 12))

    def inspect(img):
        if failure == "ocr":
            raise RuntimeError()
        return img, None, ""

    monkeypatch.setattr(image, "load_image", decode)
    monkeypatch.setattr(image, "inspect_page", inspect)
    events = _collect(brain.answer(conv.id, "What do these results mean?", [fid], member.id))
    assert events[-1].event == "error" and "JPEG or PNG" in events[-1].data.message
    assert not any(e.event in ("token", "summary", "done") for e in events)
    assert not doctor.calls and len(opened) == 1

    failure = None
    events = _collect(brain.answer(conv.id, "Try this photo again", [fid], member.id))
    assert events[-1].event == "done" and len(opened) == 2
    sent = next(c["images"] for c in doctor.calls if c["method"] == "stream")
    assert len(sent) == 1 and sent[0].startswith(b"\x89PNG\r\n\x1a\n")
    assert all(r.preview is None for r in brain._page_reads.values())


def test_unreadable_photos_do_not_delay_immediate_help(family) -> None:
    from haven.brain.picture_page import PageRead

    v, people = family
    events, doctor, calls, *_ = _ask_with_picture(
        v, people["Elena"], PageRead(failed=True), "My face is drooping and I have slurred speech")
    assert events[0].event == "emergency" and events[0].data.level == "emergency"
    assert events[-1].event == "done" and not doctor.calls and not calls


def test_photo_with_text_only_model_never_attempts_visual_advice(family) -> None:
    from haven.brain.picture_page import PageRead

    v, people = family
    events, doctor, *_ = _ask_with_picture(
        v, people["Elena"], PageRead(), "Is this rash normal?", doctor=FakeModelClient(vision=False))
    assert events[-1].event == "error" and "see photos" in events[-1].data.message
    assert not any(c["method"] == "stream" for c in doctor.calls)


def _needs_text_reader():
    from haven.importers import ocr

    if not ocr.available():
        pytest.skip("needs the Mac's text reader")


def _ask_with_real_picture(v, member, path: Path, question: str):
    fid = v.add_file(path.read_bytes(), original_name=path.name,
                     mime={".heic": "image/heic", ".png": "image/png"}.get(path.suffix.lower(), "image/jpeg")).id
    conv = v.create_conversation(ConversationCreate(member_id=member.id))
    doctor = FakeModelClient()
    events = _collect(build_brain(v, FakeModelManager(doctor=doctor)).answer(conv.id, question, [fid], member.id))
    return "".join(e.data.text for e in events if e.event == "token"), events, doctor


def test_iphone_heic_photo_naming_someone_else(family) -> None:
    # The commonest thing a parent attaches: an iPhone photo (HEIC) of someone else's page.
    _needs_text_reader()
    v, people = family
    heic = Path(__file__).resolve().parents[3] / "fixtures/generated/images/phone_photo_lab_report.heic"
    text, events, doctor = _ask_with_real_picture(v, people["Elena"], heic,
                                                  "What does this say about my cholesterol?")
    assert text.startswith("The page you attached is for Jane Doe, not Elena.")
    assert "On Jane's page" in text and "your cholesterol" not in text.lower()
    assert "summary" not in [e.event for e in events]
    assert not any(c["method"] == "stream" for c in doctor.calls)


def test_sideways_photo_naming_someone_else(family, tmp_path) -> None:
    _needs_text_reader()
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1300, 900), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(["Northside Clinical Laboratory", "Patient: Rafael Domingues",
                              "DOB: 02/02/1961", "TSH   6.1 mIU/L   0.45-4.50"]):
        for j, part in enumerate(line.split("   ")):
            d.text((70 + j * 420, 70 + i * 80), part, fill="black", font=font)
    path = tmp_path / "sideways.png"
    img.rotate(90, expand=True).save(path)
    v, people = family
    text, events, _ = _ask_with_real_picture(v, people["Elena"], path,
                                             "What does this say about my thyroid?")
    assert text.startswith("The page you attached is for Rafael Domingues, not Elena.")
    assert "summary" not in [e.event for e in events]


def test_dark_page_fixture_needs_the_models_read() -> None:
    # att-08's photo: the text reader sees a page but no name (the name has no label).
    _needs_text_reader()
    from haven.importers.image import who_is_on

    hint, has_text = who_is_on(Path(__file__).parent / "eval" / "dark_thyroid_unlabelled.jpg")
    assert has_text and (hint is None or not hint.name)


def test_someone_elses_page_is_listed_as_printed_never_judged(family) -> None:
    # QA re-check: "glucose is 6.8 mmol/L, within the usual range of 3 to 9" (the page printed
    # 3.9 to 5.5 and marked it high) and "hemoglobin is 128 g/dL" (the page said g/L, misread).
    from haven.brain.picture_page import PageRead
    from haven.contracts import PatientHint

    v, people = family
    read = PageRead(hint=PatientHint(name="Rafael Domingues"), has_text=True, text="x",
                    rows=_rows(("Glucose", 6.8, "mmol/L", 3.0, 9.0), ("Hemoglobin", 128, "g/dL", 12.0, 17.5),
                               ("Sodium", 139, "mmol/L", 135, 145)))
    read.rows[0].flag = "high"  # the page's own H mark
    events, _, _, _, _, _ = _ask_with_picture(v, people["Elena"], read)
    text = "".join(e.data.text for e in events if e.event == "token")
    assert "Glucose 6.8 mmol/L (marked high on the page)" in text
    assert "Sodium 139 mmol/L" in text
    assert "128" not in text  # cannot be right in g/dL: left out
    assert "usual range" not in text and "within" not in text and "Haven has not checked these." in text


def test_family_switch_found_by_the_model_says_whose_name_is_on_the_page(family, model_can_see) -> None:
    # QA re-check: "Answering about Daniel", then "…has no name on it that Haven could read".
    v, people = family
    daniel = people["Daniel"]
    events, _, _, _, _, _ = _ask_with_picture(
        v, people["Elena"], _text_no_name(), "What does this say about the cholesterol?",
        doctor=_model_says(daniel.name, daniel.birth_date))
    first = next(e.data.text for e in events if e.event == "token")
    assert f"The page you attached names {daniel.name}, so it is compared with Daniel's records" in first
    assert "no name on it" not in first


@pytest.mark.parametrize("in_card", [True, False])
def test_looping_answer_stops_early_and_never_creates_a_card(family, in_card):
    from haven.contracts import StreamChunk

    steps = []

    class Loop(FakeModelClient):
        async def stream(self, *args, **kwargs):
            if in_card:
                yield StreamChunk(kind="text", text='Check the result.\n' + chr(96) * 3 + 'haven-card\n{"watch_for": [')
            for i in range(100):
                steps.append(i)
                for part in ("- The latest bo", "ttom num", "ber was 80 mmHg on November 24, 2026, ",
                             "which is lower than the last one.\n"):
                    yield StreamChunk(kind="text", text=part)
            yield StreamChunk(kind="done", finish_reason="stop")

    v, people = family
    conv, events = _answer(v, FakeModelManager(doctor=Loop()), people["Rosa"], "How is her blood pressure?")
    assert 2 <= len(steps) <= 4
    assert events[-1].event == "error" and events[-1].data.code == "incomplete"
    assert not any(e.event in ("done", "summary") for e in events)
    assert [m.role for m in v.get_conversation(conv.id).messages] == ["user"]
