// @vitest-environment happy-dom
// QA P2-14: deleting a conversation hides it at once with an Undo toast; nothing is deleted
// on the server until the toast has gone, and Undo brings it back.

import { afterEach, describe, expect, it, vi } from "vitest";
import { Frame } from "../../app/Frame";
import { parseHash } from "../../lib/router";
import { button, click, fakeServer, member, mount } from "../../test/harness";
import { Ask } from "../Ask";

const convs = [
  { id: "c1", member_id: null, title: "Is my iron back to normal?", created_at: "2026-12-08T10:00:00Z", updated_at: "2026-12-08T10:00:00Z" },
  { id: "c2", member_id: null, title: "What does eGFR mean?", created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z" },
];

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("deleting a conversation", () => {
  it("can be undone, and reaches the server only after the toast", async () => {
    const calls = fakeServer([member("m_maya", "Maya Rivera", "Me")], (c) => {
      if (c.path.startsWith("/api/conversations") && c.method === "GET") return Response.json(convs);
      if (c.path.startsWith("/api/suggestions")) return Response.json([]);
      if (c.method === "DELETE") return new Response(null, { status: 204 });
      return undefined;
    });
    const { el } = await mount(
      <Frame section="ask">
        <Ask route={parseHash("#/ask")} />
      </Frame>,
    );
    expect(el.querySelectorAll(".conv-list li")).toHaveLength(2);
    await click(el.querySelector<HTMLElement>(".conv-list li .conv-delete")!);
    expect(el.querySelectorAll(".conv-list li")).toHaveLength(1);
    expect(document.body.textContent).toContain("Conversation deleted");
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await click(button(document.body, "Undo"));
    expect(el.querySelectorAll(".conv-list li")).toHaveLength(2);
    await new Promise((r) => setTimeout(r, 7300));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false); // undone: never deleted
  }, 12_000);
});
