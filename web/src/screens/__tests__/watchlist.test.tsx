// @vitest-environment happy-dom
// 复查关注：只汇总全家人"需留意"的结果，按成员分组。

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord } from "../../api/types";
import { fakeServer, member, mount, settle } from "../../test/harness";
import { Watchlist } from "../Watchlist";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

const maya = member("m_maya", "Maya Rivera", "Me");
const chen = member("m_chen", "Chen Rivera", "Son");

function rec(id: string, memberId: string, title: string, flag: HealthRecord["flag"], value: number): HealthRecord {
  return {
    id, member_id: memberId, kind: "lab", title, flag, value_num: value, unit: "ng/mL",
    occurred_at: "2026-12-12", source: "manual", reviewed: true, detail: {},
    created_at: "2026-12-12", updated_at: "2026-12-12",
  } as HealthRecord;
}

describe("复查关注", () => {
  it("只显示需留意的结果，并按成员分组", async () => {
    fakeServer([maya, chen], (c) => {
      if (c.path.startsWith("/api/records?"))
        return Response.json({ items: [
          rec("r1", "m_maya", "Ferritin", "low", 8),
          rec("r2", "m_maya", "Vitamin D", "normal", 30),
          rec("r3", "m_chen", "Lead", "high", 12),
        ], next_cursor: null });
      return undefined;
    });
    const { el } = await mount(<Watchlist />);
    await settle();

    expect(el.querySelector("h1")?.textContent).toBe("复查关注");
    expect(el.querySelectorAll(".wl-item")).toHaveLength(2);
    expect(el.querySelectorAll(".wl-group")).toHaveLength(2);
    expect(el.textContent).toContain("Ferritin");
    expect(el.textContent).toContain("Lead");
    expect(el.textContent).not.toContain("Vitamin D");
    expect(el.textContent).toContain("低于通常范围");
    expect(el.textContent).toContain("高于通常范围");
    expect(el.querySelector(".wl-disclaimer")?.textContent).toContain("120");
  });

  it("没有需留意结果时给出中文空状态", async () => {
    fakeServer([maya], (c) => {
      if (c.path.startsWith("/api/records?")) return Response.json({ items: [rec("r", "m_maya", "Iron", "normal", 30)], next_cursor: null });
      return undefined;
    });
    const { el } = await mount(<Watchlist />);
    await settle();
    expect(el.textContent).toContain("暂时没有需要留意的记录");
  });
});
