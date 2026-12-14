// @vitest-environment happy-dom
// Owner P1: during setup, "Check them" changed the address but nothing happened (the router is
// not mounted in the welcome flow). Every import control reachable in setup must do something
// visible there.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord, Import } from "../../api/types";
import { STATUS, button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { Welcome } from "../Welcome";

afterEach(() => {
  vi.unstubAllGlobals();
  location.hash = "";
});

const now = new Date().toISOString();
const imp = (id: string, over: Partial<Import>): Import =>
  ({ id, member_id: "m1", source: "pdf", label: id, status: "done", progress: 1, counts: {}, already_had: {}, created_at: now, ...over }) as Import;

const IMPORTS: Import[] = [
  imp("waiting", { label: "Patient Health Summary from Kaiser", source: "ccda", status: "needs_review", needs: "review", message: "Read 1 medicine and 22 conditions. Waiting for you to check them.", file_id: "f1" }),
  imp("whose", { member_id: null, label: "lab.pdf", status: "needs_review", needs: "member", message: "This page has no name on it. Who is it for?" }),
  imp("locked", { member_id: null, label: "records.zip", status: "needs_review", needs: "password", message: "This zip is protected with a password." }),
  imp("broken", { label: "scan.pdf", status: "failed", message: "Haven could not read this file.", file_id: "f4" }),
  imp("busy", { label: "export.zip", status: "reading", progress: 0.4, message: "Reading…" }),
  imp("doc1", { label: "Health summary", source: "ccda", batch_id: "b1", origin: "HealthSummary_Mar_14_2026.zip", counts: { conditions: 2 } }),
  imp("doc2", { label: "Health summary", source: "ccda", batch_id: "b1", origin: "HealthSummary_Mar_14_2026.zip", status: "needs_review", needs: "review", message: "Read 1 note." }),
  imp("kept", { label: "Quest results", counts: { labs: 3 }, message: "Added 3 lab results." }),
];

const lab = { id: "r1", member_id: "m1", kind: "lab", title: "LDL", value_num: 100, unit: "mg/dL", detail: {}, source: "ccda", reviewed: false, created_at: "", updated_at: "" } as unknown as HealthRecord;

async function toRecordsStep() {
  const calls = fakeServer([member("m1", "Elena Rivera", "Me")], (c) => {
    if (c.path === "/api/imports" && c.method === "GET") return Response.json(IMPORTS);
    if (/^\/api\/imports\/(waiting|doc2|busy)$/.test(c.path) && c.method === "GET") return Response.json(IMPORTS.find((x) => c.path.endsWith(x.id)), { headers: { ETag: '"1"' } });
    if (c.path.startsWith("/api/records")) return Response.json({ items: [lab], next_cursor: null });
    if (c.path === "/api/imports/waiting/review") return Response.json({ ...IMPORTS[0], status: "done", needs: null, message: "You kept 1 lab result." });
    if (c.method === "POST" || c.method === "DELETE") return Response.json({ ...IMPORTS[0], status: "queued" });
    return undefined;
  });
  const { el } = await mount(<Welcome onDone={() => {}} />, { ...STATUS, consent_accepted: true, onboarding_done: false });
  await settle(200);
  for (let n = 0; n < 3 && !el.textContent?.includes("Add your first records"); n++) {
    await click([...el.querySelectorAll("button")].find((b) => /^Continue/.test(b.textContent ?? ""))!);
    await settle(300);
  }
  expect(el.textContent).toContain("Add your first records");
  return { el, calls };
}
const row = (el: HTMLElement, text: string) => [...el.querySelectorAll<HTMLElement>(".imports > ul > li")].find((li) => li.textContent?.includes(text))!;

describe("imports during setup", () => {
  it("Check them opens the review right there, and finishing it comes back to the same step", async () => {
    const { el, calls } = await toRecordsStep();
    await click(button(row(el, "Patient Health Summary"), "Check them"));
    await settle(300);
    expect(el.querySelector(".welcome-review")).not.toBeNull();
    expect(el.textContent).toContain("Check what Haven read");
    expect(el.querySelector('a[href="#/add"]')).toBeNull(); // no link to a section that is not there
    await click(button(el, /^Keep/));
    await settle(400);
    expect(calls.some((c) => c.path === "/api/imports/waiting/review" && c.method === "POST")).toBe(true);
    expect(el.querySelector(".welcome-review")).toBeNull();
    expect(el.textContent).toContain("Add your first records");
  });

  it("Back to adding records leaves the review, and the grouped file's Check them opens its waiting document", async () => {
    const { el } = await toRecordsStep();
    await click(button(row(el, "HealthSummary_Mar_14_2026.zip"), "Check them"));
    await settle(300);
    expect(el.querySelector(".welcome-review")).not.toBeNull();
    await click(button(el, "Back to adding records"));
    expect(el.querySelector(".welcome-review")).toBeNull();
    expect(el.textContent).toContain("Add your first records");
  });

  it("every other control works in place", async () => {
    const { el, calls } = await toRecordsStep();
    const posted = (p: string) => calls.some((c) => c.method === "POST" && c.path === p);
    // Who is it for
    const whose = row(el, "lab.pdf");
    const sel = whose.querySelector("select")!;
    sel.value = "m1";
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    await settle(50);
    await click(button(whose, /^Add to/));
    expect(posted("/api/imports/whose/review")).toBe(true);
    // Password
    const locked = row(el, "records.zip");
    const pw = locked.querySelector<HTMLInputElement>("input[type=password]")!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    setter.call(pw, "Haven123");
    pw.dispatchEvent(new Event("input", { bubbles: true }));
    await settle(50);
    await click(button(locked, "Open it"));
    expect(posted("/api/imports/locked/password")).toBe(true);
    // Try again, Stop
    await click(button(row(el, "scan.pdf"), "Try again"));
    expect(posted("/api/imports/broken/retry")).toBe(true);
    await click(button(row(el, "export.zip"), "Stop"));
    expect(calls.some((c) => c.path.startsWith("/api/imports/busy") && c.method === "POST")).toBe(true);
    // Remove works in place (finished rows give way to the ones that need you in setup)
    await click(button(row(el, "lab.pdf"), "Remove this file"));
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/imports/whose")).toBe(true);
    // The documents of a grouped file unfold
    const file = row(el, "HealthSummary_Mar_14_2026.zip");
    await click(file.querySelector<HTMLElement>("summary")!);
    expect(file.querySelector("details")!.open).toBe(true);
    // A source guide opens its panel
    await click(button(el, /^Kaiser Permanente/));
    expect(document.body.textContent).toContain("From Kaiser Permanente");
    expect(location.hash).toBe("");
  });
});
