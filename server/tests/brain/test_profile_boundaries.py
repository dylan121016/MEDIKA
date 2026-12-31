"""Conversation titles, history and attached files follow the people they used."""
import pytest
from fastapi.testclient import TestClient

from medika import db
from medika.app import create_app
from medika.brain import build_brain
from medika.contracts import ConversationCreate, ImportCreate, ImportUpdate, MemberCreate, MemberPatch, MessageIn, RecordIn
from medika.db.testing import accept_consent, temp_vault
from medika.errors import MemberLocked, NotFound
from medika.testing import FakeModelClient, FakeModelManager, TEST_TOKEN


@pytest.fixture
def household():
    with temp_vault() as v:
        accept_consent(v)
        a = v.create_member(MemberCreate(name="Morgan", relation="me"))
        b = v.create_member(MemberCreate(name="Leila", birth_date="1988-11-12", height_cm=167,
                                         notes="Private note", weight_kg=60, blood_type="B+"))
        v.upsert_record(RecordIn(member_id=b.id, source="manual", kind="lab", title="Ferritin",
                                 unit="ng/mL", value_num=22, occurred_at="2025-02-01"))
        yield v, a, b


async def ask(v, cid, member_id, words, doctor=None, attachments=()):
    brain = build_brain(v, FakeModelManager(doctor=doctor or FakeModelClient()))
    return [ev async for ev in brain.answer(cid, words, member_id=member_id, attachments=attachments)]


@pytest.mark.parametrize("owner", [True, False])
async def test_cross_person_and_family_history_follow_profile_locks(household, owner):
    v, a, b = household
    mid = a.id if owner else None
    c = v.create_conversation(ConversationCreate(member_id=mid))
    other = v.create_conversation(ConversationCreate(member_id=a.id))
    question = "How is Leila's ferritin?" if owner else "What should we ask the family doctor?"
    events = await ask(v, c.id, mid, question)
    assert events[-1].event == "done"
    assert len(v.get_conversation(c.id).messages) == 2
    v.set_lock(b.id, "1234")
    assert [item.id for item in v.list_conversations()] == [other.id]
    assert [item.id for item in v.list_conversations(member_id=a.id)] == [other.id]
    with pytest.raises(MemberLocked):
        v.get_conversation(c.id)
    doctor = FakeModelClient()
    events = await ask(v, c.id, mid, "I can't breathe", doctor)
    assert events[0].event == "emergency" and events[-1].data.code == "locked"
    assert not doctor.calls
    v.unlock(b.id, "1234")
    assert v.get_conversation(c.id).messages[0].content == question
    v.lock_again(b.id)
    with pytest.raises(MemberLocked):
        v.get_conversation(c.id)


async def test_open_family_answer_does_not_bind_to_people_left_out(household):
    v, a, b = household
    v.set_lock(b.id, "1234")
    c = v.create_conversation(ConversationCreate())
    events = await ask(v, c.id, None, "Any recent lab tests in my family?")
    assert events[-1].event == "done"
    assert len(v.get_conversation(c.id).messages) == 2
    assert v.list_conversations()[0].id == c.id


async def test_unassigned_locked_attempt_is_not_in_public_history(household):
    v, _, b = household
    v.set_lock(b.id, "1234")
    c = v.create_conversation(ConversationCreate())
    events = await ask(v, c.id, b.id, "What do my results mean?")
    assert events[-1].data.code == "locked"
    assert not v.list_conversations()
    with pytest.raises(MemberLocked):
        v.get_conversation(c.id)


async def test_switching_profiles_does_not_put_other_person_in_model_history(household):
    v, a, b = household
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    await ask(v, c.id, a.id, "How is Leila's ferritin?")
    doctor = FakeModelClient()
    await ask(v, c.id, a.id, "What is my blood pressure?", doctor)
    messages = next(call["messages"] for call in doctor.calls if call["method"] == "stream")
    assert not any("Leila" in message.content for message in messages)


async def test_locked_chat_file_cannot_be_attached_to_another_question(household):
    v, a, b = household
    attachment = v.add_file(b"Private notes on paper", original_name="report.txt")
    c = v.create_conversation(ConversationCreate(member_id=b.id))
    v.add_message(MessageIn(conversation_id=c.id, role="user", content="Hi", attachments=[attachment.id]))
    v.set_lock(b.id, "1234")
    with pytest.raises(MemberLocked):
        v.check_file_access(attachment.id)
    other = v.create_conversation(ConversationCreate(member_id=a.id))
    doctor = FakeModelClient()
    events = await ask(v, other.id, a.id, "What does this mean?", doctor, [attachment.id])
    assert not doctor.calls and events[-1].data.code == "locked"
    assert not v.get_conversation(other.id).messages


