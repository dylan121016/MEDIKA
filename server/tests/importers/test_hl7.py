"""Fictional ORU files through the parser and real encrypted import queue."""
import pytest
from imp_helpers import run

from medika.brain.context import build_context
from medika.contracts import RecordQuery, ReviewRequest
from medika.importers import hl7
from medika.importers.base import ImportProblem
from medika.importers.registry import pick

MSH = r"MSH|^~\&|Example|Lab|||202510251200||ORU^R01^ORU_R01|001|P|2.5.1"
PID = "PID|1||12345^^^ID||Doe^Jane||19840309|F"
OBR = "OBR|1|||57021-8^Panel^LN|||20251023094500-0700"
LAB = "OBX|1|NM|2276-4^Ferritin^LN||12.0|ng/mL^nanogram per mL^UCUM|15-150|L|||F|||20251023103015.2-0700"
LIMIT = "OBX|2|SN|LOCAL^Other result^L||<^5|mg/L|<10|N|||F"
REPORT = "\r".join((MSH, PID, OBR, LAB, LIMIT))


def read(tmp_path, body=REPORT):
    p = tmp_path / "results.hl7"
    p.write_bytes(body.encode())
    return hl7.read(p)


@pytest.mark.parametrize("sep", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("envelope", [False, True])
def test_final_results_dates_and_identity(tmp_path, sep, envelope):
    text = REPORT.replace("\r", sep)
    table = read(tmp_path, "\ufeff\x0b" + text + "\r\x1c\r" if envelope else text)
    assert table.patient.name == "Jane Doe"
    assert table.patient.birth_date == "1984-03-09"
    a, b = table.rows
    assert a.held and b.held
    assert (a.title, a.code, a.code_system, a.unit) == ("Ferritin", "2276-4", "LOINC", "ng/mL")
    assert (a.value_num, a.ref_low, a.ref_high, a.flag) == (12, 15, 150, "low")
    assert a.detail["printed_result"] == "12.0" and a.detail["hl7_line"] == 4
    assert a.occurred_at == "2025-10-23T10:30:15.200000-07:00"
    assert b.value_text == "<5" and b.value_num is None and b.code is None
    assert b.ref_low is b.ref_high is None and b.ref_text == "<10"
    assert b.occurred_at == "2025-10-23T09:45:00-07:00"
    assert "12345" not in repr(table)


@pytest.mark.parametrize("type_,raw,answer", [
    ("SN", "<=^5.00", "<=5.00"), ("SN", ">^1^^", ">1"),
    ("CWE", "260385009^Negative^SCT", "Negative"), ("ST", r"Not \T\ never", "Not & never"),
    ("CE", "POS^Positive^L", "Positive"),
])
def test_preserve_text_and_limits(tmp_path, type_, raw, answer):
    line = LIMIT.replace("|SN|", f"|{type_}|").replace("<^5", raw)
    _, draft = read(tmp_path, REPORT.replace(LIMIT, line)).rows
    assert draft.value_text == answer and draft.value_num is None


def test_panel_date_resets_and_no_receipt_date_as_test_date(tmp_path):
    panel = "OBR|2|||Iron studies"
    row = LAB.replace("2276-4^Ferritin^LN", "11^Ferritin^L^2276-4^Ferritin^LN").split("|||20251023")[0]
    r = read(tmp_path, REPORT + "\r" + panel + "\r" + row).rows[-1]
    assert r.occurred_at is None and r.code == "2276-4"
    assert "missing" in r.detail["review_reason"]


@pytest.mark.parametrize("flag", ["H~A", "S", ">", "<", "W"])
def test_uninterpreted_flags_remain_printed(tmp_path, flag):
    r = read(tmp_path, REPORT.replace("|L|||", f"|{flag}|||")).rows[0]
    assert r.flag is None and r.detail["printed_flag"] == flag
    assert "flag" in r.detail["review_reason"]


@pytest.mark.parametrize("change", [
    REPORT.replace("ORU^R01", "ADT^A01"), REPORT + "\r" + REPORT, REPORT + "\r" + PID,
    REPORT.replace(PID + "\r", ""), REPORT.replace(OBR + "\r", ""),
    REPORT + "\rDSC|MORE", REPORT + "\rMRG|01234", REPORT.replace("MSH|^", "MSH|%"),
    REPORT.replace("20251023103015.2-0700", "20251032"),
    REPORT.replace("20251023094500-0700", "20251023094500+0061"),
    REPORT.replace("20251023094500-0700", "202510"),
    REPORT.replace("|12.0|", "|12~13|"), REPORT.replace("|12.0|", "|NaN|"),
    REPORT.replace("<^5", "^5^-^9"), REPORT.replace("<^5", ">^5~<^9"),
    REPORT.replace("|SN|", "|ED|"), REPORT.replace("Other result", r"Other\X0A\result"),
    REPORT.replace("2276-4^Ferritin", "4548-4^Ferritin"),
    REPORT.replace(OBR, OBR + "|" * 18 + "C"), REPORT + "\rORC|CA|1", MSH,
    REPORT.replace("|||F", "|||C"), REPORT.replace("|||F", "|||P"),
    REPORT.replace("|||F", "|||D"), REPORT.replace("|||F", "|||W"),
    REPORT.replace("|||F", "|||"), REPORT.replace("|SN|", "|TX|"),
])
def test_unsupported_or_ambiguous_message_rejected(tmp_path, change):
    with pytest.raises(ImportProblem):
        read(tmp_path, change)


@pytest.mark.parametrize("name", ["lab.hl7", "lab.txt", "lab.ORU", "lab.er7"])
async def test_import_waits_for_review_and_never_indexes_unapproved_rows(queue, vault, jane, tmp_path, name):
    path = tmp_path / name
    path.write_bytes((REPORT.replace("<^5", "<^56371") + "\rNTE|1||private memo from lab").encode())
    assert pick(path)[0].source == "text"
    [row] = await run(queue, path, jane.id, confirm=False)
    assert row.status == "needs_review" and row.needs == "review", row.message
    assert not vault.lab_series(jane.id) and not vault.file_text(row.file_id)
    pending = vault.list_records(RecordQuery(import_id=row.id, held=True)).items
    assert len(pending) == 3 and all(r.file_id == row.file_id for r in pending)
    keep = [r.id for r in pending if r.title != "Other result"]
    drop = [r.id for r in pending if r.title == "Other result"]
    assert len(drop) == 1
    done = await queue.review(row.id, ReviewRequest(accept=keep, reject=drop, checked=keep))
    assert done.status == "done"

    # A deferred model pass gets only a display title, not a path.
    from medika.testing import FakeModelClient
    client = FakeModelClient()
    ctx = queue._ctx(done, tmp_path / "untrusted display label")
    assert not await pick(path)[0].read_with_model(ctx, client)
    assert not client.calls
    context = build_context(vault, jane.id, "Ferritin, Other result and private memo")
    assert "56371" not in context.text and "private memo from lab" not in context.text
    assert [point.value for point in vault.lab_series(jane.id)[0].points] == [12]


async def test_wrong_member_and_malformed_messages_are_not_notes(queue, vault, jane, tmp_path):
    p = tmp_path / "results.txt"
    p.write_bytes(REPORT.replace("Doe^Jane||19840309", "Fiction^Ben||19710305").encode())
    [row] = await run(queue, p, jane.id, confirm=False)
    assert row.needs == "member", row.message
    p.write_bytes((REPORT + "\r" + PID).encode())
    [bad] = await run(queue, p, jane.id)
    assert bad.status == "failed" and bad.file_id is None
    assert not vault.list_records(RecordQuery(import_id=bad.id)).items
