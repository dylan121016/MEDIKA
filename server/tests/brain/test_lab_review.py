"""A lab question should be reproducible from the actual records, even without a model."""
import pytest

from medika.brain import build_brain
from medika.brain.context import build_context
from medika.brain.records_section import build
from medika.contracts import ConversationCreate, MemberCreate, RecordIn, SettingsPatch
from medika.db.testing import temp_vault
from medika.testing import FakeModelClient, FakeModelManager


@pytest.fixture
def family(tmp_path):
    vault = temp_vault(tmp_path)
    a, b = [vault.create_member(MemberCreate(name=name, birth_date="1988-05-04"))
            for name in ("Ada", "Ben")]
    yield vault, a, b
    vault.close()


def add(v, m, when, value, title="Ferritin", unit="ng/mL", **opts):
    return v.upsert_record(RecordIn(
        member_id=m.id, source="fhir", kind="lab", title=title, unit=unit,
        occurred_at=when, value_num=value, **opts)).record


def test_range_and_flags_belong_to_the_record(family):
    v, a, _ = family
    add(v, a, "2023-01-01", 30, ref_low=35, ref_high=200)
    add(v, a, "2024-01-01", 30, ref_low=20, ref_high=200)
    add(v, a, "2025-01-01", 30, ref_low=20, ref_high=200, flag="abnormal")
    s = v.lab_series(a.id)[0]
    assert [p.flag for p in s.points] == ["low", "normal", "abnormal"]
    assert [p.ref_low for p in s.points] == [35, 20, 20]
    assert s.what and "iron" in s.what.lower()
    assert build_context(v, a.id, "Ferritin").facts[0].flag == "abnormal"


def test_comparator_and_text_only_results_keep_their_own_units(family):
    v, a, _ = family
    add(v, a, "2024-01-01", None, "Marker A", "IU/L", value_text="<5")
    add(v, a, "2024-02-01", None, "Urine protein", None, value_text="Not detected")
    add(v, a, "2025-02-01", None, "Glucose", "mmol/L", value_text=">11")
    ctx = build_context(v, a.id, "What about my glucose?")
    assert ">11 mmol/L" in ctx.text and ">11 mg/dL" not in ctx.text
    assert "<5 IU/L" in ctx.text and "Not detected" in ctx.text
    records = build(ctx, "What about my glucose?", a, "result")
    assert ">11 mmol/L" in records and "above the usual range" not in records


def test_missing_unit_and_date_are_not_guessed(family):
    v, a, _ = family
    add(v, a, None, 5, "Glucose", None)
    add(v, a, "2024-01-01", 90, "Glucose", "mg/dL")
    ss = v.lab_series(a.id)
    assert len(ss) == 2
    unlabelled = next(s for s in ss if not s.unit)
    assert not unlabelled.latest.date and unlabelled.latest.flag is None
    assert not unlabelled.latest.range_source
    ctx = build_context(v, a.id, "glucose")
    assert "date unknown" in ctx.text and "5 mg/dL" not in ctx.text


def test_prior_citation_and_mixed_sources(family):
    v, a, _ = family
    prior = add(v, a, "2024-01-01", 55, provider="North")
    last = add(v, a, "2025-01-01", 42, provider="North")
    ctx = build_context(v, a.id, "Ferritin")
    f = ctx.facts[0]
    assert ctx.aliases.records[f.previous_alias].record_id == prior.id
    assert ctx.aliases.records[f.alias].record_id == last.id
    assert f"[{f.previous_alias}]" in build(ctx, "Ferritin", a, "result")
    add(v, a, "2026-01-01", 50, provider="South")
    f = build_context(v, a.id, "Ferritin").facts[0]
    assert f.trend_text is None and "provider" in f.comparison_note


async def test_chat_can_pin_two_older_readings_with_exact_sources(family):
    v, a, _ = family
    ids = [add(v, a, f"202{i}-01-01", value, ref_low=20, ref_high=150).id
           for i, value in enumerate((21, 37, 43))]
    client = FakeModelClient()
    chat = build_brain(v, FakeModelManager(doctor=client))
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in chat.answer(c.id, "What changed?", member_id=a.id, lab_ids=ids[1::-1])]
    first = next(e.data.text for e in events if e.event == "token")
    assert "21 ng/mL" in first and "37 ng/mL" in first and "16 ng/mL higher" in first
    assert "43 ng/mL" not in first
    assert all(f"[[record:{rid}]]" in first for rid in ids[:2])
    assert any("RESULTS SELECTED" in call["messages"][0].content for call in client.calls)
    assert {s.record_id for s in v.get_conversation(c.id).messages[0].sources} == set(ids[:2])


