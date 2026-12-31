// Accessibility check with axe-core against the mock, light and dark.
//   VITE_MOCK=1 pnpm exec vite --port 5181 &   then   node scripts/a11y.mjs
import { violations } from "./accessibility.mjs";
import { launch } from "./browser.mjs";

const BASE = process.env.MEDIKA_WEB ?? "http://127.0.0.1:5181";
const PAGES = [
  ["fresh", "#/"], ["full", "#/today"], ["full", "#/ask/c_cough"], ["full", "#/health?member=m_maya"],
  ["full", "#/health/13457-7?member=m_maya"], ["full", "#/family"], ["full", "#/family/m_nani"], ["full", "#/records"],
  ["full", "#/medicines"], ["full", "#/visits/v_maya"], ["full", "#/add"], ["full", "#/add/review/i_review"], ["full", "#/add/review/i_photo"],
  ["full", "#/health?member=m_maya&kind=history", async (p) => {
    await p.locator(".matrix-value").first().click();
    await p.locator(".matrix-chosen").waitFor();
  }],
  ["empty", "#/today"], ["offline", "#/today"],
  ["offline", "#/today", async (p) => { await p.getByRole("button", { name: "Look up a test" }).click(); }],
  ["full", "#/health?member=m_maya", async (p) => {
    await p.getByRole("button", { name: "Enter results" }).click();
    await p.getByRole("button", { name: "Add another test" }).click();
  }],
  ["full", "#/add", async (p) => {
    await p.getByRole("button", { name: "Type or paste lab results" }).click();
    await p.getByRole("radio", { name: "Paste a table" }).click();
  }],
  ["full", "#/settings/privacy"], ["full", "#/settings/advanced"],
  ["full", "#/health?member=m_maya", async (p) => {
    await p.locator(".review-tap").first().click();
    await p.locator(".review-cols input").first().check();
    await p.getByRole("button", { name: "Save a question" }).click();
  }],
  ["full", "#/today", async (p) => { await p.locator("button.sidebar-add").click(); }],
  ["full", "#/medicines?member=m_anika", async (p) => { await p.getByRole("button", { name: "Add a medicine" }).first().click(); }],
  ["full", "#/health?member=m_maya&kind=vital", async (p) => { await p.getByRole("button", { name: "Add a measurement" }).first().click(); }],
];
const b = await launch();
let total = 0;
for (const scheme of ["light", "dark"]) {
  for (const [scenario, hash, act] of PAGES) {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 820 }, colorScheme: scheme, reducedMotion: "reduce" });
    const p = await ctx.newPage();
    await p.goto(`${BASE}/?mock=${scenario}&fast${hash}`);
    await p.waitForSelector(".frame, .welcome");
    await p.waitForTimeout(800);
    if (act) {
      await act(p);
      await p.waitForTimeout(400);
    }
    const res = await violations(p);
    total += res.length;
    if (res.length) console.log(`${scheme} ${hash}\n  ` + res.join("\n  "));
    await ctx.close();
  }
}
await b.close();
console.log(total ? `${total} violations` : "No axe violations");
if (total) process.exitCode = 1;
