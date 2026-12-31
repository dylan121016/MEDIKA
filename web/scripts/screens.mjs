// Screenshots every screen against the mock, in light and dark, at 1280×820 and 1000×700 (review screens also at 800×800).
//
//   VITE_MOCK=1 pnpm exec vite --port 5181 &   (the mock API)
//   node scripts/screens.mjs [filter]          (writes ../docs/screens/*.png)
//
// Uses Playwright's Chromium. If this Playwright version's browser is not installed, set
// PW_CHROMIUM to a Chromium or chrome-headless-shell binary.

import { mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { existsSync, readdirSync } from "node:fs";
import { chromium } from "playwright";

const BASE = process.env.MEDIKA_WEB ?? "http://127.0.0.1:5181";
const OUT = new URL("../../docs/screens/", import.meta.url).pathname;
const filter = process.argv[2] ?? "";

function cachedChromium() {
  if (process.env.PW_CHROMIUM) return process.env.PW_CHROMIUM;
  const dir = join(homedir(), "Library/Caches/ms-playwright");
  if (!existsSync(dir)) return undefined;
  const shells = readdirSync(dir).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse();
  for (const s of shells) {
    const p = join(dir, s, "chrome-headless-shell-mac-arm64/chrome-headless-shell");
    if (existsSync(p)) return p;
  }
  return undefined;
}

// A tiny synthetic photo and PDF for the attachment shots (nobody's data).
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAKElEQVR42mP8z8Dwn4EIwMgwqmBUwaiCUQWjCkYVjCoYVTCqYFQBAwMAz1QfAYnS+DUAAAAASUVORK5CYII=",
  "base64",
);
const FILES = [
  { name: "rash.png", mimeType: "image/png", buffer: PNG },
  { name: "lab_report.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic") },
];

