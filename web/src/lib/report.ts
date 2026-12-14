import type { LabPoint, LabSeries } from "../api/types";
import { isDiscuss } from "./format";
import { readingsOnDay, type Reading } from "./labs";
import { validBox, type Box } from "./page";

export interface ReportRow extends Reading {
  id: string;
  page: number | null;
  line: string;
  box: Box | null;
}

const words = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();

/** A history point can inform a comparison. Only this file's own readings can
 * become buttons on the page. Undated readings never become a baseline. */
export function reportRows(list: LabSeries[], fileId: string, text = "") {
  const rows: ReportRow[] = [];
  const pages = text.split("\f").map(words);
  const position = new Map<string, number>();
  for (const series of list) {
    const days = new Map<string, LabPoint[]>();
    for (const p of series.points) {
      if (!days.has(p.date)) days.set(p.date, []);
      days.get(p.date)!.push(p);
    }
    let before: LabPoint[] = [];
    for (const date of [...days.keys()].sort()) {
      const today = days.get(date)!;
      for (const r of readingsOnDay(series, today, before)) {
        const { record_id: id, file_id, location } = r.point;
        if (file_id !== fileId || !location || !id) continue;
        const { page, line } = location;
        const box = validBox(location.box);
        const source = page ? pages[page - 1] : null;
        const where = line && source ? source.indexOf(words(line)) : -1;
        position.set(id, box?.[1] ?? (source && where >= 0 ? where / source.length : 2));
        rows.push({ ...r, id, page, line: line || "", box });
      }
      if (date) before = today;
    }
  }
  return rows.sort((a, b) =>
    (a.page ?? Infinity) - (b.page ?? Infinity) || position.get(a.id)! - position.get(b.id)! ||
    a.series.title.localeCompare(b.series.title) || b.point.date.localeCompare(a.point.date));
}

export function firstResult(rows: ReportRow[]) {
  return rows.find(r => r.point.flag?.startsWith("critical")) ?? rows.find(r => isDiscuss(r.point.flag)) ?? rows[0];
}

export type Located = { row: ReportRow; box: Box };

/** A single printed line may contain a past and a current reading. Never let a
 * click silently choose between them. Keep both in the keyboard-accessible list. */
export function pageRows(rows: ReportRow[], page: number, selected?: string) {
  const onPage = rows.filter(r => r.page === page);
  const repeated = new Set<string>();
  const seen = new Set<string>();
  for (const row of onPage) {
    const key = words(row.line);
    if (key && seen.has(key)) repeated.add(key);
    seen.add(key);
  }
  const rowsToMark = onPage.filter(r => !repeated.has(words(r.line)) && (r.line || r.box));
  // Bound requests on long tables. Always keep the chosen reading visible.
  const index = rowsToMark.findIndex(r => r.id === selected);
  const start = index >= 48 ? Math.floor(index / 48) * 48 : 0;
  return rowsToMark.slice(start, start + 48);
}

function overlap(a: Box, b: Box) {
  return a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
}

export function positionedRows(rows: ReportRow[], matches: (Box | null)[] = []): Located[] {
  const located = rows.flatMap((row, i) => {
    const box = matches[i] ?? row.box;
    return box ? [{ row, box }] : [];
  });
  return located.filter(({ box }, index) => !located.some((other, i) => i !== index && overlap(box, other.box)));
}

/** Enlarge the table on a small display. Keep the same framing between rows
 * when the whole group fits, so tapping a row doesn't move the next target. */
export function frameTable(width: number, height: number, aspect: number, rows: Located[], id: string) {
  const target = rows.find(r => r.row.id === id)?.box;
  if (!target || !(width > 0 && height > 0 && aspect > 0)) return null;
  const left = Math.min(...rows.map(({ box: b }) => b[0]));
  const right = Math.max(...rows.map(({ box: b }) => b[0] + b[2]));
  const top = Math.min(...rows.map(({ box: b }) => b[1]));
  const bottom = Math.max(...rows.map(({ box: b }) => b[1] + b[3]));
  const fit = Math.min(width, height * aspect) * 0.92;
  const w = Math.max(fit, Math.min(5 * fit,
    width * 0.91 / Math.max(0.46, right - left), height * 0.84 * aspect / target[3]));
  const h = w / aspect;
  const middle = (bottom - top) * h <= height * 0.72 ? (top + bottom) / 2 : target[1] + target[3] / 2;
  const shift = (center: number, extent: number, space: number) => {
    const limit = Math.max(0, (extent - space) / 2);
    return Math.min(limit, Math.max(-limit, (0.5 - center) * extent));
  };
  return { width: w, x: shift((left + right) / 2, w, width), y: shift(middle, h, height) };
}
