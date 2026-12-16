import { describe, expect, it } from "vitest";
import type { LabPoint, LabSeries } from "../../api/types";
import { readingHeatmap, seriesDelta, statusCounts, visualOrder } from "../insights";

function point(date: string, value: number | null, flag: LabPoint["flag"] = null): LabPoint {
  return { date, value, flag };
}

function series(key: string, points: LabPoint[], extra: Partial<LabSeries> = {}): LabSeries {
  return {
    key,
    title: key,
    latest: points[points.length - 1] ?? point("2026-12-01", null),
    points,
    count: points.length,
    ...extra,
  };
}

describe("visual overview helpers", () => {
  it("builds a Monday-to-Sunday heatmap with readings placed on their real day", () => {
    const anchor = new Date(2026, 11, 15); // Tuesday
    const list = [
      series("a", [point("2026-12-14", 1), point("2026-06-01", 2), point("2027-02-01", 3)]),
      series("b", [point("2026-12-14", 4)]),
    ];
    const cells = readingHeatmap(list, 12, anchor);
    expect(cells).toHaveLength(84);
    expect(cells[0]!.key).toBe("2026-09-28");
    expect(cells.at(-1)!.key).toBe("2026-12-20");
    expect(cells.find((c) => c.key === "2026-12-14")!.count).toBe(2);
    expect(cells.find((c) => c.key === "2026-06-01")).toBeUndefined();
    expect(cells.reduce((n, c) => n + c.count, 0)).toBe(2);
  });

  it("groups the latest reading into discuss, usual and other", () => {
    const list = [
      series("high", [point("2026-12-01", 9, "high")], { ref_low: 1, ref_high: 5 }),
      series("ok", [point("2026-12-01", 3, "normal")], { ref_low: 1, ref_high: 5 }),
      series("steps", [point("2026-12-01", 8000, "normal")]),
    ];
    expect(statusCounts(list)).toEqual({ discuss: 1, usual: 1, other: 1, total: 3 });
  });

  it("measures change only when there are two numeric readings", () => {
    expect(seriesDelta(series("w", [point("2026-01-01", 70), point("2026-02-01", 68)]))).toBe(-2);
    expect(seriesDelta(series("w", [point("2026-01-01", 70)]))).toBeNull();
    expect(seriesDelta(series("w", [point("2026-01-01", null), point("2026-02-01", 70)]))).toBeNull();
  });

  it("puts discuss-worthy and frequently recorded series first", () => {
    const list = [
      series("quiet", [point("2026-12-01", 1, "normal")]),
      series("frequent", [point("2026-10-01", 1), point("2026-11-01", 1), point("2026-12-01", 1)]),
      series("flag", [point("2026-01-01", 9, "high")]),
    ];
    expect(visualOrder(list).map((s) => s.key)).toEqual(["flag", "frequent", "quiet"]);
  });
});
