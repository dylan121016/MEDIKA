// @vitest-environment happy-dom
// 健康场景：场景中心入口 + 慢病随访/儿童成长/老人照护/体检解读四个场景。
// 每个场景都从真实记录派生，这里用假服务器验证关键视图与中文显示。

import { afterEach, describe, expect, it, vi } from "vitest";
import type { HealthRecord, Member } from "../../api/types";
import { parseHash } from "../../lib/router";
import { fakeServer, mount, settle } from "../../test/harness";
import { Scenarios } from "../Scenarios";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

const family: Member[] = [
  { ...({} as Member), id: "m_maya", name: "Maya Chen", relation: "Me", birth_date: "1988-04-12", color: "clay", locked: false, unlocked: false },
  { ...({} as Member), id: "m_anika", name: "Anika Chen", relation: "Daughter", birth_date: "2017-06-21", color: "sage", locked: false, unlocked: false },
  { ...({} as Member), id: "m_nani", name: "Nani", relation: "Mother", birth_date: "1954-02-17", color: "oat-deep", locked: false, unlocked: false },
];

function rec(id: string, memberId: string, kind: HealthRecord["kind"], title: string, date: string, extra: Partial<HealthRecord> = {}): HealthRecord {
  return {
    id, member_id: memberId, kind, title, occurred_at: date,
    source: "fhir", reviewed: true, detail: {}, created_at: date, updated_at: date,
    ...extra,
  } as HealthRecord;
}

const records: HealthRecord[] = [
  // Nani：糖尿病（慢病）+ 多次化验 + 用药 + 需留意
  rec("c1", "m_nani", "condition", "Type 2 diabetes", "2019-05-20", { status: "active" }),
  rec("h1", "m_nani", "lab", "Hemoglobin A1c", "2025-06-10", { value_num: 7.4, unit: "%", flag: "high", ref_high: 5.6 }),
  rec("h2", "m_nani", "lab", "Hemoglobin A1c", "2026-11-10", { value_num: 6.6, unit: "%", flag: "high", ref_high: 5.6 }),
  rec("m1", "m_nani", "medication", "Metformin", "2019-05-20"),
  rec("v1", "m_nani", "encounter", "Diabetes check-in", "2026-06-09", { summary: "A1c improving." }),
  // Anika：身高体重多次记录 + 疫苗
  rec("g1", "m_anika", "vital", "Height", "2025-06-01", { value_num: 128, unit: "cm" }),
  rec("g2", "m_anika", "vital", "Height", "2026-12-01", { value_num: 134, unit: "cm" }),
  rec("w1", "m_anika", "vital", "Weight", "2025-06-01", { value_num: 26, unit: "kg" }),
  rec("w2", "m_anika", "vital", "Weight", "2026-12-01", { value_num: 29, unit: "kg" }),
  rec("im1", "m_anika", "immunization", "Flu vaccine", "2026-10-10"),
];

function serve(all = records) {
  fakeServer(family, (c) => {
    if (c.path.startsWith("/api/records?")) return Response.json({ items: all, next_cursor: null });
    return undefined;
  });
}

async function open(hash: string) {
  const { el } = await mount(<Scenarios route={parseHash(hash)} />);
  await settle();
  return el;
}

describe("健康场景中心", () => {
  it("展示四个场景入口", async () => {
    serve();
    const el = await open("#/scenarios");
    expect(el.querySelector("h1")?.textContent).toBe("健康场景");
    const cards = el.querySelectorAll(".scn-hub-card");
    expect(cards).toHaveLength(4);
    const text = el.textContent ?? "";
    for (const t of ["慢病随访", "儿童成长", "老人照护", "体检解读"]) expect(text).toContain(t);
  });
});

describe("慢病随访", () => {
  it("只识别有慢性病的成员，展示中文件标名与趋势", async () => {
    serve();
    const el = await open("#/scenarios/chronic?member=m_nani");
    expect(el.querySelector("h1")?.textContent).toBe("慢病随访");
    const chips = [...el.querySelectorAll(".scn-chip")].map((c) => c.textContent);
    expect(chips).toHaveLength(1);
    expect(chips[0]).toContain("Nani");
    const text = el.textContent ?? "";
    expect(text).toContain("2 型糖尿病");
    expect(text).toContain("糖化血红蛋白");
    expect(text).toContain("二甲双胍");
    expect(text).toContain("超出通常范围");
    expect(el.querySelectorAll(".scn-metric").length).toBeGreaterThan(0);
  });
});

describe("儿童成长", () => {
  it("识别未成年成员，显示身高体重曲线与疫苗", async () => {
    serve();
    const el = await open("#/scenarios/growth?member=m_anika");
    expect(el.querySelector("h1")?.textContent).toBe("儿童成长");
    const chips = [...el.querySelectorAll(".scn-chip")].map((c) => c.textContent);
    expect(chips).toHaveLength(1);
    expect(chips[0]).toContain("Anika");
    const text = el.textContent ?? "";
    expect(text).toContain("流感疫苗");
    expect(text).toContain("身高变化");
    expect(text).toContain("体重变化");
    expect(el.querySelectorAll(".chart").length).toBeGreaterThan(0);
  });
});

describe("老人照护", () => {
  it("识别 60 岁以上成员，汇总用药、过敏与就诊", async () => {
    serve();
    const el = await open("#/scenarios/elder?member=m_nani");
    expect(el.querySelector("h1")?.textContent).toBe("老人照护");
    const chips = [...el.querySelectorAll(".scn-chip")].map((c) => c.textContent);
    expect(chips).toHaveLength(1);
    const text = el.textContent ?? "";
    expect(text).toContain("二甲双胍");
    expect(text).toContain("多种药物");
    expect(text).toContain("2 型糖尿病");
  });
});

describe("体检解读", () => {
  it("按年份归档化验并做逐年对比", async () => {
    serve();
    const el = await open("#/scenarios/checkup?member=m_nani");
    expect(el.querySelector("h1")?.textContent).toBe("体检解读");
    const text = el.textContent ?? "";
    expect(text).toContain("2026 年");
    expect(text).toContain("2025 年");
    expect(text).toContain("逐年对比");
    expect(text).toContain("糖化血红蛋白");
    expect(el.querySelectorAll(".scn-year").length).toBeGreaterThanOrEqual(2);
  });
});
