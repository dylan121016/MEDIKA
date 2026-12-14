// @vitest-environment happy-dom
// QA P1.3/P1.4/P1.7b: finished imports show the server's words (with a gentle caution and a
// Move action when the file names someone else), can be moved or removed, and changing the
// person on the review step moves every item of that import.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord, Import } from "../../api/types";
import { parseHash } from "../../lib/router";
import { button, choose, click, fakeServer, member, mount, settle } from "../../test/harness";
import { Frame } from "../../app/Frame";
import { AddRecord, ImportList, namesAgree, statusWords, withoutNameCaution } from "../AddRecord";

const maya = member("m_maya", "Maya Rivera", "Me");
const jane = member("m_jane", "Jane Doe", "Sister");

const base: Import = {
  id: "i1", member_id: "m_maya", source: "pdf", label: "Quest results", status: "done", progress: 1, counts: { labs: 12 }, already_had: {}, created_at: new Date().toISOString(),
} as Import;

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("import rows", () => {
  it("say what the server said, and nothing was added when nothing was", () => {
    expect(statusWords({ ...base, message: "Everything in this file was already in Haven, so nothing new was added." })).toMatch(/already in Haven/);
    // Never made up from counts: the server's sentence or nothing much.
    expect(statusWords({ ...base, message: null })).toBe("Done.");
    // A finished row never carries the review prompt.
    expect(statusWords({ ...base, message: "Added 3 results. Please check the items Haven read from it." })).toBe("Added 3 results.");
    expect(withoutNameCaution("Added 6 results. This file names Jane Doe. If that is not Maya Rivera, you can move these records to the right person.")).toBe("Added 6 results.");
    expect(namesAgree("Jane Doe", "Maya Rivera")).toBe(false);
    expect(namesAgree("Jane Rivera", "Maya Rivera")).toBe(true);
  });

  it("caution when the file names someone else, and move the records", async () => {
    const imp: Import = {
      ...base,
      message: "Added 12 results. This file names Jane Doe. If that is not Maya Rivera, you can move these records to the right person.",
      patient: { name: "Jane Doe" } as Import["patient"],
      suggested_member_id: "m_jane",
    };
    const calls = fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports" && c.method === "GET") return Response.json([imp]);
      if (c.path === "/api/imports/i1/move") return Response.json({ import: { ...imp, member_id: "m_jane" }, moved: 12, already_had: 0, message: "Moved 12 records to Jane." });
      return undefined;
    });
    const { el } = await mount(<Frame section="add"><ImportList /></Frame>);
    expect(el.querySelector(".import-status.is-caution")?.textContent).toContain("This file names Jane Doe");
    expect(el.querySelector<HTMLSelectElement>("select")!.value).toBe("m_jane"); // the suggestion, ready to confirm
    await click(button(el, "Move"));
    expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/api/imports/i1/move", body: { member_id: "m_jane" } }]);
    expect(document.body.textContent).toContain("Moved 12 records to Jane.");
  });

  it("says so, and changes nothing, when there was nothing to move", async () => {
    const imp: Import = { ...base, patient: { name: "Jane Doe" } as Import["patient"], suggested_member_id: "m_jane", message: "Added 12 results. This page names Jane Doe. If that is not Maya Rivera, you can move it to the right person." };
    let lists = 0;
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports" && c.method === "GET") return (lists++, Response.json([imp]));
      if (c.path === "/api/imports/i1/move")
        return Response.json({ import: imp, moved: 0, already_had: 12, message: "Nothing to move. Everything in this file was already in Haven, so it added no records of its own." });
      return undefined;
    });
    const { el } = await mount(<Frame section="add"><ImportList /></Frame>);
    const before = lists;
    await click(button(el, "Move"));
    expect(document.body.textContent).toContain("Nothing to move.");
    expect(document.body.textContent).not.toMatch(/Moved \d+ record/);
    expect(lists).toBe(before); // no refresh as if something moved
  });

  it("removes an import only after a confirm", async () => {
    const calls = fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports" && c.method === "GET") return Response.json([{ ...base, message: "Added 12 results." }]);
      if (c.method === "DELETE") return new Response(null, { status: 204 });
      return undefined;
    });
    const { el } = await mount(<ImportList />);
    await click(button(el, "Remove this import"));
    expect(el.textContent).toContain("Remove Quest results and the 12 records it added?");
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await click(button(el, "Remove"));
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.path)).toEqual(["/api/imports/i1"]);
  });
});

