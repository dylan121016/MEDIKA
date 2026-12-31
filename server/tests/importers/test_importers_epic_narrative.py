"""One portal download of 30 visit summaries must not hold dozens of conditions for review
(lead, 2026-12-09: a real portal summary held 22). The synthetic download in
epic_narrative.py has Epic's narrative-only sections; the tagger's output on it was recorded
from the real tagger add-on (data/epic_narrative_tagger.json) and is replayed here, so the
test needs no model. Measured with the real tagger: 25 held conditions, 6 held medicines and
30 held documents before (D184 and L13); after, the import is done with 9 suggestions."""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import date
from pathlib import Path

import epic_narrative
import pytest
from imp_helpers import records, run

from medika.contracts import Entity, RecordQuery, SpecialistResult
from medika.importers import build_import_queue, ccda
from medika.importers.common import same_condition
from medika.testing import FakeModelManager

RECORDED = json.loads((Path(__file__).parent / "data" / "epic_narrative_tagger.json").read_text())


class ReplayTagger:
    """The real tagger's recorded answers; a text it never saw fails the test (re-record with
    the scratch recorder when the fixture or the note text sent to the tagger changes)."""

    name = "replay-tagger"
    capabilities = frozenset({"ner"})

    def available(self) -> bool:
        return True

    async def run(self, capability, data):
        key = hashlib.sha256(data.text.encode()).hexdigest()[:16]
        assert key in RECORDED, f"no recorded tagger answer for: {data.text[:120]!r}"
        return SpecialistResult(specialist=self.name, entities=[Entity(**e) for e in RECORDED[key]])


@pytest.fixture
async def tagging_queue(vault):
    q = build_import_queue(vault, FakeModelManager(available=False), [ReplayTagger()])
    await q.start()
    yield q
    await q.aclose()


def _held_all(vault, member_id):
    return vault.list_records(RecordQuery(member_id=member_id, held=True, limit=500)).items


async def _drop(q, tmp_path, jane, org=None):
    z = tmp_path / "HealthSummary_Jan_06_2026.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for name, data in epic_narrative.build(30, org).items():
            zf.writestr(name, data)
    [row] = await run(q, z, jane.id)
    return row


async def test_thirty_visit_summaries_finish_with_suggestions(tagging_queue, vault, jane, tmp_path):
    row = await _drop(tagging_queue, tmp_path, jane, org="Riverbend Health")
    # L13: a structured download never waits on what a note mentioned
    assert row.status == "done" and row.needs is None and row.message.startswith("Added")
    assert "conditions" in row.message and "Waiting" not in row.message

    direct = {r.title: r for r in records(vault, jane.id, kinds=["condition"]) if not r.held}
    # the coded problem list, then the portal's own lists sent as tables, each once
    assert set(epic_narrative.CODED) <= set(direct)
    assert epic_narrative.LISTED <= set(direct), sorted(direct)
    assert len(direct) == len(epic_narrative.CODED) + len(epic_narrative.LISTED), sorted(direct)
    assert row.counts["conditions"] == len(direct)  # suggestions are never counted as read
    assert direct["Acute bronchitis"].status == "resolved" and direct["Gestational diabetes"].status == "resolved"
    # past history and visit diagnoses are dated, never "active" on today's list
    for t in ("Appendicitis", "Migraine", "Acute pharyngitis", "Low back pain"):
        assert direct[t].status == "unknown", (t, direct[t].status)
    assert direct["Appendicitis"].occurred_at.startswith("2005")
    assert direct["Acute pharyngitis"].occurred_at[:4] == "2025"  # the visit, not the download day

    held = _held_all(vault, jane.id)
    assert all(r.kind in ("condition", "medication") for r in held), [(r.kind, r.title) for r in held]
    assert row.counts["suggestions"] == len(held) <= 10
    titles = [r.title for r in held]
    assert len(titles) == len(set(titles)), titles  # one per fact for the whole download
    for r in held:
        d = r.detail or {}
        assert d["suggestion"] is True and d["evidence"] and d["mention"].lower() in d["evidence"].lower()
        assert d["note_kind"] == "visit note" and d["section"] == "Progress Notes"
        assert r.occurred_at is None or not r.occurred_at.startswith("2026-01-06"), r  # never the download day
        assert d.get("note_date", "")[:10] == (r.occurred_at or "")[:10]
        assert "Summary of Care" not in r.title and "Kaiser" not in r.title
    # never suggested: the family's conditions, symptoms asked about, screenings and vaccines due,
    # handout titles, "call if" lists, and the coded conditions in other words
    for never in ("Breast cancer", "Coronary artery disease", "Colon cancer", "Heart attack", "Fever",
                  "Chest pain", "Trouble breathing", "Asthma", "Diabetic kidney disease", "Diabetic eye",
                  "Pneumococcal vaccine", "Zoster vaccine", "HPV vaccine", "Diabetes mellitus type 2",
                  "Hypertension", "Htn", "T2dm", "Dm2", "Hld", "High blood pressure diabetes"):
        assert never not in titles, (never, titles)
    assert "Obesity" in titles  # said only in a note: worth offering


async def test_answering_suggestions_keeps_the_import_done(tagging_queue, vault, jane, tmp_path):
    from medika.contracts import ReviewRequest

    row = await _drop(tagging_queue, tmp_path, jane)
    held = {r.title: r for r in _held_all(vault, jane.id)}
    n = len(held)
    row = await tagging_queue.review(row.id, ReviewRequest(accept=[held["Obesity"].id], reject=[held["Snoring"].id]))
    assert row.status == "done" and row.counts["suggestions"] == n - 2
    obesity = vault.get_record(held["Obesity"].id)
    assert not obesity.held and obesity.reviewed
    assert "Snoring" not in {r.title for r in records(vault, jane.id, kinds=["condition"])}
    rest = [r.id for r in _held_all(vault, jane.id)]
    row = await tagging_queue.review(row.id, ReviewRequest(reject=rest))  # "Skip all"
    assert row.status == "done" and "suggestions" not in row.counts and not _held_all(vault, jane.id)


