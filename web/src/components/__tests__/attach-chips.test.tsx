// @vitest-environment happy-dom
// QA pass 4: a file added in chat says where it really is: reading, read but not yet
// checked (and opens the review), or added.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { Import } from "../../api/types";
import { fakeServer, mount } from "../../test/harness";
import { AttachmentChips, attachmentWords, chipFromImport, type ChatAttachment } from "../Attach";

const base: ChatAttachment = { key: "k", kind: "record", name: "lab_report.pdf", url: null, file_id: null, import_id: "i1", state: "ready", member: "Rosa's" };
const imp = (over: Partial<Import>) => ({ id: "i1", source: "pdf", status: "done", progress: 1, counts: {}, already_had: {}, created_at: "", ...over }) as Import;
const chip = (over: Partial<Import>) => ({ ...base, ...chipFromImport(imp(over)) });

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("chat file chips", () => {
  it("tell the truth about the import", () => {
    expect(attachmentWords(chip({ status: "reading" }))).toBe("Reading lab_report.pdf…");
    expect(attachmentWords(chip({ status: "needs_review", needs: "review" }))).toBe("lab_report.pdf: read. Not yet checked: open to check");
    expect(attachmentWords(chip({ status: "done" }))).toBe("Added lab_report.pdf to Rosa's records");
    expect(attachmentWords(chip({ status: "failed", message: "This file is empty." }))).toBe("lab_report.pdf was not added. This file is empty.");
  });

  it("an unchecked one opens its review", async () => {
    fakeServer([], () => undefined);
    const { el } = await mount(<AttachmentChips items={[chip({ status: "needs_review", needs: "review" })]} />);
    expect(el.querySelector("a")?.getAttribute("href")).toBe("#/add/review/i1");
  });
});
