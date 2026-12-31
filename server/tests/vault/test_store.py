"""Vault core: members, files, records, search, series, timeline, overview, imports,
conversations, visits, settings, passcodes, threads. Runs on a real temporary vault."""

from __future__ import annotations

import stat
import threading
from pathlib import Path

import pytest

from medika.contracts import (
    ConversationCreate,
    ImportCreate,
    ImportUpdate,
    MemberCreate,
    MemberPatch,
    MessageIn,
    PatientHint,
    RecordIn,
    RecordPatch,
    RecordQuery,
    ReviewRequest,
    SettingsPatch,
    Vault,
    VisitCreate,
    VisitPatch,
)
from medika.db.testing import temp_vault
from medika.errors import BadRequest, Conflict, Forbidden, MemberLocked, NotFound


@pytest.fixture
def vault(tmp_path: Path):
    v = temp_vault(tmp_path)
    yield v
    v.close()


@pytest.fixture
def ada(vault):
    return vault.create_member(MemberCreate(name="Ada Moreno", birth_date="1980-05-01", sex="female"))


def lab(member_id: str, title: str, value: float, unit: str, when: str, key: str | None = None, **kw) -> RecordIn:
    return RecordIn(
        member_id=member_id, kind=kw.pop("kind", "lab"), title=title, value_num=value, unit=unit,
        occurred_at=when, source=kw.pop("source", "fhir"), dedupe_key=key or f"{title}|{when}", **kw,
    )


def test_satisfies_protocol(vault) -> None:
    assert isinstance(vault, Vault)


def test_vault_layout_is_private(vault) -> None:
    home = vault.home
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert (home / ".metadata_never_index").exists()
    assert stat.S_IMODE((home / "medika.db").stat().st_mode) == 0o600
    assert stat.S_IMODE((home / "files").stat().st_mode) == 0o700


# ---------------------------------------------------------------- members


def test_members_crud_and_colours(vault) -> None:
    a = vault.create_member(MemberCreate(name="  Ada  "))
    b = vault.create_member(MemberCreate(name="Ben"))
    assert a.name == "Ada" and a.color != b.color  # least-used colour first
    assert a.locked is False and a.unlocked is False
    b2 = vault.update_member(b.id, MemberPatch(relation="son", birth_date="2017-03-04"))
    assert b2.relation == "son" and b2.birth_date == "2017-03-04" and b2.name == "Ben"
    with pytest.raises(BadRequest):
        vault.update_member(b.id, MemberPatch(birth_date="03/04/2017"))
    with pytest.raises(BadRequest):
        vault.create_member(MemberCreate(name="C", color="purple"))
    with pytest.raises(NotFound):
        vault.get_member("nope")
    vault.delete_member(b.id)  # archive
    assert [m.id for m in vault.list_members()] == [a.id]
    assert {m.id for m in vault.list_members(include_archived=True)} == {a.id, b.id}


def test_purge_removes_member_data_and_orphan_files(vault, ada) -> None:
    f = vault.add_file(b"%PDF-1.4 lab report", original_name="labs.pdf")
    vault.upsert_record(lab(ada.id, "Glucose", 90, "mg/dL", "2024-01-01", file_id=f.id))
    c = vault.create_conversation(ConversationCreate(member_id=ada.id))
    vault.add_message(MessageIn(conversation_id=c.id, role="user", content="hi"))
    vault.create_visit(VisitCreate(member_id=ada.id, title="Check-up"))
    vault.delete_member(ada.id, purge=True)
    with pytest.raises(NotFound):
        vault.get_member(ada.id)
    assert vault.search_records("glucose") == []
    with pytest.raises(NotFound):
        vault.get_file(f.id)
    assert not any((vault.home / "files").rglob(f.sha256))


def test_match_member(vault) -> None:
    jane = vault.create_member(MemberCreate(name="Jane Doe", birth_date="1985-02-03"))
    vault.create_member(MemberCreate(name="John Doe", birth_date="1983-07-08"))
    mia = vault.create_member(MemberCreate(name="Mia"))
    assert vault.match_member("DOE, JANE M").id == jane.id
    assert vault.match_member("Doe", "1985-02-03").id == jane.id
    assert vault.match_member("Doe") is None  # ambiguous
    assert vault.match_member("Mia Doe", "2016-01-01").id == mia.id  # no birth date on Mia
    assert vault.match_member("Jane Doe", "1990-01-01") is None  # birth date rules her out
    assert vault.match_member(None) is None


# ---------------------------------------------------------------- files


def test_files_are_content_addressed(vault, tmp_path: Path) -> None:
    src = tmp_path / "scan.png"
    src.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 5000)
    a = vault.add_file(src)
    b = vault.add_file(src.read_bytes())
    assert a.id == b.id and a.kind == "image" and a.mime == "image/png" and a.bytes == 5008
    assert a.original_name == "scan.png"
    p = vault.file_path(a.id)
    assert p.read_bytes() == src.read_bytes()
    assert stat.S_IMODE(p.stat().st_mode) in (0o600, 0o400)
    assert vault.read_file(a.id) == src.read_bytes()
    assert vault.file_text(a.id) is None and vault.preview_path(a.id) is None
    vault.set_file_text(a.id, "Hemoglobin 13.1")
    vault.set_file_preview(a.id, b"\x89PNG preview")
    ref = vault.get_file(a.id)
    assert ref.has_text and ref.has_preview
    assert vault.preview_path(a.id).read_bytes() == b"\x89PNG preview"
    assert vault.add_file(b"%PDF-1.7\n...").kind == "pdf"
    assert vault.add_file(b'{"resourceType": "Bundle"}', original_name="x.json").kind == "fhir"
    assert vault.add_file(b"<?xml version='1.0'?><ClinicalDocument/>").kind == "ccda"
    assert vault.add_file(b"just a note").kind == "text"


