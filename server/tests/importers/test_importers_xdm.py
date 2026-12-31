"""Owner feedback, first real use: a portal's IHE_XDM download of many copies of one "Summary
of Care" (same title, heavily overlapping sections, one with an extra visit). One drop is one
batch; records are stored once; "already in MEDIKA" counts only what was there before the
file was dropped; the portal's wrapping files are skipped quietly. Synthetic documents only."""

from __future__ import annotations

import zipfile

from imp_helpers import GEN, records, run

TEMPLATE = (GEN / "ccda" / "epic_style_quirks.xml").read_text()
EXTRA_VISIT = """    <component><section>
      <templateId root="2.16.840.1.113883.10.20.22.2.22.1" />
      <code code="46240-8" codeSystem="2.16.840.1.113883.6.1" displayName="Encounters" />
      <title>Encounters</title>
      <text>Office visit</text>
      <entry><encounter classCode="ENC" moodCode="EVN">
        <code code="99213" codeSystem="2.16.840.1.113883.6.12" displayName="Office visit" />
        <effectiveTime value="20261020" />
      </encounter></entry>
    </section></component>
"""


def _xdm(tmp_path, n=5, *, extra_outside=False, name="health-summary.zip"):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("README.TXT", "This download contains your health summary.")
        z.writestr("INDEX.HTM", "<html><body>Open the summary</body></html>")
        z.writestr("IHE_XDM/SUBSET01/METADATA.XML", "<SubmitObjectsRequest/>")
        z.writestr("IHE_XDM/SUBSET01/STYLE.XSL", "<xsl:stylesheet/>")
        for i in range(1, n + 1):
            doc = TEMPLATE
            if i == 3:  # a long comment before the document: its header is past the first 4 KB
                doc = doc.replace("<ClinicalDocument", "<!--" + "x" * 6000 + "-->\n<ClinicalDocument", 1)
            if i == n:  # the newest copy has one more visit
                doc = doc.replace("  </structuredBody>", EXTRA_VISIT + "  </structuredBody>", 1)
            z.writestr(f"IHE_XDM/SUBSET01/DOC{i:04d}.XML", doc)
        if extra_outside:  # something that is not part of the record: the zip is split per file
            z.writestr("notes.txt", "Questions for the next visit: ask about the cholesterol result.")
    return p


def _facts(vault, member_id):
    return [r for r in records(vault, member_id) if r.kind not in ("document", "imaging", "note")]


async def test_one_download_is_one_import_and_stores_each_record_once(queue, vault, jane, tmp_path):
    [row] = await run(queue, _xdm(tmp_path), jane.id)
    assert row.status == "done", row.message
    facts = _facts(vault, jane.id)
    keys = [(r.kind, r.title, r.occurred_at) for r in facts]
    assert len(keys) == len(set(keys))  # stored once, not five times
    assert [r.title for r in facts if r.kind == "encounter"] == ["Office visit"]  # the extra visit, once
    assert "already in MEDIKA" not in row.message
    assert sum(row.already_had.values()) == 0  # repeats inside one download are not "already"
    assert 3 <= row.counts.get("documents", 0) <= 5  # identical copies are one stored document


async def test_dropping_it_again_counts_what_was_there_before(queue, vault, jane, tmp_path):
    [first] = await run(queue, _xdm(tmp_path), jane.id)
    n_before = len(_facts(vault, jane.id))
    [again] = await run(queue, _xdm(tmp_path, name="health-summary-2.zip"), jane.id)
    assert len(_facts(vault, jane.id)) == n_before  # nothing added twice
    assert "already in MEDIKA from the health summary you added on" in again.message, again.message
    assert again.message.endswith("Nothing new to add.")
    assert sum(v for k, v in again.already_had.items() if k != "documents") == n_before  # once each, not per copy


async def test_a_split_download_shares_one_batch_and_does_not_call_repeats_already(queue, vault, jane, tmp_path):
    rows = await run(queue, _xdm(tmp_path, n=3, extra_outside=True), jane.id)
    assert len({r.batch_id for r in rows}) == 1 and rows[0].batch_id
    assert len([r for r in rows if r.source == "ccda"]) == 1  # every document of the download: one record
    assert {r.origin for r in rows} == {"health-summary.zip"}  # one drop: shown as one row
    assert not [r for r in rows if r.status == "failed"]  # README, INDEX, METADATA, STYLE skipped quietly
    assert any(r.source == "text" for r in rows)  # the one real extra file
    labels = sorted(r.label for r in rows)
    assert not any(x in " ".join(labels).upper() for x in ("README", "INDEX.HTM", "METADATA", "STYLE.XSL"))
    for r in rows:
        assert "already in MEDIKA" not in (r.message or ""), (r.label, r.message)
        assert sum(r.already_had.values()) == 0
    facts = _facts(vault, jane.id)
    keys = [(r.kind, r.title, r.occurred_at) for r in facts]
    assert len(keys) == len(set(keys))
