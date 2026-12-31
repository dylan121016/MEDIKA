"""Tools the model may call while answering (OpenAI function format, verified working).

Scope is bound by the server: a tool never takes a member id from the model. The person
the question is about (or the unlocked family, for whole-family questions) is fixed when
the ``Toolbox`` is made; a ``person`` argument may only narrow that scope by first name.
Records come back with the same short aliases the brief uses (R1…), so the model cites
them the same way. ``calculate`` runs only named calculators (knowledge/calculators.py);
the person's age and sex come from their profile, never from the model.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from medika.brain.context import Aliases, Context, _record_line, document_text, lab_fact, numbers_in
from medika.contracts import Member, ToolCall, ToolSpec, Vault
from medika.errors import MEDIKAError
from medika.knowledge import calculators as calc
from medika.knowledge import labs, references

log = logging.getLogger(__name__)

_KINDS = ["lab", "vital", "medication", "condition", "allergy", "immunization", "procedure",
          "encounter", "document", "imaging", "note", "symptom"]

TOOL_SPECS: list[ToolSpec] = [
    # search_records first: it is the most useful, and the test fake calls tools[0].
    ToolSpec(
        name="search_records",
        description="Search this family's health records (results, medicines, conditions, "
        "visit notes, documents) for words in the question. Returns matching records with "
        "their citation tags.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "words to look for"},
                "kinds": {"type": "array", "items": {"type": "string", "enum": _KINDS}},
                "person": {"type": "string", "description": "first name, when the family has several people"},
            },
            "required": ["query"],
        },
    ),
    ToolSpec(
        name="get_lab_history",
        description="Every past value of one test or measurement (for example LDL, HbA1c, "
        "blood pressure, weight), with MEDIKA's computed flags, range and trend.",
        parameters={
            "type": "object",
            "properties": {
                "test": {"type": "string", "description": "test name, e.g. 'LDL cholesterol'"},
                "person": {"type": "string"},
            },
            "required": ["test"],
        },
    ),
    ToolSpec(
        name="get_record",
        description="Full details of one record by its citation tag (e.g. R3), including the "
        "text of an attached document.",
        parameters={
            "type": "object",
            "properties": {"record": {"type": "string", "description": "citation tag like R3"}},
            "required": ["record"],
        },
    ),
    ToolSpec(
        name="lookup_reference",
        description="Plain-language reference text (MedlinePlus, US National Library of "
        "Medicine) about a condition, test or symptom. Cite it with its M tag.",
        parameters={
            "type": "object",
            "properties": {"topic": {"type": "string"}},
            "required": ["topic"],
        },
    ),
    ToolSpec(
        name="calculate",
        description="Run one of MEDIKA's health calculators. Use this instead of doing "
        "arithmetic yourself. Names: " + ", ".join(
            f"{c.name} ({c.description})" for c in calc.CALCULATORS.values()),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "enum": sorted(calc.CALCULATORS)},
                "args": {"type": "object", "description": "the calculator's inputs (numbers)"},
            },
            "required": ["name", "args"],
        },
    ),
]


MEDICINE_SPEC = ToolSpec(
    name="lookup_medicine",
    description="What the official FDA label says about a medicine (uses, warnings, side "
    "effects), or about taking two or more medicines together. Give one name, or several "
    "names separated by commas to check them together.",
    parameters={
        "type": "object",
        "properties": {"names": {"type": "string", "description": "e.g. 'ibuprofen' or 'ibuprofen, lisinopril'"}},
        "required": ["names"],
    },
)


@dataclass
class ToolResult:
    content: str
    numbers: set[str]


class Toolbox:
    """Tool calls for one answer, bound to the people in ``context``."""

    def __init__(self, vault: Vault, context: Context, specialists=()) -> None:
        self.vault = vault
        self.context = context
        self.medicines = next(
            (s for s in specialists if "medicines" in getattr(s, "capabilities", ()) and _available(s)), None)
        self.aliases: Aliases = context.aliases
        self.scope: list[Member] = [m for m in context.members if not vault.is_locked(m.id)]
        self.calls: list[tuple[str, dict[str, Any]]] = []
        try:
            self.units = vault.get_settings().units
        except Exception:
            self.units = "us"

    @property
    def specs(self) -> list[ToolSpec]:
        return TOOL_SPECS + ([MEDICINE_SPEC] if self.medicines is not None else [])

    async def medicine(self, call: ToolCall) -> ToolResult:
        """lookup_medicine, through the medicines specialist (async)."""
        self.calls.append((call.name, call.arguments))
        names = str((call.arguments or {}).get("names") or (call.arguments or {}).get("name") or "")
        if self.medicines is None or not names.strip():
            return self._result({"error": "The medicine reference is not available."})
        from medika.contracts import SpecialistInput

        try:
            out = await self.medicines.run("medicines", SpecialistInput(text=names.replace(",", "\n")))
        except Exception:
            log.exception("medicine lookup failed")
            return self._result({"error": "The medicine reference could not be read."})
        text = (out.text or "").strip() or "Nothing about that in the label reference."
        return self._result(text[:3000] + ("…" if len(text) > 3000 else ""))

    # -- dispatch

    def run(self, call: ToolCall) -> ToolResult:
        self.calls.append((call.name, call.arguments))
        fn = getattr(self, f"_t_{call.name}", None)
        if fn is None:
            return self._result({"error": "There is no tool with that name."})
        try:
            return fn(**{k: v for k, v in (call.arguments or {}).items() if isinstance(k, str)})
        except TypeError:
            return self._result({"error": "Those arguments do not fit this tool."})
        except MEDIKAError as exc:
            return self._result({"error": exc.message})
        except Exception:  # a tool must never break an answer
            log.exception("tool %s failed", call.name)
            return self._result({"error": "That did not work. Answer from the facts you have."})

    def _result(self, payload: Any) -> ToolResult:
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return ToolResult(text, numbers_in(text))

    def _people(self, person: str | None) -> list[Member]:
        if not person:
            if self.context.member is not None:
                return [self.context.member]
            return self.scope
        p = person.strip().lower()
        picked = [m for m in self.scope
                  if m.name.lower().split()[0] == p.split()[0] or m.name.lower() == p
                  or (m.relation or "").lower() == p]
        return picked or ([self.context.member] if self.context.member else self.scope)

    # -- tools

    def _t_search_records(self, query: str = "", kinds: list[str] | None = None,
                          person: str | None = None, **_: Any) -> ToolResult:
        kinds = [k for k in (kinds or []) if k in _KINDS] or None
        lines = []
        for m in self._people(person):
            for rec in self.vault.search_records(str(query), member_id=m.id, kinds=kinds, limit=8):
                alias = self.aliases.record(rec)
                prefix = f"{m.name}: " if len(self.scope) > 1 else ""
                value = ""
                if rec.value_num is not None:
                    value = f"; value {rec.value_num:g} {rec.unit or ''}".rstrip()
                    if rec.flag:
                        value += f" ({rec.flag})"
                lines.append(f"[{alias}] {prefix}" + _record_line(alias, rec).split("] ", 1)[1] + value)
        if not lines:
            return self._result("No records match that. Say plainly that the records do not show it.")
        return self._result("\n".join(lines[:12]))

    def _t_get_lab_history(self, test: str = "", person: str | None = None, **_: Any) -> ToolResult:
        want = labs.canonical(test)
        lines = []
        for m in self._people(person):
            a = calc.age(m.birth_date)
            age_years = None if a is None else a.months / 12
            for kinds in (("lab",), ("vital",)):
                for s in self.vault.lab_series(m.id, kinds=kinds):
                    d = labs.canonical(s.title, s.code, s.unit)
                    match = (want is not None and d is not None and d.key == want.key) or (
                        test.lower() in s.title.lower() or s.title.lower() in test.lower())
                    if not match:
                        continue
                    fact = lab_fact(s, m, self.aliases, self.vault, age_years, self.units)
                    if fact is None:
                        continue
                    pts = "; ".join(
                        f"{p.date or 'date unknown'}: "
                        + (f"{p.value:g} {s.unit or ''}" if p.value is not None
                           else f"{' '.join((p.text or '').split())[:160]} {p.original_unit or ''}")
                        + (f" ({p.flag})" if p.flag else "")
                        for p in s.points[-12:])
                    who = f"{m.name}: " if len(self.scope) > 1 else ""
                    lines.append(f"{who}{fact.line}\nRecent values: {pts}")
        if not lines:
            return self._result(f"No results for {test!r} in the records.")
        return self._result("\n".join(lines))

    def _t_get_record(self, record: str = "", **_: Any) -> ToolResult:
        ref = self.aliases.resolve(str(record))
        if ref is None or ref.record_id is None:
            return self._result({"error": "Unknown tag. Use a tag like R3 from the facts."})
        rec = self.vault.get_record(ref.record_id)
        if rec.held or rec.member_id not in {m.id for m in self.scope}:
            return self._result({"error": "That record is not available here."})
        # A literal line can contain a rejected previous result in the next
        # column. Expose structured facts here. The person can open the page.
        details = {k: v for k, v in (rec.detail or {}).items()
                   if k not in {"evidence", "patient_named", "patient_read", "changes", "review_reason"}}
        info: dict[str, Any] = {
            "tag": record.upper(), "title": rec.title, "kind": rec.kind,
            "date": (rec.occurred_at or "")[:10] or None, "status": rec.status,
            "summary": rec.summary, "value": rec.value_num if rec.value_num is not None else rec.value_text,
            "unit": rec.unit, "range": [rec.ref_low, rec.ref_high] if (rec.ref_low or rec.ref_high) else rec.ref_text,
            "flag": rec.flag, "details": details or None, "provider": rec.provider,
        }
        if text := document_text(self.vault, rec):
            info["document_text"] = text[:3000] + ("…" if len(text) > 3000 else "")
        return self._result({k: v for k, v in info.items() if v not in (None, "", {}, [])})

    def _t_lookup_reference(self, topic: str = "", **_: Any) -> ToolResult:
        found = references.search(str(topic), limit=2)
        if not found:
            return self._result("No reference text found for that topic.")
        parts = []
        for ref in found:
            alias = self.aliases.reference(ref.id, ref.title)
            parts.append(f"[{alias}] {ref.title}: {references.snippet(ref, 900)}")
        return self._result("\n\n".join(parts))

    def _t_calculate(self, name: str = "", args: dict[str, Any] | None = None, **extra: Any) -> ToolResult:
        if not isinstance(args, dict):
            args = {k: v for k, v in extra.items()}
        member = self.context.member
        a = calc.age(member.birth_date) if member else None
        out = calc.run_calculator(
            str(name), args or {},
            age_years=None if a is None else a.years,
            age_months=None if a is None else a.months,
            sex=member.sex if member and member.sex in ("female", "male") else None,
        )
        return self._result(out)


def _available(specialist) -> bool:
    try:
        return bool(specialist.available())
    except Exception:
        return False
