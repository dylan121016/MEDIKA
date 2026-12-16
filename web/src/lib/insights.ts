// Pure helpers for the visual overview. No rendering, no network calls: these take the
// same LabSeries the Health screen already loads and turn them into small, safe summaries.

import type { LabSeries } from "../api/types";
import { isDiscuss } from "./format";

export type SeriesStatus = "discuss" | "usual" | "other";

export interface HeatCell {
  /** Local calendar day, YYYY-MM-DD. */
  key: string;
  date: Date;
  count: number;
}

export interface StatusCounts {
  discuss: number;
  usual: number;
  other: number;
  total: number;
}

function dayKey(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function startOfWeek(d: Date): Date {
  const out = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  out.setDate(out.getDate() - ((out.getDay() + 6) % 7)); // Monday
  return out;
}

/** Twelve Monday-to-Sunday weeks ending with the week containing `anchor`. */
export function readingHeatmap(series: LabSeries[], weeks = 12, anchor = new Date()): HeatCell[] {
  const end = startOfWeek(anchor);
  const start = new Date(end);
  start.setDate(start.getDate() - (weeks - 1) * 7);

  const counts = new Map<string, number>();
  for (const s of series) {
    for (const p of s.points) {
      const key = p.date?.slice(0, 10);
      if (!key || !/^\d{4}-\d{2}-\d{2}$/.test(key)) continue;
      if (key < dayKey(start) || key > dayKey(new Date(end.getTime() + 6 * 86_400_000))) continue;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }

  const cells: HeatCell[] = [];
  const cursor = new Date(start);
  for (let i = 0; i < weeks * 7; i++) {
    const key = dayKey(cursor);
    cells.push({ key, date: new Date(cursor), count: counts.get(key) ?? 0 });
    cursor.setDate(cursor.getDate() + 1);
  }
  return cells;
}

export function statusCounts(series: LabSeries[]): StatusCounts {
  let discuss = 0;
  let usual = 0;
  let other = 0;
  for (const s of series) {
    if (isDiscuss(s.latest.flag)) discuss++;
    else if (s.ref_low != null || s.ref_high != null) usual++;
    else other++;
  }
  return { discuss, usual, other, total: series.length };
}

/** Change from the first to the last numeric reading, or null when there is no trend. */
export function seriesDelta(s: LabSeries): number | null {
  const values = s.points.filter((p) => p.value != null).map((p) => p.value as number);
  if (values.length < 2) return null;
  return values[values.length - 1]! - values[0]!;
}

/** Discuss-worthy first, then frequently recorded, then newest. Preserves extra fields. */
export function visualOrder<T extends LabSeries>(series: T[]): T[] {
  return [...series].sort((a, b) => {
    const ad = isDiscuss(a.latest.flag) ? 0 : 1;
    const bd = isDiscuss(b.latest.flag) ? 0 : 1;
    return ad - bd || b.count - a.count || b.latest.date.localeCompare(a.latest.date) || a.title.localeCompare(b.title);
  });
}