async def test_locked_cross_profile_and_held_selections_fail_closed_after_emergency(family):
    v, a, b = family
    hidden = add(v, a, "2025-01-01", 987, held=True)
    other = add(v, b, "2025-01-01", 987)
    v.set_lock(b.id, "4321")
    client = FakeModelClient()
    chat = build_brain(v, FakeModelManager(doctor=client))
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    for rid in (hidden.id, other.id, "missing"):
        events = [e async for e in chat.answer(c.id, "I can't breathe", member_id=a.id, lab_ids=[rid])]
        assert [e.event for e in events] == ["emergency", "error"]
        assert "987" not in events[-1].data.message
    assert not client.calls and not v.get_conversation(c.id).messages


def test_guide_range_has_origin_and_does_not_borrow_prior_report(family):
    v, a, _ = family
    v.update_settings(SettingsPatch(units="us"))
    add(v, a, "2020-04-01", 101, "LDL", "mg/dL", ref_high=120)
    add(v, a, "2021-04-01", 101, "LDL", "mg/dL")
    s = v.lab_series(a.id)[0]
    assert s.latest.range_source == "guide" and s.ref_high == 99 and s.latest.flag == "high"
    assert s.points[0].ref_high == 120 and s.points[0].flag == "normal"
    v.update_settings(SettingsPatch(units="metric"))
    assert [p.flag for p in v.lab_series(a.id)[0].points] == ["normal", "high"]


def test_results_keep_precision_without_a_pdf_decimal_hint(family):
    v, a, _ = family
    add(v, a, "2023-01-01", 1.025, "Urine specific gravity", "ratio", ref_low=1.005)
    add(v, a, "2023-01-01", 0.000018, "Example marker", "mg/L", ref_low=0.00001)
    add(v, a, "2023-02-01", 0.000012, "Example marker", "mg/L", ref_low=0.00001)
    ctx = build_context(v, a.id, "Example marker")
    assert "1.025" in ctx.text and "1.005" in ctx.text
    assert "0.000012 mg/L" in ctx.text and "0.00001 mg/L" in ctx.text
    assert "0.000006 mg/L lower" in build(ctx, "Example marker", a, "result")


def test_percent_differences_use_percentage_points(family):
    v, a, _ = family
    v.update_settings(SettingsPatch(units="us"))
    add(v, a, "2024-01-01", 6, "Hemoglobin A1c", "%")
    add(v, a, "2025-01-01", 5, "Hemoglobin A1c", "%")
    ctx = build_context(v, a.id, "A1c")
    assert "1 percentage point lower" in build(ctx, "A1c", a, "result")


def test_exact_date_with_same_month_and_uncertain_order(family):
    v, a, _ = family
    add(v, a, "2026-01-01", 21)
    add(v, a, "2026-01-01", 38, dedupe_key="repeat")
    add(v, a, "2026-01-09", 31)
    f = build_context(v, a.id, "Ferritin").facts[0]
    assert f.previous_alias is None and not f.trend_text and "same day" in f.comparison_note


def test_symptom_explanation_does_not_use_unrelated_trends(family):
    from medika.brain.records_section import for_explanation

    v, a, _ = family
    add(v, a, "2026-01-01", 14)
    add(v, a, "2026-01-01", 5.7, "Hemoglobin A1c", "%")
    add(v, a, "2026-01-01", 77, "Flagged", "mg/dL", flag="critical_high")
    ctx = build_context(v, a.id, "I have a headache. Can this be related to ferritin?")
    fact = next(f for f in ctx.facts if f.name == "Ferritin")
    text = for_explanation(ctx, f"Ferritin [{fact.alias}]", "symptom")
    assert "Ferritin" in text and "Flagged" in text and "Hemoglobin A1c" not in text
    assert "Hemoglobin A1c" in ctx.text  # full facts are still available to the verifier


def test_explanation_for_older_choices_does_not_inject_newer_measurements(family):
    from medika.brain.records_section import for_explanation
    from medika.brain.selection import ground_selection

    v, a, _ = family
    first = add(v, a, "2025-04-01", 34)
    add(v, a, "2026-04-01", 103)
    ctx = build_context(v, a.id, "What does this test tell me?")
    text = for_explanation(ctx, ground_selection(ctx, v, a, [first]), "result", selected=True)
    assert "34 ng/mL" in text and "103 ng/mL" not in text


