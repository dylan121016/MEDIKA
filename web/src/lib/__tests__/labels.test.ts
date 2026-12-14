import { describe, expect, it } from "vitest";
import { labTitle, medName, unitLabel, withUnit } from "../labels";

describe("lab names", () => {
  it("shows the server's display name, else the title", () => {
    expect(labTitle({ title: "WBC", display_name: "White blood cells" })).toBe("White blood cells");
    expect(labTitle({ title: "Some rare test", display_name: null })).toBe("Some rare test");
  });
});

describe("units", () => {
  it("reads like words", () => {
    expect(unitLabel("x10E3/uL")).toBe("thousand/µL");
    expect(unitLabel("10^3/uL")).toBe("thousand/µL");
    expect(unitLabel("uIU/mL")).toBe("µIU/mL");
    expect(unitLabel("mL/min/1.73m2")).toBe("mL/min");
    expect(unitLabel("mg/dL")).toBe("mg/dL");
    expect(withUnit("259", "x10E3/uL")).toBe("259 thousand/µL");
    expect(withUnit("5.7", "%")).toBe("5.7%");
  });
});

describe("medicine names", () => {
  it("puts the plain name first and lifts the strength out", () => {
    expect(medName("Ferrous sulfate 325 mg tablet")).toEqual({ name: "Iron (ferrous sulfate)", strength: "325 mg" });
    expect(medName("atenolol 25 MG Oral Tablet")).toEqual({ name: "Atenolol", strength: "25 mg" });
    expect(medName("Vitamin D3 2,000 IU")).toEqual({ name: "Vitamin D3", strength: "2,000 IU" });
    expect(medName("albuterol 0.09 MG/ACTUAT [Proventil]")).toEqual({ name: "Albuterol (Proventil)", strength: "0.09 mg per puff" });
    expect(medName("Lisinopril")).toEqual({ name: "Lisinopril", strength: null });
  });
});

import { frequencyWords } from "../format";
describe("medicine words (QA)", () => {
  it("humanises portal frequencies and hides approval codes", () => {
    expect(frequencyWords("1 time(s) every 1 d")).toBe("Once a day");
    expect(frequencyWords("2 time(s) every 1 d")).toBe("Twice a day");
    expect(frequencyWords("1 time(s) every 6 h")).toBe("Every 6 hours");
    expect(frequencyWords("With food")).toBe("With food");
    expect(medName("NDA020983 200 ACTUAT albuterol").name).toBe("Albuterol");
  });
});

import { labelText, looksLikeTable } from "../labels";
describe("label text", () => {
  it("drops section numbers and cross-references", () => {
    expect(labelText("1 INDICATIONS AND USAGE NORLIQVA is a calcium channel blocker for the treatment of: Hypertension ( 1.1 ) more.")).toBe(
      "NORLIQVA is a calcium channel blocker for the treatment of: Hypertension more.",
    );
    expect(labelText("1 INDICATIONS AND USAGE VENTOLIN HFA is a beta 2 agonist.")).toBe("VENTOLIN HFA is a beta 2 agonist.");
    expect(labelText("discontinue QBRELIS as soon as possible [see Warnings and Precautions ( 5.1 )] . Drugs that act")).toBe("discontinue QBRELIS as soon as possible. Drugs that act");
  });
  it("spots a flattened table", () => {
    expect(looksLikeTable("40 mg SD 1.37 1.16 Diltiazem 240 mg QD , 28 days 40 mg SD 1.51 1.00 Erythromycin 500 mg QID")).toBe(true);
    expect(looksLikeTable("Taking these together can raise the level of atorvastatin in the blood, so the dose may need to be lower.")).toBe(false);
  });
});