/** [name, scenario, hash, optional action] */
const SHOTS = [
  ["01-welcome-promise", "fresh", "#/"],
  ["02-welcome-agreement", "fresh", "#/", async (p) => { await p.getByRole("button", { name: "Get started" }).click(); }],
  ["03-welcome-family", "fresh", "#/", async (p) => {
    await p.getByRole("button", { name: "Get started" }).click();
    await p.getByRole("checkbox").check();
    await p.getByRole("button", { name: "Agree and continue" }).click();
    await p.getByLabel("Your name").fill("Maya Shah");
    await p.getByLabel("Birthday").fill("1988-04-12");
    await p.getByRole("button", { name: "Continue" }).first().click();
    await p.waitForTimeout(300);
    await p.getByRole("button", { name: "Add someone" }).click();
    await p.getByLabel("Name").fill("Anika");
  }],
  ["04-welcome-ready", "fresh", "#/", async (p) => {
    await p.getByRole("button", { name: "Get started" }).click();
    await p.getByRole("checkbox").check();
    await p.getByRole("button", { name: "Agree and continue" }).click();
    await p.getByLabel("Your name").fill("Maya Shah");
    await p.getByRole("button", { name: "Continue" }).first().click();
    await p.waitForTimeout(300);
    await p.getByRole("button", { name: /Continue with just me/ }).click();
    await p.getByRole("button", { name: "Start download" }).click();
    await p.waitForTimeout(1500);
  }],
  ["05-welcome-records", "fresh", "#/", async (p) => {
    await p.getByRole("button", { name: "Get started" }).click();
    await p.getByRole("checkbox").check();
    await p.getByRole("button", { name: "Agree and continue" }).click();
    await p.getByLabel("Your name").fill("Maya Shah");
    await p.getByRole("button", { name: "Continue" }).first().click();
    await p.waitForTimeout(300);
    await p.getByRole("button", { name: /Continue with just me/ }).click();
    await p.getByRole("button", { name: "Continue", exact: true }).click();
  }],
  ["10-today", "full", "#/today"],
  ["11-today-below", "full", "#/today", async (p) => { await p.evaluate(() => document.querySelector(".main")?.scrollTo(0, 820)); }],
  ["12-today-empty", "empty", "#/today"],
  ["13-today-downloading", "downloading", "#/today"],
  ["14-today-attach", "full", "#/today", async (p) => {
    await p.locator(".today-ask input[type=file]").setInputFiles(FILES);
    await p.locator("#today-ask").fill("Is this rash related to the new antibiotic?");
    await p.waitForTimeout(500);
  }],
  ["20-ask-empty", "full", "#/ask"],
  ["27-ask-attach", "full", "#/ask/c_chol", async (p) => {
    await p.locator(".composer input[type=file]").setInputFiles(FILES);
    await p.waitForTimeout(400);
    await p.locator("#composer").fill("Here is my newest lab report. Has my LDL changed?");
  }],
  ["28-ask-attach-sent", "full", "#/ask/c_chol", async (p) => {
    await p.locator(".composer input[type=file]").setInputFiles(FILES);
    await p.waitForTimeout(400);
    await p.locator("#composer").fill("Here is my newest lab report. Has my LDL changed?");
    await p.keyboard.press("Enter");
    await p.waitForTimeout(900);
    await p.evaluate(() => {
      const t = document.querySelector(".ask-thread");
      const u = [...document.querySelectorAll(".turn-user")].pop();
      if (t && u) { t.style.scrollBehavior = "auto"; t.scrollTop = u.offsetTop - 16; }
    });
  }],
  ["21-ask-conversation", "full", "#/ask/c_cough"],
  ["22-ask-card", "full", "#/ask/c_cough", async (p) => { await p.evaluate(() => { const t = document.querySelector(".ask-thread"); t && (t.style.scrollBehavior = "auto", t.scrollTop = t.scrollHeight); }); }],
  ["23-ask-emergency", "full", "#/ask", async (p) => {
    await p.locator("#composer").fill("My dad has crushing chest pain and is sweating and short of breath");
    await p.keyboard.press("Enter");
    await p.waitForSelector(".emergency");
    await p.waitForTimeout(1600);
  }],
  ["24-ask-streaming", "full", "#/ask", async (p) => {
    await p.locator("#composer").fill("Is my iron back to normal?");
    await p.keyboard.press("Enter");
    await p.waitForTimeout(2900);
  }],
  ["25-ask-source-panel", "full", "#/ask/c_chol", async (p) => { await p.locator(".chip-source").first().click(); await p.waitForSelector(".sheet .record-view"); }],
  ["26-ask-reference-panel", "full", "#/ask/c_chol", async (p) => { await p.locator(".chip-source.is-ref").first().click(); await p.waitForTimeout(400); }],
  ["30-add-record", "full", "#/add"],
  ["31-add-guide-apple", "full", "#/add", async (p) => { await p.getByRole("button", { name: /Apple Health/ }).first().click(); await p.waitForTimeout(300); }],
  ["32-add-review", "full", "#/add/review/i_review"],
  ["32b-review-picture", "full", "#/add/review/i_photo", async (p) => { await p.locator(".review-item.is-picture").nth(1).click(); await p.waitForTimeout(200); }],
  ["32d-review-picture-scrolled", "full", "#/add/review/i_photo", async (p) => { await p.evaluate(() => document.querySelector(".main")?.scrollTo({ top: 600 })); await p.waitForTimeout(150); }],
  ["32e-review-picture-fix", "full", "#/add/review/i_photo", async (p) => { await p.locator(".review-item.is-picture").nth(2).getByRole("button", { name: "Fix" }).click(); await p.waitForTimeout(150); }],
  ["32c-review-picture-ask", "full", "#/add/review/i_photo", async (p) => { await p.getByRole("button", { name: "Tick all the unflagged ones" }).click(); await p.locator(".review-ask").scrollIntoViewIfNeeded(); }],
  ["33-add-by-hand", "full", "#/add", async (p) => { await p.locator(".quick-row").scrollIntoViewIfNeeded(); }],
  ["34-add-menu", "full", "#/today", async (p) => { await p.locator("button.sidebar-add").click(); await p.waitForTimeout(200); }],
  ["35-quick-medicine", "full", "#/medicines?member=m_anika", async (p) => { await p.getByRole("button", { name: "Add a medicine" }).first().click(); await p.waitForTimeout(300); }],
  ["36-quick-measurement", "full", "#/health?member=m_maya&kind=vital", async (p) => {
    await p.getByRole("button", { name: "Add a measurement" }).first().click();
    await p.waitForTimeout(200);
    await p.locator("input[placeholder='120']").fill("128");
    await p.locator("input[placeholder='80']").fill("84");
  }],
  ["40-health", "full", "#/health?member=m_maya"],
  ["41-health-detail", "full", "#/health/13457-7?member=m_maya"],
  ["41b-health-detail-downloading", "downloading", "#/health/13457-7?member=m_maya"],
  ["41c-health-detail-not-started", "notstarted", "#/health/13457-7?member=m_maya"],
  ["20b-ask-not-started", "notstarted", "#/ask"],
  ["82b-visit-downloading", "downloading", "#/visits/v_nani"],
  ["42-health-explain", "full", "#/health/13457-7?member=m_maya", async (p) => { await p.getByRole("button", { name: "Explain this" }).click(); await p.waitForTimeout(2600); }],
  ["43-health-trends", "full", "#/health?member=m_maya&kind=vital"],
  ["23b-ask-emergency-later", "full", "#/ask/c_cough", async (p) => {
    await p.locator("#composer").fill("Now she says her throat is closing and her lips are swelling");
    await p.keyboard.press("Enter");
    await p.waitForSelector(".emergency");
    await p.waitForTimeout(2500);
  }],
  ["44-health-bp", "full", "#/health/85354-9?member=m_nani&kind=vital"],
  ["45-health-error", "broken", "#/health?member=m_maya"],
  ["50-family", "full", "#/family"],
  ["51-person", "full", "#/family/m_nani"],
  ["52-person-locked", "full", "#/family/m_dev"],
  ["53-person-anika", "full", "#/family/m_anika"],
  ["60-records", "full", "#/records"],
  ["61-records-viewer", "full", "#/records?member=m_nani", async (p) => { await p.locator(".tl-thumb").first().click(); await p.waitForTimeout(500); }],
  ["70-medicines", "full", "#/medicines"],
  ["71-medicines-labels", "full", "#/medicines?member=m_nani", async (p) => { await p.locator(".label-check").scrollIntoViewIfNeeded(); }],
  ["72-medicine-label", "full", "#/medicines?member=m_nani", async (p) => { await p.getByRole("button", { name: "The label" }).first().click(); await p.waitForTimeout(500); }],
  ["80-visits", "full", "#/visits"],
  ["81-visit-brief", "full", "#/visits/v_maya"],
  ["82-visit-prepare", "full", "#/visits/v_nani", async (p) => { await p.getByRole("button", { name: "Prepare the brief" }).click(); await p.waitForTimeout(2500); }],
  ["83-family-timeline", "full", "#/timeline"],
  ["84-watchlist", "full", "#/watchlist"],
  ["85-scenarios", "full", "#/scenarios"],
  ["86-scenario-chronic", "full", "#/scenarios/chronic?member=m_nani"],
  ["87-scenario-growth", "full", "#/scenarios/growth?member=m_anika"],
  ["88-scenario-elder", "full", "#/scenarios/elder?member=m_nani"],
  ["89-scenario-checkup", "full", "#/scenarios/checkup?member=m_nani"],
  ["90-settings-privacy", "full", "#/settings/privacy"],
  ["91-settings-advanced", "full", "#/settings/advanced"],
  ["92-settings-backup", "full", "#/settings/backup"],
  ["93-settings-emergency", "full", "#/settings/emergency"],
];