@pytest.mark.parametrize("sentence,number", [
    ("Your latest ferritin is 13 ng/mL, so it is lower.", "13"),  # another test's number
    ("Your latest ferritin is 16 ng/mL.", "16"),  # actually a past value
    ("Your ferritin result was 32 mg/dL.", "32"),  # correct number, wrong unit
    ("Your ferritin is 32 ng/mL, which is in the normal range.", "32"),  # low on report
    ("Your ferritin level is **921 ng/mL**.", "921"),
    ("Your ferritin was 32.001 ng/mL.", "32.001"),
])
async def test_unsupported_personal_result_is_held_before_first_token_and_summary(family, sentence, number):
    from medika.testing import CANNED_CARD

    v, a, _ = family
    add(v, a, "2023-02-03", 16)
    add(v, a, "2025-02-03", 32, ref_low=35, ref_high=180)
    add(v, a, "2025-02-03", 13, "Hemoglobin", "g/dL")
    v.update_settings(SettingsPatch(second_look=False))
    card = CANNED_CARD.model_copy(update={"care_reason": sentence, "care": "today",
                                         "at_home": [sentence], "ask_the_doctor": [sentence]})
    fake = FakeModelClient(answer="## What it could mean\n\n" + sentence + " Talk to your doctor today."
                           + "\n\n```medika-card\n" + card.model_dump_json() + "\n```\n", chunk_size=1)
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    brain = build_brain(v, FakeModelManager(doctor=fake))
    events = [e async for e in brain.answer(c.id, "How are my ferritin and hemoglobin?", member_id=a.id)]
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert sentence not in answer and sentence not in v.get_conversation(c.id).messages[-1].content
    assert "Talk to your doctor today." in answer and "32 ng/mL" in answer
    summary = next(e.data for e in events if e.event == "summary")
    assert summary.care == "today" and sentence not in summary.model_dump_json()
    look = next(e.data for e in events if e.event == "second_look")
    assert look.verdict == "recheck" and number in look.note


async def test_selected_older_numbers_are_the_only_ones_used_in_comparison(family):
    v, a, _ = family
    earlier = [add(v, a, date, value).id for date, value in [("2021-02-02", 15), ("2022-01-01", 23)]]
    add(v, a, "2025-05-05", 42)
    fake = FakeModelClient(answer="## What it could mean\n\nYour ferritin was 15 ng/mL. "
                           "Your ferritin is 42 ng/mL. Your ferritin was 23 ng/mL.")
    chat = build_brain(v, FakeModelManager(doctor=fake))
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in chat.answer(c.id, "Compare these two.", member_id=a.id, lab_ids=earlier)]
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert "Your ferritin was 15" in answer and "Your ferritin was 23" in answer
    assert "42 ng/mL" not in answer


async def test_comparator_is_not_turned_into_exact_value(family):
    v, a, _ = family
    r = add(v, a, "2025-05-01", None, value_text="<5")
    fake = FakeModelClient(answer="## What it could mean\n\nYour ferritin is 5 ng/mL. "
                           "Ask your clinician how a result below the test limit is reported.")
    chat = build_brain(v, FakeModelManager(doctor=fake))
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in chat.answer(c.id, "What does this mean?", member_id=a.id, lab_ids=[r.id])]
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert "<5 ng/mL" in answer and "Your ferritin is 5" not in answer and "Ask your clinician" in answer


def test_guides_resolve_offline_and_only_use_catalogue_keys(client, family):
    from medika.knowledge import guides, labs

    v, a, _ = family
    add(v, a, "2024-01-01", 43)
    add(v, a, "2024-01-01", 0.03, "Unknown protein", "mg/L")
    series = {s.key: s for s in v.lab_series(a.id)}
    assert series["ferritin"].guide.title == "Understanding iron stores"
    assert series["unknown-protein"].guide is None
    assert len(guides.BY_KEY) == sum(len(keys) for keys, _ in guides._GROUPS)
    assert len(guides.BY_ID) == len(guides._GROUPS)
    for key, guide in guides.BY_KEY.items():
        assert labs.get(key).kind == "lab"
        assert all(labs.get(other).kind == "lab" for other in guide.related)
    for ref_id, guide in guides.BY_ID.items():
        r = client.get("/api/references/" + ref_id)
        assert r.status_code == 200
        ref = r.json()
        assert ref["url"] == guide.url and ref["url"].startswith("https://medlineplus.gov/lab-tests/")
        assert guide.insight in ref["summary_md"] and guide.question in ref["summary_md"]
        assert "MEDIKA" in ref["source"] and ref["updated"] == guides.CHECKED
    assert client.get("/api/references/guide:unsourced").status_code == 404


async def test_reading_guide_cited_before_generation_and_preserved_on_reload(family):
    v, a, _ = family
    rid = add(v, a, "2025-01-09", 37).id
    add(v, a, "2025-01-09", 4.1, "TSH", "mIU/L")
    client = FakeModelClient()
    chat = build_brain(v, FakeModelManager(doctor=client))
    thread = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in chat.answer(thread.id, "What matters about this?", member_id=a.id, lab_ids=[rid])]
    ref_id = "guide:ferritin-blood-test"
    first = next(e.data.text for e in events if e.event == "token")
    assert "[[ref:" + ref_id + "]]" in first and "inflammation" in first
    assert "thyroid" not in first.lower()
    assert any(ref_id == source.reference_id for source in v.get_conversation(thread.id).messages[-1].sources)
    assert any("recent infection" in call["messages"][0].content for call in client.calls)
    explain = [e async for e in chat.explain(rid)]
    assert "[[ref:" + ref_id + "]]" in next(e.data.text for e in explain if e.event == "token")


