// Dates, ages, values and plural words, in plain English. Dates from the server are
// YYYY-MM-DD or ISO 8601 UTC; a bare date is treated as a calendar day (no time zone shift).

import type { Flag, HealthRecord, LabPoint, LabSeries, RecordKind, Units } from "../api/types";
import { unitLabel, withUnit } from "./labels";

// ---------------------------------------------------------------- display units
// Values are stored as the source gave them (Apple Health and most portals: metric).
// Settings.units decides how body measurements are shown; lab units are never touched.

let displayUnits: Units = "metric";
export function setDisplayUnits(u: Units): void {
  displayUnits = u;
}

const BODY: { [unit: string]: { to: string; f: (v: number) => number; system: Units } } = {
  kg: { to: "lb", f: (v) => v * 2.20462262, system: "metric" },
  cm: { to: "in", f: (v) => v / 2.54, system: "metric" },
  "°C": { to: "°F", f: (v) => (v * 9) / 5 + 32, system: "metric" },
  Cel: { to: "°F", f: (v) => (v * 9) / 5 + 32, system: "metric" },
  degC: { to: "°F", f: (v) => (v * 9) / 5 + 32, system: "metric" },
  lb: { to: "kg", f: (v) => v / 2.20462262, system: "us" },
  "[lb_av]": { to: "kg", f: (v) => v / 2.20462262, system: "us" },
  in: { to: "cm", f: (v) => v * 2.54, system: "us" },
  "[in_i]": { to: "cm", f: (v) => v * 2.54, system: "us" },
  "°F": { to: "°C", f: (v) => ((v - 32) * 5) / 9, system: "us" },
  "[degF]": { to: "°C", f: (v) => ((v - 32) * 5) / 9, system: "us" },
  // Walking and running distance from Apple Health.
  mi: { to: "km", f: (v) => v * 1.609344, system: "us" },
  "[mi_i]": { to: "km", f: (v) => v * 1.609344, system: "us" },
  km: { to: "mi", f: (v) => v / 1.609344, system: "metric" },
};

/** A body measurement in the person's chosen units (unchanged when already right or not a body unit). */
export function toDisplay(value: number, unit: string | null | undefined): { value: number; unit: string | null | undefined } {
  const c = unit ? BODY[unit] : undefined;
  if (!c || c.system === displayUnits) return { value, unit };
  return { value: Math.round(c.f(value) * 100) / 100, unit: c.to };
}

/** "4 ft 5 in" for a height in inches. */
export function feetInches(inches: number): string {
  const ft = Math.floor(inches / 12);
  const inch = Math.round(inches - ft * 12);
  return inch === 12 ? `${ft + 1} ft 0 in` : `${ft} ft ${inch} in`;
}

/** A whole series in display units (points, usual range, unit). */
export function seriesForDisplay(raw: LabSeries): LabSeries {
  // LabSeries.title is already the display name. Units: converted for Settings.units, else
  // the server's readable unit, else a readable fallback.
  const s = convertSeries(raw);
  const unit = s.unit !== raw.unit ? s.unit : raw.display_unit || unitLabel(raw.unit) || null;
  return { ...s, unit };
}

function convertSeries(s: LabSeries): LabSeries {
  const c = s.unit ? BODY[s.unit] : undefined;
  if (!c || c.system === displayUnits) return s;
  const f = (v: number | null | undefined) => (v == null ? v : Math.round(c.f(v) * 100) / 100);
  const convert = (p: LabPoint): LabPoint => ({
    ...p, value: f(p.value) ?? null, value2: f(p.value2) ?? null,
    ref_low: f(p.ref_low), ref_high: f(p.ref_high),
  });
  return {
    ...s,
    unit: c.to,
    ref_low: f(s.ref_low) ?? null,
    ref_high: f(s.ref_high) ?? null,
    latest: convert(s.latest),
    points: s.points.map(convert),
  };
}

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** Parse a server date or time into a local Date. "2026-03-04" is midnight local time. */
export function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** The app's idea of today. Mock mode pins it so screenshots are stable. */
export function today(): Date {
  const pinned = (globalThis as { __HAVEN_TODAY__?: string }).__HAVEN_TODAY__;
  const d = pinned ? parseDate(pinned) : null;
  return d ?? new Date();
}