describe("asking whose a file is", () => {
  it("offers Haven's suggestion, not 'Add …', when one family member matches", async () => {
    const asking = (suggested: string | null): Import => ({
      ...base, id: "i7", status: "needs_review", needs: "member", counts: {},
      message: "This file names Jane Q Doe (born March 9, 1984). Who is it for?",
      patient: { name: "Jane Q Doe", birth_date: "1984-03-09" } as Import["patient"], suggested_member_id: suggested,
    });
    fakeServer([maya, jane], (c) => (c.path === "/api/imports" && c.method === "GET" ? Response.json([asking("m_jane")]) : undefined));
    const { el } = await mount(<ImportList />);
    expect(el.querySelector<HTMLSelectElement>("select")!.value).toBe("m_jane");
    expect(el.textContent).not.toContain("Add Jane to Haven");
    expect(el.textContent?.match(/This file names Jane Q Doe/g)).toHaveLength(1); // said once
  });
});

describe("a row the stream forgot", () => {
  it("is asked for directly after 3 s", async () => {
    const stuck: Import = { ...base, id: "i9", status: "reading", message: "Checking who this is about…", counts: {} };
    const asking: Import = { ...stuck, status: "needs_review", needs: "member", message: "This file names Jane Doe, not Maya Rivera. Who is it for?" };
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports" && c.method === "GET") return Response.json([stuck]);
      if (c.path === "/api/imports/i9") return Response.json(asking);
      return undefined;
    });
    const { el } = await mount(<ImportList />);
    expect(el.textContent).toContain("Checking who this is about");
    await settle(3800);
    expect(el.textContent).toContain("This file names Jane Doe, not Maya Rivera. Who is it for?");
  }, 10_000);
});

describe("the review step", () => {
  it("changing whose results these are moves every item, decided or not", async () => {
    const rec = (id: string) => ({ id, member_id: "m_maya", kind: "lab", title: "LDL", value_num: 100, unit: "mg/dL", detail: {}, source: "pdf", reviewed: false, created_at: "", updated_at: "" }) as unknown as HealthRecord;
    const calls = fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports/i2" && c.method === "GET") return Response.json({ ...base, id: "i2", status: "needs_review", needs: "review" });
      if (c.path.startsWith("/api/records")) return Response.json({ items: [rec("a"), rec("b"), rec("c")], next_cursor: null });
      if (c.path === "/api/imports/i2/move") return Response.json({ import: { ...base, id: "i2", member_id: "m_jane" }, moved: 3, already_had: 0, message: "Moved 3 records to Jane." });
      if (c.path === "/api/imports/i2/review") return Response.json({ ...base, id: "i2" });
      return undefined;
    });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i2")} />);
    await settle();
    await choose(el.querySelector<HTMLSelectElement>("#review-who")!, "m_jane");
    await click(button(el, /Keep all/));
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.path);
    expect(posts).toEqual(["/api/imports/i2/move", "/api/imports/i2/review"]);
  });
});

describe("whose label", () => {
  it("says records, not results, when the page holds medicines", async () => {
    const med = { id: "m1", member_id: "m_maya", kind: "medication", title: "Ferrous sulfate", detail: {}, source: "image", reviewed: false, created_at: "", updated_at: "" } as unknown as HealthRecord;
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports/i3" && c.method === "GET") return Response.json({ ...base, id: "i3", status: "needs_review", needs: "review" });
      if (c.path.startsWith("/api/records")) return Response.json({ items: [med], next_cursor: null });
      return undefined;
    });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i3")} />);
    await settle();
    expect(el.querySelector('label[for="review-who"]')?.textContent).toBe("Whose records are these?");
  });
});

