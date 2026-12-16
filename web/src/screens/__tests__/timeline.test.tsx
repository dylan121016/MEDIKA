// @vitest-environment happy-dom
// 家庭时间轴：把全家人的记录按时间汇总、按月分组，可按成员与类型筛选，
// 并标出需要留意的异常结果。

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord } from "../../api/types";
import { parseHash } from "../../lib/router";
import { fakeServer, member, mount, settle } from "../../test/harness";
import { Timeline } from "../Timeline";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

const maya = member("m_maya", "Maya Rivera", "Me");
const chen = member("m_chen", "Chen Rivera", "Son");

function rec(id: string, memberId: string, kind: HealthRecord["kind"], title: string, date: string, extra: Partial<HealthRecord> = {}): HealthRecord {
  return {
    id, member_id: memberId, kind, title, occurred_at: date,
    source: "manual", reviewed: true, detail: {}, created_at: date, updated_at: date,
    ...extra,
  } as HealthRecord;
}

const records = [
  rec("r1", "m_maya", "lab", "Ferritin", "2026-12-12", { value_num: 8, unit: "ng/mL", flag: "low" }),
  rec("r2", "m_chen", "vital", "Weight", "2026-12-10", { value_num: 32, unit: "kg", flag: "normal" }),
  rec("r3", "m_maya", "encounter", "Annual check-up", "2026-11-03", { provider: "Dr. Ruiz" }),
  rec("r4", "m_chen", "medication", "Ibuprofen", "2026-11-01"),
];

function serverWith(all = records) {
  fakeServer([maya, chen], (c) => {
    if (c.path.startsWith("/api/records?")) return Response.json({ items: all, next_cursor: null });
    return undefined;
  });
}

describe("家庭时间轴", () => {
  it("把全家人的记录按月汇总，并标出异常结果", async () => {
    serverWith();
    const { el } = await mount(<Timeline route={parseHash("#/timeline")} />);
    await settle();

    expect(el.querySelector("h1")?.textContent).toBe("家庭时间轴");
    expect(el.querySelectorAll(".tlx-entry")).toHaveLength(4);
    expect(el.querySelectorAll(".tlx-month")).toHaveLength(2);
    expect(el.textContent).toContain("2026 年 12 月");
    expect(el.textContent).toContain("2026 年 11 月");
    // 异常结果带"需留意"标记，且 Ferritin 的值被显示出来。
    expect(el.querySelector(".is-flagged .tlx-flag")?.textContent).toBe("需留意");
    expect(el.textContent).toContain("Ferritin");
    expect(el.textContent).toContain("8 ng/mL");
    // 家里两个成员都出现在时间轴上。
    expect(el.textContent).toContain("Maya");
    expect(el.textContent).toContain("Chen");
    expect(el.querySelector(".tlx-disclaimer")?.textContent).toContain("不代表诊断");
  });

  it("按成员筛选后只显示该成员的记录", async () => {
    serverWith();
    const { el } = await mount(<Timeline route={parseHash("#/timeline?member=m_chen")} />);
    await settle();

    expect(el.querySelectorAll(".tlx-entry")).toHaveLength(2);
    expect(el.textContent).toContain("Weight");
    expect(el.textContent).toContain("Ibuprofen");
    expect(el.textContent).not.toContain("Ferritin");
  });

  it("没有记录时给出中文空状态", async () => {
    serverWith([]);
    const { el } = await mount(<Timeline route={parseHash("#/timeline")} />);
    await settle();

    expect(el.textContent).toContain("这里还没有记录");
  });
});