async def test_purge_also_removes_shared_conversations_using_this_profile(household):
    v, a, b = household
    shared = v.create_conversation(ConversationCreate(member_id=a.id))
    private = v.create_conversation(ConversationCreate(member_id=a.id))
    await ask(v, shared.id, a.id, "How is Leila's ferritin?")
    await ask(v, private.id, a.id, "My recent results?")
    v.delete_member(b.id, purge=True)
    with pytest.raises(NotFound):
        v.get_conversation(shared.id)
    assert v.get_conversation(private.id).messages


def test_locked_metadata_is_absent_from_the_api_and_stream(household):
    v, a, b = household
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        for url in ("/api/members", f"/api/members/{b.id}"):
            result = client.get(url)
            assert result.status_code == 200
            row = result.json() if isinstance(result.json(), dict) else result.json()[1]
            assert row["name"] == "Leila" and row["locked"]
            for field in ("notes", "blood_type", "birth_date", "weight_kg", "height_cm"):
                assert row[field] is None
        body = client.post(f"/api/conversations/{c.id}/messages", json={"content": "Leila has a cough"})
        assert body.status_code == 200 and "locked" in body.text
        assert "Private note" not in body.text and "1988-11-12" not in body.text
        assert client.get(f"/api/conversations/{c.id}").status_code == 423
        assert client.delete(f"/api/conversations/{c.id}").status_code == 423


@pytest.mark.parametrize("old", [False, True], ids=["current", "schema8"])
async def test_shared_messages_stay_private_after_upgrade_and_encrypted_restore(household, tmp_path, old):
    v, a, b = household
    chat = v.create_conversation(ConversationCreate(member_id=a.id))
    own = v.create_conversation(ConversationCreate(member_id=a.id))
    await ask(v, chat.id, a.id, "How is Leila's ferritin?")
    await ask(v, own.id, a.id, "What is my latest blood pressure?")
    v.set_lock(b.id, "1234")
    v.unlock(b.id, "1234")
    if old:
        # Recreate how a previous build actually stored/exported these rows.
        with v._tx() as conn:
            conn.execute("ALTER TABLE messages DROP COLUMN scope_json")
            db.set_meta(conn, "schema_version", "8")
    backup = v.export_zip(tmp_path / "family.medikabackup", passphrase="only synthetic records")
    if old:
        assert db.migrate(v._conn()) == db.SCHEMA_VERSION
        assert db.migrate(v._conn()) == db.SCHEMA_VERSION
        v.lock_again(b.id)
        assert not v.list_conversations()  # no way to tell which old threads used Leila
        v.unlock(b.id, "1234")
        assert v.get_conversation(chat.id).messages[0].scope_member_ids is None
    v.restore_zip(backup, passphrase="only synthetic records")
    assert v.is_locked(b.id)
    assert [c.id for c in v.list_conversations()] == ([] if old else [own.id])
    with pytest.raises(MemberLocked):
        v.get_conversation(chat.id)
    v.unlock(b.id, "1234")
    detail = v.get_conversation(chat.id)
    assert detail.messages[0].content == "How is Leila's ferritin?"
    assert "scope_member_ids" not in detail.model_dump_json()
    if old:
        # An unlocked legacy conversation can still be read, but unknown
        # history must not become input to a different person's new answer.
        doctor = FakeModelClient()
        await ask(v, chat.id, a.id, "What is my blood pressure?", doctor)
        context = next(call["messages"] for call in doctor.calls if call["method"] == "stream")
        assert not any("Leila" in m.content for m in context)


@pytest.mark.parametrize("action", ["cancel", "retry", "review", "password"])
def test_import_action_cannot_read_or_change_a_locked_import(household, action):
    v, a, b = household
    job = v.create_import(ImportCreate(member_id=b.id, source="pdf", label="Private lab label"))
    v.update_import(job.id, ImportUpdate(status="needs_review", needs="review"))
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        body = {"password": "not a secret"} if action == "password" else {"member_id": a.id}
        response = client.post(f"/api/imports/{job.id}/{action}", json=body)
        assert response.status_code == 423
        assert "Private lab label" not in response.text
        row = v.get_import(job.id)
        assert row.member_id == b.id and row.status == "needs_review"


def test_cannot_import_or_reassign_to_a_locked_profile(household):
    v, a, b = household
    job = v.create_import(ImportCreate(member_id=a.id, source="pdf", label="Lab label"))
    v.update_import(job.id, ImportUpdate(status="needs_review", needs="member"))
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        response = client.post("/api/imports", data={"member_id": b.id},
                               files={"files[]": ("demo.txt", b"Sample lab", "text/plain")})
        assert response.status_code == 423
        result = client.post(f"/api/imports/{job.id}/review", json={"member_id": b.id})
        assert result.status_code == 423
        assert v.get_import(job.id).member_id == a.id


