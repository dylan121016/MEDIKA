// @vitest-environment happy-dom
// Lead, after the blind photo test: items read from a picture are compared line by line.
// No bulk "Keep all"; "Tick all the unflagged ones" asks first; flagged items need their own
// tick; "Keep just the picture" is always there.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord, Import } from "../../api/types";
import { parseHash } from "../../lib/router";
import { button, click, fakeServer, member, mount, settle, type } from "../../test/harness";
import { AddRecord } from "../AddRecord";

const anika = member("m_anika", "Anika Shah", "Daughter");
const imp = { id: "ip", member_id: "m_anika", source: "image", label: "Photo", status: "needs_review", needs: "review", progress: 1, counts: {}, already_had: {}, file_id: "fp", created_at: "" } as unknown as Import;
const rec = (id: string, kind: string, title: string, over: Partial<HealthRecord>, detail: object) =>
  ({ id, member_id: "m_anika", kind, title, occurred_at: "2026-11-30", source: "image", reviewed: false, held: true, created_at: "", updated_at: "", ...over, detail: { read_from: "picture", ocr: true, ...detail } }) as unknown as HealthRecord;
const items = [
  rec("hb", "lab", "Hemoglobin", { value_num: 12.1, unit: "g/dL", ref_low: 11.5, ref_high: 15.5 }, { evidence: "HGB 12.1 g/dL 11.5-15.5", range_band: "Child 6-12 y" }),
  rec("fe", "lab", "Ferritin", { value_num: 9, unit: "ng/mL", ref_low: 15, ref_high: 150 }, { review_reason: "Only one reader saw this line." }),
  rec("amx", "medication", "Amoxicillin 250 mg", { status: "stopped" }, {}),
  rec("pen", "allergy", "Penicillin", { status: "active" }, { reaction: "Rash" }),
];

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

function server() {
  return fakeServer([anika], (c) => {
    if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
    if (c.path.startsWith("/api/records?")) return Response.json({ items, next_cursor: null });
    if (c.path === "/api/imports/ip/review") return Response.json({ ...imp, status: "done", message: "You kept 2 items." });
    if (c.method === "PATCH") return Response.json(items[0]);
    return undefined;
  });
}

async function open() {
  const { el } = await mount(<AddRecord route={parseHash("#/add/review/ip")} />);
  await settle();
  return el;
}

describe("reviewing a picture", () => {
  it("says it is a picture and shows what to compare for each line", async () => {
    server();
    const el = await open();
    expect(el.textContent).toContain("Haven read this from a picture. Pictures are easy to misread");
    const rows = [...el.querySelectorAll(".review-list > ul > li")];
    expect(rows[0]!.textContent).toContain("Penicillin"); // allergies first
    const hb = rows.find((r) => r.textContent?.includes("Hemoglobin"))!;
    expect(hb.textContent).toContain("Filed underNovember 30, 2026");
    expect(hb.textContent).toContain("11.5 to 15.5 g/dL, for child 6-12 y");
    expect(rows.find((r) => r.textContent?.includes("Amoxicillin"))!.textContent).toContain("Taking it?Stopped");
    await click(hb as HTMLElement);
    expect(el.textContent).toContain("HGB 12.1 g/dL 11.5-15.5");
  });

  it("has no Keep all; ticking all asks first, and never ticks a flagged line", async () => {
    const calls = server();
    const el = await open();
    expect([...el.querySelectorAll("button")].some((b) => /^Keep (all|the rest)/.test(b.textContent ?? ""))).toBe(false);
    await click(button(el, "Tick all the unflagged ones"));
    expect(el.textContent).toContain("Have you compared these with the picture?");
    await click(button(el, "Yes, tick them"));
    await click(button(el, "Keep the ones I ticked"));
    const body = calls.find((c) => c.path === "/api/imports/ip/review")!.body as { accept: string[]; checked: string[] };
    expect(body.accept.sort()).toEqual(["amx", "hb", "pen"]);
    expect(body.checked).toEqual([]);
  });

  it("keeps just the picture, adding nothing", async () => {
    const calls = server();
    const el = await open();
    await click(button(el, "Keep just the picture"));
    const body = calls.find((c) => c.path === "/api/imports/ip/review")!.body as { accept: string[]; treat_as: string };
    expect(body.accept).toEqual([]);
    expect(body.treat_as).toBe("document");
  });

  it("Fix needs a number where the picture had one", async () => {
    const calls = server();
    const el = await open();
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    await click(button(hb, /Fix/));
    await type(hb.querySelector<HTMLInputElement>("input[inputmode=decimal]")!, "abc");
    await click(button(hb, "Save"));
    expect(hb.textContent).toContain("The value should be a number");
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });
});

