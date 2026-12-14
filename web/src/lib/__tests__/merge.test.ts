import { describe, expect, it } from "vitest";
import type { HealthRecord } from "../../api/types";
import { dedupeMedicines, mergeAllergies } from "../merge";

const rec = (over: Partial<HealthRecord>): HealthRecord => ({ id: Math.random().toString(36), member_id: "m", kind: "allergy", title: "", detail: {}, source: "fhir", reviewed: true, created_at: "", updated_at: "", ...over }) as HealthRecord;

describe("repeated entries (QA)", () => {
  it("merges an allergy listed twice, keeping the reaction", () => {
    const out = mergeAllergies([rec({ title: "Peanuts" }), rec({ title: "Peanuts (hives)" })]);
    expect(out).toHaveLength(1);
    expect(out[0]!.title).toBe("Peanuts");
    expect(out[0]!.detail.reaction).toBe("hives");
  });
  it("shows a medicine once, preferring the active one", () => {
    const a = rec({ kind: "medication", title: "ATORVASTATIN 20 MG", status: "completed", occurred_at: "2024-01-01" });
    const b = rec({ kind: "medication", title: "Atorvastatin 20 mg tablet", status: "active", occurred_at: "2025-01-01" });
    const c = rec({ kind: "medication", title: "Metformin 500 mg", status: "active" });
    expect(dedupeMedicines([a, b, c])).toEqual([b, c]);
  });
});
