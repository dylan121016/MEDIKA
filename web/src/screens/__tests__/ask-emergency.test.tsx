// @vitest-environment happy-dom
// QA P1: the emergency card always shows. For a locked profile (card, then the locked note
// beneath), and again whenever a saved conversation is opened, with or without an answer.

import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Emergency, Member, Message, Status } from "../../api/types";
import { AppProvider } from "../../app/state";
import { parseHash } from "../../lib/router";
import { Ask, fromSaved } from "../Ask";

const CARD: Emergency = { level: "emergency", headline: "This could be an emergency.", steps: ["Call 911 now."], call: "911", rule: "breathing" };
const URGENT: Emergency = { level: "urgent", headline: "Get care today.", steps: ["Call the doctor."], call: "911", rule: null };

const msg = (over: Partial<Message>): Message => ({
  id: Math.random().toString(36).slice(2), conversation_id: "c1", role: "user", content: "", attachments: [], sources: [], import_ids: [], created_at: "2026-12-08T10:00:00Z", ...over,
});

describe("saved conversations", () => {
  it("show a card-only answer (older vault) as the card alone", () => {
    const turns = fromSaved([msg({ content: "lips going blue" }), msg({ role: "assistant", content: "", emergency: CARD })]);
    expect(turns).toHaveLength(1);
    expect(turns[0]!.answer.emergency).toEqual(CARD);
    expect(turns[0]!.answer.text).toBe("");
  });

  it("show the card from the user message when there is no answer", () => {
    const turns = fromSaved([msg({ content: "he is not breathing", emergency: CARD })]);
    expect(turns).toHaveLength(1);
    expect(turns[0]!.answer.emergency).toEqual(CARD);
  });

  it("keep the card when the answer has none, and never step down to urgent", () => {
    const t1 = fromSaved([msg({ content: "not breathing", emergency: CARD }), msg({ role: "assistant", content: "Call now." })]);
    expect(t1).toHaveLength(1);
    expect(t1[0]!.answer.emergency).toEqual(CARD);
    expect(t1[0]!.answer.text).toBe("Call now.");
    const t2 = fromSaved([msg({ content: "x", emergency: CARD }), msg({ role: "assistant", content: "y", emergency: URGENT })]);
    expect(t2[0]!.answer.emergency).toEqual(CARD);
  });
});

const status: Status = {
  app: "haven", version: "test", consent_accepted: true, onboarding_done: true,
  vault: { members: 1, records: 0 } as unknown as Status["vault"], ready: false, memory_gb: 16,
};
const leo: Member = { id: "m_leo", name: "Leo Rivera", relation: "Son", birth_date: null, sex: null, color: "sage", locked: true, unlocked: false } as unknown as Member;

function sse(events: [string, unknown][]): Response {
  const body = events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("asking about a locked profile", () => {
  it("shows the emergency card, then the locked note with Unlock", async () => {
    const created: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      if (url.includes("/events")) return new Response(new ReadableStream({ start() {} }));
      if (method === "POST" && url.endsWith("/api/conversations")) {
        created.push(body);
        if (body?.member_id) return Response.json({ error: { code: "locked", message: "Leo Rivera's profile is locked. Enter the passcode to open it." } }, { status: 423 });
        return Response.json({ id: "c_new", member_id: null, title: null, created_at: "", updated_at: "" }, { status: 201 });
      }
      if (method === "POST" && url.includes("/messages"))
        return sse([["emergency", CARD], ["error", { code: "locked", message: "Leo Rivera's profile is locked. Enter the passcode to open it." }]]);
      if (url.includes("/api/members")) return Response.json([leo]);
      if (url.includes("/api/conversations/c_new")) return Response.json({ conversation: { id: "c_new", member_id: null, title: null, created_at: "", updated_at: "" }, messages: [] });
      if (url.includes("/api/conversations")) return Response.json([]);
      if (url.endsWith("/api/models")) return Response.json([]);
      if (url.includes("/api/settings")) return Response.json({ emergency_number: "911", country: "US", appearance: "system", second_look: true, keep_loaded_minutes: 30, doctor_model: null, units: "us" });
      return Response.json(null);
    }));
    const el = document.createElement("div");
    document.body.append(el);
    const root = createRoot(el);
    await act(async () => {
      root.render(
        <AppProvider initialStatus={status}>
          <Ask route={{ ...parseHash("#/ask?member=m_leo"), question: { text: "he is not breathing", send: true, labIds: [] } }} />
        </AppProvider>,
      );
    });
    await act(async () => { await new Promise((r) => setTimeout(r, 300)); });

    expect(created).toEqual([{ member_id: "m_leo" }, { member_id: null }]);
    const card = el.querySelector(".emergency");
    expect(card?.textContent).toContain("This could be an emergency.");
    expect(el.textContent).toContain("profile is locked");
    expect([...el.querySelectorAll("button")].some((b) => b.textContent === "Unlock")).toBe(true);
    // The card comes before the locked note.
    const note = [...el.querySelectorAll(".notice, [role=status], div")].find((d) => d.textContent?.startsWith("Leo Rivera's profile is locked"));
    if (card && note) expect(card.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    act(() => root.unmount());
  });
});