async def test_explain_an_old_result_shows_its_range_and_never_substitutes_a_later_one(family):
    vault, member, _ = family
    old = add(vault, member, "2021-01-02", 20, ref_low=25, ref_high=150)
    add(vault, member, "2026-01-02", 83, ref_low=10, ref_high=220)
    client = FakeModelClient()
    events = [e async for e in build_brain(vault, FakeModelManager(doctor=client)).explain(old.id)]
    first = next(e.data.text for e in events if e.event == "token")
    assert "20 ng/mL" in first and "25 to 150" in first and "83 ng/mL" not in first
    assert "[[ref:guide:ferritin-blood-test]]" in first
    assert any("RESULTS SELECTED" in call["messages"][0].content and
               "83 ng/mL" not in call["messages"][0].content for call in client.calls)


def test_held_reading_cannot_be_presented_as_confirmed_in_explain(app, client):
    vault = app.state.services.vault
    member = vault.create_member(MemberCreate(name="Jordan"))
    hidden = add(vault, member, "2025-04-04", 82, held=True)
    r = client.post("/api/explain", json={"record_id": hidden.id})
    assert r.status_code == 400 and "82" not in r.text


def test_direct_result_question_scopes_the_explanation_to_relevant_facts(family):
    from medika.brain.records_section import for_explanation
    v, a, _ = family
    v.update_settings(SettingsPatch(units="us"))
    add(v, a, "2024-04-01", 42)
    add(v, a, "2024-04-01", 5.5, "Hemoglobin A1c", "%")
    ctx = build_context(v, a.id, "What about my ferritin?")
    section = build(ctx, "What about my ferritin?", a, "result")
    evidence = for_explanation(ctx, section, "result")
    assert "42 ng/mL" in evidence and "5.5%" not in evidence
    assert "5.5%" in ctx.text  # original context retained for checks

def test_offline_lab_library_is_complete_and_independent_of_the_vault(client, family):
    from medika.knowledge import guides, labs

    v, a, _ = family
    original = client.get("/api/lab-library")
    assert original.status_code == 200
    rows = original.json()
    assert len(rows) == len({r["key"] for r in rows}) == sum(d.kind == "lab" for d in labs.LABS)
    assert all(r["what"] and set(r) == {"key", "title", "what", "codes", "aliases", "guide"} for r in rows)
    topics = {r["key"]: r for r in rows}
    assert "4548-4" in topics["hba1c"]["codes"]
    assert "blood sugar" in topics["hba1c"]["aliases"]
    assert {key for key, row in topics.items() if row["guide"]} == set(guides.BY_KEY)
    add(v, a, "2024-01-01", 8)
    assert client.get("/api/lab-library").json() == rows
    assert topics["ferritin"]["guide"] == v.lab_series(a.id)[0].guide.model_dump()

@pytest.mark.parametrize("bad", [
    "His HbA1c (5.7%) is also at the very top of the normal range.",
    "Ben’s A1c is 5.3%, in range.",
    "Ada's latest hemoglobin A1c was 5.7%.",
])
async def test_family_guard_checks_person_and_range_before_stream(family, bad):
    v, a, b = family
    v.update_settings(SettingsPatch(units="us"))
    add(v, a, "2025-01-01", 5.3, "Hemoglobin A1c", "%", ref_high=5.6)
    add(v, b, "2026-01-01", 5.7, "Hemoglobin A1c", "%", ref_high=5.6)
    good = "Ada's latest HbA1c was 5.3%. Ben's A1c (5.7%) is above the report range."
    client = FakeModelClient(answer="## What it could mean\n\n" + bad + " " + good, chunk_size=1)
    c = v.create_conversation(ConversationCreate(member_id=None))
    chat = build_brain(v, FakeModelManager(doctor=client))
    events = [e async for e in chat.answer(c.id, "Compare A1c for the family.", member_id=None)]
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert bad not in answer and bad not in v.get_conversation(c.id).messages[-1].content
    assert good in answer and any(e.event == "second_look" and e.data.verdict == "recheck" for e in events)

