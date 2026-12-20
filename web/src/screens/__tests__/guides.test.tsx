// @vitest-environment happy-dom
// "How to get your records": every source checked against its company's help pages
// (December 2026, links in docs/sources.md). Plain words, the file you end up with, numbered
// steps, and the one thing that most often goes wrong.
import { afterEach, describe, expect, it, vi } from "vitest";
import { GUIDES } from "../../lib/guides";
import { button, click, fakeServer, member, mount } from "../../test/harness";
import { SourceGuides } from "../AddRecord";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("how to get your records", () => {
  it("gives every source a file, steps and the usual pitfall, in plain words", () => {
    expect(GUIDES.map((g) => g.id)).toEqual(["china-hospital", "imaging", "paper", "lab-csv", "lab-hl7", "apple-health", "android", "mychart", "athena", "oracle", "ecw", "fmh", "nextgen", "meditech", "va", "quest", "labcorp", "kaiser"]);
    for (const g of GUIDES) {
      expect(g.gets.length, g.id).toBeGreaterThan(10);
      expect(g.steps.length, g.id).toBeGreaterThanOrEqual(3);
      expect(g.pitfall.length, g.id).toBeGreaterThan(20);
      const text = [g.title, g.short, g.gets, g.pitfall, ...g.steps, ...g.notes].join(" ");
      expect(text, g.id).not.toMatch(/[—–]/); // no long dashes in the interface
    }
    // The China guide leads the list; Apple Health keeps one step per drawing.
    expect(GUIDES[0]!.id).toBe("china-hospital");
    expect(GUIDES.find((g) => g.id === "apple-health")!.steps).toHaveLength(6);
  });

  it("distinguishes the Android preview from Google’s backup", async () => {
    fakeServer([member("m1", "Maya Rivera", "Me")], () => undefined);
    const { el } = await mount(<SourceGuides />);
    await click(button(el, /Android/));
    const text = document.body.textContent;
    expect(text).toContain("源码预览");
    expect(text).toContain("Google Health Connect 备份不含医疗记录");
    expect(text).toContain("请单独保存验证码");
    expect(text).toContain("MEDIKA.zip");
    expect(text).toContain("下载 PDF 或 FHIR 报告");
  });

  it("says the same thing about passwords for Kaiser and MyChart, and never to unzip", () => {
    const kp = GUIDES.find((g) => g.id === "kaiser")!;
    const mc = GUIDES.find((g) => g.id === "mychart")!;
    for (const g of [kp, mc]) {
      expect(g.steps.join(" ")).toContain("选哪个都可以：如果");
      expect(g.steps.at(-1)).toBe("直接将 .zip 文件拖到这里。请勿先解压。");
    }
    expect(kp.gets).toContain("HealthSummary_Mar_14_2026.zip");
  });

  it("shows the file, the steps and what to do when it goes wrong", async () => {
    fakeServer([member("m1", "Maya Rivera", "Me")], () => undefined);
    const { el } = await mount(<SourceGuides />);
    await click(button(el, /Kaiser Permanente/));
    const sheet = document.body;
    expect(sheet.textContent).toContain("From Kaiser Permanente");
    expect(sheet.textContent).toContain("如果出现问题");
    expect(sheet.textContent).toContain("文件名只有日期");
    expect(sheet.textContent).toContain("已于 2026 年 12 月对照各家公司的帮助页面核对。");
  });
});
