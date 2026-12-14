"""The visit brief: one page a doctor would actually want (design §10.8).

Code writes every fact (medicines, allergies, conditions, results with flags and trends,
what changed since the last visit); the model writes only a short summary and the
questions to ask, from those facts, with thinking off and a JSON schema. Any model line
that quotes a number not in the facts is dropped. The finished markdown is saved on the
visit (``brief_md``) and rendered to print-ready HTML by ``render_html``.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json as _json
import logging
import re
from collections.abc import AsyncIterator
from datetime import date
from typing import TYPE_CHECKING

from haven.brain import prompts
from haven.brain.context import FLAG_WORDS, Context, build_context, long_date, month_year, numbers_in
from haven.brain.checks import ReadingCheck, diagnosis_phrases, direction_mismatches, number_mismatches, shape_mismatches
from haven.brain.guard import safe_summary
from haven.contracts import ChatMessage, Member, Record, SSEEvent, Visit, VisitPatch
from haven.errors import HavenError, MemberLocked, ModelUnavailable
from haven.knowledge import calculators as calc

if TYPE_CHECKING:
    from haven.brain.service import HavenBrain

log = logging.getLogger(__name__)


def _date_words(d: str | None) -> str:
    return long_date(d) if calc.parse_date(d) else "date not set"


def _last_visit_date(brain: HavenBrain, member: Member, visit: Visit) -> str | None:
    """The most recent earlier encounter or visit, as YYYY-MM-DD."""
    before = min(visit.visit_date or date.today().isoformat(), date.today().isoformat())
    dates: list[str] = []
    for v in brain.vault.list_visits(member_id=member.id):
        if v.id != visit.id and v.visit_date and v.visit_date < before:
            dates.append(v.visit_date)
    from haven.contracts import RecordQuery

    page = brain.vault.list_records(RecordQuery(member_id=member.id, kinds=["encounter"], limit=20))
    for r in page.items:
        if r.occurred_at and r.occurred_at[:10] < before:
            dates.append(r.occurred_at[:10])
    return max(dates) if dates else None


def _changes(brain: HavenBrain, member: Member, ctx: Context, since: str | None) -> list[str]:
    """What changed since the last visit, computed from records (never by the model)."""
    if since is None:
        return []
    out: list[str] = []
    for f in ctx.facts:
        if f.date > since and f.flag:
            words = f.note.rstrip(".").lower() if f.note else FLAG_WORDS.get(f.flag, f.flag).split(",")[0]
            name = f.name if f.name[:2].isupper() else f.name[:1].lower() + f.name[1:]
            line = f"New {name} result: {f.shown_value} on {long_date(f.date)} ({words})"
            if f.direction:
                if f.direction == "about the same":
                    line += ", about the same as the one before"
                else:
                    line += f", {f.direction} than the one before"
            out.append(line + ".")
    from haven.contracts import RecordQuery

    page = brain.vault.list_records(RecordQuery(member_id=member.id, kinds=["medication", "condition"],
                                                limit=100))
    for r in page.items:
        when = (r.occurred_at or "")[:10]
        if when and when > since:
            noun = "medicine" if r.kind == "medication" else "condition"
            status = ", marked stopped" if r.status == "stopped" else ""
            out.append(f"{r.title} ({noun}{status}), recorded on {long_date(when)}.")
    return out[:10]


def _n(v: float) -> str:
    return str(int(v)) if v == int(v) else f"{v:g}"


def _med_line(r: Record) -> str:
    d = r.detail or {}
    dose = " ".join(str(d[k]) for k in ("dose", "frequency") if d.get(k))
    return f"{r.title}" + (f", {dose}" if dose else "") + (f" (recorded {long_date(r.occurred_at)})" if r.occurred_at else "")


def compose_brief(member: Member, visit: Visit, ctx: Context, overview, changes: list[str],
                  since: str | None, model_part: dict | None) -> str:
    age = calc.age(member.birth_date)
    who = member.name + (f", {age.words()}" if age else "") + (
        f", {member.sex}" if member.sex and member.sex != "unknown" else "")
    lines = [f"# Visit brief: {member.name}", ""]
    lines.append(f"**Patient:** {who}")
    lines.append(f"**Visit:** {visit.title}")
    lines.append(f"**Date:** {_date_words(visit.visit_date)}")
    if visit.clinician:
        lines.append(f"**Doctor:** {visit.clinician}")
    lines.append("")
    lines += ["## Reason for visit", visit.reason or "Not written yet.", ""]
    summary = (model_part or {}).get("summary")
    if summary:
        lines += ["## In short", summary, ""]
    lines.append("## What has changed" + (f" since {_date_words(since)}" if since else ""))
    lines += [f"- {c}" for c in changes] or ["- No changes recorded since the last visit."]
    lines.append("")
    lines.append("## Current medicines to confirm")
    if overview.medications:
        lines.append("These appear in the chart. Confirm what is still being taken, including any changes.")
    lines += [f"- {_med_line(r)}" for r in overview.medications] or ["- None recorded."]
    lines.append("")
    lines.append("## Allergies")
    lines += [f"- {r.title}" + (f" ({re.sub(r'^reaction:\s*', '', r.summary.rstrip('.'), flags=re.I)})" if r.summary else "")
              for r in overview.allergies] or [
        "- None recorded."]
    lines.append("")
    if overview.conditions:
        lines.append("## Conditions")
        lines += [f"- {r.title}" + (f" (recorded {long_date(r.occurred_at)})" if r.occurred_at else "")
                  for r in overview.conditions]
        lines.append("")
    # Results the visit is about first (blood pressure for a blood pressure check), then the
    # ones out of the usual range, then the rest.
    from haven.brain.context import _word_set, mentions

    about = " ".join(x for x in (visit.title, visit.reason or "", *visit.questions) if x)
    mine = [f for f in ctx.facts if f.member_name == member.name]
    mine.sort(key=lambda f: (0 if mentions(about, _word_set(f.name) | _word_set(f.key.replace("_", " ")))
                             else 1, 0 if f.flag not in (None, "normal") else 1))
    results = mine[:14]
    if results:
        lines += ["## Key results", "", "| Test | Latest | Usual range | Trend |", "|---|---|---|---|"]
        for f in results:
            if f.note:
                flag = f.note.rstrip(".").lower()
            else:
                flag = FLAG_WORDS.get(f.flag, "").split(",")[0] if f.flag and f.flag != "normal" else ""
            latest = f"{f.shown_value}, {long_date(f.date) or 'date unknown'}" + (f" ({flag})" if flag else "")
            trend = ""
            if len(f.points) >= 2:
                pts = f.points if len(f.points) <= 4 else f.points[-4:]
                trend = " → ".join(_n(v) for _, v in pts) + f" since {month_year(pts[0][0])}"
            usual = (f.range_text or "") + (" (top number)" if f.value2 is not None and f.range_text else "")
            if f.value2 is not None and trend:
                trend = "top number " + trend
            lines.append(f"| {f.name} | {latest} | {usual} | {trend} |")
        lines.append("")
    questions = list(visit.questions) + [q for q in (model_part or {}).get("questions", [])
                                         if q not in visit.questions]
    lines.append("## Questions to ask")
    lines += [f"- {q}" for q in questions[:8]] or ["- What should we keep an eye on before the next visit?"]
    lines.append("")
    # No footer here: the Visits screen shows its own; the print page adds FOOTER (render_html).
    return "\n".join(lines).rstrip() + "\n"


FOOTER = ("Prepared at home with Haven from the family's records. Health information, not a "
          "medical diagnosis. Please check anything that looks wrong.")


# ---------------------------------------------------------------- staleness and hand edits
# Stored in the vault's meta table (key "brief:<visit id>"), so no schema change is needed:
# the visit fields the brief was written from, and a hash of the text Haven wrote.



def _inputs_hash(visit: Visit) -> str:
    data = [visit.title, visit.clinician, visit.visit_date, visit.reason, list(visit.questions)]
    return hashlib.sha256(_json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def _text_hash(md: str | None) -> str:
    return hashlib.sha256((md or "").strip().encode()).hexdigest()[:16]


def record_generated(vault, visit: Visit, md: str) -> None:
    from haven.contracts import now_iso

    old = brief_meta(vault, visit.id)
    if visit.brief_md and old and _text_hash(visit.brief_md) != old.get("text"):
        previous = visit.brief_md  # hand edits replaced by "Prepare again": keep them
    else:
        previous = (old or {}).get("previous_md")
    vault.set_meta(f"brief:{visit.id}", _json.dumps({
        "inputs": _inputs_hash(visit), "text": _text_hash(md), "at": now_iso(),
        "previous_md": previous,
    }))


def brief_meta(vault, visit_id: str) -> dict | None:
    raw = vault.get_meta(f"brief:{visit_id}")
    try:
        return _json.loads(raw) if raw else None
    except ValueError:
        return None


def brief_status(vault, visit: Visit) -> dict:
    """``stale``: the visit or its questions changed since Haven wrote the brief.
    ``edited``: the saved brief is not the text Haven wrote (hand edits). ``previous_md``:
    hand-edited text that a later "Prepare again" replaced, so nothing is lost."""
    meta = brief_meta(vault, visit.id)
    if not visit.brief_md:
        return {"has_brief": False, "stale": False, "edited": False, "generated_at": None,
                "previous_md": None}
    if meta is None:  # written before this existed, or by hand
        return {"has_brief": True, "stale": False, "edited": True, "generated_at": None,
                "previous_md": None}
    return {
        "has_brief": True,
        "stale": meta.get("inputs") != _inputs_hash(visit),
        "edited": meta.get("text") != _text_hash(visit.brief_md),
        "generated_at": meta.get("at"),
        "previous_md": meta.get("previous_md"),
    }


async def visit_brief_stream(brain: HavenBrain, visit_id: str) -> AsyncIterator[SSEEvent]:
    visit = brain.vault.get_visit(visit_id)
    if brain.vault.is_locked(visit.member_id):
        raise MemberLocked("This profile is locked. Enter the passcode to open it.")
    try:
        member = brain.vault.get_member(visit.member_id)
        yield SSEEvent.status(f"Reading {member.name}'s records…")
        question = " ".join(x for x in (visit.title, visit.reason or "") if x)
        ctx = await asyncio.to_thread(build_context, brain.vault, member.id, question,
                                      budget_tokens=3000)
        overview = await asyncio.to_thread(brain.vault.overview, member.id)
        since = await asyncio.to_thread(_last_visit_date, brain, member, visit)
        changes = await asyncio.to_thread(_changes, brain, member, ctx, since)
        model_part = None
        if brain.models is not None:
            yield SSEEvent.status("Writing the brief…")
            try:
                client = await brain.models.ensure_loaded("doctor")
                facts = ctx.text + "\nCHANGES SINCE THE LAST VISIT:\n" + "\n".join(changes)
                user = (f"Visit: {visit.title}\nReason: {visit.reason or 'not given'}\n"
                        f"Questions the family already has: {visit.questions or 'none'}\n\n{facts}")
                result = await client.chat(
                    [ChatMessage(role="system", content=prompts.BRIEF_SYSTEM),
                     ChatMessage(role="user", content=user)],
                    json_schema=prompts.BRIEF_SCHEMA, max_tokens=1500, temperature=0.2,
                )
                from haven.brain.card import extract_json

                model_part = extract_json(result.content) or None
                if model_part:
                    allowed = ctx.numbers | numbers_in(user)
                    model_part = _keep_true(model_part, allowed, ctx)
            except ModelUnavailable:
                model_part = None  # the code-written brief still works without the model
        md = compose_brief(member, visit, ctx, overview, changes, since, model_part)
        visit = brain.vault.get_visit(visit_id)  # current fields, in case they changed meanwhile
        record_generated(brain.vault, visit, md)
        brain.vault.update_visit(visit_id, VisitPatch(brief_md=md))
        for i in range(0, len(md), 400):
            yield SSEEvent.token(md[i: i + 400])
        yield SSEEvent.done(None)
    except HavenError as exc:
        yield SSEEvent.error(exc.message)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("visit brief failed")
        yield SSEEvent.error("Something went wrong on this Mac. Please try again.")


def _keep_true(part: dict, allowed: set[str], ctx: Context) -> dict:
    """Check model text independently from the code-written visit facts."""
    readings = ReadingCheck(ctx.facts)

    def ok(line: str) -> bool:
        return (safe_summary(line) and not readings.mismatch(line) and not diagnosis_phrases(line)
                and not number_mismatches(line, allowed, ctx.facts, skip_questions=False)
                and not direction_mismatches(line, ctx.facts) and not shape_mismatches(line, ctx.facts))

    summary = str(part.get("summary") or "").replace("—", ",").strip()
    questions = [str(q).replace("—", ",").strip() for q in part.get("questions") or [] if str(q).strip()]
    return {
        "summary": summary if summary and ok(summary) else None,
        "questions": [q for q in questions if ok(q)][:6],
    }


# ---------------------------------------------------------------- print-ready HTML

BRIEF_CSS = """
@page { size: letter; margin: 14mm 16mm; }
:root { color-scheme: light; }
* { box-sizing: border-box; }
html, body { background: #fff; color: #1d211e; }
body { font: 10.5pt/1.45 "Inter", -apple-system, "Helvetica Neue", Arial, sans-serif; margin: 0 auto; max-width: 760px; padding: 24px; }
h1 { font: 600 20pt/1.2 "Fraunces", Georgia, serif; margin: 0 0 6px; }
h2 { font: 600 11.5pt/1.3 "Inter", -apple-system, Arial, sans-serif; margin: 16px 0 6px; padding-bottom: 3px; border-bottom: 1px solid #d9d4c7; text-transform: none; }
p { margin: 4px 0; }
ul { margin: 4px 0 4px 18px; padding: 0; }
li { margin: 2px 0; }
table { border-collapse: collapse; width: 100%; font-size: 9.5pt; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #e6e1d5; vertical-align: top; }
th { font-weight: 600; }
em { color: #555b55; font-size: 9pt; }
.toolbar { margin-bottom: 16px; }
@media print { .toolbar { display: none; } body { padding: 0; } h2 { break-after: avoid; } tr { break-inside: avoid; } }
"""


def _inline(text: str) -> str:
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])_(.+?)_(?![\w*])", r"<em>\1</em>", t)
    t = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", t)
    return t


def render_html(md: str, *, title: str, css_href: str) -> str:
    """A tiny, safe markdown renderer for the brief: headings, lists, tables, paragraphs.
    No inline styles or scripts (CSP: style-src 'self')."""
    out: list[str] = []
    in_list = False
    table: list[list[str]] = []

    def flush_table() -> None:
        if not table:
            return
        head, *rows = table
        out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr></thead><tbody>")
        for r in rows:
            out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
        out.append("</tbody></table>")
        table.clear()

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                table.append(cells)
            continue
        flush_table()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        elif line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    flush_table()
    if in_list:
        out.append("</ul>")
    if FOOTER not in md:
        out.append(f"<p><em>{html.escape(FOOTER)}</em></p>")
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title>"
        f"<link rel=\"stylesheet\" href=\"{html.escape(css_href)}\"></head><body>"
        + "\n".join(out) + "</body></html>"
    )
