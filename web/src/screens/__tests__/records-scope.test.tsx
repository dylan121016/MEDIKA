// @vitest-environment happy-dom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { HealthRecord, RecordPage } from "../../api/types";
import { AppProvider } from "../../app/state";
import { parseHash } from "../../lib/router";
import { button, click, fakeServer, member, mount, STATUS } from "../../test/harness";
import { Records } from "../Records";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

function page(person: string, title: string, next: string | null = null): RecordPage {
  return {
    items: [{ id: title, member_id: person, kind: "note", source: "manual", title } as HealthRecord],
    next_cursor: next,
  };
}

it.each([
  ["#/records?member=second", "second"],
  ["#/records?member=first&f=7", "first"],
])("discards a late page and cancels old requests after navigating to %s", async (next, person) => {
  fakeServer([member("first", "Kai"), member("second", "Lee")], () => undefined);
  let resolve!: (value: RecordPage) => void;
  const records = vi.spyOn(api, "records")
    .mockResolvedValueOnce(page("first", "Private note", "page-2"))
    // Even if the transport ignores cancellation, the page must stay discarded.
    .mockReturnValueOnce(new Promise((done) => { resolve = done; }))
    .mockResolvedValueOnce(page(person, "New note"));
  const { el, root } = await mount(<Records route={parseHash("#/records?member=first&q=private")} />);
  expect(el.textContent).toContain("Private note");
  await click(button(el, "Show older records"));
  const signal = records.mock.calls[1]![1]!;
  expect(signal.aborted).toBe(false);
  await act(async () => root.render(<AppProvider initialStatus={STATUS}><Records route={parseHash(next)} /></AppProvider>));
  expect(signal.aborted).toBe(true);
  if (person === "second") expect(el.querySelector("input")?.value).toBe("");
  expect(el.textContent).toContain("New note");
  await act(async () => resolve(page("first", "Late note")));
  expect(el.textContent).not.toMatch(/Private note|Late note/);
  expect(el.textContent).toContain("New note");
  await act(async () => root.unmount());
});
