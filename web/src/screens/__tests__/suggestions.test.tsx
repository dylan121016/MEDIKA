// @vitest-environment happy-dom
// Owner: "idek what i need to check here". A structured download finishes as done; things only
// mentioned in notes are optional suggestions, asked one plain question at a time (L13). A
// structured review with many identical items shows them once; no empty picture frame.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord, Import } from "../../api/types";
import { makeImports, makeRecords } from "../../mocks/data";
import { parseHash } from "../../lib/router";
import { button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { AddRecord, ImportList, suggestionQuestion, usableSuggestion } from "../AddRecord";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

const maya = member("m_maya", "Maya Rivera", "Me");
const imps = makeImports();
const recs = makeRecords();
const of = (id: string) => recs.filter((r) => r.import_id === id);
const kp = imps.find((i) => i.id === "i_kp")!;

function serve(importId: string, preview: boolean) {
  return fakeServer([maya], (c) => {
    if (c.path === "/api/imports" && c.method === "GET") return Response.json(imps);
    if (c.path === `/api/imports/${importId}` && c.method === "GET") return Response.json(imps.find((i) => i.id === importId), { headers: { ETag: '"1"' } });
    if (c.path.startsWith("/api/records?")) return Response.json({ items: of(importId), next_cursor: null });
    if (c.path.endsWith("/info")) return Response.json({ id: "f", name: "f", mime: "application/zip", size: 1, has_preview: preview, has_text: false });
    if (c.path === `/api/imports/${importId}/review`) return Response.json({ ...imps.find((i) => i.id === importId), status: "done" });
    return undefined;
  });
}

describe("mentioned in your notes", () => {
  it("asks one plain question, and never shows a bare document title", () => {
    const wrist = of("i_kp").find((r) => r.title === "Knee joint pain")!;
    expect(suggestionQuestion(wrist)).toBe("2024年3月4日的一条就诊备注提到膝关节疼痛。要把它加到你的病症里吗？");
    expect(suggestionQuestion(of("i_kp").find((r) => r.kind === "medication")!)).toMatch(/要把它加到你的药品里吗？$/);
    expect(usableSuggestion(of("i_kp").find((r) => r.title === "Patient Health Summary")!, kp.label)).toBe(false);
  });

  it("the finished row offers them quietly", async () => {
    serve("i_kp", false);
    const { el } = await mount(<ImportList />);
    const row = [...el.querySelectorAll(".imports > ul > li")].find((li) => li.textContent?.includes("Patient Health Summary"))!;
    expect(row.textContent).toContain("Added 2 conditions, 37 vaccines and 12 visits.");
    expect(row.textContent).not.toContain("Waiting for you to check");
    await click(button(row as HTMLElement, "备注中有 3 项你可能想添加"));
    expect(location.hash).toBe("#/add/review/i_kp");
  });

  it("Add keeps just that one; Skip all skips the rest; nothing is added otherwise", async () => {
    const calls = serve("i_kp", false);
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_kp")} />);
    await settle();
    expect(el.querySelector("h1")!.textContent).toBe("在你的备注中提到");
    expect(el.textContent).toContain("你可以忽略这些。你的记录已经录入。");
    expect(el.querySelectorAll(".sugg-item")).toHaveLength(3);
    expect(el.textContent).not.toContain("mentions patient health summary");
    expect(el.querySelector(".review-doc, .review-picture")).toBeNull();
    expect(el.querySelector("button")?.textContent).not.toBe("修正");
    const wrist = [...el.querySelectorAll<HTMLElement>(".sugg-item")].find((li) => li.textContent?.includes("膝关节疼痛"))!;
    await click(button(wrist, "添加"));
    const reviews = () => calls.filter((c) => c.path === "/api/imports/i_kp/review").map((c) => c.body);
    expect(reviews()[0]).toEqual({ accept: [of("i_kp").find((r) => r.title === "Knee joint pain")!.id], reject: [] });
    expect(wrist.textContent).toContain("已添加。");
    await click(button(el, "全部跳过"));
    const last = reviews().at(-1) as { accept: string[]; reject: string[] };
    expect(last.accept).toEqual([]);
    expect(last.reject).toHaveLength(3); // the two left, and the hidden title-only one
    expect(el.textContent).toContain("完成。你添加的内容已存入记录。");
  });
});

describe("a structured file with many identical items", () => {
  it("shows them once with a count, decided together, with no empty picture frame", async () => {
    const calls = serve("i_dup", false);
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_dup")} />);
    await settle();
    expect(el.querySelector(".review-doc")).toBeNull();
    expect(el.querySelector(".review-layout.is-wide")).not.toBeNull();
    const rows = el.querySelectorAll(".review-list li.review-item");
    expect(rows).toHaveLength(4);
    const iron = [...rows].find((li) => li.textContent?.includes("Iron deficiency anemia")) as HTMLElement;
    expect(iron.textContent).toContain("此文件中出现 20 次");
    await click(button(iron, /Keep/));
    await click(button(el, "保存我的选择"));
    const body = calls.find((c) => c.path === "/api/imports/i_dup/review")!.body as { accept: string[] };
    expect(body.accept).toHaveLength(20);
  });

  it("Leave all out leaves out everything at once", async () => {
    const calls = serve("i_dup", false);
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_dup")} />);
    await settle();
    await click(button(el, "全部排除"));
    const body = calls.find((c) => c.path === "/api/imports/i_dup/review")!.body as { accept: string[]; reject: string[] };
    expect(body.accept).toEqual([]);
    expect(body.reject).toHaveLength(23);
  });

  it("keeps the preview card when there is a picture of the original", async () => {
    serve("i_dup", true);
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_dup")} />);
    await settle();
    expect(el.querySelector(".review-doc")).not.toBeNull();
  });
});
void ({} as HealthRecord as unknown as Import);

describe("importers' L13 contract", () => {
  it("never lists the file's own document or image record as something to check", async () => {
    const doc = { ...of("i_dup")[0]!, id: "doc", kind: "document", title: "Summary of Care from Kaiser" } as HealthRecord;
    fakeServer([maya], (c) => {
      if (c.path === "/api/imports/i_dup" && c.method === "GET") return Response.json(imps.find((i) => i.id === "i_dup"), { headers: { ETag: '"1"' } });
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [doc, ...of("i_dup")], next_cursor: null });
      if (c.path.endsWith("/info")) return Response.json({ id: "f", name: "f", mime: "application/zip", size: 1, has_preview: false, has_text: false });
      return undefined;
    });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_dup")} />);
    await settle();
    expect(el.textContent).not.toContain("Summary of Care from Kaiser");
    expect(el.querySelectorAll(".review-list li.review-item")).toHaveLength(4);
  });

  it("reads the waiting count from counts.suggestions and never adds it to what was added", async () => {
    const { fileWords } = await import("../AddRecord");
    expect(kp.counts.suggestions).toBe(3);
    const two = [{ ...kp, id: "a", batch_id: "b", origin: "x.zip" }, { ...kp, id: "b", batch_id: "b", origin: "x.zip" }] as Import[];
    expect(fileWords(two)).toBe("已添加 4 项病症、74 项疫苗和 24 次就诊。");
  });
});

