import type { Flag, LabPoint, LabSeries } from "../api/types";
import { formatValue, isDiscuss, longDate, pointValue, shortDate, unitGap } from "./format";

/** One row per reading, including repeats on the same day. A missing earlier
 * date is a gap, never an invitation to silently use another report. */
export interface Reading {
  series: LabSeries;
  point: LabPoint;
  prior?: LabPoint;
  caution?: string;
  repeated: boolean;
}

export function labDates(series: LabSeries[]) {
  return [...new Set(series.flatMap((s) => s.points.map((p) => p.date)))].sort().reverse();
}

export function revisionLabel(revision: LabPoint["revision"]) {
  if (revision === "unknown") return "Final status unknown";
  if (revision === "amended") return "Amended result";
  if (revision === "corrected") return "Corrected result";
  return "";
}

export function flagLabel(flag?: Flag | null): string {
  switch (flag) {
    case "high": return "High";
    case "low": return "Low";
    case "critical_high": return "Critically high";
    case "critical_low": return "Critically low";
    case "abnormal": return "Flagged";
    case "normal": return "In range";
    default: return "No flag";
  }
}

export function readiness(r: Reading): string {
  if (isDiscuss(r.point.flag) && r.prior?.flag === "normal" && !r.caution) return "New flag";
  if (r.point.flag === "normal" && isDiscuss(r.prior?.flag) && !r.caution) return "Back in range";
  return flagLabel(r.point.flag);
}

export function differentSources(a: LabPoint, b: LabPoint) {
  const provider = (p: LabPoint) => p.provider?.trim().toLowerCase();
  if (a.provider && b.provider && provider(a) !== provider(b)) return "Different providers";
  if (a.test_code && b.test_code && a.test_code !== b.test_code) return "Different test codes";
  return undefined;
}

export function mixedHistory(points: LabPoint[]) {
  const providers = new Set(points.map((p) => p.provider?.trim().toLowerCase()).filter(Boolean));
  const codes = new Set(points.map((p) => p.test_code).filter(Boolean));
  return providers.size > 1 || codes.size > 1;
}

/** A line through undated, same-day or qualitative observations can imply
 * an ordering, precision or continuity the reports don’t establish. */
export function historyCaution(points: LabPoint[]): string | null {
  if (points.some(p => p.revision === "unknown")) return "Check the final report before comparing results.";
  if (points.some(p => p.revision)) return "Some results changed after the first report. Check for older versions.";
  if (mixedHistory(points)) return "Providers or test codes differ.";
  if (points.some((p) => !p.date)) return "Some test dates are missing.";
  if (new Set(points.map((p) => p.date)).size < points.length) return "There are multiple readings on one day.";
  if (points.some((p) => p.value == null) && points.some((p) => p.value != null)) return "This history includes words or limits.";
  return null;
}

export function varyingRanges(points: LabPoint[]) {
  const ref = points[0];
  return points.some((p) => p.ref_high !== ref?.ref_high || p.ref_low !== ref?.ref_low || p.ref_text !== ref?.ref_text || p.range_source !== ref?.range_source);
}

const rank = (r: Reading) =>
  r.point.flag?.startsWith("critical") ? 0 :
  isDiscuss(r.point.flag) ? 1 :
  readiness(r) === "Back in range" ? 2 :
  r.prior && !r.caution && r.series.points.some((p) => p.date < r.point.date && isDiscuss(p.flag)) ? 3 : 4;

/** The same rules apply to a day in Health and to a line on the original report. */
export function readingsOnDay(series: LabSeries, today: LabPoint[], before: LabPoint[]): Reading[] {
  const prior = before.length === 1 ? before[0] : undefined;
  return today.map((point) => {
    const repeated = today.length > 1;
    const caution = !point.date ? "Date unknown" :
      repeated || before.length > 1 ? "Multiple readings" :
      point.revision || prior?.revision ? "Check source status" :
      prior ? differentSources(prior, point) : undefined;
    return { series, point, prior, caution, repeated };
  });
}