async def test_care_timing_and_fixed_source_for_current_persistent_swelling(family, client):
    from medika.testing import CANNED_CARD

    v, a, _ = family
    card = CANNED_CARD.model_copy(update={"care_reason": "Wait until your next annual checkup.", "care": "routine"})
    fake = FakeModelClient(answer="## What it could mean\n\nAsk about possible causes."
                           + "\n\n```medika-card\n" + card.model_dump_json() + "\n```\n", chunk_size=1)
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    brain = build_brain(v, FakeModelManager(doctor=fake))
    events = [e async for e in brain.answer(c.id, "Both my feet have been swollen for days.", member_id=a.id)]
    first = next(e.data.text for e in events if e.event == "token")
    assert "[[ref:care:leg-swelling]]" in first
    summary = next(e.data for e in events if e.event == "summary")
    assert summary.care == "this_week" and "annual" not in summary.care_reason
    ref = client.get("/api/references/care:leg-swelling")
    assert ref.json()["url"] == "https://www.nhs.uk/conditions/oedema/"

async def test_small_model_does_not_publish_a_draft_or_guess_a_card(family):
    from medika.brain.stream import DRAFT_NOTICE

    v, a, _ = family
    add(v, a, "2025-02-01", 34)
    fake = FakeModelClient(model_id="medgemma-2-e4b-q4_k_m", chunk_size=1, answer=(
        "## What it could mean\n\nThe user is asking about two tests.\n"
        "Drafting the answer: hidden material.\n"
        '```medika-card\n{"care": "routine", "care_reason": "untrusted draft"}\n```\n'))
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    brain = build_brain(v, FakeModelManager(doctor=fake))
    events = [e async for e in brain.answer(c.id, "How is my ferritin?", member_id=a.id)]
    generated = [call for call in fake.calls if call["method"] == "stream"]
    assert generated and all(not call["thinking"] for call in generated)
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert "34 ng/mL" in answer and DRAFT_NOTICE in answer
    assert "asking" not in answer and "hidden material" not in answer
    assert not any(e.event == "summary" for e in events)
    saved = v.get_conversation(c.id).messages[-1].model_dump_json()
    assert "hidden material" not in saved and "untrusted draft" not in saved


@pytest.mark.parametrize("raw", ["## What it could mean\n\n", "## What your records show\nMade up.\n", ""])
async def test_ungrounded_card_without_explanation_is_discarded(family, raw):
    from medika.brain.stream import DRAFT_NOTICE

    v, ada, _ = family
    add(v, ada, "2025-02-01", 34)
    fake = FakeModelClient(chunk_size=1, answer=(
        raw + '```medika-card\n{"care": "routine", "care_reason": "unverified care"}\n```\n'))
    chat = v.create_conversation(ConversationCreate(member_id=ada.id))
    brain = build_brain(v, FakeModelManager(doctor=fake))
    events = [e async for e in brain.answer(chat.id, "How is my ferritin?", member_id=ada.id)]
    answer = "".join(e.data.text for e in events if e.event == "token")
    assert "34 ng/mL" in answer and DRAFT_NOTICE in answer
    assert not any(e.event == "summary" for e in events)
    assert "unverified care" not in v.get_conversation(chat.id).messages[-1].model_dump_json()


async def test_selected_dates_exclude_current_treatments_and_old_turns_from_model(family):
    v, a, _ = family
    old = add(v, a, "2023-01-01", 21)
    add(v, a, "2026-01-01", 87)
    v.upsert_record(RecordIn(member_id=a.id, kind="medication", source="fhir", title="Ferrous sulfate",
                             status="active", occurred_at="2026-03-14"))
    v.upsert_record(RecordIn(member_id=a.id, kind="condition", source="fhir", title="New example diagnosis",
                             status="active", occurred_at="2026-02-02"))
    client = FakeModelClient()
    chat = build_brain(v, FakeModelManager(doctor=client))
    thread = v.create_conversation(ConversationCreate(member_id=a.id))
    _ = [e async for e in chat.answer(thread.id, "What about my ferrous sulfate?", member_id=a.id)]
    client.calls.clear()
    _ = [e async for e in chat.answer(thread.id, "What does this measure?", member_id=a.id, lab_ids=[old.id])]
    for call in client.calls:
        visible = "\n".join(m.content for m in call["messages"])
        assert "ferrous sulfate" not in visible.lower() and "New example diagnosis" not in visible
        assert "87 ng/mL" not in visible
    main = [c for c in client.calls if c["method"] == "stream"]
    assert main
    for call in main:
        assert not call["tools"]
        prompt = "\n".join(m.content for m in call["messages"])
        assert "21 ng/mL" in prompt and "inflammation" in prompt
        assert "87 ng/mL" not in prompt and "ferrous sulfate" not in prompt.lower()
        assert "New example diagnosis" not in prompt


@pytest.mark.parametrize("revision", ["corrected", "unknown", "amended"])
def test_check_the_source_before_comparing_revised_reports(family, revision):
    from medika.brain.selection import ground_selection

    v, a, _ = family
    first = add(v, a, "2024-01-01", 10)
    last = add(v, a, "2025-01-01", 20, detail={"fhir_status": revision})
    ctx = build_context(v, a.id, "Ferritin")
    f = ctx.facts[0]
    assert f.trend_text is None and revision in f.line
    assert revision in build(ctx, "Ferritin", a, "result")
    selected = ground_selection(ctx, v, a, [first, last])
    assert revision in selected and "second reading is" not in selected



