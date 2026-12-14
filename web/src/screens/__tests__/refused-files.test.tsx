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
        haven: {
          postMessage: async () => ({
            paths: ["/Users/x/Desktop/labs.pdf", "/private/var/tmp/scan.pdf"],
            imported: 1,
            refused: [{ path: "/private/var/tmp/scan.pdf", message: "Haven only adds files from your own folders or an external drive or disc." }],
          }),
        },
      },
    };
    const { el } = await mount(<DropZone memberId={null} />);
    await click(button(el, "Choose files"));
    expect(el.textContent).toContain("1 file was not added");
    expect(el.textContent).toContain("scan.pdf");
    expect(el.textContent).toContain("Haven only adds files from your own folders or an external drive or disc.");
    await click(button(el, "Dismiss"));
    expect(el.textContent).not.toContain("scan.pdf");
  });
});
