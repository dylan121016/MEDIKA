import { describe, expect, it } from "vitest";
import type { LabEvidence, SourceRef } from "../../api/types";
import { groupEvidence, sourceLabel } from "../evidence";

function cite(id: string, date: string, data: Partial<LabEvidence> = {}): SourceRef {
  return { record_id: id, label: "Ferritin", date, reading: {
    key: "ferritin", title: "Ferritin", unit: "ng/mL", value: 24,
    comparable: true, calculated: true, ...data,
  }};
}

describe("evidence saved with answers", () => {
  const a = cite("a", "2022-01-01", { value: 10, ref_low: 12, flag: "low" });
  const b = cite("b", "2023-02-03", { value: 20, ref_low: 14 });
  it("sorts by date, deduplicates exact citations and keeps the historical interval", () => {
    const view = groupEvidence([b, b, { label: "Old essay" }, a]);
    expect(view.dates).toEqual(["2022-01-01", "2023-02-03"]);
    expect(view.count).toEqual(2);
    expect(view.groups[0].plot).toBe(true);
    expect(view.groups[0].points.map(p => p.ref_low)).toEqual([12, 14]);
    expect(view.groups[0].points[0].flag).toEqual("low");
  });

  it("aligns separate axes on the union of real dates without filling holes", () => {
    const hgb = { key: "hgb", title: "Hemoglobin", unit: "g/dL" };
    const view = groupEvidence([b, a, cite("c", "2023-02-03", hgb), cite("d", "2022-10-02", hgb)]);
    expect(view.dates).toEqual(["2022-01-01", "2022-10-02", "2023-02-03"]);
    expect(view.groups.map(g => g.points.map(p => p.record_id))).toEqual([["a", "b"], ["d", "c"]]);
  });

  it.each([
    cite("c", "2022-01-01"),
    cite("c", ""),
    cite("c", "bad-date"),
    cite("c", "2023-01-01", { value: null, text: "<3" }),
    cite("c", "2023-01-01", { unit: "IU/mL" }),
    cite("c", "2023-01-01", { comparable: false }),
    cite("c", "2023-01-01", { revision: "amended" }),
  ])("keeps an ambiguous point as evidence without graphing it", c => {
    const view = groupEvidence([a, b, c]);
    expect(view.dates).toEqual([]);
    expect(view.count).toBe(3);
    expect(view.groups[0].plot).toBe(false);
  });

  it("strips only the citation's own date from a label", () => {
    const s = { label: "Ferritin, August 12, 2025", date: "2025-08-12" };
    expect(sourceLabel(s)).toBe("Ferritin");
    expect(sourceLabel({ ...s, date: "2025-09-03" })).toBe(s.label);
    expect(sourceLabel({ label: "MedlinePlus" })).toBe("MedlinePlus");
  });
});
