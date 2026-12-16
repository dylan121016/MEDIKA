// 首页必须给出显眼的「健康场景」入口，避免它只藏在侧栏最底部。
// @vitest-environment happy-dom

import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer, mount, settle } from "../../test/harness";
import { Today } from "../Today";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("首页健康场景入口", () => {
  it("显示健康场景入口，并链接到场景中心与四个场景", async () => {
    fakeServer([], () => undefined);
    const { el } = await mount(<Today />);
    await settle(200);

    const hub = el.querySelector<HTMLAnchorElement>(".today-scenarios-lead");
    expect(hub).not.toBeNull();
    expect(hub?.getAttribute("href")).toBe("#/scenarios");
    expect(hub?.textContent).toContain("健康场景");

    const links = [...el.querySelectorAll<HTMLAnchorElement>(".today-scenarios-links a")];
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "#/scenarios/chronic",
      "#/scenarios/growth",
      "#/scenarios/elder",
      "#/scenarios/checkup",
    ]);
    expect(links.map((a) => a.textContent?.trim())).toEqual([
      "慢病随访",
      "儿童成长",
      "老人照护",
      "体检解读",
    ]);
  });
});
