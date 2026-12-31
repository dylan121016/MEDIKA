// @vitest-environment happy-dom
// Shell: files the server refuses when picked in the Mac app stay listed with its reason.

import { afterEach, describe, expect, it, vi } from "vitest";
import { button, click, fakeServer, member, mount } from "../../test/harness";
import { DropZone } from "../AddRecord";

afterEach(() => {
  vi.unstubAllGlobals();
  delete (window as unknown as { webkit?: unknown }).webkit;
  document.body.innerHTML = "";
});

describe("choosing files in the Mac app", () => {
  it("shows each refused file with the server's reason", async () => {
    fakeServer([member("m_maya", "Maya Rivera", "Me")], () => undefined);
    (window as unknown as { webkit: unknown }).webkit = {
      messageHandlers: {
        medika: {
          postMessage: async () => ({
            paths: ["/Users/x/Desktop/labs.pdf", "/private/var/tmp/scan.pdf"],
            imported: 1,
            refused: [{ path: "/private/var/tmp/scan.pdf", message: "MEDIKA only adds files from your own folders or an external drive or disc." }],
          }),
        },
      },
    };
    const { el } = await mount(<DropZone memberId={null} />);
    await click(button(el, "选择文件"));
    expect(el.textContent).toContain("有 1 个文件未添加");
    expect(el.textContent).toContain("scan.pdf");
    expect(el.textContent).toContain("MEDIKA only adds files from your own folders or an external drive or disc.");
    await click(button(el, "关闭"));
    expect(el.textContent).not.toContain("scan.pdf");
  });
});