describe("flagged review items", () => {
  const rec = (id: string, over: Partial<HealthRecord> = {}) =>
    ({ id, member_id: "m_maya", kind: "lab", title: `Test ${id}`, value_num: 100, unit: "mg/dL", detail: {}, source: "image", reviewed: false, held: true, created_at: "", updated_at: "", ...over }) as unknown as HealthRecord;
  const items = [
    rec("a"),
    rec("b"),
    rec("f", { kind: "medication", title: "Warfarin 5 mg", status: "stopped", value_num: null, detail: { review_reason: "The document may say to stop this medicine.", rotate: 90 } }),
  ];
  const setup = (reviewAnswer: Partial<Import>) =>
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports/i3" && c.method === "GET") return Response.json({ ...base, id: "i3", status: "needs_review", needs: "review", file_id: "f1" });
      if (c.path.startsWith("/api/records")) return Response.json({ items, next_cursor: null });
      if (c.path === "/api/imports/i3/review") return Response.json({ ...base, id: "i3", ...reviewAnswer });
      return undefined;
    });

  it("shows them first with the reason, Stopped, and the photo turned", async () => {
    setup({ status: "done" });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i3")} />);
    await settle();
    const flagged = el.querySelector(".review-flagged")!;
    expect(flagged.textContent).toContain("The document may say to stop this medicine.");
    expect(flagged.textContent).toContain("Stopped");
    expect(flagged.textContent).toContain("Check");
    expect(button(el, /^Keep the rest/).textContent).toBe("Keep the rest (1 to check)");
    expect(flagged.querySelector<HTMLInputElement>("input[type=checkbox]")!.checked).toBe(false);
    // No picture of the original known: no preview frame at all (owner: a broken empty card).
    expect(el.querySelector(".review-doc")).toBeNull();
  });

  it("'Keep the rest' never keeps or ticks a flagged item", async () => {
    const calls = setup({ status: "done", message: "You kept 2 lab results." });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i3")} />);
    await settle();
    await click(button(el, /^Keep the rest/));
    const body = calls.find((c) => c.path === "/api/imports/i3/review")!.body as { accept: string[]; checked: string[] };
    expect(body.accept).toEqual(["a", "b"]);
    expect(body.checked).toEqual([]);
  });

  it("a ticked flagged item goes in accept and checked", async () => {
    const calls = setup({ status: "done" });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i3")} />);
    await settle();
    await click(el.querySelector<HTMLInputElement>(".review-flagged input[type=checkbox]")!);
    await click(button(el, /^Keep the rest/));
    const body = calls.find((c) => c.path === "/api/imports/i3/review")!.body as { accept: string[]; checked: string[] };
    expect(body.accept).toEqual(["a", "b", "f"]);
    expect(body.checked).toEqual(["f"]);
  });

  it("stays on the page with the server's words while flagged items are unticked", async () => {
    setup({ status: "needs_review", needs: "review", message: "1 item still needs a closer look. Tick each one to keep them." });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i3")} />);
    await settle();
    await click(button(el, /^Keep the rest/));
    await settle();
    expect(el.textContent).toContain("1 item still needs a closer look. Tick each one to keep them.");
    expect(el.querySelector(".review-flagged")).not.toBeNull();
  });
});

import { possibleLine } from "../../components/Panel";
describe("possible conditions on a document", () => {
  it("are said as possible, never as conditions", () => {
    expect(possibleLine({ possible_conditions: ["Pneumonia", "Bronchitis"] })).toBe("The document mentions as possible: Pneumonia, Bronchitis.");
    expect(possibleLine({})).toBeNull();
  });
});

import { historyLines } from "../../components/Panel";
describe("proposed updates to what Haven already has", () => {
  const prop = {
    id: "p1", member_id: "m_maya", kind: "medication", title: "Metformin 1000 mg", source: "pdf", reviewed: false, held: true, created_at: "", updated_at: "",
    detail: { updates: "r_old", changes: { "detail.dose": ["500 mg", "1000 mg"], "detail.frequency": ["1 time(s) every 1 d", "2 time(s) every 1 d"] } },
  } as unknown as HealthRecord;
  const plain = { id: "a", member_id: "m_maya", kind: "lab", title: "LDL", value_num: 100, unit: "mg/dL", detail: {}, source: "pdf", reviewed: false, held: true, created_at: "", updated_at: "" } as unknown as HealthRecord;
  const setup = () =>
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports/i5" && c.method === "GET") return Response.json({ ...base, id: "i5", status: "needs_review", needs: "review" });
      if (c.path.startsWith("/api/records")) return Response.json({ items: [prop, plain], next_cursor: null });
      if (c.path === "/api/imports/i5/review") return Response.json({ ...base, id: "i5", status: "done" });
      return undefined;
    });

  it("shows old to new and needs its own tick, and shows how many still need a check", async () => {
    const calls = setup();
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i5")} />);
    await settle();
    const updates = el.querySelector(".review-updates")!;
    expect(updates.textContent).toContain("Update it?");
    expect(updates.textContent).toMatch(/Dose:\s*500 mg\s*→\s*to\s*1000 mg/);
    expect(updates.textContent).toContain("Twice a day");
    await click(button(el, "Keep the rest (1 to check)"));
    const body = calls.find((c) => c.path === "/api/imports/i5/review")!.body as { accept: string[]; checked: string[] };
    expect(body.accept).toEqual(["a"]);
    expect(body.checked).toEqual([]);
  });

  it("applies only when ticked, in accept and checked", async () => {
    const calls = setup();
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i5")} />);
    await settle();
    await click(el.querySelector<HTMLInputElement>(".review-updates input[type=checkbox]")!);
    expect(el.textContent).not.toContain("Leave all out");
    await click(button(el, "Keep the rest"));
    const body = calls.find((c) => c.path === "/api/imports/i5/review")!.body as { accept: string[]; checked: string[] };
    expect(body.accept.sort()).toEqual(["a", "p1"]);
    expect(body.checked).toEqual(["p1"]);
  });

  it("an applied record says what changed", () => {
    expect(historyLines({ history: [{ at: "2026-12-08T10:00:00Z", changes: { "detail.dose": ["500 mg", "1000 mg"] } }] })).toEqual([
      "Changed on December 8, 2026: dose from 500 mg to 1000 mg.",
    ]);
  });
});