export function isoDate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** "2026年12月7日"; the year is left out when it is this year and `short` is set. */
export function longDate(value: string | null | undefined, opts: { omitThisYear?: boolean } = {}): string {
  const d = parseDate(value);
  if (!d) return "";
  const sameYear = d.getFullYear() === today().getFullYear();
  const base = `${d.getMonth() + 1}月${d.getDate()}日`;
  return opts.omitThisYear && sameYear ? base : `${d.getFullYear()}年${base}`;
}

/** The original English long date, for parsing legacy citation labels (not shown in UI). */
export function longDateEn(value: string | null | undefined): string {
  const d = parseDate(value);
  if (!d) return "";
  return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
}

/** "12月7日" or "2026年12月7日". */
export function shortDate(value: string | null | undefined): string {
  const d = parseDate(value);
  if (!d) return "";
  const base = `${d.getMonth() + 1}月${d.getDate()}日`;
  return d.getFullYear() === today().getFullYear() ? base : `${d.getFullYear()}年${base}`;
}

/** 中文短日期："12月7日"；跨年时带上年份："2025年12月7日"。
 *  直接产出中文，避免依赖 DOM 翻译的时序。 */
export function zhShortDate(value: string | null | undefined): string {
  const d = parseDate(value);
  if (!d) return "";
  const base = `${d.getMonth() + 1}月${d.getDate()}日`;
  return d.getFullYear() === today().getFullYear() ? base : `${d.getFullYear()}年${base}`;
}

/** "Mar 2026" */
export function monthYearShort(value: string | null | undefined): string {
  const d = parseDate(value);
  return d ? `${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}` : "";
}

/** "July 2023" */
export function monthYearLong(value: string | null | undefined): string {
  const d = parseDate(value);
  return d ? `${MONTHS[d.getMonth()]} ${d.getFullYear()}` : "";
}

/** "2026-03" → "March 2026" */
export function monthTitle(month: string): string {
  const [y, m] = month.split("-").map(Number);
  if (!y || !m) return month;
  return `${MONTHS[m - 1]} ${y}`;
}

