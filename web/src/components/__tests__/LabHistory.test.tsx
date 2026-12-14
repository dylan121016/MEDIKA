// @vitest-environment happy-dom
import { afterEach, expect, it, vi } from "vitest";
import { act } from "react";
import type { LabPoint, LabSeries } from "../../api/types";
import { button, click, fakeServer, mount, STATUS, type } from "../../test/harness";
import { LabHistory } from "../LabHistory";

afterEach(() => vi.unstubAllGlobals());

function series(title: string, dates: string[], values: Partial<LabPoint>[] = []): LabSeries {
  const points = dates.map((date, index) => ({
    record_id: title + "-" + index, date, value: 3.1, ...values[index],
  }));
  return { key: title, title, unit: "ng/mL", count: points.length, latest: points.at(-1)!, points };
}

function show(list: LabSeries[], ready = true, size = 1050) {
  fakeServer([], () => undefined);
  vi.stubGlobal("ResizeObserver", class {
    constructor(private callback: (entries: unknown[]) => void) {}
    observe() { this.callback([{ contentRect: { width: size } }]); }
    disconnect() {}
  });
  return mount(<LabHistory memberId="person" list={list} />, { ...STATUS, ready });
}

it("keeps repeated results separate and preserves their own source ranges", async () => {
  const { el } = await show([series("Example", ["2025-12-01", "2025-12-01"], [
    { provider: "North", flag: "critical_low", ref_low: 4, range_source: "record" },
    { provider: "South", flag: "normal", ref_low: 2, range_source: "guide" },
  ])]);
  const buttons = el.querySelectorAll<HTMLButtonElement>(".matrix-value");
  expect(buttons).toHaveLength(2);
  expect(buttons[0]!.textContent).toContain("Critically low");
  await click(buttons[1]!);
  expect(el.querySelector(".matrix-chosen")?.textContent).toContain("South");
  expect(el.querySelector(".matrix-chosen")?.textContent).not.toContain("North");
  await click(buttons[0]!);
  expect(el.querySelector(".matrix-chosen")?.textContent).toContain("Record range ≥ 4");
  expect(el.querySelector(".matrix-chosen")?.textContent).toContain("General guide ≥ 2");
  expect(el.querySelectorAll(".matrix-record")).toHaveLength(2);
});

it("does not turn missing days, qualitative results or an undated reading into measurements", async () => {
  const { el } = await show([series("Example", [""], [{ value: null, text: "<0.008", original_unit: "mg/dL" }]),
    series("Other", ["2025-01-01"], [{ value: null, text: "Negative", flag: "normal" }])], false);
  expect(el.querySelector("thead")?.textContent).toContain("Date unknown");
  expect(el.querySelectorAll("thead button")).toHaveLength(1);
  expect(el.querySelectorAll(".matrix-gap")).toHaveLength(2);
  expect(el.querySelector(".matrix-value")?.textContent).toContain("<0.008 mg/dL");
  const qualitative = button(el, /Negative/);
  expect(qualitative.querySelector("strong")?.textContent).toBe("Negative");
  expect(qualitative.textContent).toContain("Marked normal");
  await click(qualitative);
  expect(el.querySelector(".matrix-chosen input")).toBeNull();
  expect(button(el, "Prepare a report")).toBeTruthy();
  expect(el.querySelector(".matrix-record")?.textContent).toContain("Negative");
});

it("keeps chosen IDs through a filter and allows no more than eight measurements", async () => {
  const { el } = await show(Array.from({ length: 9 }, (_, n) => series("Test " + n, ["2026-01-01"])));
  expect(el.querySelector("thead button")).toBeNull();
  const cells = [...el.querySelectorAll<HTMLButtonElement>(".matrix-value")];
  for (const b of cells.slice(0, 8)) await click(b);
  expect(cells[8]?.disabled).toBe(true);
  await type(el.querySelector("input[type=search]")!, "missing");
  expect(el.querySelectorAll(".matrix-record")).toHaveLength(8);
  await click(button(el, "Clear selection"));
  expect(el.querySelector(".matrix-record")).toBeNull();
});

it("uses arrow keys to skip gaps on the same test and move to a repeated reading", async () => {
  const { el } = await show([series("A", ["2024-01-01", "2026-01-01", "2026-01-01"]),
    series("B", ["2025-01-01", "2026-01-01"])]);
  const cells = el.querySelectorAll<HTMLButtonElement>(".matrix-value");
  cells[0]!.focus();
  const move = async (key: string) => act(() => {
    document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, key }));
  });
  await move("ArrowRight");
  expect(document.activeElement).toBe(cells[1]);
  await move("ArrowDown");
  expect(document.activeElement).toBe(cells[2]);
  await move("ArrowDown");
  expect(document.activeElement).toBe(cells[4]);
});

it("keeps the chosen jump date visible when the earliest column fills out a page", async () => {
  const { el } = await show([series("A", ["2023-01-01", "2024-01-01", "2025-01-01"])], true, 330);
  const jump = el.querySelector("select")!;
  await act(() => {
    jump.selectedIndex = 2;
    jump.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(jump.value).toBe("2023-01-01");
  expect(el.querySelector("thead")?.textContent).toContain("2023");
  await click(el.querySelector<HTMLButtonElement>('button[aria-label="Later dates"]')!);
  expect(jump.value).toBe("2025-01-01");
});