describe("a finished download (real server shape)", () => {
  it("shows only the suggestions, not records it already added", async () => {
    const added = { ...of("i_dup")[0]!, id: "added1", import_id: "i_kp", title: "腰痛", held: false, detail: {} } as HealthRecord;
    fakeServer([maya], (c) => {
      if (c.path === "/api/imports/i_kp" && c.method === "GET") return Response.json(kp, { headers: { ETag: '"1"' } });
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [added, ...of("i_kp")], next_cursor: null });
      if (c.path.endsWith("/info")) return Response.json({ id: "f", name: "f", mime: "application/zip", size: 1, has_preview: false, has_text: false });
      return undefined;
    });
    const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_kp")} />);
    await settle();
    expect(el.querySelector("h1")!.textContent).toBe("在你的备注中提到");
    expect(el.textContent).not.toContain("腰痛");
    expect(el.querySelectorAll(".sugg-item")).toHaveLength(3);
  });
});

it("keeps equal results on separate dates independent and labels a partial review", async () => {
  const review = imps.find((i) => i.id === "i_dup")!;
  let more = true;
  const result = (date: string, row: number) => ({
    id: "lab-" + row, member_id: maya.id, import_id: review.id, source: "text", title: "铁蛋白",
    kind: "lab", occurred_at: date, value_num: 22, unit: "ng/mL", detail: { csv_row: row }, held: true,
  });
  const calls = fakeServer([maya], (c) => {
    if (c.path.startsWith("/api/records?")) {
      return Response.json(more
        ? { items: [result("2026-01-04", 4), result("2025-01-04", 3)], next_cursor: "more" }
        : { items: [result("2024-01-04", 2)], next_cursor: null });
    }
    if (c.path === "/api/imports/i_dup/review") {
      more = false;
      return Response.json({ ...review, status: "needs_review" });
    }
    if (c.path === "/api/imports/i_dup") return Response.json(review);
    if (c.path.endsWith("/info")) return Response.json({ has_preview: false });
    return undefined;
  });
  const { el } = await mount(<AddRecord route={parseHash("#/add/review/i_dup")} />);
  const rows = el.querySelectorAll(".review-item");
  expect(rows).toHaveLength(2);
  expect(el.textContent).not.toContain("全部保留");
  await click(button(rows[0]!, "排除"));
  await click(button(el, "保留此组"));
  expect(calls.find((c) => c.path === "/api/imports/i_dup/review")!.body)
    .toMatchObject({ accept: ["lab-3"], reject: ["lab-4"] });
  expect(el.textContent).toContain("第 2 行");
  expect(el.textContent).not.toContain("第 3 行");
  expect(button(el, "全部保留")).toBeDefined();
});

