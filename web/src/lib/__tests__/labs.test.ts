import { describe, expect, it } from "vitest";
import type { LabPoint, LabSeries } from "../../api/types";
import { change, historyCaution, labDates, matchLab, measured, readingIds, readiness, reference, reviewRows, sameDay, varyingRanges, visitQuestion } from "../labs";

function reading(record_id: string, date: string, value: number | null, more: Partial<LabPoint> = {}): LabPoint {
  return { record_id, date, value, ...more };
}

function series(points: LabPoint[], unit = "%"): LabSeries {
  return { key: "a1c", title: "Hemoglobin A1c", code: "4548-4", points,
    unit, latest: points.at(-1)!, count: points.length, search_terms: ["HbA1c", "blood sugar"] };
}

const a = reading("a", "2023-01-01", 6.6, { flag: "high" });
const b = reading("b", "2024-01-01", 5.6, { flag: "normal" });
const c = reading("c", "2024-03-04", 5.5, { flag: "normal" });

describe("side-by-side results", () => {
  it("pairs a related test only on the chosen date and never picks a duplicate", () => {
    const glucose = { ...series([a, b, c]), key: "glucose", what: "Blood sugar" };
    const main = { ...series([b]), key: "hba1c", guide: {
      reference_id: "guide:example", title: "A1c", insight: "", question: "", related: ["glucose", "hba1c"],
    } };
    const current = reviewRows([main])[0]!;
    expect(sameDay(current, [glucose, main]).map(r => r.point.record_id)).toEqual(["b"]);
    expect(sameDay(current, [{ ...glucose, points: [a, c] }])).toEqual([]);
    expect(sameDay(current, [{ ...glucose, points: [b, b] }])).toEqual([]);
    expect(sameDay(current, [glucose, { ...glucose, key: "glucose--mmol" }])).toEqual([]);
    expect(sameDay({ ...current, repeated: true }, [glucose])).toEqual([]);
    expect(sameDay({ ...current, point: { ...b, date: "" } }, [glucose])).toEqual([]);
  });

  it("uses precisely the chosen readings, even when both are older", () => {
    const list = [series([a, b, c])];
    const rows = reviewRows(list, b.date, a.date);
    expect(readingIds(rows)).toEqual(["a", "b"]);
    expect(change(rows[0]!)).toMatchObject({ compact: "−1 pp", words: "1 percentage point lower" });
    expect(readiness(rows[0]!)).toBe("Back in range");
    expect(visitQuestion(rows[0]!)).toContain("from 6.6% on January 1, 2023 to 5.6% on January 1, 2024");
    expect(readingIds(reviewRows(list))).toEqual(["b", "c"]);
    expect(change(reviewRows(list)[0]!)?.compact).toBe("−0.1 pp");
  });

  it("leaves a gap for a test not run on a chosen date", () => {
    const list = [series([a, c]), series([b])];
    expect(labDates(list)).toEqual([c.date, b.date, a.date]);
    const rows = reviewRows(list, c.date, b.date);
    expect(readingIds(rows)).toEqual(["c"]);
    expect(change(rows[0]!)).toBeNull();
    expect(reviewRows(list, "2025-04-01")).toEqual([]);
  });

  it("keeps all repeats and avoids silently picking one of multiple samples", () => {
    const repeated = { ...b, record_id: "d", value: 9 };
    const s = series([a, b, repeated, c]);
    expect(reviewRows([s], b.date)).toHaveLength(2);
    expect(readingIds(reviewRows([s]))).toEqual(["c"]);
    expect(historyCaution(s.points)).toMatch(/multiple/);
    expect(change(reviewRows([s])[0]!)).toBeNull();
  });

  it("does not calculate a trend across methods, labs or missing dates", () => {
    for (const values of [
      [{ ...a, provider: "North" }, { ...b, provider: "South" }],
      [{ ...a, test_code: "a" }, { ...b, test_code: "b" }],
      [{ ...a, date: "" }, b],
    ]) {
      expect(historyCaution(values)).toBeTruthy();
      expect(change(reviewRows([series(values)])[0]!)).toBeNull();
    }
    expect(historyCaution([{ ...a, provider: "North " }, { ...b, provider: "north" }])).toBeNull();
  });

  it("preserves the operator, source unit and wording for non-numeric results", () => {
    const p = reading("a", a.date, null, { text: "<5", original_unit: "mmol/L" });
    expect(measured(p, "mg/dL")).toBe("<5 mmol/L");
    expect(measured({ ...p, text: "<5 mmol/L" }, "mg/dL")).toBe("<5 mmol/L");
    expect(measured({ ...p, text: "Not detected" }, "mg/dL")).toBe("Not detected");
    expect(change(reviewRows([series([p, b])])[0]!)).toBeNull();
    expect(historyCaution([p, b])).toMatch(/limits/);
  });

  it("distinguishes the lab's range from general guidance and keeps small decimals", () => {
    const p = { ...a, ref_low: 0.0000012, ref_high: 0.001, value: 0.0000018 };
    expect(reference(p, "mg/L")).toBe("0.0000012–0.001 mg/L");
    const previous = { ...p, range_source: "record" as const };
    const next = { ...p, date: b.date, value: 0.0000012, range_source: "guide" as const };
    expect(varyingRanges([previous, next])).toBe(true);
    expect(change(reviewRows([series([previous, next], "mg/L")])[0]!)?.words).toBe("0.0000006 mg/L lower");
    expect(reference({ ...b, ref_text: "See the original page" })).toBe("See the original page");
  });

  it("recognizes aliases and LOINC codes, ignoring case and whitespace", () => {
    for (const term of ["hba1c", "4548-4", "  sugar  BLOOD "]) expect(matchLab(series([a]), term)).toBe(true);
    expect(matchLab(series([a]), "iron")).toBe(false);
  });

  it("prioritizes critical flags and avoids implying change for equal values", () => {
    const high = reading("high", a.date, 9, { flag: "critical_high" });
    const list = [series([a, b]), series([high])];
    expect(reviewRows(list)[0]!.point).toBe(high);
    const flat = reviewRows([series([b, { ...c, value: b.value }])])[0]!;
    expect(change(flat)?.same).toBe(true);
    expect(visitQuestion(flat)).not.toContain("change");
  });
});

it("keeps a corrected result visible without assuming which earlier result it replaces", () => {
  const corrected = { ...c, revision: "corrected" as const };
  const readings = [b, corrected];
  const row = reviewRows([series(readings)])[0]!;
  expect(row.caution).toBe("Check source status");
  expect(historyCaution(readings)).toContain("older versions");
  expect(change(row)).toBeNull();
  expect(readingIds([row])).toEqual(["b", "c"]);
});