class TitleTagger(ReplayTagger):
    """A tagger that reads the document's own title and organisation as conditions."""

    async def run(self, capability, data):
        found = []
        for phrase in ("Summary of Care", "Riverbend Health", "Knee joint pain"):
            i = data.text.find(phrase)
            if i >= 0:
                found.append(Entity(text=phrase, label="condition", start=i, end=i + len(phrase), score=0.97,
                                    normalized=phrase.lower(), assertion="present"))
        return SpecialistResult(specialist=self.name, entities=found)


async def test_a_documents_own_title_is_never_suggested(vault, jane, tmp_path):
    q = build_import_queue(vault, FakeModelManager(available=False), [TitleTagger()])
    await q.start()
    try:
        xml = epic_narrative.document(1, date(2025, 3, 3), "Riverbend Health").replace(
            b"<paragraph>SUBJECTIVE:</paragraph>",
            b"<paragraph>Summary of Care from Riverbend Health</paragraph>"
            b"<paragraph>Knee joint pain since a fall last week.</paragraph>")
        f = tmp_path / "DOC0002.XML"
        f.write_bytes(xml)
        [row] = await run(q, f, jane.id)
    finally:
        await q.aclose()
    held = _held_all(vault, jane.id)
    assert [r.title for r in held] == ["Knee joint pain"]
    assert held[0].occurred_at.startswith("2025-03-03") and held[0].detail["note_date"] == "2025-03-03"
    assert held[0].detail["evidence"] == "Knee joint pain since a fall last week."
    assert row.status == "done"


async def test_an_old_note_review_is_settled_on_upgrade(vault, jane):
    """An import from before L13: held document records titled like the download,
    a proposal that is the document's title, and one real mention, waiting for review."""
    from medika.contracts import ImportCreate, ImportUpdate, RecordIn

    label = "Summary of Care from Riverbend Health"
    imp = vault.create_import(ImportCreate(member_id=jane.id, source="ccda", label=label))
    f = vault.add_file(b"<ClinicalDocument/>", original_name="DOC0001.XML", kind="ccda")
    vault.set_file_text(f.id, "Progress Notes\nShe fell last week. Knee joint pain since then. Ice and rest.")
    common = dict(member_id=jane.id, source="ccda", import_id=imp.id, file_id=f.id)
    vault.upsert_records([
        RecordIn(kind="document", title=label, occurred_at="2026-01-06", dedupe_key="d1", held=True, **common),
        RecordIn(kind="condition", title="Essential hypertension", dedupe_key="c0", **common),
        RecordIn(kind="condition", title=label, occurred_at="2026-01-06", dedupe_key="c1", held=True,
                 confidence=0.8, detail={"read_from": "tagged in the text", "mention": label}, **common),
        RecordIn(kind="condition", title="Knee joint pain", occurred_at="2026-01-06", dedupe_key="c2", held=True,
                 confidence=0.8, detail={"read_from": "tagged in the text", "mention": "knee joint pain"},
                 **common),
    ])
    vault.update_import(imp.id, ImportUpdate(status="needs_review", needs="review", counts={
        "documents": 1, "conditions": 3}, message="Read 3 conditions. Waiting for you to check them."))
    q = build_import_queue(vault, FakeModelManager(available=False), [])
    await q.start()
    await q.aclose()
    row = vault.get_import(imp.id)
    assert row.status == "done" and row.needs is None and row.counts == {
        "documents": 1, "conditions": 1, "suggestions": 1}, row
    assert row.message == "Added 1 condition and 1 document."
    held = _held_all(vault, jane.id)
    assert [r.title for r in held] == ["Knee joint pain"]
    d = held[0].detail
    assert d["suggestion"] and d["evidence"] == "Knee joint pain since then." and held[0].occurred_at is None
    doc = next(r for r in records(vault, jane.id, kinds=["document"]))
    assert not doc.held


def test_list_tables_are_read_as_the_list():
    res = ccda.map_cda(epic_narrative.document(0, date(2025, 2, 1)))
    listed = {d.title: d for d in res.listed}
    assert listed["Acute bronchitis"].status == "resolved" and listed["Acute bronchitis"].ended_at.startswith("2021-04")
    assert listed["Appendicitis"].status == "unknown"
    assert "Breast cancer" not in listed  # family history is not a list of hers
    assert not any(t in listed for t in ("Office Visit", "Riverbend Family Medicine"))  # encounter details
    assert [n[0] for n in res.notes] == ["Progress Notes"]
    assert all("\n" in n[2] for n in res.notes)  # paragraphs kept apart


@pytest.mark.parametrize("a,b,same", [
    ("Diabetes mellitus type 2", "Type 2 diabetes mellitus without complication", True),
    ("Hypertension, unspecified type", "Essential hypertension", True),
    ("HTN (hypertension)", "Essential hypertension", True),
    ("Acute cough", "Cough", True),
    ("Breast cancer", "Colon cancer", False),
    ("Type 1 diabetes", "Type 2 diabetes", False),
    ("Acute bronchitis", "Chronic bronchitis", False),
])
def test_one_condition_many_wordings(a, b, same):
    assert same_condition(a, b) is same
