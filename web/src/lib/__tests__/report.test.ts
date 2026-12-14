import { describe, expect, it } from "vitest";
import type { LabPoint, LabSeries } from "../../api/types";
import { change } from "../labs";
import { firstResult, frameTable, pageRows, positionedRows, reportRows } from "../report";

function lab(key: string, points: LabPoint[]): LabSeries {
  return { key, title: key, points, count: points.length, latest: points.at(-1)!, unit: "ng/mL" };
}

function reading(id: string, value: number, date: string, extra: Partial<LabPoint> = {}): LabPoint {
  return { record_id: id, file_id: "file", value, date, location: { page: 2, line: id, box: null }, ...extra };
}

const before = reading("previous", 11, "2025-10-03", { file_id: "older", location: null });
const now = reading("current", 24, "2026-10-06");
const glucose = reading("glucose", 95, "2026-10-06");
const group = (points: LabPoint[]) => reportRows([lab("Ferritin", points)], "file");

describe("reading an original document", () => {
  it("uses only this document's rows but the real history to get the previous value", () => {
    const other = reading("private", 2, "2025-01-01", { file_id: "not this file" });
    const later = reading("future", 29, "2026-12-30", { file_id: "different" });
    const rows = group([now, other, later, before]);
    expect(rows.map(r => r.id)).toEqual(["current"]);
    expect(rows[0].prior).toBe(before);
    expect(change(rows[0])?.words).toBe("13 ng/mL higher");
    expect(group([other, before]).length).toBe(0);
  });

  it("keeps a repeat even if it is in another report, without claiming a direction", () => {
    const [current] = group([before, now, { ...now, file_id: "other" }]);
    expect(current.caution).toBe("Multiple readings");
    expect(change(current)).toBeNull();
    const [duplicatePrior] = group([before, { ...before }, now]);
    expect(duplicatePrior.prior).toBeUndefined();
    expect(duplicatePrior.caution).toBe("Multiple readings");
  });

  it.each([
    [before, { ...now, date: "" }, "Date unknown"],
    [before, { ...now, revision: "corrected" as const }, "Check source status"],
    [{ ...before, provider: "Earlier" }, { ...now, provider: "New" }, "Different providers"],
    [{ ...before, test_code: "abc" }, { ...now, test_code: "xyz" }, "Different test codes"],
  ] as const)("respects missing dates, report changes and provider differences", (a, b, caution) => {
    const [current] = group([a, b]);
    expect(current.caution).toBe(caution);
    expect(change(current)).toBeNull();
  });

  it("uses page order and literal line positions without assigning unknown pages", () => {
    const first = reading("first", 0, "", { location: { page: 1, line: "First", box: null } });
    const unknown = reading("uncertain", 0, "", { location: { page: null, line: "unknown", box: null } });
    const rows = reportRows([lab("F", [now]), lab("A", [first]), lab("G", [glucose]), lab("X", [unknown])],
      "file", "first\fGlucose   95\ncurrent  24");
    expect(rows.map(r => r.id)).toEqual(["first", "glucose", "current", "uncertain"]);
    expect(pageRows(rows, 1).map(r => r.id)).toEqual(["first"]);
    expect(firstResult(rows)?.id).toBe("first");
    rows[1].point = { ...rows[1].point, flag: "low" };
    rows[2].point = { ...rows[2].point, flag: "critical_low" };
    expect(firstResult(rows)?.id).toBe("current");
  });

  it("keeps duplicate or overlapping targets off the page including earlier results", () => {
    const rows = group([now, { ...before, file_id: "file", location: { page: 2, line: " CURRENT ", box: null } }]);
    expect(rows.length).toBe(2);
    expect(pageRows(rows, 2)).toEqual([]);
    expect(positionedRows(rows, [[.1, .1, .7, .08], [.1, .13, .45, .08]])).toEqual([]);
    expect(positionedRows(rows, [[.1, .1, .7, .08], null])).toHaveLength(1);
  });

  it("never sends more than 48 lines per view, even on a long table", () => {
    const rows = group(Array.from({length: 100}, (_, i) => reading("line" + i, i, "2025-12-15")));
    expect(pageRows(rows, 2)).toHaveLength(48);
    expect(pageRows(rows, 2, rows[97].id).map(r => r.id)).toContain(rows[97].id);
  });

  it("frames nearby rows together and brings a distant result into the small window", () => {
    const rows = group([now, glucose]);
    const near = positionedRows(rows, [[.1, .3, .75, .03], [.1, .36, .8, .025]]);
    const far = positionedRows(rows, [[.1, .12, .75, .03], [.1, .87, .8, .025]]);
    const frame = frameTable(390, 238, .75, near, rows[0].id)!;
    expect(frame.width).toBeGreaterThan(390);
    expect(frameTable(390, 238, .75, near, rows[1].id)).toEqual(frame);
    expect(frameTable(390, 238, .75, far, rows[0].id)!.y).toBeGreaterThan(0);
    expect(frameTable(390, 238, .75, far, rows[1].id)!.y).toBeLessThan(0);
    expect(frameTable(390, 238, .75, near, "missing")).toBeNull();
  });
});