const SIZES = [
  ["1280", { width: 1280, height: 820 }],
  ["1000", { width: 1000, height: 700 }],
];
const THEMES = ["light", "dark"];

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: cachedChromium() });
let n = 0;
for (const [name, scenario, hash, act] of SHOTS) {
  if (filter && !name.includes(filter)) continue;
  for (const theme of THEMES) {
    // The review screens are also checked at 800 px (QA pass 3).
    const sizes = name.startsWith("32") ? [...SIZES, ["800", { width: 800, height: 800 }]] : SIZES;
    for (const [sizeName, viewport] of sizes) {
      const ctx = await browser.newContext({ viewport, colorScheme: theme, deviceScaleFactor: Number(process.env.SCALE ?? 1), reducedMotion: "reduce" });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
      await page.goto(`${BASE}/?mock=${scenario}${name.includes("streaming") || name.includes("prepare") || name.includes("downloading") ? "" : "&fast"}${hash}`);
      await page.waitForSelector(".frame, .welcome, .boot-error", { timeout: 10000 });
      await page.waitForTimeout(700);
      if (act) await act(page);
      await page.waitForTimeout(350);
      const file = join(OUT, `${name}-${theme}-${sizeName}.png`);
      await page.screenshot({ path: file });
      n++;
      if (errors.length) console.log(`  ${name} ${theme} ${sizeName}: ${errors.join(" | ").slice(0, 300)}`);
      await ctx.close();
    }
  }
  console.log("shot", name);
}
await browser.close();
console.log(`${n} screenshots in ${OUT}`);
