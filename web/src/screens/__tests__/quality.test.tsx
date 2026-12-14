// @vitest-environment happy-dom
// L9/L10: choosing a quality level that is not on this Mac asks first ("This downloads
// 51.7 GB.") and starts nothing until "Download". Names and notes come from the server.

import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Status } from "../../api/types";
import { AppProvider } from "../../app/state";
import type { Extra } from "../../lib/extras";
import { parseHash } from "../../lib/router";
import { SettingsScreen } from "../Settings";

const status: Status = {
  app: "haven",
  version: "test",
  consent_accepted: true,
  onboarding_done: true,
  vault: { members: 1, records: 0 } as unknown as Status["vault"],
  ready: true,
  memory_gb: 64,
};

const NOTE = "Largest version. Needs almost all of a 64 GB Mac's memory; no more accurate in our tests.";
const models: Extra[] = [
  { role: "doctor", id: "q8", name: "Main Q8", label: "Higher", note: null, size_gb: 27.7, state: "ready", progress: 1, message: null, recommended: true, optional_followup: false, skipped: false },
  { role: "doctor", id: "bf16", name: "Main BF16", label: "Largest version", note: NOTE, size_gb: 51.7, state: "missing", progress: 0, message: null, recommended: false, optional_followup: false, skipped: false },
];

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("Quality chooser", () => {
  it("asks before downloading a level, with the server's wording", async () => {
    const calls: { method: string; url: string }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
        calls.push({ method: (init?.method ?? "GET").toUpperCase(), url });
        if (url.includes("/api/models/events")) return new Response(new ReadableStream({ start() {} }));
        if (url.endsWith("/api/models")) return Response.json(models);
        if (url.includes("/download")) return Response.json(models[1], { status: 202 });
        if (url.includes("/api/settings")) return Response.json({ emergency_number: "911", country: "US", appearance: "system", second_look: true, keep_loaded_minutes: 30, doctor_model: null, units: "us" });
        if (url.includes("/api/members")) return Response.json([]);
        return Response.json(null);
      }),
    );
    const el = document.createElement("div");
    document.body.append(el);
    const root = createRoot(el);
    await act(async () => {
      root.render(
        <AppProvider initialStatus={status}>
          <SettingsScreen route={parseHash("#/settings/advanced")} />
        </AppProvider>,
      );
    });
    await act(async () => { await new Promise((r) => setTimeout(r, 200)); });

    expect(el.textContent).toContain(NOTE);
    const level = [...el.querySelectorAll<HTMLButtonElement>("button[role=radio]")].find((b) => b.textContent?.includes("Largest version"))!;
    await act(async () => level.click());
    expect(el.textContent).toContain("This downloads 51.7 GB.");
    const isDownload = (c: { method: string; url: string }) => c.method === "POST" && /\/download|followups\/start/.test(c.url);
    expect(calls.filter(isDownload)).toEqual([]);

    const cancel = [...el.querySelectorAll("button")].find((b) => b.textContent === "Cancel")!;
    await act(async () => cancel.click());
    expect(el.textContent).not.toContain("This downloads");
    expect(calls.filter(isDownload)).toEqual([]);

    await act(async () => level.click());
    const go = [...el.querySelectorAll(".quality-confirm button")].find((b) => b.textContent?.includes("Download"))!;
    await act(async () => (go as HTMLButtonElement).click());
    expect(calls.filter(isDownload).map((c) => c.url)).toEqual(["/api/models/bf16/download"]);
    act(() => root.unmount());
  });
});
