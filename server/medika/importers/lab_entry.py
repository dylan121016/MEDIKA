"""Local preview for typed or pasted lab tables. Never attach or index raw clipboard data."""

from datetime import date

from medika.contracts import EnteredLab, LabEntry, Vault
from medika.db import labcatalog
from medika.errors import BadRequest
from medika.importers import labcsv
from medika.importers.common import Draft


def _reference(row: Draft) -> str | None:
    if row.ref_text:
        return row.ref_text
    if row.ref_low is not None and row.ref_high is not None:
        return f"{row.ref_low}–{row.ref_high}"
    if row.ref_low is not None:
        return f"≥ {row.ref_low}"
    if row.ref_high is not None:
        return f"≤ {row.ref_high}"
    return None


def enter(vault: Vault, member_id: str, data: LabEntry) -> list[EnteredLab]:
    vault.check_access(member_id)
    table = labcsv.parse(data.table, entry=True, date=data.date, provider=(data.provider or "").strip())
    if table is None:
        raise BadRequest("Start with a header row that includes Test and Result. Use tabs, commas or semicolons.")
    rows = table.rows
    if data.keep is not None:
        if (len(set(data.keep)) != len(data.keep) or min(data.keep) < 0 or max(data.keep) >= len(rows)):
            raise BadRequest("Check which readings to keep and try again.")
        rows = [rows[i] for i in data.keep]

    records = []
    preview = []
    for row in rows:
        if row.occurred_at and row.occurred_at[:10] > date.today().isoformat():
            raise BadRequest("There’s a test date in the future. Check it against the report.")
        if row.provider and len(row.provider) > 150:
            raise BadRequest("Use a shorter lab or provider name.")
        value = row.detail["printed_result"]
        if row.detail.get("printed_flag") and not row.flag:
            raise BadRequest("One of the flags is unfamiliar. Use H, L, N or leave it blank.")
        record = row.to_record(member_id=member_id, source="manual", import_id=None)
        record = record.model_copy(update={
            "reviewed": True, "held": False, "detail": {"printed_result": value},
        })
        records.append(record)
        display, _ = labcatalog.display(record.title, record.code, record.unit, kind="lab")
        preview.append(EnteredLab(
            title=record.title, display_name=display, date=record.occurred_at, value=value, unit=record.unit,
            reference=_reference(row), provider=record.provider, loinc=record.code, flag=record.flag,
            note=row.detail.get("review_reason"), duplicate=False,
        ))

    duplicates = vault.manual_labs(member_id, records, confirm=data.keep is not None)
    for item, duplicate in zip(preview, duplicates, strict=True):
        item.duplicate = duplicate
    return preview
