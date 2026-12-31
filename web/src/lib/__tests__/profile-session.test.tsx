// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { keepProfilesOpen, lockProtectedProfiles, useProfileSession } from "../profileSession";
import { usePrivacyVersion } from "../privacy";
import { askMedika, useRoute } from "../router";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

function Gate() {
  const version = usePrivacyVersion();
  return <Probe key={version} unlocked={version === 0} />;
}

function Probe({ unlocked }: { unlocked: boolean }) {
  const state = useProfileSession(unlocked, 1);
  const route = useRoute();
  return <p>{state}|{route.question?.text}</p>;
}

async function start() {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const el = document.createElement("div");
  document.body.append(el);
  const root = createRoot(el);
  await act(async () => { root.render(<Gate />); });
  return { el, stop: () => act(async () => root.unmount()) };
}

it("checks at 30 seconds, ignores passive events and clears the in-window question on expiry", async () => {
  // Start on Ask. The question handoff has no navigation or history entry.
  window.location.hash = "#/ask?member=m1";
  await new Promise(resolve => setTimeout(resolve, 0));
  vi.useFakeTimers();
  const initial = Date.now();
  const check = vi.spyOn(api, "profileSession").mockImplementation(async () => ({
    generation: Date.now() - initial < 60_000 ? 1 : 2,
    remaining_ms: Math.max(0, initial + 60_000 - Date.now()),
  }));
  const { el, stop } = await start();
  try {
    await act(async () => { askMedika("m1", "private question", ["lab-1"]); });
    expect(el.textContent).toBe("open|private question");
    expect(location.hash).not.toContain("private");
    expect(location.hash).not.toContain("lab-1");
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(el.textContent).toMatch(/^expiring/);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    expect(check.mock.calls.every(([k]) => k === "check")).toBe(true);
    await act(async () => { await vi.advanceTimersByTimeAsync(30_100); });
    expect(el.textContent).toBe("closed|");
  } finally {
    await stop();
  }
});

it("never uncovers private screens if the lock request fails or older activity resolves later", async () => {
  let resolve!: (data: { generation: number; remaining_ms: number }) => void;
  const outstanding = new Promise<{ generation: number; remaining_ms: number }>((done) => { resolve = done; });
  const check = vi.spyOn(api, "profileSession")
    .mockResolvedValueOnce({ generation: 1, remaining_ms: 30_000 })
    .mockReturnValueOnce(outstanding)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue({ generation: 2, remaining_ms: 0 });
  const { el, stop } = await start();
  try {
    await act(async () => { keepProfilesOpen(); });
    await act(async () => { lockProtectedProfiles(); });
    expect(el.textContent).toBe("retry|");
    expect(document.documentElement.dataset.protect).toBe("true");
    await act(async () => { resolve({ generation: 1, remaining_ms: 60_000 }); });
    expect(el.textContent).toBe("retry|");
    await act(async () => { lockProtectedProfiles(); });
    expect(el.textContent).toBe("closed|");
    expect(document.documentElement.dataset.protect).toBeUndefined();
    expect(check.mock.calls.map(([mode]) => mode)).toEqual(["check", "activity", "lock", "lock", "check"]);
  } finally {
    await stop();
  }
});
