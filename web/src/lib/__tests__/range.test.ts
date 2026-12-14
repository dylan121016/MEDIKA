import { describe, expect, it } from "vitest";
import { band, linePath, nearestIndex, niceTicks, position, rangeDomain, relation } from "../range";

describe("rangeDomain", () => {
  it("shows the whole two-sided range and the value, with room", () => {
    const d = rangeDomain(70, 99, [132]);
    expect(d.min).toBeLessThan(70);
    expect(d.max).toBeGreaterThan(132);
  });
  it("gives a one-sided 'under 100' range a visible band", () => {
    const d = rangeDomain(null, 100, [118]);
    const b = band(null, 100, d)!;
    expect(b.start).toBe(0);
    expect(b.end).toBeGreaterThan(0.3);
    expect(b.end).toBeLessThan(position(118, d));
  });
  it("gives a one-sided 'over 40' range a visible band", () => {
    const d = rangeDomain(40, null, [64]);
    const b = band(40, null, d)!;
    expect(b.end).toBe(1);
    expect(b.start).toBeLessThan(position(64, d));
  });
  it("never goes below zero for values that cannot be negative", () => {
    expect(rangeDomain(0.5, 1.1, [0.6]).min).toBeGreaterThanOrEqual(0);
  });
  it("copes with no range and a single value", () => {
    const d = rangeDomain(null, null, [5]);
    expect(d.max).toBeGreaterThan(d.min);
    expect(band(null, null, d)).toBeNull();
  });
});

describe("position", () => {
  it("clamps values outside the domain to the edges", () => {
    expect(position(500, { min: 0, max: 100 })).toBe(1);
    expect(position(-5, { min: 0, max: 100 })).toBe(0);
    expect(position(25, { min: 0, max: 100 })).toBe(0.25);
  });
});

describe("relation", () => {
  it("compares with the usual range, computed here and not by a model", () => {
    expect(relation(131, null, 100)).toBe("above");
    expect(relation(58, 60, null)).toBe("below");
    expect(relation(4.6, 3.5, 5.1)).toBe("within");
    expect(relation(5, null, null)).toBe("unknown");
    expect(relation(100, null, 100)).toBe("within"); // the limit itself is in range
  });
});

describe("niceTicks", () => {
  it("picks round steps inside the domain", () => {
    expect(niceTicks({ min: 47, max: 171 }, 4)).toEqual([50, 100, 150]);
    expect(niceTicks({ min: 0.31, max: 1.29 }, 4)).toEqual([0.5, 0.75, 1, 1.25]);
  });
});

describe("linePath and nearestIndex", () => {
  it("breaks the line at gaps", () => {
    expect(linePath([{ x: 0, y: 1 }, { x: 1, y: null }, { x: 2, y: 3 }])).toBe("M0.0 1.0M2.0 3.0");
  });
  it("finds the closest point for the crosshair", () => {
    expect(nearestIndex([0, 10, 20], 13)).toBe(1);
    expect(nearestIndex([0, 10, 20], 19)).toBe(2);
  });
});

import { chartDomain, effectiveLow } from "../range";
import { rangeText } from "../format";

describe("chartDomain: honest about size", () => {
  it("covers the whole usual range, so a small wobble around the limit stays small", () => {
    const d = chartDomain(0, 99, [99, 104, 101, 96, 99]);
    // at least 40% of the top value tall, so 96 to 104 is not stretched across the chart
    expect(d.max - d.min).toBeGreaterThanOrEqual(104 * 0.4);
    expect(d.max).toBeGreaterThan(104); // a gridline above the highest point
  });
  it("an improving series above the limit shows the limit too", () => {
    const d = chartDomain(null, 100, [162, 141, 131, 118]);
    expect(d.min).toBeLessThanOrEqual(100);
    expect(d.max).toBeGreaterThan(162);
  });
  it("values inside a wide range show the whole range", () => {
    const d = chartDomain(15, 150, [31, 34, 38]);
    expect(d.min).toBeLessThanOrEqual(15);
    expect(d.max).toBeGreaterThanOrEqual(150);
  });
  it("one outlier stays on the chart with room above it", () => {
    const d = chartDomain(70, 99, [88, 90, 87, 180, 89]);
    expect(d.max).toBeGreaterThan(180);
    expect(d.min).toBeLessThanOrEqual(70);
  });
  it("a single point gets a round window around its range", () => {
    const d = chartDomain(3.5, 5.1, [4.6]);
    expect(position(4.6, d)).toBeGreaterThan(0.1);
    expect(position(4.6, d)).toBeLessThan(0.9);
  });
  it("ends on round numbers and never below zero for positive values", () => {
    const d = chartDomain(null, 100, [118]);
    expect(d.min).toBeGreaterThanOrEqual(0);
    expect(Number.isInteger(d.min / 10)).toBe(true);
  });
  it("treats a zero lower bound as no lower limit, so the band reaches the floor", () => {
    expect(effectiveLow(0)).toBeNull();
    expect(band(0, 99, { min: 80, max: 120 })!.start).toBe(0);
  });
});

describe("rangeText", () => {
  it("says 'under 100' for a stored 0 to 99", () => {
    expect(rangeText(0, 99, "mg/dL")).toBe("under 100 mg/dL");
    expect(rangeText(null, 100, "mg/dL")).toBe("up to 100 mg/dL");
    expect(rangeText(null, 5.6, "%")).toBe("up to 5.6 %");
  });
  it("says 'above' for a lower bound only, and 'to' for both", () => {
    expect(rangeText(40, null, "mg/dL")).toBe("above 40 mg/dL");
    expect(rangeText(70, 99, "mg/dL")).toBe("70 to 99 mg/dL");
  });
});
