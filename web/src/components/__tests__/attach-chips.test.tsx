// @vitest-environment happy-dom
// QA pass 4: a file added in chat says where it really is: reading, read but not yet
// checked (and opens the review), or added.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { Import } from "../../api/types";
import { fakeServer, mount } from "../../test/harness";
import { AttachmentChips, attachmentWords, chipFromImport, type ChatAttachment } from "../Attach";

const base: ChatAttachment = { key: "k", kind: "record", name: "lab_report.pdf", url: null, file_id: null, import_id: "i1", state: "ready", member: "王秀兰的" };
const imp = (over: Partial<Import>) => ({ id: "i1", source: "pdf", status: "done", progress: 1, counts: {}, already_had: {}, created_at: "", ...over }) as Import;
const chip = (over: Partial<Import>) => ({ ...base, ...chipFromImport(imp(over)) });

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("chat file chips", () => {
  it("tell the truth about the import", () => {
    expect(attachmentWords(chip({ status: "reading" }))).toBe("正在读取lab_report.pdf…");
    expect(attachmentWords(chip({ status: "needs_review", needs: "review" }))).toBe("lab_report.pdf：已读取，尚未核对，打开以核对");
    expect(attachmentWords(chip({ status: "done" }))).toBe("已将lab_report.pdf添加到王秀兰的记录");
    expect(attachmentWords(chip({ status: "failed", message: "此文件为空。" }))).toBe("lab_report.pdf 未添加。此文件为空。");
  });

  it("an unchecked one opens its review", async () => {
    fakeServer([], () => undefined);
    const { el } = await mount(<AttachmentChips items={[chip({ status: "needs_review", needs: "review" })]} />);
    expect(el.querySelector("a")?.getAttribute("href")).toBe("#/add/review/i1");
  });
});