@pytest.mark.parametrize("archived", [False, True])
def test_whole_vault_actions_require_open_profiles(household, archived):
    v, _, b = household
    v.set_lock(b.id, "1234")
    if archived:
        v.delete_member(b.id)
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        assert client.post("/api/vault/export", json={"passphrase": "test backup"}).status_code == 423
        files = {"file": ("demo.medikabackup", b"Sample", "application/octet-stream")}
        assert client.post("/api/vault/restore", files=files).status_code == 423
        assert client.post("/api/vault/erase", json={"confirm": "erase"}).status_code == 423
        assert client.get(f"/api/members/{b.id}/fhir").status_code == 423
        v.unlock(b.id, "1234")
        assert client.post("/api/vault/export", json={"passphrase": "test backup"}).status_code == 200
        assert client.get(f"/api/members/{b.id}/fhir").status_code == 200


def test_locked_attachment_cannot_be_reused_as_a_photo_or_a_document(household):
    v, a, b = household
    attachment = v.add_file(b"Private report", original_name="report.jpg")
    chat = v.create_conversation(ConversationCreate(member_id=b.id))
    v.add_message(MessageIn(conversation_id=chat.id, role="user", content="Photo", attachments=[attachment.id]))
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        assert client.get(f"/api/files/{attachment.id}").status_code == 423
        photo = {"photo_file_id": attachment.id}
        assert client.post("/api/members", json={"name": "Test", **photo}).status_code == 423
        assert client.patch(f"/api/members/{a.id}", json=photo).status_code == 423
        doc = {"member_id": a.id, "kind": "document", "title": "Copy", "file_id": attachment.id}
        assert client.post("/api/records", json=doc).status_code == 423


def test_rules_run_before_attachment_wait_without_storing_content_or_touching_a_model(household):
    v, a, b = household
    doctor = FakeModelClient()
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v,
                     model_manager=FakeModelManager(doctor=doctor), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        for who in [a.id, b.id, None]:
            data = {"content": "I can't breathe", "member_id": who}
            response = client.post("/api/ask/screen", json=data)
            assert response.status_code == 200
            assert response.json()["emergency"]["level"] == "emergency"
            assert response.json()["emergency"]["call"] == "120"  # CN default emergency number
            assert "1988-" not in response.text and "Private note" not in response.text
        assert client.post("/api/ask/screen", json={"content": "What is ferritin?"}).json() == {
            "emergency": None, "confirm_profile": False,
        }
        assert not v.list_conversations() and not doctor.calls


async def test_visit_target_follows_the_actual_answer_after_reopening(household):
    v, a, b = household
    c = v.create_conversation(ConversationCreate(member_id=a.id))
    await ask(v, c.id, a.id, "What are Leila's ferritin results?")
    await ask(v, c.id, a.id, "What about my blood pressure?")
    messages = v.get_conversation(c.id).messages
    assert [m.answered_for for m in messages] == [None, b.id, None, a.id]
    other = v.create_conversation(ConversationCreate())
    await ask(v, other.id, None, "What is in our family records?")
    assert v.get_conversation(other.id).messages[-1].answered_for is None


def test_private_profile_photo_never_leaks_and_can_be_removed(household):
    v, a, _ = household
    photo = v.add_file(b"First avatar", original_name="name.jpg")
    v.update_member(a.id, MemberPatch(photo_file_id=photo.id))
    v.set_lock(a.id, "4567")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        assert photo.id not in client.get("/api/members").text
        assert photo.id not in client.get(f"/api/members/{a.id}").text
        for suffix in ("", "/info", "/text", "/preview"):
            assert client.get(f"/api/files/{photo.id}{suffix}").status_code == 423
        v.unlock(a.id, "4567")
        assert client.get(f"/api/files/{photo.id}").content == b"First avatar"
        second = v.add_file(b"Second avatar")
        assert client.patch(f"/api/members/{a.id}", json={"photo_file_id": second.id}).status_code == 200
        assert client.get(f"/api/files/{photo.id}").status_code == 404
        assert client.patch(f"/api/members/{a.id}", json={"photo_file_id": None}).status_code == 200
        assert client.get(f"/api/files/{second.id}").status_code == 404