import { reactionWords, secondLookSays, takingWords } from "../AddRecord";
import { documentNotes } from "../../components/Panel";
describe("picture fields (importers)", () => {
  it("reads on hold before stopped, and the other medicine states", () => {
    expect(takingWords(rec("a", "medication", "X", { status: "stopped" }, { on_hold: true }))).toBe("On hold");
    expect(takingWords(rec("b", "medication", "X", { status: "stopped" }, {}))).toBe("Stopped");
    expect(takingWords(rec("c", "medication", "X", { status: "active" }, { as_needed: true }))).toBe("As needed");
    expect(takingWords(rec("d", "medication", "X", { status: "active" }, {}))).toBe("Being taken");
  });
  it("shows what a second look says, reactions, and a document's other mentions", () => {
    expect(secondLookSays(rec("e", "lab", "X", {}, { second_look: { verdict: "no", page_says: "181 mg/dL" } }))).toBe("181 mg/dL");
    expect(secondLookSays(rec("f", "lab", "X", {}, { second_look: { verdict: "yes", page_says: "181" } }))).toBeNull();
    expect(reactionWords(rec("g", "allergy", "X", {}, { reactions: ["Hives", "Swelling"] }))).toBe("Hives, Swelling");
    expect(documentNotes({ possible_conditions: ["Asthma"], family_history: ["Diabetes (mother)"], ruled_out: ["Pneumonia"] })).toEqual([
      "The document mentions as possible: Asthma.",
      "In the family: Diabetes (mother).",
      "Ruled out: Pneumonia.",
    ]);
  });
  it("never shows a date guess as fact; Fix offers it", async () => {
    const undated = rec("u", "lab", "Glucose", { occurred_at: null, value_num: 101, unit: "mg/dL" }, { printed_date: "11/20", date_guess: "2026-11-20" });
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [undated], next_cursor: null });
      return undefined;
    });
    const el = await open();
    expect(el.textContent).toContain('the page says "11/20" with no year');
    expect(el.textContent).not.toContain("November 20, 2026");
    await click(button(el, /Fix/));
    await click(button(el, /Did you mean/));
    expect(el.querySelector<HTMLInputElement>("input[type=date]")!.value).toBe("2026-11-20");
  });
});

describe("Fix checks (QA pass 3)", () => {
  async function fixHb() {
    const calls = server();
    const el = await open();
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    await click(button(hb, /Fix/));
    const inputs = () => [...hb.querySelectorAll<HTMLInputElement>("input")];
    return { calls, hb, inputs, value: () => inputs()[1]!, date: () => hb.querySelector<HTMLInputElement>("input[type=date]")! };
  }
  it("opens with the name field focused and Esc cancels", async () => {
    const { hb, inputs } = await fixHb();
    expect(document.activeElement).toBe(inputs()[0]);
    await (await import("react")).act(async () => {
      hb.querySelector("form")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    expect(hb.querySelector("form")).toBeNull();
  });
  it("refuses an empty value, a future date, a range upside down and a negative value", async () => {
    const f = await fixHb();
    await type(f.value(), "");
    await click(button(f.hb, "Save"));
    expect(f.hb.textContent).toContain("Add the value");
    await type(f.value(), "-3");
    await click(button(f.hb, "Save"));
    expect(f.hb.textContent).toContain("cannot be below zero");
    await type(f.value(), "12.1");
    await type(f.date(), "2031-01-01");
    await click(button(f.hb, "Save"));
    expect(f.hb.textContent).toContain("in the future");
    await type(f.date(), "2026-11-30");
    const [lo, hi] = [...f.hb.querySelectorAll<HTMLInputElement>("input[inputmode=decimal]")].slice(1);
    await type(lo!, "5");
    await type(hi!, "1");
    await click(button(f.hb, "Save"));
    expect(f.hb.textContent).toContain("low end of the usual range should be below the high end");
    expect(f.calls.some((c) => c.method === "PATCH")).toBe(false);
  });
  it("asks once about an enormous value, then keeps it", async () => {
    const f = await fixHb();
    await type(f.value(), "9,999,999");
    await click(button(f.hb, "Save"));
    expect(f.hb.textContent).toContain("is unusual");
    expect(f.calls.some((c) => c.method === "PATCH")).toBe(false);
    await click(button(f.hb, "Save"));
    expect(f.calls.filter((c) => c.method === "PATCH")).toHaveLength(1);
  });
});

describe("evidence hints", () => {
  it("do not invite selecting when no line kept its words", async () => {
    const bare = items.map((r) => ({ ...r, detail: { ...r.detail, evidence: undefined } }));
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json({ ...imp, message: "This photo is of a report you already added, so only one new line was read." });
      if (c.path.startsWith("/api/records?")) return Response.json({ items: bare, next_cursor: null });
      return undefined;
    });
    const el = await open();
    expect(el.textContent).not.toContain("Select a line to see the words");
    expect(el.textContent).not.toContain("did not keep the words");
    expect(el.textContent).toContain("This photo is of a report you already added"); // the server's words, up front
  });
});

