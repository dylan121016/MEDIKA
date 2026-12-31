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
  if (revision === "unknown") return "最终状态未知";
  if (revision === "amended") return "修订结果";
  if (revision === "corrected") return "更正结果";
  return "";
}

export function flagLabel(flag?: Flag | null): string {
  switch (flag) {
    case "high": return "偏高";
    case "low": return "偏低";
    case "critical_high": return "危急偏高";
    case "critical_low": return "危急偏低";
    case "abnormal": return "已标记";
    case "normal": return "在范围内";
    default: return "无标记";
  }
}

export function readiness(r: Reading): string {
  if (isDiscuss(r.point.flag) && r.prior?.flag === "normal" && !r.caution) return "新出现异常";
  if (r.point.flag === "normal" && isDiscuss(r.prior?.flag) && !r.caution) return "回到正常范围";
  return flagLabel(r.point.flag);
}

export function differentSources(a: LabPoint, b: LabPoint) {
  const provider = (p: LabPoint) => p.provider?.trim().toLowerCase();
  if (a.provider && b.provider && provider(a) !== provider(b)) return "不同机构";
  if (a.test_code && b.test_code && a.test_code !== b.test_code) return "不同检验代码";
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
  if (points.some(p => p.revision === "unknown")) return "比较结果前，请核对最终报告。";
  if (points.some(p => p.revision)) return "部分结果在首次报告后有改动，请核对是否有更早的版本。";
  if (mixedHistory(points)) return "医疗机构或检验代码不同。";
  if (points.some((p) => !p.date)) return "部分检验缺少日期。";
  if (new Set(points.map((p) => p.date)).size < points.length) return "同一天有多项读数。";
  if (points.some((p) => p.value == null) && points.some((p) => p.value != null)) return "此历史包含文字描述或限值。";
  return null;
}

export function varyingRanges(points: LabPoint[]) {
  const ref = points[0];
  return points.some((p) => p.ref_high !== ref?.ref_high || p.ref_low !== ref?.ref_low || p.ref_text !== ref?.ref_text || p.range_source !== ref?.range_source);
}

const rank = (r: Reading) =>
  r.point.flag?.startsWith("critical") ? 0 :
  isDiscuss(r.point.flag) ? 1 :
  readiness(r) === "回到正常范围" ? 2 :
  r.prior && !r.caution && r.series.points.some((p) => p.date < r.point.date && isDiscuss(p.flag)) ? 3 : 4;

/** The same rules apply to a day in Health and to a line on the original report. */
export function readingsOnDay(series: LabSeries, today: LabPoint[], before: LabPoint[]): Reading[] {
  const prior = before.length === 1 ? before[0] : undefined;
  return today.map((point) => {
    const repeated = today.length > 1;
    const caution = !point.date ? "日期未知" :
      repeated || before.length > 1 ? "多项读数" :
      point.revision || prior?.revision ? "请核对来源状态" :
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
  const amount = u === "%" ? fmt(delta) + " 个百分点"
    : fmt(delta) + (u ? unitGap(u) + u : "");
  return {
    compact: diff === 0 ? "相同" : (diff > 0 ? "+" : "−") + fmt(delta) + (u === "%" ? " 个百分点" : ""),
    words: diff === 0 ? "没有变化" : (diff > 0 ? "升高 " : "降低 ") + amount,
    same: diff === 0,
  };
}

export function readingIds(rows: Reading[]) {
  return [...new Set(rows.flatMap((r) => [r.prior?.record_id, r.point.record_id])
    .filter((id): id is string => !!id))];
}

export function when(p: LabPoint, short = false) {
  return (short ? shortDate(p.date) : longDate(p.date)) || "日期未知";
}

export function visitQuestion(r: Reading) {
  const subject = r.series.title;
  if (r.caution) return `在比较之前，能否核对 ${subject} 结果的来源和时间？`;
  const delta = change(r);
  if (r.prior && delta && !delta.same) {
    return `我的${subject}从 ${when(r.prior)} 的 ${measured(r.prior, r.series.unit)} 变为 ${r.point.date ? when(r.point) + " 的 " : ""}${measured(r.point, r.series.unit)}，这一变化对我意味着什么？`;
  }
  return `${r.point.date ? when(r.point) + " 的" : ""}${subject}结果为 ${measured(r.point, r.series.unit)}，这对我意味着什么？`;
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
