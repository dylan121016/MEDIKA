"""Synthetic Mac → Android → Mac exchange. All files live under a private temporary folder."""

import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

from medika.contracts import LabReportRequest, MemberCreate, RecordIn, RecordQuery, ReviewRequest
from medika.db.lab_report import lab_report
from medika.db.testing import temp_vault
from medika.importers import build_import_queue
from medika.testing import FakeModelManager


def write_source(path: Path) -> None:
    vault = temp_vault(path / "sender")
    try:
        person = vault.create_member(MemberCreate(name="Private Name", birth_date="1980-02-04"))
        records = [
            vault.upsert_record(RecordIn(
                member_id=person.id, source="fhir", kind="lab", title=name, code_system="LOINC",
                code=code, unit=unit, value_num=number, value_text=text, occurred_at=date,
                ref_text=ref, provider="Private Clinic", summary="Private comment",
            )).record.id for name, code, unit, number, text, date, ref in (
                ("Ferritin", "2276-4", "ng/mL", 11.5, None, "2025-01-09", "15–150"),
                ("Ferritin", "2276-4", "ng/mL", None, "<5", "2025-06-09", "15–150"),
                ("Hemoglobin", "718-7", "g/dL", 12.8, None, "2026-01-04", None),
            )]
        report = lab_report(vault, person.id, LabReportRequest(
            record_ids=records, include_provider=True, include_name=True))
        assert "Private Clinic" in report.fhir and "Private Name" in report.fhir
        (path / "mac.json").write_text(report.fhir, encoding="utf-8")
    finally:
        vault.close()


async def verify(path: Path) -> None:
    vault = temp_vault(path / "receiving")
    queue = build_import_queue(vault, FakeModelManager(available=False), [])
    try:
        person = vault.create_member(MemberCreate(name="Test receiver"))
        await queue.start()
        [item] = await queue.submit_path(path / "android.zip", member_id=person.id)
        await queue.drain()
        assert vault.get_import(item.id).needs == "password"
        await queue.provide_password(item.id, "wrong-password")
        await queue.drain()
        assert vault.get_import(item.id).needs == "password"
        await queue.provide_password(item.id, (path / "test-code.txt").read_text())
        await queue.drain()
        assert vault.get_import(item.id).status == "done"
        [item] = [row for row in vault.list_imports() if row.id != item.id]
        assert item.needs == "review" and item.member_id == person.id, item.message
        assert not vault.lab_series(person.id)
        held = vault.list_records(RecordQuery(import_id=item.id, held=True)).items
        labs = [row for row in held if row.kind == "lab"]
        assert len(labs) == 2 and {row.title for row in labs} == {"Ferritin"}
        assert all(not r.provider and r.unit == "ng/mL" and r.code == "2276-4" for r in labs)
        assert all(r.detail.get("fhir_status") == "unknown" and "Private" not in r.model_dump_json() for r in labs)
        assert {(r.occurred_at[:10], r.value_num, r.value_text) for r in labs} == {
            ("2025-01-09", 11.5, None), ("2025-06-09", None, "<5")}
        ids = [r.id for r in held]
        assert (await queue.review(item.id, ReviewRequest(accept=ids, checked=ids))).status == "done"
        assert len(vault.lab_series(person.id)) == 1
        staging = vault.home / "run" / "imports"
        assert not staging.exists() or not any(staging.iterdir())
    finally:
        await queue.aclose()
        vault.close()


def manifest() -> None:
    root = ElementTree.parse(Path(__file__).parent / "app/src/main/AndroidManifest.xml").getroot()
    android = "{http://schemas.android.com/apk/res/android}"
    declared = {e.get(android + "name") for e in root if e.tag.startswith("uses-permission")}
    assert declared == {"android.permission.health.READ_MEDICAL_DATA_LABORATORY_RESULTS"}
    app = root.find("application")
    assert app.get(android + "allowBackup") == "false" and app.get(android + "usesCleartextTraffic") == "false"
    assert app.find("activity-alias").get(android + "permission") == "android.permission.START_VIEW_PERMISSION_USAGE"


def main() -> None:
    manifest()
    with tempfile.TemporaryDirectory(prefix="medika-android-") as temp:
        path = Path(temp)
        write_source(path)
        # Both the Android plugin and the SDK-free JVM runner accept this fixture.
        command = sys.argv[1:] or ["./gradlew", "-p", "checks", "test", "-PmedikaExchange={folder}"]
        subprocess.run([part.replace("{folder}", str(path)) for part in command],
                       cwd=Path(__file__).resolve().parent, check=True)
        asyncio.run(verify(path))
    print("Passed FHIR selection, encrypted ZIP, wrong password, manual review and staging cleanup.")


if __name__ == "__main__":
    main()