# ---------------------------------------------------------------- records


def test_upsert_is_idempotent_and_keeps_identity(vault, ada) -> None:
    first = vault.upsert_record(lab(ada.id, "LDL Chol Calc", 162, "mg/dL", "2023-01-05", key="k1"))
    assert first.created and first.record.flag == "high"  # computed from the table (no range)
    vault.update_record(first.record.id, RecordPatch(reviewed=True))
    again = vault.upsert_record(lab(ada.id, "LDL Chol Calc", 160, "mg/dL", "2023-01-05", key="k1"))
    assert not again.created
    assert again.record.id == first.record.id and again.record.created_at == first.record.created_at
    assert again.record.reviewed is True and again.record.value_num == 160
    summary = vault.upsert_records([
        lab(ada.id, "HDL", 55, "mg/dL", "2023-01-05", key="k2"),
        lab(ada.id, "LDL Chol Calc", 158, "mg/dL", "2023-01-05", key="k1"),
    ])
    assert (summary.created, summary.updated) == (1, 1) and summary.ids[1] == first.record.id
    assert len(vault.list_records(RecordQuery(member_id=ada.id)).items) == 2
    with pytest.raises(NotFound):
        vault.upsert_record(lab("missing", "HDL", 1, "mg/dL", "2023-01-01"))


def test_report_range_wins_over_table(vault, ada) -> None:
    r = vault.upsert_record(lab(ada.id, "Glucose", 105, "mg/dL", "2024-01-01", ref_low=65, ref_high=110))
    assert r.record.flag == "normal"
    r = vault.upsert_record(lab(ada.id, "Glucose", 105, "mg/dL", "2024-02-01"))
    assert r.record.flag == "high"
    r = vault.upsert_record(lab(ada.id, "Glucose", 5.2, "mmol/L", "2024-03-01"))
    assert r.record.flag == "normal"  # 5.2 mmol/L = 94 mg/dL
    r = vault.upsert_record(lab(ada.id, "Glucose", 99, "mg/dL", "2024-04-01", flag="abnormal"))
    assert r.record.flag == "abnormal"  # the importer's flag is kept


def test_manual_records_get_a_dedupe_key(vault, ada) -> None:
    rec = RecordIn(member_id=ada.id, kind="symptom", title="Headache", occurred_at="2024-05-01", source="manual")
    a = vault.upsert_record(rec)
    b = vault.upsert_record(rec)
    assert a.record.dedupe_key and a.record.id == b.record.id


def test_update_and_delete_record(vault, ada) -> None:
    kid = vault.create_member(MemberCreate(name="Kid"))
    r = vault.upsert_record(lab(ada.id, "Ferritin", 10, "ng/mL", "2024-01-01")).record
    assert r.flag == "low"
    r2 = vault.update_record(r.id, RecordPatch(value_num=60))
    assert r2.flag == "normal"  # recomputed when the value changes
    r3 = vault.update_record(r.id, RecordPatch(member_id=kid.id, detail={"note": "moved"}))
    assert r3.member_id == kid.id and r3.detail == {"note": "moved"}
    with pytest.raises(BadRequest):
        vault.update_record(r.id, RecordPatch(title=None))
    vault.delete_record(r.id)
    with pytest.raises(NotFound):
        vault.get_record(r.id)
    assert vault.search_records("ferritin") == []


def test_move_conflict(vault, ada) -> None:
    kid = vault.create_member(MemberCreate(name="Kid"))
    a = vault.upsert_record(lab(ada.id, "TSH", 2, "mIU/L", "2024-01-01", key="same")).record
    vault.upsert_record(lab(kid.id, "TSH", 2, "mIU/L", "2024-01-01", key="same"))
    with pytest.raises(Conflict):
        vault.update_record(a.id, RecordPatch(member_id=kid.id))


def test_search_handles_questions_and_punctuation(vault, ada) -> None:
    vault.upsert_record(lab(ada.id, "LDL Chol Calc", 131, "mg/dL", "2024-01-01"))
    vault.upsert_record(lab(ada.id, "Hemoglobin A1c", 5.9, "%", "2024-01-01"))
    vault.upsert_record(RecordIn(
        member_id=ada.id, kind="medication", title="Atorvastatin", status="active", source="fhir",
        detail={"dose": "20 mg", "reason": "high cholesterol"}, dedupe_key="med1",
    ))
    vault.upsert_record(RecordIn(
        member_id=ada.id, kind="note", title="Visit note", source="text", dedupe_key="n1",
        search_text="Talked about knee pain after running.",
    ))
    assert [r.title for r in vault.search_records("what's my LDL-C?")] == ["LDL Chol Calc"]
    assert "Hemoglobin A1c" in [r.title for r in vault.search_records("how is my a1c / blood sugar")]
    assert "Atorvastatin" in [r.title for r in vault.search_records("cholesterol")]
    assert [r.title for r in vault.search_records("knee")] == ["Visit note"]
    assert vault.search_records("\"';:-*()") == []
    assert vault.search_records("ldl", kinds=["medication"]) == []
    page = vault.list_records(RecordQuery(member_id=ada.id, q="atorva dose"))
    assert [r.title for r in page.items] == ["Atorvastatin"]


def test_file_text_feeds_search(vault, ada) -> None:
    f = vault.add_file(b"%PDF scan", original_name="x.pdf")
    vault.upsert_record(RecordIn(member_id=ada.id, kind="document", title="Scan", source="pdf", file_id=f.id, dedupe_key="d"))
    assert vault.search_records("echocardiogram") == []
    vault.set_file_text(f.id, "Echocardiogram shows normal ejection fraction.")
    assert [r.title for r in vault.search_records("echocardiogram")] == ["Scan"]


