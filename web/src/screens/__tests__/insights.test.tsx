// @vitest-environment happy-dom
// The visual overview must turn real lab/vital series into charts, not show an empty frame.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { LabSeries } from "../../api/types";
import { parseHash } from "../../lib/router";
import { fakeServer, member, mount, settle } from "../../test/harness";
import { Insights } from "../Insights";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  location.hash = "";
});

const maya = member("m_maya", "Maya Rivera", "Me");

function series(key: string, title: string, flag: LabSeries["latest"]["flag"]): LabSeries {
  const points = [
    { date: "2026-11-20", value: 6, flag: "normal" as const },
    { date: "2026-12-12", value: 7, flag },
  ];
  return { key, title, unit: null, latest: points[1]!, points, count: 2 };
}

describe("visual overview", () => {
  it("combines labs and measurements into a chart wall, heatmap and status bar", async () => {
    fakeServer([maya], (c) => {
      if (!c.path.startsWith("/api/members/m_maya/labs?")) return undefined;
      const kind = new URLSearchParams(c.path.split("?")[1]).get("kind");
      return Response.json(kind === "lab"
        ? [series("glucose", "Glucose", "high")]
        : [series("weight", "Weight", "normal")]);
    });
    const { el } = await mount(<Insights route={parseHash("#/insights?member=m_maya")} />);
    await settle();

    expect(el.querySelector("h1")?.textContent).toBe("可视化总览");
    expect(el.textContent).toContain("趋势速览");
    expect(el.querySelectorAll(".insight-card")).toHaveLength(2);
    expect(el.querySelector(".insight-grid")?.textContent).toContain("Glucose");
    expect(el.querySelector(".insight-grid")?.textContent).toContain("Weight");
    expect(el.querySelectorAll(".heat-cell")).toHaveLength(84);
    expect(el.querySelector(".status-bar")).not.toBeNull();
    expect(el.querySelector(".insight-disclaimer")?.textContent).toContain("不用于诊断");
  });
});
