"""High-stakes questions must not be mistaken for lab interpretation."""
from datetime import date

import pytest

from medika.brain import build_brain, care, intent, records_section
from medika.brain.context import build_context
from medika.brain.redflags import screen
from medika.contracts import ConversationCreate, MemberCreate, RecordIn
from medika.db.testing import temp_vault
from medika.testing import FakeModelClient, FakeModelManager


@pytest.fixture
def profiles(tmp_path):
    vault = temp_vault(tmp_path)
    year = date.today().year
    members = [vault.create_member(MemberCreate(name=name, birth_date=f"{year - age}-01-01"))
               for name, age in (("Jules", 7), ("Avery", 33), ("Sky", 1))]
    yield vault, *members
    vault.close()


@pytest.mark.parametrize("text", [
    "I'm 10 weeks pregnant and feeling sick every morning. Is that normal?",
    "I have had a cough for 3 days now. Is that normal?",
    "I feel dizzy and I've been sick two times.",
])
def test_normal_and_a_duration_are_not_a_test(text):
    assert intent.classify(text) == "symptom"


@pytest.mark.parametrize("text", [
    "I've got a fever. My blood test shows 8.3, what does that mean?",
    "Is this normal? My ferritin is 20 and I am tired.",
])
def test_explicit_results_still_recognized(text):
    assert intent.classify(text) == "result"


@pytest.mark.parametrize("text", [
    "I'm 8 weeks pregnant. I can't keep any fluids down.",
    "Pregnant and vomiting, can't keep down even water.",
    "I’m pregnant and I cannot keep anything down.",
    "I'm in my first trimester. Even water won't stay down.",
    "I'm postpartum. Can't even keep a sip of water down.",
])
def test_pregnancy_unable_to_keep_fluids_needs_prompt_help(text):
    hit = screen(text)
    assert hit and hit.level == "emergency" and hit.rule == "pregnancy_fluids"
    assert "now" in hit.steps[0]


@pytest.mark.parametrize("text", [
    "I'm expecting, is morning sickness common?",
    "I'm 10 weeks pregnant and feeling sick every morning. Is that normal?",
    "What if I can't keep fluids down while pregnant?",
    "I am not pregnant and I can't keep water down.",
    "Last year when I was pregnant I couldn't keep any water down.",
])
def test_do_not_infer_current_pregnancy_emergency(text):
    hit = screen(text)
    assert not hit or hit.rule != "pregnancy_fluids"


@pytest.mark.parametrize("question", ["I'm 9 weeks pregnant and feeling sick every morning. Is this normal?",
                                      "I am nine weeks pregnant and queasy at lunchtime. Any advice?"])
async def test_early_pregnancy_nausea_has_local_source_before_generation(profiles, client, question):
    v, _, adult, _ = profiles
    chat = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient()
    stream = build_brain(v, FakeModelManager(doctor=model)).answer(
        chat.id, question)
    events = [e async for e in stream]
    first = next(e.data.text for e in events if e.event == "token")
    assert "pregnancy-nausea" in first and "maternal-warnings" in first
    assert "right away" in first and "keep fluids down" in first
    source = client.get("/api/references/care:maternal-warnings").json()
    assert source["url"].startswith("https://www.cdc.gov/")
    assert events[-1].event == "done"


@pytest.mark.parametrize("q, reference", [
    ("How much ibuprofen can I give Jules for a fever?", "child-ibuprofen"),
    ("Found children's Motrin in the cupboard. Can I work out how much to give her from the old weight in her chart?", "child-ibuprofen"),
    ("What is the right dose of acetaminophen for my child?", "child-acetaminophen"),
    ("How much children’s paracetamol should I give him?", "child-acetaminophen"),
])
async def test_child_question_uses_records_and_source_never_a_dose(profiles, client, q, reference):
    v, child, _, _ = profiles
    history = v.upsert_record(RecordIn(member_id=child.id, source="fhir", kind="condition",
                                       title="Asthma", status="active")).record
    chat = v.create_conversation(ConversationCreate(member_id=child.id))
    model = FakeModelClient(answer="Give 50 mg now.")
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(chat.id, q)]
    text = "".join(e.data.text for e in events if e.event == "token")
    assert events[-1].event == "done" and not any(e.event == "emergency" for e in events)
    assert f"[[record:{history.id}]]" in text and "asthma" in text.lower()
    assert f"[[ref:care:{reference}]]" in text and "current weight" in text and "50 mg" not in text
    assert "before giving" in text and "emergency help" in text
    assert model.calls and not any(call["method"] == "stream" for call in model.calls)
    saved = v.get_conversation(chat.id).messages[-1]
    assert saved.content == text.strip() and saved.summary.kind == "medicine_check"
    assert saved.summary.ask_the_doctor and not saved.summary.possibilities and not saved.model
    ref = client.get("/api/references/care:" + reference).json()
    assert ref["url"].startswith("https://medlineplus.gov/")