def test_list_filters_and_pagination(vault, ada) -> None:
    for i in range(1, 8):
        vault.upsert_record(lab(ada.id, "Glucose", 90 + i, "mg/dL", f"2024-03-0{i}T08:00:00Z"))
    vault.upsert_record(lab(ada.id, "TSH", 2, "mIU/L", "2024-03-01"))
    page = vault.list_records(RecordQuery(member_id=ada.id, to="2024-03-01"))
    assert {r.title for r in page.items} == {"Glucose", "TSH"}  # a bare date includes that day
    page = vault.list_records(RecordQuery(member_id=ada.id, **{"from": "2024-03-06"}))
    assert len(page.items) == 2
    seen, cursor = [], None
    while True:
        page = vault.list_records(RecordQuery(member_id=ada.id, kinds=["lab"], limit=3, cursor=cursor))
        seen += [r.id for r in page.items]
        cursor = page.next_cursor
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 8
    dates = [vault.get_record(i).occurred_at for i in seen]
    assert dates == sorted(dates, reverse=True)
    with pytest.raises(BadRequest):
        vault.list_records(RecordQuery(cursor="garbage"))


# ---------------------------------------------------------------- series


def test_lab_series_merges_labs_and_units(vault, ada) -> None:
    vault.update_settings(SettingsPatch(units="us"))
    vault.upsert_record(lab(ada.id, "LDL Chol Calc", 162, "mg/dL", "2023-01-05", ref_high=99))
    vault.upsert_record(lab(ada.id, "LDL Cholesterol", 3.65, "mmol/L", "2024-01-05", source="pdf"))
    vault.upsert_record(lab(ada.id, "Cholesterol, LDL", 131, "mg/dL", "2025-01-05", code="13457-7"))
    vault.upsert_record(lab(ada.id, "Weird Lab", 4, "zz", "2025-01-05"))
    series = {s.key: s for s in vault.lab_series(ada.id)}
    ldl = series["ldl"]
    assert ldl.count == 3 and ldl.unit == "mg/dL" and ldl.code == "13457-7"
    assert [p.value for p in ldl.points] == [162, 141.1, 131]  # 3.65 mmol/L converted
    assert [p.flag for p in ldl.points] == ["high", "high", "high"]
    assert ldl.latest.value == 131 and ldl.ref_high == 99  # the table (brain) range: under 100
    assert all(p.record_id for p in ldl.points)
    assert series["weird-lab"].unit == "zz" and series["weird-lab"].latest.flag is None
    only = vault.lab_series(ada.id, key="ldl")
    assert [s.key for s in only] == ["ldl"]


def test_unconvertible_units_get_their_own_series(vault, ada) -> None:
    vault.upsert_record(lab(ada.id, "Lipoprotein(a)", 20, "mg/dL", "2023-01-01"))
    vault.upsert_record(lab(ada.id, "Lp(a)", 75, "nmol/L", "2024-01-01"))
    keys = sorted(s.key for s in vault.lab_series(ada.id))
    assert keys == ["lp-a", "lpa"]  # nmol/L cannot become mg/dL: its own series


def test_children_get_their_own_ranges_never_adult_ones(vault) -> None:
    kid = vault.create_member(MemberCreate(name="Mia", birth_date="2017-06-01", sex="female"))
    r = vault.upsert_record(lab(kid.id, "Alkaline phosphatase", 250, "U/L", "2025-01-01"))
    # 250 U/L would be high for an adult (44 to 147); for a girl of 7 it is normal
    assert r.record.flag == "normal"
    s = vault.lab_series(kid.id)[0]
    assert (s.ref_low, s.ref_high) == (125, 445)  # OHSU 3 to 11 years (brain's table)


def test_flags_and_ranges_use_the_age_on_the_test_date(vault) -> None:
    girl = vault.create_member(MemberCreate(name="Ava", birth_date="2010-01-01", sex="female"))
    at_10 = vault.upsert_record(lab(girl.id, "Alkaline phosphatase", 400, "U/L", "2020-01-02", key="a")).record
    at_12 = vault.upsert_record(lab(girl.id, "Alkaline phosphatase", 400, "U/L", "2022-07-01", key="b")).record
    assert (at_10.flag, at_12.flag) == ("normal", "high")
    assert vault.get_record(at_10.id).flag == "normal"  # read back with the age on that day too
    s = vault.lab_series(girl.id)[0]
    assert [p.flag for p in s.points] == ["normal", "high"]
    from medika.knowledge import labs as K

    band = K.reference_range("alp", 12.5, "female")
    assert (s.ref_low, s.ref_high) == (band.low, band.high)  # the latest result's band


def test_vital_trends_and_blood_pressure_pairs(vault, ada) -> None:
    v = dict(kind="vital", source="apple_health")
    vault.upsert_record(lab(ada.id, "Systolic blood pressure", 128, "mmHg", "2025-01-01T08:00:00Z", **v))
    vault.upsert_record(lab(ada.id, "Diastolic blood pressure", 82, "mmHg", "2025-01-01T08:00:00Z", **v))
    vault.upsert_record(RecordIn(
        member_id=ada.id, kind="vital", title="Blood pressure", value_text="118/76", unit="mmHg",
        occurred_at="2025-02-01T08:00:00Z", source="manual",
    ))
    vault.upsert_record(lab(ada.id, "Weight", 150, "lb", "2025-01-01", **v))
    vault.upsert_record(lab(ada.id, "Body weight", 67, "kg", "2025-02-01", **v))
    series = {s.key: s for s in vault.lab_series(ada.id, kinds=["vital"])}
    bp = series["blood_pressure"]
    assert [(p.value, p.value2, p.flag) for p in bp.points] == [(128, 82, "high"), (118, 76, "normal")]
    assert "bp_systolic" not in series and "bp_diastolic" not in series
    weight = series["weight"]
    assert weight.unit == "kg" and [p.value for p in weight.points] == [68.04, 67]
    assert vault.lab_series(ada.id) == []  # labs only by default