describe("QA pass 4", () => {
  it("acts on the first click: Tick on a line that was not selected", async () => {
    const calls = server();
    const el = await open();
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    const before = hb.textContent;
    expect(before).toContain("HGB 12.1 g/dL 11.5-15.5"); // the words are there before selecting: nothing moves
    await click(button(hb, /Tick/));
    expect(hb.className).toContain("is-accept");
    expect(calls.length).toBeGreaterThan(0);
  });

  it("shows and edits a medicine's dose and how often", async () => {
    const med = rec("m1", "medication", "Metformin", { status: "active" }, { dose: "1000 mg", frequency: "2 time(s) every 1 d" });
    const calls = fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [med], next_cursor: null });
      if (c.method === "PATCH") return Response.json(med);
      return undefined;
    });
    const el = await open();
    expect(el.textContent).toContain("Dose1000 mg");
    expect(el.textContent).toContain("How oftenTwice a day");
    await click(button(el, /Fix/));
    const dose = el.querySelector<HTMLInputElement>("input[placeholder='500 mg']")!;
    expect(dose.value).toBe("1000 mg");
    await type(dose, "500 mg");
    await click(button(el, "Save"));
    const patch = calls.find((c) => c.method === "PATCH")!.body as { detail: { dose: string; frequency: string } };
    expect(patch.detail.dose).toBe("500 mg");
    expect(patch.detail.frequency).toBe("2 time(s) every 1 d");
  });

  it("marks out-of-range values and words the unit the same way on value and range", async () => {
    const wbc = rec("w", "lab", "White blood cells", { value_num: 12.9, unit: "x10E3/uL", display_unit: "thousand/µL", ref_low: 3.4, ref_high: 10.8, flag: "high" } as Partial<HealthRecord>, {});
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [wbc], next_cursor: null });
      return undefined;
    });
    const el = await open();
    expect(el.textContent).toContain("Above the usual range");
    expect(el.textContent).toContain("12.9 thousand/µL");
    expect(el.textContent).toContain("3.4 to 10.8 thousand/µL");
  });

  it("while the careful read runs: first glance greyed and not keepable; then it loads by itself", async () => {
    let reading = true;
    const draft = rec("d1", "lab", "Glucose", { value_num: 101, unit: "mg/dL" }, { draft: true });
    const careful = rec("c1", "lab", "Glucose", { value_num: 110, unit: "mg/dL" }, {});
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(reading ? { ...imp, status: "reading", progress: 0.4 } : imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: reading ? [draft] : [careful], next_cursor: null });
      return undefined;
    });
    const el = await open();
    expect(el.textContent).toContain("Haven is still reading this carefully");
    expect(el.querySelector(".review-item.is-draft")).not.toBeNull();
    expect(el.querySelector(".review-item .review-actions")).toBeNull();
    expect(button(el, "Keep the ones I ticked").disabled).toBe(true);
    reading = false;
    await settle(3400);
    expect(el.textContent).toContain("Haven finished reading this page carefully");
    expect(el.textContent).toContain("110");
    expect(el.querySelector(".review-item.is-draft")).toBeNull();
  }, 10_000);

  it("a stale Keep reloads the careful read and says so", async () => {
    let stale = true;
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items, next_cursor: null });
      if (c.path === "/api/imports/ip/review" && stale) return (stale = false), Response.json({ error: { code: "stale_review", message: "Changed." } }, { status: 409 });
      return undefined;
    });
    const el = await open();
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    await click(button(hb, /Tick/));
    await click(button(el, "Keep the ones I ticked"));
    await settle();
    // The server's own words about what changed (importers: show the error message).
    expect(el.textContent).toContain("Changed.");
  });
});

