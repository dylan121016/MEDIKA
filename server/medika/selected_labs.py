"""Resolve a person's selection for both Ask and the report preview."""

from collections.abc import Sequence

from medika.contracts import Member, Record, Vault
from medika.errors import BadRequest, MEDIKAError

UNAVAILABLE = "These results are no longer available together. Open Health and choose them again."


def selected_records(vault: Vault, member: Member, ids: Sequence[str]) -> list[Record]:
    records = []
    for rid in dict.fromkeys(ids):
        try:
            r = vault.get_record(rid)
        except MEDIKAError:
            raise BadRequest(UNAVAILABLE) from None
        if r.member_id != member.id or r.kind != "lab" or r.held:
            raise BadRequest(UNAVAILABLE)
        records.append(r)
    return records
