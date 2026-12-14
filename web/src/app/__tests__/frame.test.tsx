// @vitest-environment happy-dom
// L9: Haven never starts a download by itself. Opening the app (mounting the frame, with
// optional extras missing and Haven ready) must not POST to any download endpoint.

import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelStatus, Status } from "../../api/types";
import { Frame } from "../Frame";
import { AppProvider } from "../state";

const status: Status = {
  app: "haven",
  version: "test",
  consent_accepted: true,
  onboarding_done: true,
  vault: { members: 1, records: 0 } as unknown as Status["vault"],
  ready: true,
  memory_gb: 64,
};

const models: ModelStatus[] = [
  { role: "doctor", id: "main", name: "Main", size_gb: 52, state: "ready", progress: 1, message: null, recommended: true, optional_followup: false, skipped: false },
  { role: "doctor", id: "lighter", name: "Lighter", size_gb: 28, state: "missing", progress: 0.4, message: null, recommended: false, optional_followup: true, skipped: false },
  { role: "clerk", id: "reader", name: "Reader", size_gb: 33, state: "missing", progress: 0, message: null, recommended: false, optional_followup: true, skipped: false },
];

function answer(url: string): Response {
  if (url.includes("/api/models/events")) return new Response(new ReadableStream({ start() {} }), { headers: { "Content-Type": "text/event-stream" } });
  if (url.endsWith("/api/models")) return Response.json(models);
  if (url.includes("/api/members")) return Response.json([]);
  if (url.includes("/api/settings")) return Response.json({ emergency_number: "911", country: "US", appearance: "system", second_look: true, keep_loaded_minutes: 30, doctor_model: null, units: "us" });
  if (url.includes("/api/status")) return Response.json(status);
  if (url.includes("/api/models/followups/start")) return Response.json([], { status: 202 });
  return Response.json(null);
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

async function mount() {
  const calls: { method: string; url: string; body?: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ method: (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase(), url, body });
      return answer(url);
    }),
  );
  const el = document.createElement("div");
  document.body.append(el);
  const root = createRoot(el);
  await act(async () => {
    root.render(
      <AppProvider initialStatus={status}>
        <Frame section="today">
          <p>Today</p>
        </Frame>
      </AppProvider>,
    );
  });
  await settle();
  return { calls, el, root };
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const downloadsIn = (calls: { method: string; url: string; body?: unknown }[]) =>
  calls.filter((c) => c.method !== "GET" && /\/api\/models\/(followups\/start|[^/]+\/download)/.test(c.url));

describe("opening the app", () => {
  it("never starts a download by itself", async () => {
    const { calls, el, root } = await mount();
    // The frame did load the model list, so it knew the extras were missing...
    expect(calls.some((c) => c.method === "GET" && c.url.endsWith("/api/models"))).toBe(true);
    // ...and offered them, but downloaded nothing.
    expect(el.textContent).toContain("A stronger document reader, 33 GB. Optional.");
    expect(downloadsIn(calls)).toEqual([]);
    act(() => root.unmount());
  });

  it("'Not now' hides the offer and downloads nothing", async () => {
    localStorage.clear();
    const { calls, el, root } = await mount();
    const later = [...el.querySelectorAll("button")].find((b) => b.textContent === "Not now")!;
    await act(async () => later.click());
    await settle();
    expect(el.textContent).not.toContain("Optional.");
    expect(downloadsIn(calls)).toEqual([]);
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url.split("/").pop())).toEqual(["lighter", "reader"]);
    act(() => root.unmount());
  });

  it("downloads only the extras offered, and only on the click", async () => {
    localStorage.clear();
    const { calls, el, root } = await mount();
    expect(downloadsIn(calls)).toEqual([]);
    const go = [...el.querySelectorAll("button")].find((b) => b.textContent === "Resume")!;
    await act(async () => go.click());
    await settle();
    const started = downloadsIn(calls);
    expect(started.map((c) => [c.method, new URL(c.url, "http://x").pathname, c.body])).toEqual([
      ["POST", "/api/models/followups/start", { ids: ["lighter", "reader"] }],
    ]);
    act(() => root.unmount());
  });

  it("offers only the lighter version when the reader is on disk but not an extra, and nothing once it is skipped", async () => {
    const l11 = [
      models[0]!,
      { ...models[1]!, label: "Lighter version", progress: 0 },
      { ...models[2]!, state: "ready" as const, optional_followup: false, label: "Separate document reader" },
    ];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      return url.endsWith("/api/models") ? Response.json(l11) : answer(url);
    }));
    localStorage.clear();
    const el = document.createElement("div");
    document.body.append(el);
    const root = createRoot(el);
    await act(async () => {
      root.render(
        <AppProvider initialStatus={status}>
          <Frame section="today"><p>Today</p></Frame>
        </AppProvider>,
      );
    });
    await settle();
    const card = el.querySelector(".sidebar-extras");
    expect(card?.textContent).toContain("A lighter version for when memory is tight, 28 GB. Optional.");
    expect(card?.textContent).not.toMatch(/reader/i);
    expect(card?.querySelector("button")?.textContent).toBe("Download");
    act(() => root.unmount());

    // After "Not now" (server: skipped), a fresh launch shows no card.
    const skipped = l11.map((m) => (m.id === "lighter" ? { ...m, skipped: true } : m));
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      return url.endsWith("/api/models") ? Response.json(skipped) : answer(url);
    }));
    localStorage.clear();
    const el2 = document.createElement("div");
    document.body.append(el2);
    const root2 = createRoot(el2);
    await act(async () => {
      root2.render(
        <AppProvider initialStatus={status}>
          <Frame section="today"><p>Today</p></Frame>
        </AppProvider>,
      );
    });
    await settle();
    expect(el2.querySelector(".sidebar-extras")).toBeNull();
    act(() => root2.unmount());
  });
});