import { recordValue } from "../../lib/format";
import { pointValue } from "../../lib/format";
describe("importers pass 4", () => {
  it("sends the page's ETag back as If-Match", async () => {
    const sentHeaders: (string | null)[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/imports/ip/review")) {
        sentHeaders.push(new Headers(init?.headers).get("If-Match"));
        return Response.json({ ...imp, status: "done" });
      }
      if (url.includes("/api/imports/ip")) return Response.json(imp, { headers: { ETag: '"v7"' } });
      if (url.includes("/api/records?")) return Response.json({ items, next_cursor: null });
      if (url.includes("/api/members")) return Response.json([anika]);
      if (url.endsWith("/api/models")) return Response.json([]);
      if (url.endsWith("/events")) return new Response(new ReadableStream({ start() {} }));
      return Response.json(null);
    }));
    const el = await open();
    await click(button(el, "Keep just the picture"));
    expect(sentHeaders).toEqual(['"v7"']);
  });

  it("first-glance lines come back tickable when the careful read could not happen", async () => {
    const fg = rec("g1", "lab", "Glucose", { value_num: 101, unit: "mg/dL" }, { first_glance: true, review_reason: "Read by the simple text reader only. Check every line." });
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [fg], next_cursor: null });
      return undefined;
    });
    const el = await open();
    expect(el.querySelector(".review-item.is-draft")).toBeNull();
    expect(el.querySelector<HTMLInputElement>(".review-flagged input[type=checkbox]")!.disabled).toBe(false);
    expect(el.textContent).toContain("Read by the simple text reader only");
  });

  it("shows the printed decimals, and words for word results", () => {
    expect(recordValue({ value_num: 1.025, value_text: null, unit: "", detail: { decimals: 3 } })).toBe("1.025");
    // Word results arrive as series points with text (vault).
    expect(pointValue({ value: null, text: "Positive", flag: "abnormal" } as never, null)).toBe("Positive");
    expect(pointValue({ value: 1.025 }, null)).toBe("1.025");
  });
});

import { pictureBox } from "../AddRecord";
describe("where a line was read (detail.box)", () => {
  it("takes boxes on the first page only, and ignores bad ones", () => {
    expect(pictureBox(rec("a", "lab", "X", {}, { box: [0.1, 0.2, 0.3, 0.04] }))).toEqual([0.1, 0.2, 0.3, 0.04]);
    expect(pictureBox(rec("b", "lab", "X", {}, { box: [0.1, 0.2, 0.3, 0.04], page: 1 }))).toBeNull();
    expect(pictureBox(rec("c", "lab", "X", {}, { box: [0.1, 0.2] }))).toBeNull();
    expect(pictureBox(null)).toBeNull();
  });

  it("never turns the server's preview, even when detail.rotate says the photo was turned (QA pass 6)", async () => {
    const turned = items.map((r) => ({ ...r, detail: { ...r.detail, rotate: 90, ...(r.id === "hb" ? { box: [0.1, 0.4, 0.5, 0.05] } : {}) } }));
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: turned, next_cursor: null });
      return undefined;
    });
    const el = await open();
    const img = el.querySelector<HTMLImageElement>(".review-picture-page img")!;
    Object.defineProperty(img, "naturalWidth", { value: 1200 });
    Object.defineProperty(img, "naturalHeight", { value: 1600 });
    await (await import("react")).act(async () => { img.dispatchEvent(new Event("load")); });
    expect(img.style.transform).toBe("");
    expect(el.querySelector<HTMLElement>(".review-picture-page")!.style.aspectRatio).toMatch(/^0.75/); // the preview's own shape
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    await click(hb as HTMLElement);
    expect(el.querySelector<HTMLElement>(".review-picture-box")!.style.top).toBe("40%");
  });

  it("marks the selected line on the upright picture", async () => {
    const boxed = items.map((r) => (r.id === "hb" ? { ...r, detail: { ...r.detail, box: [0.1, 0.4, 0.5, 0.05] } } : r));
    fakeServer([anika], (c) => {
      if (c.path === "/api/imports/ip" && c.method === "GET") return Response.json(imp);
      if (c.path.startsWith("/api/records?")) return Response.json({ items: boxed, next_cursor: null });
      return undefined;
    });
    const el = await open();
    const img = el.querySelector<HTMLImageElement>(".review-picture-page img")!;
    Object.defineProperty(img, "naturalWidth", { value: 1200 });
    Object.defineProperty(img, "naturalHeight", { value: 1600 });
    await (await import("react")).act(async () => { img.dispatchEvent(new Event("load")); });
    expect(el.querySelector(".review-picture-box")).toBeNull(); // nothing selected yet
    const hb = [...el.querySelectorAll(".review-list > ul > li")].find((r) => r.textContent?.includes("Hemoglobin"))!;
    await click(hb as HTMLElement);
    const box = el.querySelector<HTMLElement>(".review-picture-box")!;
    expect(box.style.left).toBe("10%");
    expect(box.style.top).toBe("40%");
    expect(box.style.width).toBe("50%");
  });
});

import { rangeFromWords } from "../AddRecord";
describe("turning and range sources (importers)", () => {
  it("says where the usual range came from", () => {
    expect(rangeFromWords(rec("a", "lab", "X", {}, { range_from: "range column" }))).toBe("From the page's range column.");
    expect(rangeFromWords(rec("b", "lab", "X", {}, { range_from: "band table", range_band: "Child 6-12 y" }))).toBe("From the page's table of ranges, the row for child 6-12 y.");
    expect(rangeFromWords(rec("c", "lab", "X", {}, {}))).toBeNull();
  });
});
