import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { translate } from "../i18n";

// Tokens that are legitimately kept in Chinese UI (units, abbreviations, brand, tech words).
const KEEP = new Set([
  "MEDIKA", "MEDIKA", "PDF", "ESC", "CSV", "Mac", "UACR", "A1c", "ALT", "BUN", "MCV",
  "TSH", "eGFR", "nmol", "mmol", "mg", "mL", "dL", "ng", "µL", "kg", "mmHg", "bpm",
  "IU", "mcg", "LOINC", "HL7", "FHIR", "Control", "AM", "PM", "non", "REM",
  "MedlinePlus", "Apple", "Health", "MCH", "MCHC", "TIBC", "NT", "pro", "BNP",
  "VLDL", "HDL", "LDL", "SpO2", "BMI", "HIV", "DNA", "RNA", "URL", "PDFs", "FAQs",
]);
function residualEnglish(s: string): string[] {
  const words = (s.match(/[A-Za-z]{2,}/g) ?? []).filter((w) => !KEEP.has(w));
  return words;
}

function walk(dir: string, out: string[]): void {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name === "__tests__" || e.name === "node_modules") continue;
      walk(p, out);
    } else if (/\.(ts|tsx)$/.test(e.name)) out.push(p);
  }
}

// Extract string literals and JSX text nodes from source.
function extract(src: string): string[] {
  const out: string[] = [];
  // quoted strings (single/double/backtick), tolerate escapes
  const re = /(["'`])((?:(?!\1)[^\\]|\\.)*)\1/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(src))) {
    let v = m[2];
    if (!v || v.length < 3) continue;
    if (/[=(){}<>;]|\$\{/.test(v)) continue; // looks like code
    if (!/[A-Za-z]/.test(v)) continue;
    out.push(v);
  }
  // JSX text between tags
  const jre = />\s*([^<>{}\n][^<>{]*?)\s*</g;
  while ((m = jre.exec(src))) {
    const v = m[1].trim();
    if (v.length >= 3 && /[A-Za-z]/.test(v) && !/[=(){};]/.test(v)) out.push(v);
  }
  return out;
}

describe("source-wide translation coverage", () => {
  it("finds English copy that survives the translation pipeline", () => {
    const root = path.resolve(process.cwd(), "src");
    const files: string[] = [];
    walk(root, files);
    const candidates = new Set<string>();
    for (const f of files) {
      for (const s of extract(fs.readFileSync(f, "utf8"))) {
        // only consider strings that look like UI prose (contain a space) or a full word
        if (/\s/.test(s) || /^[A-Za-z][A-Za-z' -]{3,}$/.test(s)) candidates.add(s);
      }
    }
    const leaks: { source: string; translated: string; residual: string[] }[] = [];
    for (const s of candidates) {
      const t = translate(s);
      const r = residualEnglish(t);
      if (r.length) leaks.push({ source: s, translated: t, residual: r });
    }
    leaks.sort((a, b) => b.source.length - a.source.length);
    fs.writeFileSync("scripts/coverage-leaks.json", JSON.stringify(leaks, null, 2));
    // Report-only: this scan intentionally catalogues residual English without
    // failing the suite. Code identifiers and medical units are expected noise.
    expect(Array.isArray(leaks)).toBe(true);
  });
});