def test_timeline_and_overview(vault, ada) -> None:
    vault.upsert_record(lab(ada.id, "TSH", 2.1, "mIU/L", "2024-11-03"))
    vault.upsert_record(lab(ada.id, "Glucose", 92, "mg/dL", "2024-12-10"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="medication", title="Levothyroxine", status="active",
                                 source="fhir", dedupe_key="m1", occurred_at="2023-01-01"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="medication", title="Amoxicillin", status="stopped",
                                 source="fhir", dedupe_key="m2", occurred_at="2022-01-01"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="condition", title="Hypothyroidism", status="active",
                                 source="fhir", dedupe_key="c1"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="condition", title="Strep throat", status="resolved",
                                 source="fhir", dedupe_key="c2"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="allergy", title="Penicillin", source="fhir", dedupe_key="a1"))
    vault.upsert_record(lab(ada.id, "Weight", 65, "kg", "2024-12-01", kind="vital"))
    vault.upsert_record(lab(ada.id, "Weight", 66, "kg", "2024-12-20", kind="vital"))
    tl = vault.timeline(ada.id, kinds=["lab"])
    assert [m.month for m in tl] == ["2024-12", "2024-11"]
    assert vault.timeline(ada.id, from_="2024-12-01", to="2024-12-31", kinds=["lab"])[0].items[0].title == "Glucose"
    ov = vault.overview(ada.id)
    assert ov.age is not None and ov.age_months == ov.age * 12 + ov.age_months % 12
    assert [m.title for m in ov.medications] == ["Levothyroxine"]
    assert [c.title for c in ov.conditions] == ["Hypothyroidism"]
    assert [a.title for a in ov.allergies] == ["Penicillin"]
    assert ov.vitals["Weight"].value_num == 66
    assert ov.recent_labs[0].title == "Glucose"
    assert ov.counts["lab"] == 2 and ov.counts["medication"] == 2


def test_overview_upcoming_visit(vault, ada) -> None:
    vault.create_visit(VisitCreate(member_id=ada.id, title="Old", visit_date="2020-01-01"))
    nxt = vault.create_visit(VisitCreate(member_id=ada.id, title="Next", visit_date="2099-01-01"))
    assert vault.overview(ada.id).upcoming_visit.id == nxt.id


# ---------------------------------------------------------------- imports


def test_imports_and_review(vault, ada) -> None:
    kid = vault.create_member(MemberCreate(name="Kid"))
    f = vault.add_file(b"%PDF report")
    imp = vault.create_import(ImportCreate(source="pdf", label="Quest report", file_id=f.id))
    assert imp.status == "queued" and imp.needs is None
    imp = vault.update_import(imp.id, ImportUpdate(
        status="reading", progress=0.5, counts={"labs": 2}, needs="member",
        patient=PatientHint(name="Kid Moreno", birth_date="2017-01-01"), suggested_member_id=kid.id,
    ))
    assert imp.counts == {"labs": 2} and imp.patient.name == "Kid Moreno" and imp.suggested_member_id == kid.id
    recs = vault.upsert_records([
        lab(ada.id, "Hemoglobin", 12.5, "g/dL", "2025-01-01", import_id=imp.id, confidence=0.8, source="pdf"),
        lab(ada.id, "Platelets", 9999, "x10^3/uL", "2025-01-01", import_id=imp.id, confidence=0.6, source="pdf"),
    ]).ids
    imp = vault.update_import(imp.id, ImportUpdate(status="needs_review", needs="review"))
    assert imp.finished_at is not None
    assert [i.id for i in vault.list_imports(statuses=["needs_review"])] == [imp.id]
    assert vault.list_imports(statuses=["done"]) == []
    with pytest.raises(NotFound):
        vault.review_import(imp.id, ReviewRequest(accept=["nope"]))
    imp = vault.review_import(imp.id, ReviewRequest(accept=[recs[0]], reject=[recs[1]], member_id=kid.id))
    assert imp.status == "done" and imp.member_id == kid.id
    moved = vault.get_record(recs[0])
    assert moved.reviewed and moved.member_id == kid.id
    with pytest.raises(NotFound):
        vault.get_record(recs[1])


# ---------------------------------------------------------------- conversations, visits, settings


def test_conversations(vault, ada) -> None:
    c = vault.create_conversation(ConversationCreate(member_id=ada.id))
    vault.add_message(MessageIn(conversation_id=c.id, role="user", content="Why is my LDL high this year?"))
    vault.add_message(MessageIn(conversation_id=c.id, role="assistant", content="## What your records show\n..."))
    detail = vault.get_conversation(c.id)
    assert detail.conversation.title == "Why is my LDL high this year?"
    assert [m.role for m in detail.messages] == ["user", "assistant"]
    assert vault.update_conversation(c.id, title="LDL").title == "LDL"
    assert [x.id for x in vault.list_conversations(member_id=ada.id)] == [c.id]
    vault.delete_conversation(c.id)
    with pytest.raises(NotFound):
        vault.get_conversation(c.id)


def test_visits(vault, ada) -> None:
    v = vault.create_visit(VisitCreate(member_id=ada.id, title="Annual physical", visit_date="2026-01-10"))
    assert v.questions == []
    v = vault.update_visit(v.id, VisitPatch(questions=["Should I recheck my LDL?", "  "], brief_md="# Brief"))
    assert v.questions == ["Should I recheck my LDL?"] and v.brief_md == "# Brief"
    assert [x.id for x in vault.list_visits(member_id=ada.id)] == [v.id]
    vault.delete_visit(v.id)
    with pytest.raises(NotFound):
        vault.get_visit(v.id)


