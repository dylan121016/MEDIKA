// @vitest-environment happy-dom
// ⌘N (keyboard or the Mac app's menu) opens the sidebar add menu, focused on its first item.

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer, member, mount, settle } from "../../test/harness";
import { Frame } from "../Frame";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("⌘N", () => {
  it("opens the add menu from the keyboard, focused on its first item", async () => {
    fakeServer([member("m_maya", "Maya Rivera", "Me")], () => undefined);
    const { el } = await mount(<Frame section="health"><p>Health</p></Frame>);
    expect(el.querySelector("[role=menu]")).toBeNull();
    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "n", metaKey: true, bubbles: true }));
    });
    await settle(50);
    const first = el.querySelector<HTMLElement>("[role=menuitem]");
    expect(first?.textContent).toContain("Add files");
    expect(document.activeElement).toBe(first);
    expect(window.location.hash).not.toContain("/add");
  });

  it("opens it from the Mac app's menu command too", async () => {
    fakeServer([member("m_maya", "Maya Rivera", "Me")], () => undefined);
    const { el } = await mount(<Frame section="today"><p>Today</p></Frame>);
    await act(async () => {
      window.dispatchEvent(new CustomEvent("haven:command", { detail: { command: "add-record" }, cancelable: true }));
    });
    await settle(50);
    expect(document.activeElement).toBe(el.querySelector("[role=menuitem]"));
  });
});