/** "MONDAY, DECEMBER 7" is styled in CSS; this returns "Monday, December 7". */
export function dayLine(d: Date = today()): string {
  return `${DAYS[d.getDay()]}, ${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

/** Whole days from today to the date (negative = past). */
export function daysFrom(value: string | null | undefined): number | null {
  const d = parseDate(value);
  if (!d) return null;
  const t = today();
  const a = Date.UTC(t.getFullYear(), t.getMonth(), t.getDate());
  const b = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((b - a) / 86_400_000);
}

/** "Today", "Tomorrow", "In 11 days", "Yesterday", "3 days ago", else a short date. */
export function relativeDay(value: string | null | undefined): string {
  const n = daysFrom(value);
  if (n === null) return "";
  if (n === 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n === -1) return "Yesterday";
  if (n > 1 && n <= 21) return `In ${n} days`;
  if (n < -1 && n >= -6) return `${-n} days ago`;
  return shortDate(value);
}

/** Age in whole years and months from a birth date, as of today. */
export function ageParts(birth: string | null | undefined): { years: number; months: number } | null {
  const b = parseDate(birth);
  if (!b) return null;
  const t = today();
  let months = (t.getFullYear() - b.getFullYear()) * 12 + (t.getMonth() - b.getMonth());
  if (t.getDate() < b.getDate()) months -= 1;
  if (months < 0) return null;
  return { years: Math.floor(months / 12), months };
}

/** "38", "9", "7 months", "3 weeks": how families say a child's age. */
export function ageLabel(birth: string | null | undefined): string {
  const a = ageParts(birth);
  if (!a) return "";
  if (a.months >= 24) return String(a.years);
  if (a.months >= 1) return `${a.months} month${a.months === 1 ? "" : "s"}`;
  const days = -(daysFrom(birth) ?? 0);
  const weeks = Math.floor(days / 7);
  return weeks >= 1 ? `${weeks} week${weeks === 1 ? "" : "s"}` : `${days} day${days === 1 ? "" : "s"}`;
}

/** relativeDay for the middle of a sentence: "in 19 days", "today", but "Jan 9, 2027". */
export function relativeDayInline(value: string | null | undefined): string {
  const r = relativeDay(value);
  return /^(In|Today|Tomorrow|Yesterday)\b/.test(r) || /days ago$/.test(r) ? r.charAt(0).toLowerCase() + r.slice(1) : r;
}

/** "" before %, °F and °C (written straight after the number), else a space. */
export function unitGap(unit: string | null | undefined): string {
  return unit && ["%", "°F", "°C"].includes(unit) ? "" : " ";
}

/** "9:41 AM" today, else "Yesterday", "3 days ago" or a date. */
export function whenShort(iso: string): string {
  const n = daysFrom(iso);
  if (n === 0) {
    const d = new Date(iso);
    return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  }
  return relativeDay(iso);
}

/** Chinese has no singular/plural; map the count nouns used in the UI to a measure word + noun.
 *  Unknown words keep the old English behaviour so callers outside the UI are unaffected. */
const PLURAL_ZH: Record<string, string> = {
  reading: "项读数",
  "linked reading": "项关联读数",
  minute: "分钟",
  medicine: "种药品",
  condition: "项病症",
  result: "项结果",
  test: "项检验",
  date: "个日期",
  record: "条记录",
  file: "个文件",
  document: "份文档",
  item: "项",
};

export function plural(n: number, one: string, many = one + "s"): string {
  const zh = PLURAL_ZH[one];
  if (zh) return `${n.toLocaleString("en-US")} ${zh}`;
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** A measured value as people write it: up to 2 decimals, no trailing zeros, grouped. */
const TEMPERATURE = /^(°F|°C|Cel|\[degF\]|degF|degC|F|C)$/i;

/** A number for reading: fewer decimals as it grows. A temperature always keeps one decimal
 *  ("104.2 °F"), since a few tenths matter there. */
export function formatValue(v: number | null | undefined, unit?: string | null): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "";
  // Converted values are already rounded. Do not flatten a tiny result to 0.
  if (unit && TEMPERATURE.test(unit.trim())) return v.toLocaleString("en-US", { maximumFractionDigits: 1 });
  return v.toLocaleString("en-US", { maximumSignificantDigits: 15 });
}

/** The value of a record as text: "131 mg/dL", "Positive", "10 mg". */
/** "64th" */
export function ordinal(n: number): string {
  const v = Math.round(n);
  const s = v % 100 >= 11 && v % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as { [k: number]: string })[v % 10] ?? "th";
  return `${v}${s}`;
}

export function recordValue(r: Pick<HealthRecord, "value_num" | "value_text" | "unit"> & { detail?: { [k: string]: unknown }; display_unit?: string | null; title?: string; display_name?: string | null }): string {
  if (r.value_num !== null && r.value_num !== undefined) {
    // A growth-chart percentile is a rank, not a share: "64th percentile", not "64.2%".
    if (r.unit === "percentile" || (/percentile|centile/i.test(`${r.title ?? ""} ${r.display_name ?? ""}`) && (!r.unit || r.unit === "%")))
      return `${ordinal(r.value_num)} percentile`;
    const d2 = r.detail?.diastolic ?? r.detail?.value2;
    if (typeof d2 === "number") return withUnit(pairValue(r.value_num, d2), r.display_unit || r.unit);
    const shown = toDisplay(r.value_num, r.unit);
    if (shown.unit === "in" && shown.value > 30) return feetInches(shown.value); // a person's height
    // As many decimals as the report printed (importers' detail.decimals: 1.025, not 1.03).
    const dec = r.detail?.decimals;
    if (typeof dec === "number" && dec >= 0 && dec <= 6 && shown.unit === r.unit)
      return withUnit(r.value_num.toFixed(dec), r.display_unit || r.unit);
    // Converted for Settings.units: the new unit; otherwise the server's readable unit.
    return withUnit(formatValue(shown.value, shown.unit), shown.unit !== r.unit ? shown.unit : r.display_unit || r.unit);
  }
  return r.value_text ?? "";
}

/** The usual range in words: "70 to 99", "under 100", "over 40". */
export function rangeText(lowIn?: number | null, high?: number | null, unit?: string | null): string {
  const u = unit ? ` ${unitLabel(unit)}` : "";
  // A lower bound of 0 means "no lower limit" (labs often store "<100" as 0 to 99).
  const low = lowIn != null && lowIn > 0 ? lowIn : null;
  if (low != null && high != null) return `${formatValue(low)} 至 ${formatValue(high)}${u}`;
  if (high != null) {
    // "0 to 99" is how "under 100" is often stored; say it the way the report did.
    if (Number.isInteger(high) && (high + 1) % 10 === 0) return `低于 ${formatValue(high + 1)}${u}`;
    return `最高 ${formatValue(high)}${u}`;
  }
  if (low != null) return `高于 ${formatValue(low)}${u}`;
  return "";
}

/** True when a flag means "something to discuss with your doctor". */
export function isDiscuss(flag: Flag | null | undefined): boolean {
  return !!flag && flag !== "normal";
}

/** Plain words for a flag. Never alarming; never red (design §2). */
export function flagWords(flag: Flag | null | undefined): string {
  switch (flag) {
    case "high":
      return "Above the usual range";
    case "low":
      return "Below the usual range";
    case "critical_high":
      return "Well above the usual range";
    case "critical_low":
      return "Well below the usual range";
    case "abnormal":
      return "Different from usual";
    case "normal":
      return "In the usual range";
    default:
      return "";
  }
}

export const KIND_WORDS: { [K in RecordKind]: { one: string; many: string } } = {
  lab: { one: "Result", many: "Results" },
  vital: { one: "Measurement", many: "Measurements" },
  medication: { one: "Medicine", many: "Medicines" },
  condition: { one: "Condition", many: "Conditions" },
  allergy: { one: "Allergy", many: "Allergies" },
  immunization: { one: "Vaccine", many: "Vaccines" },
  procedure: { one: "Procedure", many: "Procedures" },
  encounter: { one: "Visit", many: "Visits" },
  document: { one: "Document", many: "Documents" },
  imaging: { one: "Scan", many: "Scans" },
  note: { one: "Note", many: "Notes" },
  symptom: { one: "Symptom", many: "Symptoms" },
};

export function bytesLabel(bytes: number | null | undefined): string {
  if (!bytes) return "0 KB";
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(bytes >= 1e8 ? 0 : 1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

/** "About 6 minutes", "Under a minute", "About 1 hour 10 minutes". */
export function durationLabel(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  if (seconds < 60) return "Under a minute";
  const mins = Math.round(seconds / 60);
  if (mins < 60) return `About ${mins} minute${mins === 1 ? "" : "s"}`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `About ${h} hour${h === 1 ? "" : "s"}${m ? ` ${m} minutes` : ""}`;
}

export function firstName(name: string | null | undefined): string {
  return (name ?? "").trim().split(/\s+/)[0] ?? "";
}

/** "Maya's" / "James'" */
export function possessive(name: string): string {
  return /s$/i.test(name) ? `${name}'` : `${name}'s`;
}

/** A profile with a passcode that has not been opened in this launch (L5, D43). */
export function isLockedNow(m: { locked?: boolean; unlocked?: boolean } | null | undefined): boolean {
  return !!m?.locked && !m?.unlocked;
}

/** "128/82" for blood pressure pairs, else the single value. */
/** A value, or a pair like blood pressure: whole numbers on both sides ("121/81"). */
export function pairValue(v: number | null | undefined, v2?: number | null, unit?: string | null): string {
  if (v2 != null && v != null) return `${Math.round(v)}/${Math.round(v2)}`;
  if (unit === "percentile" && v != null) return ordinal(v); // "64th", then the unit
  return formatValue(v, unit);
}

/** A series point: its number, or its words ("Positive") when the report gave words. */
export function pointValue(p: { value: number | null; value2?: number | null; text?: string | null }, unit?: string | null): string {
  if (p.value == null && p.text) return p.text;
  return pairValue(p.value, p.value2, unit);
}

/** "325 mg, once a day, with orange juice" from a medicine's detail. */
/** A detail value worth showing: not empty and not a placeholder like "None" or "null". */
export function present(v: unknown): string | null {
  if (v === null || v === undefined) return null;
  const s = String(v).trim();
  return s && !/^(none|null|undefined|n\/a|unknown|-)$/i.test(s) ? s : null;
}

/** "1 time(s) every 1 d" from a portal, in words: "once a day". Anything else as given. */
export function frequencyWords(f: string): string {
  const m = /^\s*(\d+)\s*time\(?s?\)?\s*(?:every|per|\/)\s*(\d*)\s*(h|hr|hours?|d|days?|wk|weeks?|mo|months?)\s*$/i.exec(f);
  if (!m) return f;
  const n = Number(m[1]);
  const every = Number(m[2] || "1");
  const unit = /^h/i.test(m[3]!) ? "hour" : /^d/i.test(m[3]!) ? "day" : /^w/i.test(m[3]!) ? "week" : "month";
  const unitZh = unit === "hour" ? "小时" : unit === "day" ? "天" : unit === "week" ? "周" : "月";
  if (every === 1) return `${n === 1 ? "每日" : n === 2 ? "每日两次" : `每日 ${n} 次`}${unit === "day" ? "" : `，每 ${unitZh}`}`;
  if (n === 1) return `每 ${every} ${unitZh}一次`;
  return `每 ${every} ${unitZh} ${n} 次`;
}

export function doseLine(detail: { [k: string]: unknown }): string {
  // A bare count ("1", "2") from a portal is not a dose anyone can read; leave it out.
  const d0 = present(detail.dose);
  const dose = d0 && /[a-z]/i.test(d0) ? d0 : null;
  const f0 = present(detail.frequency);
  const freq = f0 ? frequencyWords(f0) : null;
  const parts = [dose, freq].filter((x) => typeof x === "string" && x) as string[];
  return parts.map((p, i) => (i === 0 ? p : p.charAt(0).toLowerCase() + p.slice(1))).join(", ");
}

/** "You" for the person at the keyboard, else the relation with a capital: "Partner". */
export function relationLabel(relation: string | null | undefined): string {
  const r = (relation ?? "").trim();
  if (!r) return "";
  if (r.toLowerCase() === "me") return "You";
  return r.charAt(0).toUpperCase() + r.slice(1);
}

/** A series key for a title, the way the vault makes them ("Resting heart rate" -> resting_heart_rate). */
export function slugKey(title: string): string {
  return title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
}

// Demo household members are shown by their Chinese surname once localised.
const CN_SURNAME: Record<string, string> = {
  "Elena Rivera": "林",
  "Daniel Rivera": "张",
  "Lucy Rivera": "张",
  "Rosa Delgado": "王",
  "Maya Shah": "林",
  "Dev Shah": "张",
  "Anika Shah": "张",
};

export function initials(name: string): string {
  const cn = CN_SURNAME[name.trim()];
  if (cn) return cn;
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0]!.slice(0, 1).toUpperCase();
  return (parts[0]!.slice(0, 1) + parts[parts.length - 1]!.slice(0, 1)).toUpperCase();
}