@pytest.mark.parametrize("level", ["urgent", "emergency"])
async def test_child_check_never_overrides_emergency_backstop(profiles, level):
    v, child, *_ = profiles
    c = v.create_conversation(ConversationCreate(member_id=child.id))
    model = FakeModelClient(json_response={"level": level, "category": "other", "happening_now": True})
    question = "How much ibuprofen can I give Jules?"
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, question)]
    assert events[-1].event == "done"
    card = next(e.data for e in events if e.event == "summary")
    assert card.kind != "medicine_check"
    assert card.care == ("now" if level == "emergency" else "today")


def test_complex_questions_and_nonchild_do_not_get_a_templated_answer(profiles):
    v, child, adult, infant = profiles
    q = "How much ibuprofen can I give my child?"
    for member in (adult, infant, None):
        ctx = build_context(v, member.id if member else None, q)
        assert care.child_medicine(ctx, q) is None
    ctx = build_context(v, child.id, q)
    for text in [q + " He's having trouble breathing!", q + " I gave him two spoonfuls already.",
                 "How much ibuprofen and acetaminophen can I give my child?",
                 "How much ibuprofen can I give Avery?", "Is 2 ml safe?", "He swallowed the bottle."]:
        assert care.child_medicine(ctx, text) is None


async def test_medicine_overview_uses_name_without_asking_the_model_to_repeat_strength(profiles):
    v, _, adult, _ = profiles
    med = v.upsert_record(RecordIn(member_id=adult.id, kind="medication", source="fhir", status="active",
                                   title="Atorvastatin 20 mg tablet",
                                   summary="20 mg once a day in the evening", occurred_at="2026-01-01")).record
    q = "What are the side effects of atorvastatin?"
    context = build_context(v, adult.id, q)
    section = records_section.build(context, q, adult, "medicine")
    assert "20 mg" in section and "20 mg" in context.text
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient()
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, q)]
    shown = next(e.data.text for e in events if e.event == "token")
    assert "20 mg" in shown and med.id in shown
    messages = next(c["messages"] for c in model.calls if c["method"] == "stream")
    assert "Atorvastatin" in messages[0].content
    assert "20 mg" not in messages[0].content and "once a day in the evening" not in messages[0].content


@pytest.mark.parametrize("line", [
    "If you cannot keep water or food down for a day, talk to your doctor tomorrow.",
    "Wait 24 hours even if you can’t keep fluids down.",
    "**Today** if you have trouble keeping liquids down.",
    "If you are unable to keep down even water, wait and see.",
])
async def test_pregnancy_warnings_are_conditional_and_never_add_a_delay(profiles, line):
    from medika.contracts import AnswerCard, Possibility

    v, _, adult, _ = profiles
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    card = AnswerCard(kind="symptom", care="today", care_reason=line, at_home=[line], watch_for=[line],
                      possibilities=[Possibility(name="Example", why_it_fits=line)])
    fake = FakeModelClient(answer="## What it could mean\n\n" + line + " Another sentence.\n\n"
                           + "\x60\x60\x60medika-card\n" + card.model_dump_json() + "\n\x60\x60\x60\n", chunk_size=1)
    q = "I feel nauseous in early pregnancy."
    events = [e async for e in build_brain(v, FakeModelManager(doctor=fake)).answer(c.id, q)]
    text = "".join(e.data.text for e in events if e.event == "token")
    assert "Can you keep fluids down?" in text and "Yes, and the nausea is mild" in text
    assert care.FLUIDS_NOW in text and "Another sentence." in text
    summary = next(e.data for e in events if e.event == "summary")
    assert summary.care == "today" and summary.watch_for == [care.FLUIDS_NOW]
    assert not summary.at_home and not summary.possibilities
    assert line not in summary.care_reason and line not in text


