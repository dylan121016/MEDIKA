// Run locally installed axe in the document. This also works with MEDIKA's script-src 'self' policy.
import { readFileSync } from "node:fs";

const axe = readFileSync(new URL("../node_modules/axe-core/axe.min.js", import.meta.url), "utf8");

export async function violations(page) {
  await page.evaluate(axe + "\n;void 0");
  return page.evaluate(async () => {
    await document.fonts.ready;
    // Wait for the color-scheme change before comparing text against its background.
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    await Promise.allSettled(document.getAnimations()
      .filter(a => a instanceof CSSTransition).map(a => a.finished));
    const r = await window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] });
    return r.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) =>
      n.target.join(" ") + " " + (n.failureSummary ?? "").split("\n")[1]).join(" | ")}`);
  });
}
