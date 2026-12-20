import type { LabEvidence, SourceRef } from "../api/types";
import { longDateEn } from "./format";

export type EvidencePoint = LabEvidence & { date: string; record_id: string };
export type EvidenceGroup = { key: string; title: string; points: EvidencePoint[]; plot: boolean };

/** A snapshot belongs to one turn. Never backfill old answers from the current profile. */
export function groupEvidence(sources: SourceRef[]) {
  const byTest = new Map<string, EvidenceGroup>();
  const seen = new Set<string>();
  for (const { record_id, date, reading } of sources) {
    if (!record_id || !reading || seen.has(record_id)) continue;
    seen.add(record_id);
    const { key, title } = reading;
    if (!byTest.has(key)) byTest.set(key, { key, title, points: [], plot: false });
    byTest.get(key)!.points.push({ ...reading, record_id, date: date || "" });
  }
  const groups = [...byTest.values()];
  const dates = new Set<string>();
  for (const group of groups) {
    const points = group.points;
    points.sort((a, b) => a.date.localeCompare(b.date));
    // Require an explicit go-ahead from the server. Ambiguous or text results
    // stay in the list, where every source is still directly accessible.
    group.plot = points.length >= 2 && points.every((p, i) =>
      p.comparable && p.unit && p.unit === points[0].unit && !p.revision && Number.isFinite(p.value)
      && p.date && Number.isFinite(Date.parse(p.date)) && p.date !== points[i - 1]?.date);
    if (group.plot) points.forEach(p => dates.add(p.date));
  }
  const calculated = groups.some(group => group.points.some(p => p.calculated));
  return { groups, dates: [...dates].sort(), calculated, count: seen.size };
}

/** Some legacy citations include the long date in the label. */
export function sourceLabel(source: SourceRef): string {
  const suffix = ", " + longDateEn(source.date);
  return source.date && source.label.endsWith(suffix) ? source.label.slice(0, -suffix.length) : source.label;
}