@pytest.mark.parametrize("question, keys", [
    ("How have my ferritin and hemoglobin changed together?", ["ferritin", "hemoglobin"]),
    ("Compare A1c, LDL, and TSH", ["hba1c", "ldl", "tsh"]),
    ("  Show me my glucose history? ", ["glucose"]),
    ("How did my eGFR change?", ["egfr"]),
    ("Chart 2276-4 VS hgb", ["ferritin", "hemoglobin"]),
    ("My hemoglobin results over time", ["hemoglobin"]),
    ("triglycerides trends", ["triglycerides"]),
    ("What was my last HDL level?", ["hdl"]),
    ("Plot my ferritin", ["ferritin"]),
    ("List my ALT results", ["alt"]),
    ("Compare ferritin and my breathing today", []),
    ("Compare WBC and LDL. How worried should I be?", []),
    ("Compare ferritin and hemoglobin since 2024", []),
    ("Compare neutrophils", []),  # fraction or absolute?
    ("Show my LDL history, I just passed out", []),
    ("What does my eGFR mean?", []),
    ("My chest hurts. Show my WBC history", []),
    ("Compare ferritin, glucose, A1c and cholesterol", []),
])
def test_complete_history_questions_only(question, keys):
    from medika.brain.comparison import requested
    assert requested(question) == keys


async def history(vault, person, question, ids=None, client=None):
    chat = build_brain(vault, FakeModelManager(doctor=client) if client else None)
    c = vault.create_conversation(ConversationCreate(member_id=person.id))
    events = [e async for e in chat.answer(c.id, question, member_id=person.id, lab_ids=ids or [])]
    assert events[-1].event == "done", events[-1]
    msg = vault.get_conversation(c.id).messages[-1]
    assert msg.role == "assistant"
    assert msg.content == "".join(e.data.text for e in events if e.event == "token").strip()
    return msg


async def test_dated_history_cites_every_point_without_loading_a_model(family):
    v, a, b = family
    v.update_settings(SettingsPatch(units="us"))
    for i, (f, h) in enumerate([(34, 13.1), (18, 12.4), (11, 11.6), (24, 12.5), (38, 13)]):
        when = f"202{i}-07-02"
        add(v, a, when, f, ref_low=15+i, ref_high=155, provider="A private hospital")
        add(v, a, when, h, "Hemoglobin", "g/dL")
    add(v, a, "2025-01-01", 444, held=True)
    add(v, b, "2026-01-01", 555)
    client = FakeModelClient()
    msg = await history(v, a, "How have my ferritin and hemoglobin changed together?", client=client)
    assert not client.calls and not msg.model
    assert "Both readings fell to their lowest values shown on July 2, 2022, then rose" in msg.content
    assert "on July 2, 2024" in msg.content and "than on July 2, 2023" in msg.content
    assert "0.5 g/dL higher" in msg.content
    assert "14 ng/mL higher" in msg.content
    assert not any(word in msg.model_dump_json() for word in ["444 ng/mL", "555 ng/mL", "A private hospital"])
    points = [s for s in msg.sources if s.reading]
    assert len(points) == len({s.record_id for s in points}) == 10
    assert all(s.reading.comparable and s.reading.calculated for s in points)
    assert [s.reading.ref_low for s in points[:5]] == [15, 16, 17, 18, 19]
    assert [s.reading.value for s in points[5:]] == [13.1, 12.4, 11.6, 12.5, 13]
    assert any(s.reference_id == "guide:ferritin-blood-test" for s in msg.sources)
    assert len([s for s in msg.sources if s.visit_question and s.visit_question in msg.content]) == 2


async def test_comparison_only_uses_common_dates_and_never_fills_gaps(family):
    v, a, _ = family
    for y, f in [(2021, 44), (2023, 19), (2025, 50)]:
        add(v, a, f"{y}-02-01", f)
    for y, h in [(2021, 9), (2022, 10), (2023, 12), (2024, 14)]:
        add(v, a, f"{y}-02-01", h, "Hemoglobin", "g/dL")
    msg = await history(v, a, "Compare my ferritin & Hgb")
    assert "From February 1, 2021 to February 1, 2023, the two numbers moved in opposite directions" in msg.content
    assert len([s for s in msg.sources if s.reading]) == 7
    add(v, a, "2021-02-01", 50, "Glucose", "mg/dL")
    add(v, a, "2021-03-01", 60, "Glucose", "mg/dL")
    msg = await history(v, a, "Compare ferritin and glucose")
    assert "fewer than two dates in common" in msg.content