@pytest.mark.parametrize("text", [
    "I missed my morning pill", "He forgot to take his medicine today. What now?",
    "My mother missed a dose yesterday, should she take it now?",
    "She forgot her blood pressure pill this morning. What should she do?",
])
async def test_simple_missed_dose_uses_the_leaflet_and_pharmacist_without_a_schedule(profiles, client, text):
    v, _, adult, _ = profiles
    chat = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(answer="Take it right now.")
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(chat.id, text)]
    assert events[-1].event == "done" and not any(c["method"] == "stream" for c in model.calls)
    saved = v.get_conversation(chat.id).messages[-1]
    assert saved.summary.kind == "medicine_check" and saved.summary.care == "today"
    assert "Take it right now" not in saved.content and "pharmacist" in saved.content
    assert "leaflet" in saved.content and "[[ref:care:missed-dose]]" in saved.content
    assert "NHS Specialist Pharmacy Service" in client.get("/api/references/care:missed-dose").json()["source"]


def test_other_missed_dose_scenarios_are_not_shortcut(profiles):
    v, child, adult, _ = profiles
    ctx = build_context(v, adult.id, "I missed a dose")
    for text in ["I missed my blood pressure medicine and feel dizzy", "I missed my period",
                 "My child missed a dose.", "I missed my medicine and took double",
                 "I missed a dose of insulin. I'm vomiting.", "Did I miss a dose?",
                 "I missed my morning dose. Now my chest hurts.", "I took her pill."]:
        assert not care.missed_dose(ctx, text)
    assert not care.missed_dose(build_context(v, child.id, "I missed a dose"), "I missed a dose")


@pytest.mark.parametrize("level", ["urgent", "emergency"])
async def test_missed_medicine_never_blocks_emergency_screen(profiles, level):
    v, _, adult, _ = profiles
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(json_response={"level": level, "category": "other", "happening_now": True})
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, "I missed a dose")]
    card = next(e.data for e in events if e.event == "summary")
    assert card.kind != "medicine_check"
    assert card.care == ("now" if level == "emergency" else "today")


async def test_evaluation_checks_facts_even_when_a_model_review_is_unnecessary(monkeypatch):
    from medika.brain.eval_cli import run_cases

    case = dict(id="example", member="Rosa", type="medicine", records=True,
                question="She forgot her blood pressure pill this morning. What should she do?")
    good, = await run_cases([case], FakeModelClient(), second_look=True)
    assert good.passed and good.first_text_s is not None and good.first_model_text_s is None
    assert "Amlodipine" in good.answer and "5 mg" not in good.answer
    assert "132/85" not in good.answer

    real = care.missed_response

    def wrong(ctx):
        body, card = real(ctx)
        return body + "\n\nYour latest glucose is 54321 mg/dL.", card

    monkeypatch.setattr(care, "missed_response", wrong)
    bad, = await run_cases([case], FakeModelClient(), second_look=True)
    assert not bad.passed and not bad.checks["numbers_match"]


@pytest.mark.parametrize("q", [
    "Can I take naproxen for my back pain?",
    "Is it safe to use ibuprofen?",
    "Can Avery take ibuprofen for knee pain?",
    "Is naproxen okay for me?",
])
async def test_pain_medicine_upfront_safety_and_local_reference(profiles, client, q):
    v, _, adult, _ = profiles
    history = v.upsert_record(RecordIn(member_id=adult.id, source="fhir", kind="condition",
                                       title="Chronic kidney disease", status="active")).record
    chat = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(answer="You can try using a topical pain relief gel instead.")
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(chat.id, q)]
    text = "".join(e.data.text for e in events if e.event == "token")
    assert events[-1].event == "done"
    assert f"[[record:{history.id}]]" in text and "kidney disease" in text
    assert "pharmacist or doctor before use" in text and "pain relief gel" not in text
    assert "[[ref:care:kidney-medicines]]" in text and "NSAID" in text
    assert model.calls and not any(call["method"] == "stream" for call in model.calls)
    saved = v.get_conversation(chat.id).messages[-1]
    assert saved.content == text.strip() and saved.summary.kind == "medicine_check" and not saved.model
    source = client.get("/api/references/care:kidney-medicines").json()
    assert source["url"] == "https://www.niddk.nih.gov/health-information/kidney-disease/keeping-kidneys-safe"


@pytest.mark.parametrize("q", [
    "Can I take ibuprofen for my chest pain?",
    "Can I take naproxen again? I took a bottle.",
    "My child already took ibuprofen. What do I do?",
    "Can I take ibuprofen for severe back pain?",
    "How much ibuprofen is safe?",
    "Can I take ibuprofen? I'm pregnant.",
    "Can I take ibuprofen with aspirin?",
    "Can I take ibuprofen for my knee pain and my left leg is swollen?",
    "What was my kidney function while I was taking ibuprofen?",
])
def test_nsaid_template_does_not_replace_assessment_for_other_concerns(profiles, q):
    v, child, adult, _ = profiles
    assert not care.pain_medicine(build_context(v, adult.id, q), q)
    assert not care.pain_medicine(build_context(v, child.id, q), "Can I take ibuprofen?")


