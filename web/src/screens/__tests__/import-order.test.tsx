// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { Import } from "../../api/types";
import { useImports } from "../AddRecord";

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function pending<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

const reading = { id: "abc", status: "reading" } as Import;
const ready = { id: "abc", status: "needs_review", needs: "review" } as Import;

function Rows() {
  const { list, reload } = useImports(500);
  return <button onClick={reload}>{list?.map((i) => i.status).join(" ") ?? "loading"}</button>;
}

it("does not replace newer event data with an older list or poll response", async () => {
  vi.useFakeTimers();
  const event = pending<Import>(), poll = pending<Import>(), refresh = pending<Import[]>();
  const lists = vi.spyOn(api, "imports").mockResolvedValueOnce([reading]).mockReturnValueOnce(refresh.promise);
  const row = vi.spyOn(api, "import").mockReturnValue(poll.promise);
  vi.spyOn(api, "importEvents").mockImplementation(async function* (signal) {
    yield { event: "import" as const, data: await event.promise };
    await new Promise((resolve) => signal?.addEventListener("abort", resolve));
  });
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<Rows />));
  expect(el.textContent).toBe("reading");
  await act(async () => vi.advanceTimersByTimeAsync(600).then(() => {}));
  expect(row).toHaveBeenCalledTimes(1);
  await act(async () => event.resolve(ready));
  expect(el.textContent).toBe("needs_review");
  expect(lists).toHaveBeenCalledTimes(2);
  await act(async () => {
    poll.resolve(reading);
    refresh.resolve([reading]);
  });
  expect(el.textContent).toBe("needs_review");
  await act(async () => root.unmount());
  expect(row.mock.calls[0]?.[1]?.aborted).toBe(true);
  expect(lists.mock.calls[1]?.[0]?.aborted).toBe(true);
});

it("keeps a removed import gone if a slower refresh returns late", async () => {
  const old = pending<Import[]>();
  vi.spyOn(api, "imports").mockReturnValueOnce(old.promise).mockResolvedValue([]);
  vi.spyOn(api, "importEvents").mockImplementation(async function* (signal) {
    await new Promise((resolve) => signal?.addEventListener("abort", resolve));
  });
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<Rows />));
  await act(async () => el.querySelector("button")!.click());
  expect(el.textContent).toBe("");
  await act(async () => old.resolve([ready]));
  expect(el.textContent).toBe("");
  await act(async () => root.unmount());
});