/** 'latest' means each test's latest day. 'previous' is test-specific too. */
export function reviewRows(list: LabSeries[], date = "latest", baseline = "previous"): Reading[] {
  return list.flatMap((series) => {
    const current = date === "latest" ? series.latest.date : date;
    const today = series.points.filter((p) => p.date === current);
    const older = series.points.filter((p) => p.date && p.date < current);
    const earlier = baseline === "previous" ? older.at(-1)?.date : baseline;
    const before = older.filter((p) => p.date === earlier);
    return readingsOnDay(series, today, before);
  }).sort((a, b) => rank(a) - rank(b) || b.point.date.localeCompare(a.point.date) || a.series.title.localeCompare(b.series.title));
}

export function matchLab(s: LabSeries, search: string) {
  const haystack = [s.key, s.title, s.code, ...(s.search_terms ?? [])].join(" ").toLowerCase();
  return search.trim().toLowerCase().split(/\s+/).every((w) => haystack.includes(w));
}

export function measured(p: LabPoint, unit?: string | null) {
  const value = pointValue(p, unit);
  const u = p.value == null ? (/^[<>≤≥~=]?\s*\d/.test(value) ? p.original_unit : null) : unit;
  if (!u || (p.value == null && value.toLowerCase().endsWith(u.toLowerCase()))) return value;
  return value + unitGap(u) + u;
}

const fmt = (value: number) => formatValue(value);

export function reference(p: LabPoint, unit?: string | null) {
  const lo = p.ref_low, hi = p.ref_high;
  if (lo == null && hi == null) return p.ref_text || "";
  const range = lo == null ? "≤ " + fmt(hi!) : hi == null ? "≥ " + fmt(lo) : fmt(lo) + "–" + fmt(hi);
  return range + (unit ? unitGap(unit) + unit : "");
}

export function change(r: Reading) {
  if (!r.prior || r.caution || r.prior.value == null || r.point.value == null) return null;
  const diff = Number((r.point.value - r.prior.value).toPrecision(12));
  const delta = Math.abs(diff);
  const u = r.series.unit;
  const amount = u === "%" ? fmt(delta) + (delta === 1 ? " percentage point" : " percentage points")
    : fmt(delta) + (u ? unitGap(u) + u : "");
  return {
    compact: diff === 0 ? "Same" : (diff > 0 ? "+" : "−") + fmt(delta) + (u === "%" ? " pp" : ""),
    words: diff === 0 ? "Unchanged" : amount + (diff > 0 ? " higher" : " lower"),
    same: diff === 0,
  };
}

export function readingIds(rows: Reading[]) {
  return [...new Set(rows.flatMap((r) => [r.prior?.record_id, r.point.record_id])
    .filter((id): id is string => !!id))];
}

export function when(p: LabPoint, short = false) {
  return (short ? shortDate(p.date) : longDate(p.date)) || "Date unknown";
}

export function visitQuestion(r: Reading) {
  const subject = r.series.title;
  const date = r.point.date ? " on " + when(r.point) : "";
  if (r.caution) return `Can we check the source and timing of the ${subject} results before comparing them?`;
  const delta = change(r);
  if (r.prior && delta && !delta.same) {
    return `What does the change in ${subject} from ${measured(r.prior, r.series.unit)} on ${when(r.prior)} to ${measured(r.point, r.series.unit)}${date} mean for me?`;
  }
  return `What does the ${subject} result of ${measured(r.point, r.series.unit)}${date} mean for me?`;
}

/** Only dated, unambiguous companions from this person's displayed list.
 * A shared date doesn't imply that two samples came from the same draw. */
export function sameDay(reading: Reading, list: LabSeries[]) {
  const day = reading.point.date;
  const guide = reading.series.guide;
  if (!guide || !day || reading.repeated) return [];
  const main = reading.series.key.split("--")[0];
  return guide.related.filter(key => key !== main).flatMap(key => {
    const matches = list.filter(s => s.key.split("--")[0] === key && !!s.what)
      .flatMap(series => series.points.filter(p => p.date === day).map(point => ({ series, point })));
    return matches.length === 1 && matches[0]?.point.record_id ? matches : [];
  }).slice(0, 4);
}
