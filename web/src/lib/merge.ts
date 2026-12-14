// The same allergy or medicine often arrives twice (a portal and Apple Health, or two visits):
// show it once (QA: "Peanuts, Peanuts (hives)", Atorvastatin listed twice).

import type { HealthRecord } from "../api/types";
import { present } from "./format";
import { medName } from "./labels";

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

/** One entry per allergen, keeping the reaction and severity from whichever copy has them. */
export function mergeAllergies(rs: HealthRecord[]): HealthRecord[] {
  const by = new Map<string, HealthRecord>();
  for (const r0 of rs) {
    // "Peanuts (hives)": the allergen is Peanuts, the reaction hives.
    const paren = /^(.*?)\s*\(([^)]+)\)\s*$/.exec(r0.title);
    const r = paren ? { ...r0, title: paren[1]!, detail: { ...r0.detail, reaction: present(r0.detail?.reaction) ?? paren[2] } } : r0;
    const k = norm(r.title);
    const had = by.get(k);
    if (!had) {
      by.set(k, r);
      continue;
    }
    const detail = { ...had.detail };
    for (const key of ["reaction", "severity"]) if (!present(detail[key]) && present(r.detail?.[key])) detail[key] = r.detail[key];
    by.set(k, { ...had, detail });
  }
  return [...by.values()];
}

/** One entry per medicine and strength: the active one, else the most recent. */
export function dedupeMedicines(rs: HealthRecord[]): HealthRecord[] {
  const by = new Map<string, HealthRecord>();
  const rank = (r: HealthRecord) => (r.status === "active" ? "1" : "0") + (r.occurred_at ?? "");
  for (const r of rs) {
    const m = medName(r.title);
    const dose = present(r.detail?.dose);
    const k = `${norm(m.name)}|${norm(m.strength ?? dose ?? "")}`;
    const had = by.get(k);
    if (!had || rank(r) > rank(had)) by.set(k, r);
  }
  return rs.filter((r) => [...by.values()].includes(r));
}

/** Importers mark a record that may duplicate another (`detail.same_as`, D-importers): show the
 *  pair as one line, the existing record, carrying the candidate for a "Same?" question. A
 *  candidate whose partner is not in the list stays a line of its own. */
export function foldSameAs(rs: HealthRecord[]): { shown: HealthRecord[]; candidates: Map<string, HealthRecord> } {
  const ids = new Set(rs.map((r) => r.id));
  const candidates = new Map<string, HealthRecord>();
  for (const r of rs) {
    const to = typeof r.detail?.same_as === "string" ? r.detail.same_as : null;
    if (to && to !== r.id && ids.has(to) && !candidates.has(to)) candidates.set(to, r);
  }
  const folded = new Set([...candidates.values()].map((r) => r.id));
  return { shown: rs.filter((r) => !folded.has(r.id)), candidates };
}

/** What "Same" changes on the record that stays: the more specific (longer) name, the earlier start. */
export function sameAsPatch(keep: HealthRecord, other: HealthRecord): { title?: string; occurred_at?: string } {
  const patch: { title?: string; occurred_at?: string } = {};
  if (other.title.trim().length > keep.title.trim().length) patch.title = other.title.trim();
  if (other.occurred_at && (!keep.occurred_at || other.occurred_at.slice(0, 10) < keep.occurred_at.slice(0, 10))) patch.occurred_at = other.occurred_at;
  return patch;
}