def test_remove_only_unshared_photos_when_deleting_a_chat(household):
    v, a, b = household
    files = [v.add_file(data) for data in (b"Only here", b"In another chat", b"Profile photo", b"Report", b"Import")]
    v.update_member(b.id, MemberPatch(photo_file_id=files[2].id))
    v.upsert_record(RecordIn(member_id=a.id, source="manual", title="Report", kind="document", file_id=files[3].id))
    imp = v.create_import(ImportCreate(member_id=a.id, source="image", label="Scan", file_id=files[4].id))
    v.update_import(imp.id, ImportUpdate(status="done"))
    chat = v.create_conversation(ConversationCreate(member_id=a.id))
    v.add_message(MessageIn(conversation_id=chat.id, role="user", content="Photo", attachments=[f.id for f in files]))
    other = v.create_conversation(ConversationCreate(member_id=a.id))
    v.add_message(MessageIn(conversation_id=other.id, role="user", content="Photo", attachments=[files[1].id]))
    v.delete_conversation(chat.id)
    with pytest.raises(NotFound):
        v.get_file(files[0].id)
    assert not v._blob_path(files[0].sha256).exists()
    for f in files[1:]:
        assert v.read_file(f.id)
    v.delete_conversation(other.id)
    with pytest.raises(NotFound):
        v.get_file(files[1].id)


def test_old_cleanup_must_not_unlink_a_concurrent_reimport(household, monkeypatch):
    v, *_ = household
    first = v.add_file(b"A new copy")
    remove = v._remove_file_blobs
    added = []

    def during_cleanup(*args):
        added.append(v.add_file(b"A new copy"))
        remove(*args)

    monkeypatch.setattr(v, "_remove_file_blobs", during_cleanup)
    v.delete_file(first.id)
    assert added[0].id != first.id and v.read_file(added[0].id) == b"A new copy"


def test_rejected_or_unreviewed_lines_stay_out_of_ordinary_answers_and_tool_results(household):
    from medika.brain.context import build_context
    from medika.brain.tools import Toolbox
    v, a, _ = household
    secret = "Ferritin 998 on the discarded line"
    original = v.add_file(b"fictional report", original_name="Lab report.pdf", kind="pdf")
    v.set_file_text(original.id, secret)
    doc = v.upsert_record(RecordIn(member_id=a.id, source="pdf", kind="document", title="Ferritin report",
                                  reviewed=True, detail={"left_out": 1}, file_id=original.id, search_text=secret)).record
    lab = v.upsert_record(RecordIn(member_id=a.id, source="pdf", kind="lab", title="Ferritin", value_num=38,
                                  reviewed=True, unit="ng/mL", file_id=original.id, occurred_at="2025-02-06",
                                  detail={"evidence": secret + " and ferritin 38"})).record
    held = v.upsert_record(RecordIn(member_id=a.id, source="pdf", kind="lab", title="Iron", value_num=998,
                                   held=True, file_id=original.id, occurred_at="2025-02-06")).record
    context = build_context(v, a.id, "Ferritin")
    assert "998" not in context.text and "38" in context.text
    tools = Toolbox(v, context)
    for item in (doc, lab, held):
        result = tools._t_get_record(context.aliases.record(item))
        assert "998" not in result.content and "document_text" not in result.content
    assert secret in v.file_text(original.id)  # still available to open the original


@pytest.mark.parametrize("photos", [False, True])
async def test_mixed_people_on_multiple_attached_pages_stop_before_comparison(household, photos):
    from medika.brain.picture_page import PageRead
    from medika.contracts import PatientHint
    v, a, b = household
    doctor = FakeModelClient()
    conv = v.create_conversation(ConversationCreate(member_id=a.id))
    brain = build_brain(v, FakeModelManager(doctor=doctor))
    attachments = []
    if photos:
        for who in [a, b]:
            attachments.append(v.add_file(b"\x89PNG\r\n\x1a\n" + who.name.encode(), kind="image",
                                           original_name=f"{who.name}.png", mime="image/png").id)
        brain.page_reader = lambda data, name: PageRead(hint=PatientHint(name=name.split(".")[0]),
                                                       has_text=True, text="Ferritin results")
    else:
        ids = []
        for who in [a, b]:
            imp = v.create_import(ImportCreate(member_id=a.id, source="pdf"))
            ids.append(imp.id)
            v.update_import(imp.id, ImportUpdate(status="done", patient=PatientHint(name=who.name)))
        v.stage_message_imports(conv.id, ids)
    events = [e async for e in brain.answer(conv.id, "Compare these results", attachments, a.id)]
    assert any(e.event == "error" and "separately" in e.data.message for e in events)
    assert not any(e.event == "token" for e in events)
    assert not doctor.calls
    assert set(v.get_conversation(conv.id).messages[-1].scope_member_ids) == {a.id, b.id}