describe("QA pass 5", () => {
  it("a second 409 in a row says what to do instead of 'check again'", async () => {
    const rec = (id: string) => ({ id, member_id: "m_maya", kind: "lab", title: `T${id}`, value_num: 1, unit: "mg/dL", detail: {}, source: "fhir", reviewed: false, held: true, created_at: "", updated_at: "" }) as unknown as HealthRecord;
    fakeServer([maya, jane], (c) => {
      if (c.path === "/api/imports/i8" && c.method === "GET") return Response.json({ ...base, id: "i8", source: "fhir", status: "needs_review", needs: "review" });
      if (c.path.startsWith("/api/records")) return Response.json({ items: [rec("a"), rec("b")], next_cursor: null });
      if (c.path === "/api/imports/i8/review") return Response.json({ error: { code: "conflict", message: "Haven has read this again since the page opened. Please check again." } }, { status: 409 });
      return undefined;
    });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i8")} />);
    await settle();
    await click(button(el, /^Keep all/));
    await settle();
    expect(el.textContent).toContain("Please check again");
    await click(button(el, /^Keep all/));
    await settle();
    expect(el.textContent).toContain("Tick the ones to keep and press Save my choices.");
    expect(el.textContent).not.toContain("Please check again");
  });

  it("lists each waiting file with the server's reason", async () => {
    const w = (id: string, label: string, message: string): Import => ({ ...base, id, label, status: "needs_review", needs: "member", batch_id: "b1", message, counts: {} });
    fakeServer([maya, jane], (c) => (c.path === "/api/imports" && c.method === "GET" ? Response.json([w("x1", "page1.jpg", "This page has no name on it."), w("x2", "page2.jpg", "This file names Ana Ruiz. Who is it for?")]) : undefined));
    const { el } = await mount(<ImportList />);
    const batch = el.querySelector(".import-batch")!;
    expect(batch.textContent).toContain("page1.jpg This page has no name on it.");
    expect(batch.textContent).toContain("page2.jpg This file names Ana Ruiz.");
    expect(batch.textContent).not.toContain("Who is it for?"); // the form asks it once
  });

  it("after the person said whose it is, the name stays as a quiet line with no Move offer", async () => {
    const kept: Import = { ...base, id: "k1", status: "done", member_id: "m_maya", patient: { name: "Marta Hollis" } as Import["patient"], message: "Added 4 results. This page names Marta Hollis." };
    fakeServer([maya, jane], (c) => (c.path === "/api/imports" && c.method === "GET" ? Response.json([kept]) : undefined));
    const { el } = await mount(<ImportList />);
    expect(el.textContent).toContain("Added 4 results. This page names Marta Hollis.");
    expect(el.querySelector(".import-status.is-caution")).toBeNull();
    expect(el.querySelector('[aria-label="Move these records"]')).toBeNull(); // the move form is not opened for them
  });

  it("with no family yet, offers to add someone first", async () => {
    const lone: Import = { ...base, id: "n1", status: "needs_review", needs: "member", counts: {}, message: "This page has no name on it. Add the person to your family first, then choose them." };
    fakeServer([], (c) => (c.path === "/api/imports" && c.method === "GET" ? Response.json([lone]) : undefined));
    const { el } = await mount(<ImportList />);
    expect(el.textContent).toContain("Add the person to your family first");
    expect(button(el, "Add someone to your family")).toBeTruthy();
  });
});