def test_settings(vault) -> None:
    s = vault.get_settings()
    assert s.emergency_number == "120" and s.units == "metric" and s.second_look is True
    s = vault.update_settings(SettingsPatch(emergency_number="112", country="de", second_look=False, units="metric"))
    assert (s.emergency_number, s.country, s.second_look, s.units) == ("112", "DE", False, "metric")
    s = vault.update_settings(SettingsPatch(emergency_number=None))
    assert s.emergency_number == "120"
    with pytest.raises(BadRequest):
        vault.update_settings(SettingsPatch(emergency_number="call me"))
    vault.set_meta("consent_accepted_at", "2026-01-01T00:00:00Z")
    assert vault.get_meta("consent_accepted_at") == "2026-01-01T00:00:00Z"
    vault.set_meta("consent_accepted_at", None)
    assert vault.get_meta("consent_accepted_at") is None


# ---------------------------------------------------------------- passcodes (L5)


def test_passcode_lock(vault, ada) -> None:
    other = vault.create_member(MemberCreate(name="Other"))
    vault.upsert_record(lab(ada.id, "TSH", 2, "mIU/L", "2024-01-01"))
    rid = vault.upsert_record(lab(other.id, "TSH", 3, "mIU/L", "2024-01-01")).record.id
    status = vault.set_lock(other.id, "1234")
    assert status.locked and not status.unlocked and vault.is_locked(other.id)
    assert vault.get_member(other.id).locked
    with pytest.raises(MemberLocked):
        vault.get_record(rid)
    with pytest.raises(MemberLocked):
        vault.lab_series(other.id)
    assert {r.member_id for r in vault.search_records("tsh")} == {ada.id}  # whole family skips them
    assert {r.member_id for r in vault.list_records(RecordQuery()).items} == {ada.id}
    with pytest.raises(Forbidden):
        vault.unlock(other.id, "0000")
    assert vault.unlock(other.id, "1234").unlocked
    assert vault.get_record(rid).id == rid
    assert len(vault.search_records("tsh")) == 2
    with pytest.raises(Forbidden):
        vault.set_lock(other.id, "5678")  # changing needs the current passcode
    vault.set_lock(other.id, "5678", current="1234")
    assert vault.is_locked(other.id)
    nonce = vault.create_reset_nonce(other.id).nonce
    with pytest.raises(Forbidden):
        vault.remove_lock(other.id, reset_nonce="wrong")
    nonce = vault.create_reset_nonce(other.id).nonce
    assert vault.remove_lock(other.id, reset_nonce=nonce).locked is False
    with pytest.raises(BadRequest):
        vault.remove_lock(other.id)


def test_too_many_wrong_passcodes(vault, ada) -> None:
    vault.set_lock(ada.id, "1234")
    for _ in range(5):
        with pytest.raises(Forbidden):
            vault.unlock(ada.id, "0000")
    with pytest.raises(Forbidden, match="wait"):
        vault.unlock(ada.id, "1234")


# ---------------------------------------------------------------- threads and restarts


