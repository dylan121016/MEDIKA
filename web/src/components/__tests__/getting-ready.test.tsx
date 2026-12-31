// @vitest-environment happy-dom
// QA: a control that needs the download says what is happening and how long, and offers to
// start it there when it never started. Nothing starts without the click.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelStatus, Status } from "../../api/types";
import { STATUS, button, click, fakeServer, mount } from "../../test/harness";
import { GettingReady, etaWords } from "../GettingReady";

const notReady: Status = { ...STATUS, ready: false };
const main = (over: Partial<ModelStatus>): ModelStatus =>
  ({ role: "doctor", id: "main", name: "Main", size_gb: 27.7, state: "missing", progress: 0, message: null, recommended: true, optional_followup: false, skipped: false, ...over }) as ModelStatus;

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

function withModels(m: ModelStatus) {
  return fakeServer([], (c) => {
    if (c.path === "/api/models") return Response.json([m]);
    if (c.path.endsWith("/download")) return Response.json({ ...m, state: "downloading" }, { status: 202 });
    return undefined;
  });
}

describe("getting ready", () => {
  it("offers the download right there when it never started, and only on click", async () => {
    const calls = withModels(main({}));
    const { el } = await mount(<GettingReady what="explanations" />, notReady);
    expect(el.textContent).toContain("解读需要 MEDIKA 的一次性下载（28 GB），目前尚未开始。");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await click(button(el, /Get MEDIKA ready \(28 GB\)/));
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual(["/api/models/main/download"]);
  });

  it("says how far along it is and how long is left", async () => {
    withModels(main({ state: "downloading", progress: 0.62, message: "27.7 GB 中的 17.2 GB，大约还剩 4 分钟" }));
    const { el } = await mount(<GettingReady what="explanations" />, notReady);
    expect(el.textContent).toContain("MEDIKA 仍在准备中（62%，约还需 4 分钟）。你可以先随便看看；准备完成后即可查看解读。");
    expect(el.querySelector(".progress")).not.toBeNull();
  });

  it("is silent once MEDIKA is ready", async () => {
    withModels(main({ state: "ready", progress: 1 }));
    const { el } = await mount(<GettingReady what="answers" />);
    expect(el.textContent).toBe("");
    expect(etaWords("x · about 2 minutes left")).toBe("about 2 minutes left");
  });
});
