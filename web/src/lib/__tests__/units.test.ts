import { afterEach, describe, expect, it } from "vitest";
import type { LabSeries } from "../../api/types";
import { feetInches, recordValue, seriesForDisplay, setDisplayUnits, toDisplay } from "../format";

afterEach(() => setDisplayUnits("us"));

describe("body units", () => {
  it("shows metric weights and temperatures in US units by default", () => {
    setDisplayUnits("us");
    expect(toDisplay(70, "kg").unit).toBe("lb");
    expect(toDisplay(70, "kg").value).toBeCloseTo(154.32, 2);
    expect(toDisplay(38.9, "°C").value).toBeCloseTo(102.02, 2);
  });
  it("leaves lab units alone", () => {
    expect(toDisplay(118, "mg/dL")).toEqual({ value: 118, unit: "mg/dL" });
  });
  it("converts US values to metric when asked", () => {
    setDisplayUnits("metric");
    expect(toDisplay(154.32, "lb").value).toBeCloseTo(70, 1);
    expect(toDisplay(70, "kg")).toEqual({ value: 70, unit: "kg" });
  });
  it("writes a person's height in feet and inches", () => {
    expect(feetInches(53)).toBe("4 ft 5 in");
    expect(feetInches(71.8)).toBe("6 ft 0 in");
    expect(recordValue({ value_num: 134, value_text: null, unit: "cm" })).toBe("4 ft 5 in");
  });
  it("converts a series, its range and both values", () => {
    const s: LabSeries = {
      key: "weight", title: "Weight", unit: "kg", ref_low: 50, ref_high: 80,
      latest: { date: "2026-12-01", value: 60 }, points: [{ date: "2026-12-01", value: 60 }], count: 1,
    };
    const d = seriesForDisplay(s);
    expect(d.unit).toBe("lb");
    expect(d.ref_high).toBeCloseTo(176.4, 1);
    expect(d.points[0]!.value).toBeCloseTo(132.3, 1);
  });
});

import { pairValue } from "../format";
describe("rounding (QA)", () => {
  it("keeps a temperature's decimal and makes blood pressure whole on both sides", () => {
    expect(recordValue({ value_num: 104.2, value_text: null, unit: "°F" })).toBe("104.2°F");
    expect(recordValue({ value_num: 120.5, value_text: null, unit: "mmHg", detail: { diastolic: 80.5 } })).toBe("121/81 mmHg");
    expect(pairValue(120.5, 80.4)).toBe("121/80");
  });
});

describe("percentiles (QA)", () => {
  it("read as ranks", () => {
    expect(recordValue({ value_num: 64.2, value_text: null, unit: "percentile" })).toBe("64th percentile");
    expect(pairValue(92.6, null, "percentile")).toBe("93rd");
  });
});

import { emergencyNumberProblem } from "../../screens/Settings";
describe("emergency numbers (QA)", () => {
  it("take 2 to 15 digits and say what is wrong", () => {
    expect(emergencyNumberProblem("911")).toBeNull();
    expect(emergencyNumberProblem("+44 20 7946 0000")).toBeNull();
    expect(emergencyNumberProblem("1")).toMatch(/at least 2 digits/);
    expect(emergencyNumberProblem("1".repeat(30))).toMatch(/at most 15 digits/);
    expect(emergencyNumberProblem("abc")).toMatch(/digits only/);
  });
});