describe("private Mac sources", () => {
  it("sends only the chosen profile to a supported native sheet", async () => {
    serve("i_kp", false);
    const postMessage = vi.fn(async () => ({}));
    vi.stubGlobal("webkit", { messageHandlers: { medika: { postMessage } } });
    vi.stubGlobal("medikaShell", { reportFolder: true, receiveHealth: true });
    const { el } = await mount(<AddRecord route={parseHash("#/add?member=m_maya")} />);
    expect(el.textContent).toContain("私人连接，用于 Maya Rivera");
    await click(button(el, "查看文件夹"));
    expect(postMessage).toHaveBeenCalledWith({ type: "reportFolder", member_id: "m_maya" });
    await click(button(el, "从 iPhone 接收"));
    expect(postMessage).toHaveBeenCalledWith({ type: "receiveHealth", member_id: "m_maya" });
  });

  it("does not offer unsupported actions in a browser", async () => {
    serve("i_kp", false);
    const { el } = await mount(<AddRecord route={parseHash("#/add")} />);
    expect(el.textContent).not.toContain("查看文件夹");
    expect(el.textContent).not.toContain("从 iPhone 接收");
  });

  it("requires a deliberate profile choice for multiple people and blocks locked targets", async () => {
    const other = { ...member("m_b", "Bea"), locked: true, unlocked: false };
    fakeServer([maya, other], (c) => c.path === "/api/imports" ? Response.json([]) : undefined);
    const postMessage = vi.fn(async () => ({}));
    vi.stubGlobal("webkit", { messageHandlers: { medika: { postMessage } } });
    vi.stubGlobal("medikaShell", { reportFolder: true });
    const { el } = await mount(<AddRecord route={parseHash("#/add")} />);
    expect(button(el, "查看文件夹").disabled).toBe(true);
    expect(el.textContent).not.toContain("从 iPhone 接收");
    const select = el.querySelector<HTMLSelectElement>("#drop-who")!;
    select.value = "m_b";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await settle();
    expect(button(el, "查看文件夹").disabled).toBe(true);
    expect(el.textContent).toContain("解锁 Bea");
    expect(postMessage).not.toHaveBeenCalledWith(expect.objectContaining({ type: "reportFolder" }));
  });
});
