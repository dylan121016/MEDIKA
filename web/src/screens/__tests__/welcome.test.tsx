// @vitest-environment happy-dom
// QA pass 4: with people already in Haven (seeded or restored), Welcome does not open an
// empty "add someone" form, and Continue works at once.

import { afterEach, describe, expect, it, vi } from "vitest";
import { STATUS, button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { Welcome } from "../Welcome";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("Welcome with a family already there", () => {
  it("after the agreement, shows the people and an enabled Continue, no open form", async () => {
    let consented = false;
    fakeServer([member("m1", "Elena Rivera", "Me"), member("m2", "Rosa Delgado", "Mother")], (c) => {
      if (c.path === "/api/consent") return (consented = true), Response.json({ accepted: true });
      if (c.path === "/api/status") return Response.json({ ...STATUS, consent_accepted: consented, onboarding_done: false });
      return undefined;
    });
    const { el } = await mount(<Welcome onDone={() => {}} />, { ...STATUS, consent_accepted: false, onboarding_done: false });
    await click(button(el, "Get started"));
    await click(el.querySelector<HTMLInputElement>("input[type=checkbox]")!);
    await click(button(el, "Agree and continue"));
    await settle(300);
    expect(el.textContent).toContain("Rosa Delgado");
    expect(el.querySelector(".welcome-form")).toBeNull();
    const cont = [...el.querySelectorAll("button")].find((b) => /^Continue/.test(b.textContent ?? ""))!;
    expect(cont.disabled).toBe(false);
  });
});

describe("Model setup", () => {
  const compact = "medgemma-2-e4b-q4_k_m";
  const setup = async (defaultId = "large", fail = false) => {
    let preferred = defaultId;
    const calls = fakeServer([member("m1", "Elena Rivera", "Me")], (c) => {
      if (c.path === "/api/settings" && c.method === "PUT") {
        if (fail) return Response.json({ error: { code: "bad_request", message: "Try again." } }, { status: 400 });
        preferred = (c.body as { doctor_model: string }).doctor_model;
        return Response.json(c.body);
      }
      const missing = { state: "missing", progress: 0, optional_followup: false };
      if (c.path === "/api/models") return Response.json([
        { ...missing, role: "doctor", id: "large", name: "MedGemma 2 26B", size_gb: 27.7, recommended: preferred === "large" },
        { ...missing, role: "doctor", id: compact, name: "MedGemma 2 E4B", size_gb: 6.2, recommended: preferred === compact },
        { ...missing, role: "specialist", id: "helper", name: "Specialist", size_gb: 0.6, recommended: true },
      ]);
      return undefined;
    });
    const { el } = await mount(<Welcome onDone={() => {}} />, { ...STATUS, ready: false, onboarding_done: false });
    return { el, writes: () => calls.filter(c => c.method !== "GET") };
  };

  it("previews both totals and only starts the selected version and helpers after consent", async () => {
    const { el, writes } = await setup();
    const choices = el.querySelectorAll<HTMLInputElement>(".ready-models input");
    expect(el.textContent).toContain("28.3 GB");
    expect(el.textContent).toContain("6.8 GB");
    await click(choices[1]!);
    expect(el.querySelector(".ready-foot")?.textContent).toContain("6.8 GB");
    expect(writes()).toHaveLength(0);
    await click(button(el, "Start download"));
    expect(writes().map(c => c.path)).toEqual(["/api/settings", "/api/models/" + compact + "/download", "/api/models/helper/download"]);
    expect(writes()[0]?.body).toMatchObject({ doctor_model: compact });
  });

  it("keeps the compact default on small Macs and lets you proceed without any download", async () => {
    const { el, writes } = await setup(compact);
    expect(el.querySelector(".ready-models")).toBeNull();
    expect(el.querySelector(".ready-foot")?.textContent).toContain("6.8 GB");
    await click(button(el, "Continue"));
    expect(writes()).toHaveLength(0);
  });

  it("does not start a different download if saving the preference failed", async () => {
    const { el, writes } = await setup("large", true);
    await click(el.querySelectorAll<HTMLInputElement>(".ready-models input")[1]!);
    await click(button(el, "Start download"));
    expect(writes().map(c => c.path)).toEqual(["/api/settings"]);
  });
});