def test_same_birth_date_and_last_name_do_not_make_twins_interchangeable(household):
    from medika.brain.page_owner import decide
    from medika.contracts import PatientHint
    v, *_ = household
    a, b = [v.create_member(MemberCreate(name=name, birth_date="2016-03-05"))
            for name in ["Ash Lake", "Sky Lake"]]
    other = PatientHint(name="Lake, Sky", birth_date=a.birth_date)
    assert decide([other], a, [a, b]).member.id == b.id
    assert decide([PatientHint(birth_date=a.birth_date)], a, [a, b]).kind == "unsure"
    assert decide([PatientHint(name="Ash Lake"), other], a, [a, b]).kind == "mixed"


@pytest.mark.parametrize("name,phrase", [
    ("Will", "Will my glucose go up?"),
    ("May", "My labs from May are above the range."),
    ("Rose", "Why do you think my glucose rose after dinner?"),
    ("April", "What did my April report say?"),
    ("Bill", "Where is my pharmacy bill?"),
    ("Mark", "Does the H mark mean high?"),
    ("Hope", "I hope the results are OK."),
    ("Miles", "I walked two miles today."),
    ("Grant", "Did I grant access to my health records?"),
    ("Ray", "Can you read my X-ray?"),
])
def test_an_ordinary_word_is_not_a_reason_to_open_someone_elses_chart(household, name, phrase):
    v, a, b = household
    person = v.create_member(MemberCreate(name=name + " Lane"))
    brain = build_brain(v, FakeModelManager())
    assert brain._switch_for_question(phrase, a) is None
    assert brain._switch_for_question(f"Can {name} take ibuprofen?", a).id == person.id
    assert brain._switch_for_question(f"How is {name}’s ferritin?", a).id == person.id
    assert brain._switch_for_question(f"Has {name} Lane had this test?", a).id == person.id


async def test_shared_first_name_asks_instead_of_guessing_or_opening_the_family(household):
    v, a, b = household
    other = v.create_member(MemberCreate(name="Leila Price"))
    v.set_lock(b.id, "1234")
    conv = v.create_conversation(ConversationCreate(member_id=a.id))
    doctor = FakeModelClient()
    for who in (a.id, other.id, None):
        for words in ("Are Leila's labs changing?", "Leila has a cough"):
            events = await ask(v, conv.id, who, words, doctor)
            assert [e.event for e in events] == ["error"]
            assert events[0].data.code == "choose_profile"
    events = await ask(v, conv.id, a.id, "Leila can't breathe", doctor)
    assert [e.event for e in events] == ["emergency", "error"]
    assert events[-1].data.code == "choose_profile"
    assert not doctor.calls and not v.get_conversation(conv.id).messages
    brain = build_brain(v, FakeModelManager())
    assert brain._switch_for_question("Leila Price’s ferritin?", a).id == other.id
    assert brain._switch_for_question("How is Leila Price?", other) is None
    v.unlock(b.id, "1234")
    events = [e async for e in brain.answer(conv.id, "Are Leila's labs changing?",
                                             member_id=b.id, keep_member=True)]
    assert next(e.data.member.id for e in events if e.event == "context") == b.id


async def test_shared_relation_does_not_silently_change_the_person_or_age(household):
    v, a, b = household
    older = v.create_member(MemberCreate(name="Alex Lane", relation="son", birth_date="2003-07-11"))
    v.create_member(MemberCreate(name="Alex Greene", relation="son", birth_date="2026-07-11"))
    brain = build_brain(v, FakeModelManager())
    assert brain._switch_for_question("My son's iron results", a) == "choose"
    assert brain._switch_for_question("My son Alex Lane's iron results", a).id == older.id
    assert brain._switch_for_question("My son Alex Lane's tests", older) is None
    assert brain._switch_for_question("Alex Greene and Alex Lane have a fever", a) == "choose"


def test_question_screen_checks_recipient_without_disclosing_records(household):
    v, a, b = household
    v.set_lock(b.id, "1234")
    app = create_app(v.home, token=TEST_TOKEN, vault=v, model_manager=FakeModelManager(), specialists=[])
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as client:
        body = {"content": "Leila can't breathe", "member_id": a.id}
        response = client.post("/api/ask/screen", json=body)
        assert response.json()["emergency"]["level"] == "emergency"
        assert response.json()["confirm_profile"] is True
        assert "Leila" not in response.text and "1988-" not in response.text
        assert not client.post("/api/ask/screen", json={**body, "keep_member": True}).json()["confirm_profile"]
        assert not v.list_conversations()