@pytest.mark.parametrize("options, reason", [
    ({"provider": "Other"}, "different provider"),
    ({"value_text": "<11"}, "limit"),
    ({"occurred_at": None}, "date is missing"),
    ({"occurred_at": "2025-06-10"}, "same day"),
    ({"detail": {"fhir_status": "corrected"}}, "version"),
])
async def test_uncertain_comparison_preserves_readings_without_numeric_change(family, options, reason):
    v, a, _ = family
    add(v, a, "2025-06-10", 30, provider="One")
    add(v, a, options.pop("occurred_at", "2024-01-01"), None if "value_text" in options else 18, **options)
    msg = await history(v, a, "Compare ferritin")
    assert reason in msg.content
    assert "higher" not in msg.content and "lower" not in msg.content
    points = [s.reading for s in msg.sources if s.reading]
    assert len(points) == 2 and all(not p.comparable for p in points)


async def test_history_limit_is_visible_and_selection_can_go_farther_back(family):
    from medika.brain.comparison import SELECTED

    v, a, _ = family
    ids = [add(v, a, f"20{i:02}-03-01", 20+i).id for i in range(10)]
    msg = await history(v, a, "Chart my ferritin")
    assert "last 8" in msg.content
    assert [s.record_id for s in msg.sources if s.reading] == ids[-8:]
    msg = await history(v, a, SELECTED, ids[:2])
    assert [s.record_id for s in msg.sources if s.reading] == ids[:2]
    assert "1 ng/mL higher" in msg.content
    assert "2009" not in msg.content


async def test_model_answer_has_snapshots_only_for_cited_member_labs(family):
    v, a, b = family
    ids = [add(v, a, f"202{i}-01-01", i+25).id for i in range(3)]
    add(v, b, "2022-01-01", 700)
    for selected in [ids[:2], []]:
        msg = await history(v, a, "What does my ferritin mean?", selected, FakeModelClient())
        assert {s.record_id for s in msg.sources if s.reading} == set(selected or ids[-2:])
        assert all(not s.reading.calculated for s in msg.sources if s.reading)



@pytest.mark.parametrize("left, right, shape", [
    ([12, 18, 14], [11, 16, 15], "highest"),
    ([18, 12, 14], [16, 11, 15], "lowest"),
    ([12, 18, 14], [15, 12, 15], None),
    ([12, 18, 18], [11, 16, 15], None),
    ([12, 18, 14, 11], [11, 16, 17, 15], None),
    ([12, 18, 14, 19], [11, 16, 15, 20], None),
])
async def test_shared_low_and_high_require_a_single_matching_turn(family, left, right, shape):
    v, a, _ = family
    for i, (x, y) in enumerate(zip(left, right, strict=True)):
        add(v, a, f"202{i}-01-04", x)
        add(v, a, f"202{i}-01-04", y, "Hemoglobin", "g/dL")
    answer = await history(v, a, "Compare ferritin and hemoglobin")
    if shape:
        assert f"their {shape} values shown on January 4, 2021" in answer.content
    else:
        assert "values shown on" not in answer.content


async def test_history_handles_separate_units_missing_reports_and_critical_flag(family):
    v, a, _ = family
    add(v, a, "2024-03-04", 17, "Glucose", None)
    add(v, a, "2025-03-04", 82, "Glucose", "mg/dL")
    add(v, a, "2025-04-20", None, "Ferritin", "ng/mL", value_text="<3", flag="critical_low")
    for request in ["Compare glucose", "My TSH history", "Compare ferritin and TSH"]:
        msg = await history(v, a, request)
        assert not msg.sources and "Open Health" in msg.content
    msg = await history(v, a, "What is my latest ferritin result?")
    assert "<3 ng/mL" in msg.content and "marked critical" in msg.content
    assert not msg.sources[0].reading.comparable and msg.sources[0].reading.value is None



@pytest.mark.parametrize("level", ["self_care", "routine", "this_week", "today", "now"])
async def test_result_explanations_do_not_offer_a_diagnosis_or_imply_recovery(family, level):
    from medika.contracts import AnswerCard, Possibility

    v, a, _ = family
    v.update_settings(SettingsPatch(units="us", country="US", emergency_number="911"))
    add(v, a, "2025-02-03", 32, ref_low=15, ref_high=150)
    question = "What else affects this test?"
    claim = "Your iron levels appear to be improving based on your recent lab results."
    card = AnswerCard(kind="general", care=level, care_reason=claim,
                      possibilities=[Possibility(name="Iron deficiency anemia")],
                      at_home=["Keep a daily diary"], watch_for=["New symptoms"], ask_the_doctor=[question])
    fake = FakeModelClient(answer="## What it could mean\n\nFerritin is related to stored iron. "
                           + claim + "\n\n```medika-card\n" + card.model_dump_json() + "\n```\n", chunk_size=1)
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in build_brain(v, FakeModelManager(doctor=fake)).answer(
        c.id, "What does my ferritin tell me about iron?", member_id=a.id)]
    text = "".join(e.data.text for e in events if e.event == "token")
    summary = next(e.data for e in events if e.event == "summary")
    assert claim not in text and claim not in summary.model_dump_json()
    assert summary.care == level and summary.kind == "result"
    assert summary.ask_the_doctor == [question] and summary.watch_for == ["New symptoms"]
    assert summary.call == ("911" if level == "now" else None)
    if level in ("self_care", "routine"):
        assert not summary.possibilities and not summary.at_home
    else:
        assert summary.at_home == card.at_home
    saved = v.get_conversation(c.id).messages[-1]
    assert saved.summary == summary and claim not in saved.content


