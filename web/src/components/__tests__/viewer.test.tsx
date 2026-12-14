// @vitest-environment happy-dom
// QA pass 5: the document viewer says whose it is, when, and what it says, with the text Haven
// read beside the picture.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord } from "../../api/types";
import { fakeServer, member, mount } from "../../test/harness";
import { DocumentViewer } from "../Panel";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const rec = { id: "r1", member_id: "m_rosa", kind: "document", title: "Discharge summary", occurred_at: "2025-11-02", summary: "Fall at home, no fracture. Medicines unchanged.", detail: {}, source: "pdf", reviewed: true, created_at: "", updated_at: "" } as unknown as HealthRecord;

describe("the document viewer", () => {
  it("shows whose, when, the first line, and the text", async () => {
    fakeServer([member("m_rosa", "Rosa Delgado", "Mother")], (c) => {
      if (c.path === "/api/files/f1/info") return Response.json({ id: "f1", sha256: "x", kind: "pdf", has_preview: true, has_text: true, created_at: "" });
      if (c.path === "/api/files/f1/text") return Response.json({ text: "Lakeside Community Hospital\nReason for stay: fall at home." });
      return undefined;
    });
    const { el } = await mount(<DocumentViewer fileId="f1" name="Discharge summary" record={rec} onClose={() => {}} />);
    expect(el.querySelector(".viewer-about")?.textContent).toBe("Rosa Delgado, November 2, 2025, Fall at home, no fracture.");
    expect(el.querySelector(".viewer-text")?.textContent).toContain("Reason for stay: fall at home.");
  });

  it("shows the picture alone when there is no text", async () => {
    fakeServer([], (c) => (c.path === "/api/files/f2/info" ? Response.json({ id: "f2", sha256: "x", kind: "image", has_preview: true, has_text: false, created_at: "" }) : undefined));
    const { el } = await mount(<DocumentViewer fileId="f2" name="X-ray" onClose={() => {}} />);
    expect(el.querySelector(".viewer-text")).toBeNull();
  });
});
