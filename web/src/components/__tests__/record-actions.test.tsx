// @vitest-environment happy-dom
// QA P1.3: a record can be edited, moved to another person, and deleted (with a confirm).

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord } from "../../api/types";
import { button, choose, click, fakeServer, member, mount, type } from "../../test/harness";
import { RecordView } from "../Panel";
import { QuickAddSheet, checkBloodPressure, num, oddAdultWeight } from "../QuickAdd";

const maya = member("m_maya", "Maya Rivera", "Me");
const nani = member("m_nani", "Nani Rivera", "Grandmother");

const bp: HealthRecord = {
  id: "r1", member_id: "m_maya", kind: "vital", title: "Blood pressure", source: "manual", occurred_at: "2026-12-01",
  value_num: 128, unit: "mmHg", detail: { diastolic: 84 }, reviewed: true, created_at: "", updated_at: "",
} as unknown as HealthRecord;

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const routes = (c: { method: string; path: string; body?: unknown }) => {
  if (c.method === "PATCH" && c.path === "/api/records/r1") return Response.json({ ...bp, ...(c.body as object) });
  if (c.method === "DELETE" && c.path === "/api/records/r1") return new Response(null, { status: 204 });
  return undefined;
};

describe("the record panel", () => {
  it("edits a reading in the same short form, prefilled", async () => {
    const calls = fakeServer([maya, nani], routes);
    await mount(
      <>
        <RecordView record={bp} onOpenFile={() => {}} />
        <QuickAddSheet />
      </>,
    );
    await click(button(document.body, "Edit"));
    const top = document.querySelector<HTMLInputElement>("input[placeholder='120']")!;
    expect(top.value).toBe("128");
    expect(document.querySelector<HTMLInputElement>("input[placeholder='80']")!.value).toBe("84");
    await type(top, "131");
    await click(button(document.body, "Save"));
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.path).toBe("/api/records/r1");
    expect(patch?.body).toMatchObject({ member_id: "m_maya", value_num: 131, detail: { diastolic: 84 } });
    expect(patch?.body).not.toHaveProperty("title"); // an unchanged name keeps the server's display name
  });

  it("moves a record to another person", async () => {
    const calls = fakeServer([maya, nani], routes);
    const { el } = await mount(<RecordView record={bp} onOpenFile={() => {}} />);
    await click(button(el, "Move to another person"));
    await choose(el.querySelector<HTMLSelectElement>("#move-to")!, "m_nani");
    await click(button(el, "Move"));
    expect(calls.filter((c) => c.method === "PATCH")).toEqual([{ method: "PATCH", path: "/api/records/r1", body: { member_id: "m_nani" } }]);
  });

  it("deletes only after a confirm", async () => {
    const calls = fakeServer([maya, nani], routes);
    const { el } = await mount(<RecordView record={bp} onOpenFile={() => {}} />);
    await click(button(el, "Delete"));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    expect(el.textContent).toContain("Delete this record from your records?");
    await click(button(el, "Delete"));
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.path)).toEqual(["/api/records/r1"]);
  });
});

describe("blood pressure checks", () => {
  it("explains what is wrong", () => {
    expect(checkBloodPressure("120", "80")).toEqual({ sys: 120, dia: 80 });
    expect(checkBloodPressure("80", "120")).toMatch(/top number should be higher/);
    expect(checkBloodPressure("900", "80")).toMatch(/top number is usually between 50 and 300/);
    expect(checkBloodPressure("120", "")).toMatch(/Enter both numbers/);
  });
});

describe("typed weights (QA)", () => {
  it("reads comma decimals and thousands, and flags unusual adult weights", () => {
    expect(num("1,5")).toBe(1.5);
    expect(num("1,500")).toBe(1500);
    expect(num("142.5")).toBe(142.5);
    expect(num("abc")).toBeNull();
    expect(oddAdultWeight(1.5, "lb", 38)).toBe(true);
    expect(oddAdultWeight(150, "lb", 38)).toBe(false);
    expect(oddAdultWeight(30, "lb", 4)).toBe(false); // a child
    expect(oddAdultWeight(20, "kg", null)).toBe(true);
  });
});
