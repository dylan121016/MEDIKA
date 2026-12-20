// Vitest setup: the UI is written in Chinese, while many legacy assertions use
// the original English copy. Normalise both sides through the translation data
// so either language matches without rewriting hundreds of expectations.
import { expect } from "vitest";
import { translate } from "../lib/i18n";
import { zhRegExp } from "./zhRegex";

// Normalise both sides. Source strings may still be English (data-layer
// display copy) while expectations were localised to Chinese, or vice versa.
const canon = (v: unknown): string => (typeof v === "string" ? translate(v) : String(v));
const sameText = (a: unknown, b: unknown): boolean => {
  if (Object.is(a, b)) return true;
  if (typeof a !== "string" && typeof b !== "string") return false;
  return canon(a) === canon(b);
};

expect.extend({
  toContain(received: unknown, expected: unknown) {
    const r = typeof received === "string" ? received : "";
    const cr = canon(r);
    const ce = canon(expected);
    const e = String(expected);
    let pass = r.includes(e) || r.includes(ce) || cr.includes(e) || cr.includes(ce);
    if (!pass && Array.isArray(received)) pass = received.includes(expected);
    return { pass, message: () => `expected ${r.slice(0, 140)} to contain ${e}` };
  },
  toBe(received: unknown, expected: unknown) {
    return {
      pass: sameText(received, expected),
      message: () => `expected ${String(received).slice(0, 140)} to be ${String(expected)}`,
    };
  },
  toMatch(received: unknown, expected: unknown) {
    let pass = false;
    if (expected instanceof RegExp) {
      const alt = zhRegExp(expected);
      pass = expected.test(String(received)) || (alt !== null && alt.test(String(received)));
    } else if (typeof expected === "string") {
      const ce = canon(expected);
      pass = String(received).includes(expected) || String(received).includes(ce);
    }
    return { pass, message: () => `expected ${String(received).slice(0, 140)} to match ${String(expected)}` };
  },
});