def test_concurrent_writers_and_readers(vault, ada) -> None:
    errors: list[BaseException] = []

    def writer(n: int) -> None:
        try:
            vault.upsert_records([
                lab(ada.id, "Glucose", 80 + i, "mg/dL", f"2024-01-{i + 1:02d}T{n:02d}:00:00Z") for i in range(20)
            ])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def reader() -> None:
        try:
            for _ in range(20):
                vault.search_records("glucose")
                vault.lab_series(ada.id)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
    threads += [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert vault.lab_series(ada.id)[0].count == 160


def test_reopen_keeps_data(tmp_path: Path) -> None:
    v = temp_vault(tmp_path)
    m = v.create_member(MemberCreate(name="Ada"))
    v.upsert_record(lab(m.id, "TSH", 2, "mIU/L", "2024-01-01"))
    v.close()
    v2 = temp_vault(tmp_path)
    assert v2.list_members()[0].name == "Ada"
    assert len(v2.search_records("tsh")) == 1
    assert v2.rebuild_search_index() == 1 and len(v2.search_records("tsh")) == 1
    v2.close()


def test_erase_leaves_a_working_empty_vault(vault, ada) -> None:
    vault.add_file(b"%PDF x")
    vault.erase()
    assert vault.list_members() == [] and vault.list_files() == []
    m = vault.create_member(MemberCreate(name="Fresh"))
    assert vault.get_member(m.id).name == "Fresh"


def test_review_treat_as_document(vault, ada) -> None:
    f = vault.add_file(b"%PDF scan", original_name="discharge.pdf")
    imp = vault.create_import(ImportCreate(source="pdf", file_id=f.id, member_id=ada.id))
    rid = vault.upsert_record(lab(ada.id, "Gibberish", 1, "x", "2025-01-01", import_id=imp.id,
                                  confidence=0.3, source="pdf")).record.id
    vault.update_import(imp.id, ImportUpdate(status="needs_review", needs="review"))
    imp = vault.review_import(imp.id, ReviewRequest(reject=[rid], treat_as="document"))
    assert imp.status == "done" and imp.needs is None
    docs = vault.list_records(RecordQuery(member_id=ada.id, kinds=["document"])).items
    assert [(d.title, d.file_id, d.reviewed) for d in docs] == [("discharge.pdf", f.id, True)]


def test_title_patch_keeps_flag(vault, ada) -> None:
    r = vault.upsert_record(lab(ada.id, "Potassium", 6.9, "mmol/L", "2025-01-01", flag="critical_high")).record
    assert vault.update_record(r.id, RecordPatch(title="Potassium, serum")).flag == "critical_high"
    note = vault.upsert_record(RecordIn(member_id=ada.id, kind="note", title="n", source="text", dedupe_key="nn")).record
    assert vault.update_record(note.id, RecordPatch(title="Renamed")).flag is None


def test_erase_spares_the_install(vault, ada, monkeypatch) -> None:
    monkeypatch.delenv("MEDIKA_MODELS_DIR", raising=False)
    home = vault.home
    for d in ("app", "venv", "bin", "runtime", "tools", "cache", "models"):
        (home / d).mkdir(exist_ok=True)
        (home / d / "keep.txt").write_text("x")
    vault.erase()
    assert all((home / d / "keep.txt").exists() for d in ("app", "venv", "bin", "runtime", "tools", "cache", "models"))
    vault.erase(include_models=True)
    assert not (home / "models").exists()
    assert all((home / d / "keep.txt").exists() for d in ("app", "venv", "bin", "runtime", "tools", "cache"))


def test_series_key_rule_and_unit_disambiguation(vault, ada) -> None:
    from medika.db.labcatalog import series_key

    assert series_key("LDL Chol Calc (NIH)", None) == "ldl"
    assert series_key("Some odd test", "12345-6") == "12345-6"
    assert series_key("Some odd test", None) == "some-odd-test"
    vault.upsert_record(lab(ada.id, "Neutrophils", 55, "%", "2025-01-01", key="n1"))
    vault.upsert_record(lab(ada.id, "Neutrophils", 3.1, "x10E3/uL", "2025-01-01", key="n2"))
    keys = {s.key for s in vault.lab_series(ada.id)}
    assert {"neutrophils_pct", "neutrophils_abs"} <= keys


def test_everyday_words_find_results(vault, ada) -> None:
    vault.upsert_record(lab(ada.id, "LDL Chol Calc (NIH)", 131, "mg/dL", "2024-01-01"))
    vault.upsert_record(lab(ada.id, "eGFR", 52, "mL/min/1.73m2", "2024-01-01"))
    vault.upsert_record(lab(ada.id, "TSH", 2.0, "uIU/mL", "2024-01-01"))
    assert [r.title for r in vault.search_records("bad cholesterol")] == ["LDL Chol Calc (NIH)"]
    assert [r.title for r in vault.search_records("how are my kidneys doing")] == ["eGFR"]
    assert [r.title for r in vault.search_records("thyroid")] == ["TSH"]


def test_upsert_keeps_better_provenance(vault, ada) -> None:
    pdf = vault.add_file(b"%PDF text layer")
    photo = vault.add_file(b"\x89PNG photo of the page")
    i1 = vault.create_import(ImportCreate(source="pdf", file_id=pdf.id)).id
    i2 = vault.create_import(ImportCreate(source="image", file_id=photo.id)).id
    i3 = vault.create_import(ImportCreate(source="fhir")).id

    def put(conf, imp, fid, source):
        return vault.upsert_record(lab(ada.id, "Ferritin", 22, "ng/mL", "2025-01-01", key="fe",
                                       confidence=conf, import_id=imp, file_id=fid, source=source)).record

    first = put(0.95, i1, pdf.id, "pdf")
    weaker = put(0.85, i2, photo.id, "image")  # the photo of the same page: keep the PDF
    assert (weaker.id, weaker.confidence, weaker.import_id, weaker.file_id, weaker.source) == \
        (first.id, 0.95, i1, pdf.id, "pdf")
    same = put(0.95, i2, photo.id, "image")  # equal is not strictly better
    assert (same.import_id, same.file_id) == (i1, pdf.id)
    better = put(1.0, i3, None, "fhir")  # a strictly better source replaces
    assert (better.confidence, better.import_id, better.file_id, better.source) == (1.0, i3, None, "fhir")


def test_reviewed_row_keeps_provenance(vault, ada) -> None:
    i1 = vault.create_import(ImportCreate(source="image")).id
    i2 = vault.create_import(ImportCreate(source="pdf")).id
    r = vault.upsert_record(lab(ada.id, "TSH", 2.1, "mIU/L", "2025-01-01", key="t", confidence=0.6,
                                import_id=i1, source="image")).record
    vault.update_record(r.id, RecordPatch(reviewed=True))  # the person confirmed what was read
    again = vault.upsert_record(lab(ada.id, "TSH", 2.1, "mIU/L", "2025-01-01", key="t", confidence=0.9,
                                    import_id=i2, source="pdf")).record
    assert (again.reviewed, again.confidence, again.import_id) == (True, 0.6, i1)


def test_import_origin_and_label(vault) -> None:
    imp = vault.create_import(ImportCreate(source="pdf", label="scan_0042.pdf", origin="family_records.zip"))
    assert imp.origin == "family_records.zip"
    imp = vault.update_import(imp.id, ImportUpdate(label="Blood tests, March 2025"))
    assert imp.label == "Blood tests, March 2025" and imp.origin == "family_records.zip"
    assert vault.create_import(ImportCreate(source="image")).origin is None
    assert vault.list_imports()[1].origin == "family_records.zip"


def test_message_import_ids(vault, ada) -> None:
    other = vault.create_member(MemberCreate(name="Other"))
    mine = vault.create_import(ImportCreate(source="pdf", member_id=ada.id, label="lab_report.pdf")).id
    theirs = vault.create_import(ImportCreate(source="pdf", member_id=other.id)).id
    vault.set_lock(other.id, "1234")
    c = vault.create_conversation(ConversationCreate(member_id=ada.id))
    # passed directly: unknown and locked ids are dropped, order kept, duplicates removed
    m = vault.add_message(MessageIn(conversation_id=c.id, role="user", content="q1",
                                    import_ids=["nope", mine, theirs, mine]))
    assert m.import_ids == [mine]
    # staged by the API, picked up by the next user message only
    assert vault.stage_message_imports(c.id, [mine, "nope"]) == [mine]
    a = vault.add_message(MessageIn(conversation_id=c.id, role="assistant", content="a1"))
    assert a.import_ids == []
    u = vault.add_message(MessageIn(conversation_id=c.id, role="user", content="q2"))
    assert u.import_ids == [mine]
    assert vault.add_message(MessageIn(conversation_id=c.id, role="user", content="q3")).import_ids == []
    vault.stage_message_imports(c.id, [mine])
    vault.clear_staged_imports(c.id)
    assert vault.add_message(MessageIn(conversation_id=c.id, role="user", content="q4")).import_ids == []
    # read back after reopening the conversation
    msgs = vault.get_conversation(c.id).messages
    assert [x.import_ids for x in msgs] == [[mine], [], [mine], [], []]


def test_display_names_and_units_on_records_and_series(vault, ada) -> None:
    vault.update_settings(SettingsPatch(units="us"))
    vault.upsert_record(lab(ada.id, "BUN", 18, "mg/dL", "2025-01-01"))
    vault.upsert_record(lab(ada.id, "Platelets", 250, "x10E3/uL", "2025-01-01"))
    vault.upsert_record(lab(ada.id, "Some odd test", 4, "zz", "2025-01-01"))
    vault.upsert_record(RecordIn(member_id=ada.id, kind="medication", title="Lisinopril", source="fhir",
                                 status="active", dedupe_key="med"))
    recs = {r.title: r for r in vault.list_records(RecordQuery(member_id=ada.id)).items}
    assert (recs["BUN"].display_name, recs["BUN"].display_unit) == ("Kidney waste (BUN)", "mg/dL")
    assert (recs["Platelets"].display_name, recs["Platelets"].display_unit) == ("Platelets", "thousand/µL")
    assert recs["Some odd test"].display_name == "Some odd test"
    assert recs["Lisinopril"].display_name is None and recs["Lisinopril"].display_unit is None
    # the same fields on every path that returns records
    assert vault.search_records("bun")[0].display_name == "Kidney waste (BUN)"
    assert vault.overview(ada.id).recent_labs[0].display_name is not None
    assert vault.get_record(recs["BUN"].id).display_name == "Kidney waste (BUN)"
    assert all(i.display_name for m in vault.timeline(ada.id, kinds=["lab"]) for i in m.items)
    series = {s.key: s for s in vault.lab_series(ada.id)}
    assert (series["bun"].title, series["bun"].display_unit) == ("Kidney waste (BUN)", "mg/dL")
    assert (series["platelets"].unit, series["platelets"].display_unit) == ("x10E3/uL", "thousand/µL")


def test_active_pulse_note_replaces_the_low_flag(vault, ada) -> None:
    kid = vault.create_member(MemberCreate(name="Mia", birth_date="2017-06-01"))
    v = dict(kind="vital", source="apple_health")
    r = vault.upsert_record(lab(ada.id, "Resting heart rate", 58, "bpm", "2025-01-01", **v)).record
    assert r.flag == "normal"
    # a row stored before the table had the note (flag "low") reads as normal now
    vault._conn().execute("UPDATE records SET flag = 'low' WHERE id = ?", (r.id,))
    assert vault.get_record(r.id).flag == "normal"
    vault.upsert_record(lab(ada.id, "Resting heart rate", 72, "bpm", "2025-02-01", **v))
    vault.upsert_record(lab(ada.id, "Resting heart rate", 55, "bpm", "2025-03-01", **v))
    s = vault.lab_series(ada.id, kinds=["vital"], key="resting_heart_rate")[0]
    assert [(p.value, p.flag, p.note is not None) for p in s.points] == [
        (58, "normal", True), (72, "normal", False), (55, "normal", True)]
    assert s.note == "A little below the usual range, common in active people."
    vault.upsert_record(lab(ada.id, "Resting heart rate", 40, "bpm", "2025-04-01", **v))
    s = vault.lab_series(ada.id, kinds=["vital"], key="resting_heart_rate")[0]
    assert s.latest.flag == "low" and s.latest.note is None and s.note is None
    # children: no adult note
    vault.upsert_record(lab(kid.id, "Resting heart rate", 58, "bpm", "2025-01-01", **v))
    ks = vault.lab_series(kid.id, kinds=["vital"])[0]
    assert ks.latest.note is None


def test_update_message_sets_only_the_emergency(vault, ada) -> None:
    from medika.contracts import Emergency

    c = vault.create_conversation(ConversationCreate(member_id=ada.id))
    m = vault.add_message(MessageIn(conversation_id=c.id, role="user", content="chest pain"))
    card = Emergency(level="emergency", headline="Call 911 now", steps=["Call 911"], call="911")
    u = vault.update_message(m.id, emergency=card)
    assert u.emergency == card and u.content == "chest pain"
    assert vault.get_conversation(c.id).messages[0].emergency == card
    assert vault.update_message(m.id, emergency=None).emergency is None
    with pytest.raises(NotFound):
        vault.update_message("nope", emergency=None)


def test_home_reading_keeps_its_plain_name(vault, ada) -> None:
    vault.upsert_record(lab(ada.id, "Blood sugar", 104, "mg/dL", "2025-01-01T08:00:00Z", kind="vital",
                            source="manual"))
    vault.upsert_record(lab(ada.id, "Glucose", 92, "mg/dL", "2025-01-01"))
    recs = {r.kind: r for r in vault.list_records(RecordQuery(member_id=ada.id)).items}
    assert recs["vital"].display_name == "Blood sugar" and recs["lab"].display_name == "Glucose"
    assert vault.lab_series(ada.id, kinds=["vital"])[0].title == "Blood sugar"
    assert recs["vital"].title == "Blood sugar"  # titles are never renamed on save


def test_boolean_settings_are_stored_as_one_and_zero(vault) -> None:
    assert vault.get_settings().use_document_reader is False
    s = vault.update_settings(SettingsPatch(use_document_reader=True, second_look=False))
    assert (s.use_document_reader, s.second_look) == (True, False)
    assert vault.get_meta("use_document_reader") == "1" and vault.get_meta("second_look") == "0"
    vault.set_meta("use_document_reader", "true")  # written by an older build
    assert vault.get_settings().use_document_reader is True
    assert vault.update_settings(SettingsPatch(use_document_reader=None)).use_document_reader is False


def test_records_for_file_include_held_rows(vault, ada) -> None:
    f = vault.add_file(b"%PDF x")
    a = vault.upsert_record(RecordIn(member_id=ada.id, kind="document", title="D", source="pdf",
                                     file_id=f.id, dedupe_key="d", held=True)).record
    b = vault.upsert_record(lab(ada.id, "TSH", 2, "mIU/L", "2025-01-01", file_id=f.id)).record
    assert [r.id for r in vault.records_for_file(f.id, member_id=ada.id)] == [a.id, b.id]
    assert vault.records_for_file(f.id, member_id="someone-else") == []


def test_one_report_from_abroad_does_not_flip_a_trend(vault, ada) -> None:
    vault.update_settings(SettingsPatch(units="us"))
    for i, (v, d) in enumerate([(5.6, "2023-01-01"), (5.8, "2023-07-01"), (5.7, "2024-01-01")]):
        vault.upsert_record(lab(ada.id, "Hemoglobin A1c", v, "%", d, key=f"a{i}", ref_low=4.8, ref_high=5.6))
    vault.upsert_record(lab(ada.id, "HbA1c (IFCC)", 52, "mmol/mol", "2024-06-01", key="si",
                            ref_low=20, ref_high=41))
    s = vault.lab_series(ada.id)[0]
    assert s.key == "hba1c" and s.unit == "%" and s.count == 4  # US setting: %, not the newest unit
    # Each report keeps its own limits. The header uses the latest pair, converted.
    assert (s.ref_low, s.ref_high) == (3.98, 5.9)
    assert (s.points[0].ref_low, s.points[0].ref_high) == (4.8, 5.6)
    assert s.latest.original_unit == "mmol/mol" and s.latest.original_value == 52
    assert [p.value for p in s.points][-1] == 6.91  # 52 mmol/mol
    assert [p.flag for p in s.points] == ["normal", "high", "high", "high"]
    vault.update_settings(SettingsPatch(units="metric"))
    m = vault.lab_series(ada.id)[0]
    assert m.unit == "mmol/mol" and (m.ref_low, m.ref_high) == (20, 41)
    # A change of units used to silently mark the older high results normal.
    assert [p.flag for p in m.points] == [p.flag for p in s.points]
    assert all(p.range_source == "record" for p in m.points)
    for p in m.points:
        assert (p.flag == "normal") == (p.ref_low <= p.value <= p.ref_high)
    # Records keep each result's own flag from its own report
    assert {r.flag for r in vault.list_records(RecordQuery(member_id=ada.id, kinds=["lab"])).items} == {"normal", "high"}


def test_majority_unit_for_tests_the_table_does_not_know(vault, ada) -> None:
    for i, d in enumerate(["2023-01-01", "2023-06-01", "2024-01-01"]):
        vault.upsert_record(lab(ada.id, "Zonulin", 40 + i, "ng/mL", d, key=f"z{i}"))
    vault.upsert_record(lab(ada.id, "Zonulin", 41, "ug/L", "2024-06-01", key="z9"))
    series = {s.key: s for s in vault.lab_series(ada.id)}
    # the main series stays in the unit most results came in, not the newest one's
    assert series["zonulin"].unit == "ng/mL" and series["zonulin"].count == 3
    assert series["zonulin--ug-l"].count == 1


def test_a_misread_unit_never_starts_a_new_series(vault, ada) -> None:
    vault.update_settings(SettingsPatch(units="us"))
    vault.upsert_record(lab(ada.id, "Triglycerides", 150, "mg/dL", "2024-01-01", key="t1"))
    vault.upsert_record(lab(ada.id, "Triglycerides", 175, "mg/dI", "2024-06-01", key="t2"))  # OCR
    vault.upsert_record(lab(ada.id, "Triglycerides", 160, "mg/zz", "2024-09-01", key="t3"))  # unknown
    series = vault.lab_series(ada.id)
    assert [s.key for s in series] == ["triglycerides"]
    assert [p.value for p in series[0].points] == [150, 175]  # the misread one repaired
    # the unknown one is left out of the chart but still in Records
    assert len(vault.list_records(RecordQuery(member_id=ada.id)).items) == 3


def test_printed_decimals_are_kept(vault, ada) -> None:
    for i, (v, d) in enumerate([(1.025, "2024-01-01"), (1.010, "2024-06-01")]):
        vault.upsert_record(RecordIn(member_id=ada.id, kind="lab", title="Specific gravity, urine",
                                     value_num=v, ref_low=1.005, ref_high=1.030, occurred_at=d, source="pdf",
                                     dedupe_key=f"sg{i}", detail={"decimals": 3}))
    s = vault.lab_series(ada.id)[0]
    assert [p.value for p in s.points] == [1.025, 1.01] and (s.ref_low, s.ref_high) == (1.005, 1.03)


def test_results_in_words_appear_in_health(vault, ada) -> None:
    for i, (word, flag, d) in enumerate([("Negative", "normal", "2024-01-01"), ("Small", "abnormal", "2024-06-01")]):
        vault.upsert_record(RecordIn(member_id=ada.id, kind="lab", title="Protein, urine", value_text=word,
                                     flag=flag, occurred_at=d, source="pdf", dedupe_key=f"p{i}"))
    vault.upsert_record(lab(ada.id, "Glucose", 90, "mg/dL", "2024-06-01", key="g"))
    series = {s.title: s for s in vault.lab_series(ada.id)}
    words = next(s for t, s in series.items() if "rotein" in t)
    assert [(p.value, p.text, p.flag) for p in words.points] == [(None, "Negative", "normal"), (None, "Small", "abnormal")]
    assert words.latest.flag == "abnormal" and words.count == 2  # counts as something to discuss
    assert [p.text for p in series["Glucose"].points] == [None]
    ov = vault.overview(ada.id)
    assert any(r.value_text == "Small" and r.flag == "abnormal" for r in ov.recent_labs)