@pytest.mark.parametrize("line,wrong", [
    ("Ask about the reasons for the slight increase in the March reading and if a repeat test is needed.", True),
    ("What could explain the drop in the earlier result?", True),
    ("Why did the November reading increase?", True),
    ("The November value fell slightly.", False),
    ("The second reading increased.", True),
    ("Daniel's March test was higher than the November reading.", False),
    ("The March reading is lower than the later one.", True),
    ("The reading from November was slightly higher than the one from March.", True),
    ("The result in March was a little higher than in November.", False),
    ("The later result was lower than the earlier one.", False),
    ("The first result is higher than the top of the range.", False),
    ("Both results are higher than the reference interval.", False),
    ("If the November reading increased, what would it mean?", False),
    ("Ask whether the November value rose.", False),
    ("The increase in the upper limit could make the flags look different.", False),
    ("The increase in the first week could have many causes.", False),
    ("The reading from March 2024 was lower than the later one.", False),
    ("The first results were higher than the second opinion indicated.", False),
    ("Blood glucose can change during the day.", False),
])
async def test_two_selected_dates_have_a_baseline_and_a_direction(family, line, wrong):
    from medika.contracts import AnswerCard

    v, a, _ = family
    first = add(v, a, "2026-03-31", 5.8, "Hemoglobin A1c", "%")
    last = add(v, a, "2026-11-05", 5.7, "Hemoglobin A1c", "%")
    card = AnswerCard(kind="result", care="routine", care_reason="", ask_the_doctor=[line])
    fake = FakeModelClient(answer="## What it could mean\n\n" + line + "\n\n"
                           + "```medika-card\n" + card.model_dump_json() + "\n```\n", chunk_size=1)
    chat = v.create_conversation(ConversationCreate(member_id=a.id))
    events = [e async for e in build_brain(v, FakeModelManager(doctor=fake)).answer(
        chat.id, "Explain these two results.", member_id=a.id, lab_ids=[last.id, first.id])]
    text = "".join(e.data.text for e in events if e.event == "token")
    summary = next(e.data for e in events if e.event == "summary")
    assert ("couldn’t match" in text) is wrong
    assert (line in text) != wrong
    assert bool(summary.ask_the_doctor) != wrong
    saved = v.get_conversation(chat.id).messages[-1]
    assert (line in saved.content) != wrong
    assert saved.summary == summary


def test_printed_kidney_unit_and_changing_lab_range(family):
    from medika.brain.checks import direction_mismatches
    from medika.brain.selection import ground_selection

    v, a, _ = family
    v.update_settings(SettingsPatch(units="us"))
    record = add(v, a, "2026-03-01", 85, "eGFR", "mL/min/1.73 m²")
    first = add(v, a, "2026-04-01", 105, "LDL", "mg/dL", ref_high=100)
    second = add(v, a, "2026-05-01", 105, "LDL", "mg/dL", ref_high=110)
    ctx = build_context(v, a.id, "Show the changes").readings_only()
    result = ground_selection(ctx, v, a, [record, first, second])
    assert "85 mL/min/1.73 m²" in result
    assert not direction_mismatches(result, ctx.facts)
    assert direction_mismatches("LDL on April 1, 2026, 105 mg/dL is normal.", ctx.facts)


def test_a_printed_bound_is_not_an_operand(family):
    from medika.brain.checks import ReadingCheck
    from medika.brain.selection import ground_selection

    v, a, _ = family
    first = add(v, a, "2026-01-01", None, value_text="<12")
    second = add(v, a, "2026-03-01", 22)
    ctx = build_context(v, a.id, "What changed?").readings_only()
    result = ground_selection(ctx, v, a, [first, second])
    assert "exact change" in result
    check = ReadingCheck(ctx.facts, selected=True)
    assert check.mismatch("Your reading went up by 10.")
    assert check.mismatch("The difference between the two values is ten units.")
    assert check.mismatch("The actual amount was somewhere between zero and 11.9.")
    assert check.mismatch("The value could be as high as 11.9.")
    assert not check.mismatch("The reported value was less than 12.")
    assert not check.mismatch("The exact difference is unknown.")
