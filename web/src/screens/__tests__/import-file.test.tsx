// @vitest-environment happy-dom
// Owner feedback: one dropped portal zip (37 summaries) showed 37 near-identical rows. One row
// per dropped file, with one sentence, one Check them, one Remove, and the documents folded away.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Import } from "../../api/types";
import { makeSummaryZip } from "../../mocks/data";
import { button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { ImportList, countWords, fileWords, groupImports } from "../AddRecord";

const maya = member("m_maya", "Maya Rivera", "Me");
const zip = () => makeSummaryZip().map((i) => ({ ...i, created_at: new Date().toISOString() }));
const loose: Import = { id: "solo", member_id: "m_maya", source: "pdf", label: "Quest results", status: "done", progress: 1, counts: { labs: 12 }, already_had: {}, message: "Added 12 lab results.", created_at: new Date().toISOString() } as Import;

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

describe("one row per dropped file", () => {
  it("groups the documents of one dropped file, and leaves single files alone", () => {
    const entries = groupImports([...zip(), loose]);
    expect(entries).toHaveLength(2);
    expect(entries[0]).toMatchObject({ kind: "file", name: "HealthSummary_Mar_14_2026.zip" });
    expect(entries[0]!.kind === "file" && entries[0]!.items).toHaveLength(37);
    expect(entries[1]).toMatchObject({ kind: "one", imp: { id: "solo" } });
    // Loose files dropped together (no origin) stay separate rows.
    const two = [{ ...loose, id: "a", batch_id: "b1" }, { ...loose, id: "b", batch_id: "b1" }];
    expect(groupImports(two).map((e) => e.kind)).toEqual(["one", "one"]);
  });

  it("says what the whole file added, once, and only what was there before as already in Haven", () => {
    expect(countWords({ labs: 140, conditions: 2, immunizations: 37, visits: 12, notes: 5 })).toBe("140 lab results, 2 conditions, 37 vaccines, 12 visits and 5 notes");
    expect(fileWords(zip())).toBe("Added 140 lab results, 2 conditions, 37 vaccines, 12 visits and 5 notes. 1 condition was already in Haven. 1 document has items to check.");
    const reading = zip().map((i, n) => (n >= 12 ? { ...i, status: "reading" as const } : i));
    expect(fileWords(reading)).toBe("Reading 13 of 37…");
    // Documents are not news, and a download that only repeated itself says so.
    const copies = zip().map((i) => ({ ...i, counts: { documents: 1 }, already_had: {}, status: "done" as const, needs: null }));
    expect(fileWords(copies)).toBe("Nothing new: everything was already in this download.");
  });

  it("shows one row with one Check them, one Remove, and the 37 documents folded away", async () => {
    const calls = fakeServer([maya], (c) => {
      if (c.path === "/api/imports" && c.method === "GET") return Response.json([...zip(), loose]);
      if (c.method === "DELETE") return new Response(null, { status: 204 });
      return undefined;
    });
    const { el } = await mount(<ImportList />);
    const rows = el.querySelectorAll(".imports > ul > li");
    expect(rows).toHaveLength(2);
    const file = el.querySelector(".import-file")!;
    expect(file.textContent).toContain("HealthSummary_Mar_14_2026.zip");
    expect(file.textContent).toContain("37 documents from Riverbend Health");
    expect(file.textContent).not.toContain("already in Haven from the health summary");
    expect(file.querySelector("details")!.open).toBe(false);
    expect(file.querySelectorAll("details li.import-item")).toHaveLength(37);
    expect(file.querySelector("summary")!.textContent).toBe("Show the 37 documents");
    expect(file.querySelector("details li.import-item")!.textContent).toContain("Health summary, 1 of 37");
    expect(file.querySelector("details")!.textContent).not.toContain("From HealthSummary");
    // One Check them, opening the document that waits.
    await click(button(file as HTMLElement, "Check them"));
    expect(location.hash).toBe("#/add/review/i_xdm_05");
    // One Remove for everything the file added, confirmed once.
    const remove = [...file.querySelectorAll<HTMLButtonElement>(".import-manage.is-quiet button")].find((b) => b.textContent === "Remove this import" && b.closest(".import-file > .import-main > .import-manage"))!;
    await click(remove);
    expect(file.textContent).toContain("Remove HealthSummary_Mar_14_2026.zip and the 197 records it added?");
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await click(button(file as HTMLElement, "Remove"));
    await settle();
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(37);
  });
});
