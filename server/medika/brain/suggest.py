"""Suggested questions for Today, drawn from the family's real records (no model call).

Order: results to discuss (out of range, newest first), results moving the wrong way,
medicines started in the last 90 days, the next visit. At most six; locked profiles are
left out (L5). Wording follows the voice table (design §2).
"""

from __future__ import annotations

from datetime import date, timedelta

from medika.contracts import Member, RecordQuery, Suggestion, Vault
from medika.errors import MEDIKAError
from medika.knowledge import labs

MAX = 6


def _whose(m: Member) -> str:
    rel = (m.relation or "").strip().lower()
    return "my" if rel in ("me", "self", "myself") else f"{m.name.split()[0]}'s"


def _n(v: float) -> str:
    return str(int(v)) if v == int(v) else f"{v:g}"


def suggestions(vault: Vault, member_id: str | None = None, *, today: date | None = None) -> list[Suggestion]:
    today = today or date.today()
    members = [vault.get_member(member_id)] if member_id else vault.list_members()
    members = [m for m in members if not vault.is_locked(m.id)]
    flagged: list[tuple[str, Suggestion]] = []
    worse: list[tuple[str, Suggestion]] = []
    meds: list[tuple[str, Suggestion]] = []
    visits: list[tuple[str, Suggestion]] = []
    for m in members:
        whose = _whose(m)
        try:
            series = vault.lab_series(m.id)
        except MEDIKAError:
            continue
        for s in series:
            p = s.latest
            if p.value is None or not p.record_id:
                continue
            name = s.title
            d = labs.canonical(s.title, s.code, s.unit)
            if d is not None:
                name = d.name
            if p.flag and p.flag != "normal":
                flagged.append((p.date, Suggestion(
                    text=f"What does {whose} {name} of {_n(p.value)} {s.unit or ''} mean?".replace(" ?", "?").replace("  ", " "),
                    member_id=m.id, record_id=p.record_id, kind="result")))
            elif d is not None and len(s.points) >= 2 and d.higher_is != "neither":
                prev = s.points[-2].value
                if prev is not None:
                    direction = labs.describe_direction(d.key, prev, p.value)
                    if "(worse)" in direction:
                        worse.append((p.date, Suggestion(
                            text=f"Why is {whose} {name} going {'up' if p.value > prev else 'down'}?",
                            member_id=m.id, record_id=p.record_id, kind="result")))
        try:
            page = vault.list_records(RecordQuery(member_id=m.id, kinds=["medication"], status="active", limit=50))
        except MEDIKAError:
            page = None
        for r in (page.items if page else []):
            when = (r.occurred_at or "")[:10]
            if when and when >= (today - timedelta(days=90)).isoformat():
                med = r.title.split(" ")[0]
                meds.append((when, Suggestion(
                    text=f"What is {med} for, and what side effects should we watch for?",
                    member_id=m.id, record_id=r.id, kind="medicine")))
        try:
            upcoming = [v for v in vault.list_visits(member_id=m.id)
                        if v.visit_date and v.visit_date >= today.isoformat()]
        except MEDIKAError:
            upcoming = []
        for v in sorted(upcoming, key=lambda v: v.visit_date or "")[:1]:
            when = date.fromisoformat(v.visit_date).strftime("%B %-d")
            who = "my" if whose == "my" else f"{m.name.split()[0]}'s"
            visits.append((v.visit_date, Suggestion(
                text=f"Help me prepare for {who} visit on {when}", member_id=m.id, kind="visit")))
    out: list[Suggestion] = []
    per_member: dict[str | None, int] = {}
    cap = MAX if member_id else 2  # whole family: no one person fills the list
    for group, newest_first in ((flagged, True), (visits, False), (worse, True), (meds, True)):
        for _, s in sorted(group, key=lambda x: x[0], reverse=newest_first):
            if len(out) >= MAX:
                break
            if s.text in {o.text for o in out} or per_member.get(s.member_id, 0) >= cap:
                continue
            per_member[s.member_id] = per_member.get(s.member_id, 0) + 1
            out.append(s)
    if not out:
        out = [
            Suggestion(text="What should I ask at my next check-up?", kind="general"),
            Suggestion(text="How can I tell a cold from the flu?", kind="general"),
        ]
    return out
