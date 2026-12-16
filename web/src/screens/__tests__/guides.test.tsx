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
    expect(GUIDES.map((g) => g.id)).toEqual(["china-hospital", "apple-health", "android", "lab-csv", "lab-hl7", "mychart", "athena", "oracle", "ecw", "fmh", "nextgen", "meditech", "va", "quest", "labcorp", "kaiser", "imaging", "paper"]);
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
    expect(text).toContain("source preview");
    expect(text).toContain("Health Connect backup leaves out medical records");
    expect(text).toContain("Keep the code separate");
    expect(text).toContain("Haven.zip");
    expect(text).toContain("Download a PDF or FHIR report");
  });

  it("says the same thing about passwords for Kaiser and MyChart, and never to unzip", () => {
    const kp = GUIDES.find((g) => g.id === "kaiser")!;
    const mc = GUIDES.find((g) => g.id === "mychart")!;
    for (const g of [kp, mc]) {
      expect(g.steps.join(" ")).toContain("either choice is fine: if");
      expect(g.steps.at(-1)).toBe("Drop the .zip here as it is. Do not unzip it first.");
    }
    expect(kp.gets).toContain("HealthSummary_Mar_14_2026.zip");
  });

  it("shows the file, the steps and what to do when it goes wrong", async () => {
    fakeServer([member("m1", "Maya Rivera", "Me")], () => undefined);
    const { el } = await mount(<SourceGuides />);
    await click(button(el, /Kaiser Permanente/));
    const sheet = document.body;
    expect(sheet.textContent).toContain("From Kaiser Permanente");
    expect(sheet.textContent).toContain("If it goes wrong");
    expect(sheet.textContent).toContain("The file name has only a date");
    expect(sheet.textContent).toContain("Checked against each company's help pages in December 2026.");
  });
});
