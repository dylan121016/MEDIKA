import { describe, it, expect } from "vitest";
import { translate } from "../i18n";
import { ZH_THEMES } from "../zhPreferences";

describe("about page: theme label + China content + LOINC notice", () => {
  it("default theme label is simply 默认, no Notion branding", () => {
    expect(ZH_THEMES[0]).toEqual({ value: "notion", label: "默认" });
    expect(ZH_THEMES.some((t) => /Notion/i.test(t.label))).toBe(false);
  });
  it("China localisation entries translate to Chinese", () => {
    const pairs: [string, string][] = [
      ["China localisation", "中国本地化"],
      ["Simplified Chinese interface, metric units and the 120 emergency number; Chinese names and examples adapted for users in China.", "简体中文界面、公制单位与 120 急救电话；姓名与示例均针对中国用户适配。"],
      ["Chinese growth standard (reference)", "中国儿童生长标准（参考）"],
      ["WS/T 423-2022 Growth Standard for Children Under 7, National Health Commission of China (public standard, effective 2023-03-01).", "WS/T 423—2022《7 岁以下儿童生长标准》，国家卫生健康委员会发布（公开标准，2023 年 3 月 1 日起施行）。"],
      ["Chinese medicine names (reference)", "中国药品名称（参考）"],
      ["Chinese Pharmacopoeia, Chinese Pharmacopoeia Commission (published by the National Medical Products Administration).", "《中国药典》，国家药典委员会编纂（国家药品监督管理局颁布）。"],
    ];
    for (const [src, zh] of pairs) expect(translate(src)).toBe(zh);
  });
  it("LOINC notice is Chinese with trademark/URLs preserved", () => {
    const src = "This material contains content from LOINC (http://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at http://loinc.org/license. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.";
    const out = translate(src);
    expect(out).toContain("本材料包含来自 LOINC");
    expect(out).toContain("http://loinc.org/license");
    expect(out).toContain("Regenstrief Institute, Inc.");
    expect(out).toContain("商标");
    expect(/[A-Za-z]{5,}/.test(out.replace(/LOINC|Regenstrief|Institute|http|loinc|org|license|Copyright|Inc/gi, ""))).toBe(false);
  });
});
