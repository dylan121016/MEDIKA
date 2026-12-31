// Test helpers: a fake server for fetch, and mounting a screen inside the app's state.

import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { onTestFinished, vi } from "vitest";
import type { Member, Status } from "../api/types";
import { AppProvider } from "../app/state";
import { translate } from "../lib/i18n";
import { zhRegExp } from "./zhRegex";

export interface Call {
  method: string;
  path: string;
  body?: unknown;
}

export const STATUS: Status = {
  app: "medika", version: "test", consent_accepted: true, onboarding_done: true,
  vault: { encrypted: true, key_store: "keychain", filevault: null }, ready: true, memory_gb: 64,
};

export const member = (id: string, name: string, relation: string | null = null): Member =>
  ({ id, name, relation, birth_date: null, sex: null, color: "sage", locked: false, unlocked: false } as unknown as Member);

type Handler = (c: Call) => Response | undefined;

/** Stub fetch: `routes` answer first; then the app's background calls get harmless answers. */
export function fakeServer(members: Member[], routes: Handler): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const u = new URL(url, "http://medika.test");
      const c: Call = { method: (init?.method ?? "GET").toUpperCase(), path: u.pathname + u.search, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
      calls.push(c);
      const r = routes(c);
      if (r) return r;
      if (u.pathname.endsWith("/events")) return new Response(new ReadableStream({ start() {} }));
      if (u.pathname === "/api/profile-session") return Response.json({ generation: 0, remaining_ms: 0 });
      if (u.pathname === "/api/members") return Response.json(members);
      if (u.pathname === "/api/models") return Response.json([]);
      if (u.pathname === "/api/settings") return Response.json({ emergency_number: "911", country: "US", appearance: "system", second_look: true, keep_loaded_minutes: 30, doctor_model: null, units: "us" });
      return Response.json(null);
    }),
  );
  return calls;
}

export async function mount(ui: ReactNode, status: Status = STATUS): Promise<{ el: HTMLElement; root: Root }> {
  const el = document.createElement("div");
  document.body.append(el);
  const root = createRoot(el);
  // Removing the host element alone leaves polling and event listeners alive.
  onTestFinished(() => {
    act(() => root.unmount());
    el.remove();
  });
  await act(async () => {
    root.render(<AppProvider initialStatus={status}>{ui}</AppProvider>);
  });
  await settle();
  return { el, root };
}

export const settle = (ms = 150) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

export function button(root: ParentNode, text: string | RegExp): HTMLButtonElement {
  const altRe = text instanceof RegExp ? zhRegExp(text) : null;
  const altStr = typeof text === "string" ? translate(text) : null;
  const b = [...root.querySelectorAll<HTMLButtonElement>("button")].find((x) => {
    const t = x.textContent?.trim() ?? "";
    if (typeof text === "string") return t === text || (altStr !== null && t === altStr);
    return text.test(t) || (altRe !== null && altRe.test(t));
  });
  if (!b) throw new Error(`No button "${text}" in: ${[...root.querySelectorAll("button")].map((x) => x.textContent?.trim()).join(" | ")}`);
  return b;
}

export async function click(b: HTMLElement) {
  await act(async () => b.click());
  await settle(50);
}

export async function choose(sel: HTMLSelectElement, value: string) {
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!;
    set.call(sel, value);
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

export async function type(input: HTMLInputElement | HTMLTextAreaElement, value: string) {
  await act(async () => {
    const proto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