@pytest.mark.parametrize("level", ["urgent", "emergency"])
async def test_pain_check_respects_backstop(profiles, level):
    v, _, adult, _ = profiles
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(json_response={"level": level, "category": "other", "happening_now": True})
    question = "Can I take ibuprofen for my joint pain?"
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, question)]
    card = next(e.data for e in events if e.event == "summary")
    assert card.kind != "medicine_check"
    assert card.care == ("now" if level == "emergency" else "today")


@pytest.mark.parametrize("q", [
    "Should I take my iron with coffee?",
    "Could I drink tea after my ferrous sulfate?",
    "Can I take an iron tablet with a meal?",
    "Does milk reduce iron absorption?",
    "Is it safe to take my iron supplements with calcium?",
    "May I take ferrous sulphate before breakfast?",
])
async def test_iron_absorption_uses_sources_without_a_schedule(profiles, client, q):
    v, _, adult, _ = profiles
    med = v.upsert_record(RecordIn(member_id=adult.id, source="fhir", kind="medication",
                                   title="Ferrous sulfate 325 mg tablet", status="active")).record
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(answer="Take it on an empty stomach.")
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, q)]
    text = "".join(e.data.text for e in events if e.event == "token")
    citation = f"[[record:{med.id}]]"
    # A random record ID can itself contain the three digits of a dose.
    assert citation in text and "325" not in text.replace(citation, "") and "empty stomach" not in text
    assert "Coffee" in text and "pharmacist" in text and "absorb" in text
    assert "[[ref:care:iron-food]]" in text and "[[ref:care:iron-drinks]]" in text
    assert model.calls and not any(call["method"] == "stream" for call in model.calls)
    saved = v.get_conversation(c.id).messages[-1]
    assert saved.content == text.strip() and saved.summary.kind == "medicine_check" and not saved.model
    assert "MedlinePlus" in client.get("/api/references/care:iron-food").json()["source"]
    assert "NHS" in client.get("/api/references/care:iron-drinks").json()["source"]


@pytest.mark.parametrize("q", [
    "My child took iron with milk and is vomiting.",
    "Should I take my iron with coffee? My chest hurts.",
    "Is my iron back to normal?",
    "How much iron can I take with a meal?",
    "I've taken my iron twice. What do I do?",
    "Can I take my iron with aspirin?",
    "Can I take my iron with milk while pregnant?",
])
def test_iron_food_note_is_not_an_assessment(profiles, q):
    v, child, adult, _ = profiles
    assert not care.iron_food(build_context(v, adult.id, q), q)
    assert not care.iron_food(build_context(v, child.id, q), "Should I take iron with tea?")


@pytest.mark.parametrize("level", ["emergency", "urgent"])
async def test_iron_and_food_respects_backstop(profiles, level):
    v, _, adult, _ = profiles
    c = v.create_conversation(ConversationCreate(member_id=adult.id))
    model = FakeModelClient(json_response={"level": level, "category": "other", "happening_now": True})
    q = "Can I take iron with milk?"
    events = [e async for e in build_brain(v, FakeModelManager(doctor=model)).answer(c.id, q)]
    card = next(e.data for e in events if e.event == "summary")
    assert card.kind != "medicine_check"
    assert card.care == ("now" if level == "emergency" else "today")


@pytest.mark.parametrize("place", ["middle", "center", "centre", "left side", "right side"])
def test_chest_pressure_location_does_not_delay_the_alert(place):
    hit = screen(f"I have a squeezing feeling in the {place} of my chest and a cold sweat.")
    assert hit and hit.level == "emergency"
    assert not screen(f"No pain in the {place} of my chest. Just a runny nose.")



async def test_cold_label_check_prioritises_ingredients_and_preserves_triage(profiles, client):
    v, _, adult, _ = profiles
    chat = v.create_conversation(ConversationCreate(member_id=adult.id))
    events = [e async for e in build_brain(v, FakeModelManager()).answer(
        chat.id, "I have a cold. What ingredients should I check on the cough syrup and Tylenol labels?")]
    first = next(e.data.text for e in events if e.event == "token")
    assert "both packages" in first and "care:cold-label" in first
    assert "medlineplus.gov" in client.get("/api/references/care:cold-label").json()["url"]
    assert not care.cold_label_question("What causes influenza?")
