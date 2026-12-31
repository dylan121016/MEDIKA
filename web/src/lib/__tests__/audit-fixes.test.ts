import { describe, it, expect } from "vitest";
import { translate } from "../i18n";

// Regression tests for the whole-app audit (round 8). Each group pins user-visible
// English that was found by source-level scanning of data sources the earlier
// UI-only audits never reached: the lab library, import error messages, answer-card
// urgency fallbacks, dynamically generated suggested questions, and a settings page
// whose two sentences live in one JSX text node.

const KEEP = new Set([
  "MEDIKA", "MEDIKA", "MedlinePlus", "NHS", "CDC", "APAP", "NSAID",
  "A1c", "LDL", "HDL", "TSH", "T4", "B12", "eGFR", "BMI", "SpO2",
  "D", "C", "F", "PSA", "VO2",
  "PDF", "CSV", "HL7", "LOINC", "UTF", "ASCII", "MB", "zip", "HTML", "JPEG", "HEIC",
  "Health", "iPhone", "iPad", "Mac", "mg", "dL", "mmol", "nmol", "µg", "ug", "mL", "kg",
]);
const latinLeaks = (out: string) =>
  (out.match(/[A-Za-z]{3,}/g) ?? []).filter((w) => !KEEP.has(w));
const isChinese = (src: string) => expect(latinLeaks(translate(src))).toEqual([]);

describe("whole-app audit fixes", () => {
  it("lab library: reference-range notes and measurement descriptions are Chinese", () => {
    const labCopy = [
      "No public reference range was verified; use the range on the report.",
      "The pressure in the arteries when the heart beats.",
      "How many times the heart beats in a minute.",
      "Children's counts are higher and vary with age.",
      "Under 60 for three months or more can mean kidney disease. Some sources call 90 or higher normal and 60–89 possibly early kidney disease when there are other signs.",
      "For a fasting test. After eating, up to 125 mg/dL is usual. 100–125 fasting is the prediabetes range; 126 or higher on two tests is the diabetes range.",
      "Under 3 mg/L (under 0.3 mg/dL) for most healthy adults",
      "More than 45 mg/dL",
      "Body mass index (BMI)",
      "The part of PSA not bound to other proteins; used together with total PSA.",
    ];
    labCopy.forEach(isChinese);
    // The full fasting-test note (a real lab-library entry) must be fully Chinese,
    // not the previous half-translated "对象：a fasting test..." fragment.
    expect(translate("For a fasting test. After eating, up to 125 mg/dL is usual. 100–125 fasting is the prediabetes range; 126 or higher on two tests is the diabetes range.")).not.toContain("对象：");
  });

  it("import error messages surfaced from the backend are Chinese", () => {
    const errors = [
      "This zip is too large for MEDIKA to read in one go.",
      "That file or folder could not be found.",
      "This Health export looks damaged. Try exporting it again from your iPhone.",
      "This PDF has no pages.",
      "This file is empty.",
      "One of these images is too large to read.",
      "We could not read this photo; try a clearer one, or save it as a JPEG.",
      "Split this table into files of at most 1,000 results each.",
      "MEDIKA could not find a health record in this file.",
      "That file or folder could not be found.",
      "Profiles locked while you were signing in. Enter the passcode to try again.",
      "This profile is locked. Enter the passcode to open it.",
    ];
    errors.forEach(isChinese);
    expect(translate("This zip is too large for MEDIKA to read in one go.")).toContain("MEDIKA");
  });

  it("answer-card urgency fallbacks and generic error are Chinese", () => {
    const fallbacks = [
      "Some of what you describe needs help right away.",
      "This should be checked by a doctor today.",
      "Worth seeing a doctor in the next few days.",
      "Worth mentioning at your next check-up.",
      "This can usually be looked after at home.",
      "Some of what is described needs help right away.",
      "The answer above suggests a doctor should see this today.",
      "This can usually be looked after at home; see the answer above for what to watch for.",
      "Check the original results with a clinician.",
      "Something went wrong on this Mac. Please try again.",
    ];
    fallbacks.forEach(isChinese);
  });

  it("dynamically generated suggested questions are Chinese", () => {
    const questions = [
      "What does my LDL of 130 mg/dL mean?",
      "What does 林静's eGFR of 58 mean?",
      "What does my blood sugar of 104 mean?",
      "Why is my LDL going up?",
      "Why is 迪伦's blood sugar going down?",
      "What is Atorvastatin for, and what side effects should we watch for?",
      "Help me prepare for my visit on January 20",
      "Help me prepare for 林静's visit on March 5",
    ];
    questions.forEach(isChinese);
  });

  it("month-day without a year (upcoming-visit suggestions) is Chinese", () => {
    expect(translate("January 20")).toBe("1月20日");
    expect(translate("December 25")).toBe("12月25日");
    // Full date patterns must not regress.
    const full = translate("对象：张伟, January 3, 2027, in 19 days");
    expect(full).toContain("2027");
  });

  it("settings auto-lock paragraph (one JSX text node) is Chinese", () => {
    isChinese("After this long without activity in MEDIKA, profiles with a passcode lock in all windows.\n        Save changes before stepping away. Unsaved edits and drafts close when profiles lock.");
  });

  it("whole 'For ...' sentences are not mangled into the dose fragment '对象：'", () => {
    const sentences = [
      "For lab results, export this spreadsheet as CSV with Test and Result columns. You can also save it as a PDF.",
      "For babies, doctors use weight-for-length charts instead.",
      "For children and teens, BMI is compared with others of the same age and sex.",
      "For a baby 3 to 6 months old, a temperature of 38.3 °C (101 °F) or more needs a call to the doctor today.",
      "For an open wound, press firmly with a clean cloth. Keep pressing without lifting to check.",
    ];
    sentences.forEach((s) => expect(translate(s).startsWith("对象：")).toBe(false));
  });

  it("short lab reference-range labels are Chinese", () => {
    expect(translate("Under 100 mg/dL")).toBe("低于 100 mg/dL");
    expect(translate("Under 120 mmHg")).toBe("低于 120 mmHg");
    expect(translate("60 or higher")).toBe("60 或以上");
    expect(translate("70–99 mg/dL (fasting)")).toBe("70–99 mg/dL（空腹）");
  });

  it("quick-add menu labels are Chinese", () => {
    expect(translate("Condition")).toBe("病症");
    expect(translate("Vaccine")).toBe("疫苗");
    expect(translate("Note")).toBe("笔记");
  });

  it("settings Privacy section label and title are Chinese", () => {
    expect(translate("Privacy")).toBe("隐私");
  });

  it("settings connection-count and usage sentences are Chinese", () => {
    expect(translate("The model downloader has opened 496 connections since MEDIKA opened."))
      .toBe("自 MEDIKA 打开以来，模型下载程序已建立 496 个连接。");
    expect(translate("The model downloader has opened 1 connection since MEDIKA opened."))
      .toBe("自 MEDIKA 打开以来，模型下载程序已建立 1 个连接。");
    expect(translate("0 records and 0 files, 354 KB")).toBe("0 条记录和 0 个文件，354 KB");
    expect(translate("1,234 records and 5 files, 2 MB")).toBe("1,234 条记录和 5 个文件，2 MB");
  });

  it("source-guide card titles seen in the screenshot are Chinese", () => {
    expect(translate("VA health records")).toBe("VA 健康档案");
    expect(translate("Paper")).toBe("纸质文件");
  });
});
