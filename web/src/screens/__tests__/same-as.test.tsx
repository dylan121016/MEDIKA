// @vitest-environment happy-dom
// Importers' "may be the same" records (detail.same_as): one line with a "Same?" question.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord } from "../../api/types";
import { SameAsNote } from "../../components/SameAs";
import { foldSameAs, sameAsPatch } from "../../lib/merge";
import { button, click, fakeServer, member, mount } from "../../test/harness";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const rec = (id: string, title: string, over: Partial<HealthRecord> = {}): HealthRecord =>
  ({ id, member_id: "m1", kind: "condition", title, detail: {}, source: "manual", reviewed: true, created_at: "", updated_at: "", ...over }) as unknown as HealthRecord;

const asthma = rec("a1", "Asthma", { occurred_at: "2026-11-03" });
const mild = rec("a2", "Mild intermittent asthma", {
  source: "apple_health",
  occurred_at: "2022-12-01",
  detail: { same_as: "a1", same_as_reason: "This may be the same as “Asthma” (since 2026-11-03).", code: "J45.20" },
});

describe("may be the same", () => {
  it("folds the candidate under the record it may duplicate", () => {
    const { shown, candidates } = foldSameAs([asthma, mild, rec("c", "Eczema")]);
    expect(shown.map((r) => r.id)).toEqual(["a1", "c"]);
    expect(candidates.get("a1")?.id).toBe("a2");
    // Its partner is not in the list: it stays a line of its own.
    expect(foldSameAs([mild]).shown.map((r) => r.id)).toEqual(["a2"]);
  });

  it("Same keeps the existing record, with the longer name and earlier start, and removes the other", async () => {
    expect(sameAsPatch(asthma, mild)).toEqual({ title: "Mild intermittent asthma", occurred_at: "2022-12-01" });
    const calls = fakeServer([member("m1", "Maya Rivera", "Me")], (c) => (c.path.startsWith("/api/records/") ? Response.json({}) : undefined));
    const done = vi.fn();
    const { el } = await mount(<SameAsNote keep={asthma} other={mild} onDone={done} />);
    expect(el.textContent).toContain("May be the same as Mild intermittent asthma (from Apple Health). Same?");
    await click(button(el, "Same"));
    const sent = calls.filter((c) => c.path.startsWith("/api/records/")).map((c) => [c.method, c.path, c.body]);
    expect(sent).toEqual([
      ["PATCH", "/api/records/a1", { title: "Mild intermittent asthma", occurred_at: "2022-12-01" }],
      ["DELETE", "/api/records/a2", undefined],
    ]);
    expect(done).toHaveBeenCalled();
  });

  it("Different clears the mark on the other record and keeps both", async () => {
    const calls = fakeServer([member("m1", "Maya Rivera", "Me")], (c) => (c.path.startsWith("/api/records/") ? Response.json({}) : undefined));
    const { el } = await mount(<SameAsNote keep={asthma} other={mild} onDone={() => {}} />);
    await click(button(el, "Different"));
    const sent = calls.filter((c) => c.path.startsWith("/api/records/")).map((c) => [c.method, c.path, c.body]);
    expect(sent).toEqual([["PATCH", "/api/records/a2", { detail: { code: "J45.20" } }]]);
  });
});
