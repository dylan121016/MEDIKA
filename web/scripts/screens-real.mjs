// Screenshots against a real server (for example a `medika demo-seed` vault) at 1280×820 into
// ../docs/screens/real/. Each state is set up once and photographed in light, then dark, so
// both pictures show the same thing (answers are not regenerated per mode). Never starts model
// downloads. When a model is ready it also covers Ask (an answer with its card, a symptom
// question, an emergency), Explain this and a visit brief, which take a while each.
//
//   node scripts/screens-real.mjs http://127.0.0.1:PORT TOKEN [FRESH_BASE FRESH_TOKEN]
//
// The optional second server is a fresh vault, for the Welcome (first run) pictures.

import { existsSync, mkdirSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";

const [base, token, freshBase, freshToken] = process.argv.slice(2);
if (!base) throw new Error("Usage: node scripts/screens-real.mjs http://127.0.0.1:PORT TOKEN [FRESH_BASE FRESH_TOKEN]");
const url = (b, t) => (t ? `${b.replace(/\/+$/, "")}/?token=${encodeURIComponent(t)}` : b);
const OUT = new URL("../../docs/screens/real/", import.meta.url).pathname;
const SLOW = 180_000; // a real answer with thinking can take a minute or two
mkdirSync(OUT, { recursive: true });

function exe() {
  if (process.env.PW_CHROMIUM) return process.env.PW_CHROMIUM;
  const dir = join(homedir(), "Library/Caches/ms-playwright");
  if (!existsSync(dir)) return undefined;
  for (const s of readdirSync(dir).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()) {
    const p = join(dir, s, "chrome-headless-shell-mac-arm64/chrome-headless-shell");
    if (existsSync(p)) return p;
  }
}

const b = await chromium.launch({ executablePath: exe() });

/** One state, two pictures: the same page in light, then dark. */
async function both(p, name) {
  await p.waitForTimeout(300);
  await p.emulateMedia({ colorScheme: "light" });
  await p.waitForTimeout(150);
  await p.screenshot({ path: join(OUT, `${name}-light.png`) });
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForTimeout(150);
  await p.screenshot({ path: join(OUT, `${name}-dark.png`) });
  await p.emulateMedia({ colorScheme: "light" });
}

async function newPage(start) {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 820 }, colorScheme: "light", reducedMotion: "reduce" });
  const p = await ctx.newPage();
  await p.route(/\/api\/models\/(followups\/start|[^/]+\/download)/, (r) => r.fulfill({ status: 202, contentType: "application/json", body: "[]" }));
  await p.goto(start);
  await p.waitForSelector(".frame, .welcome");
  return { ctx, p };
}

const go = async (p, hash) => {
  await p.evaluate((h) => (location.hash = h), hash);
  await p.waitForTimeout(700);
};
/** Wait until a result page has its chart (never photograph the loading shape). */
const chartReady = (p) => p.waitForSelector(".chart svg, .chart-empty", { timeout: 20_000 });

// ---------------------------------------------------------------- Welcome on a fresh vault
if (freshBase) {
  const { ctx, p } = await newPage(url(freshBase, freshToken));
  if (await p.$(".welcome")) {
    await both(p, "welcome-1-promise");
    await p.getByRole("button", { name: "Get started" }).click();
    await both(p, "welcome-2-agreement");
    await p.getByRole("checkbox").check();
    await p.getByRole("button", { name: "Agree and continue" }).click();
    await p.getByLabel("Your name").fill("Elena Rivera");
    await both(p, "welcome-3-family");
    await p.getByRole("button", { name: "Continue" }).first().click();
    await p.waitForTimeout(500);
    await p.getByRole("button", { name: /Continue with just me/ }).click();
    await both(p, "welcome-4-ready");
    await p.getByRole("button", { name: "Continue", exact: true }).click();
    await both(p, "welcome-5-records");
  } else {
    console.log("The fresh server is past Welcome; skipping those pictures.");
  }
  await ctx.close();
}

// ---------------------------------------------------------------- the seeded family
const { ctx, p } = await newPage(url(base, token));
if (await p.$(".welcome")) throw new Error("Finish Welcome on this vault first.");
const members = await p.evaluate(async () => (await (await fetch("./api/members")).json()).map((m) => m.id));

const shots = [
  ["today", "#/today"],
  ["today-below", "#/today", async () => p.evaluate(() => document.querySelector(".main")?.scrollTo(0, 820))],
  ["health", `#/health?member=${members[0]}`],
  ["health-trends", `#/health?member=${members[0]}&kind=vital`],
  ["health-bp", `#/health/blood_pressure?member=${members[3]}&kind=vital`, () => chartReady(p)],
  ["health-detail", `#/health/hba1c?member=${members[3]}`, () => chartReady(p)],
  ["health-ldl", `#/health/ldl?member=${members[0]}`, () => chartReady(p)],
  ["family", "#/family"],
  ["person", `#/family/${members[3]}`],
  ["records", "#/records"],
  ["record-panel", "#/records", async () => {
    await p.locator(".tl-item").first().click();
    const sub = p.locator(".tl-group-items .tl-item").first();
    if (await sub.count()) await sub.click();
    await p.waitForSelector(".sheet .record-view, .viewer", { timeout: 10_000 }).catch(() => {});
  }],
  ["document-viewer", "#/records?f=5", async () => {
    const thumb = p.locator(".tl-thumb").first();
    if (await thumb.count()) {
      await thumb.click();
      await p.waitForSelector(".viewer", { timeout: 10_000 });
    } else console.log("No documents in this vault: document-viewer shows the empty Documents filter.");
  }],
  ["medicines", "#/medicines"],
  ["visits", "#/visits"],
  ["add", "#/add"],
  ["settings-privacy", "#/settings/privacy"],
  ["settings-backup", "#/settings/backup"],
  ["settings-advanced", "#/settings/advanced"],
  ["settings-about", "#/settings/about"],
];

const ready = await p.evaluate(async () => (await (await fetch("./api/status")).json()).ready);
if (ready) {
  const waitDone = async () => {
    await p.waitForFunction(() => !document.querySelector(".send-btn.is-stop"), null, { timeout: SLOW });
    await p.waitForTimeout(600);
  };
  const ask = (q, member) => async () => {
    await p.evaluate(({ m }) => (location.hash = `#/ask?member=${m}`), { m: member });
    await p.waitForSelector("#composer");
    await p.locator("#composer").fill(q);
    await p.keyboard.press("Enter");
    await waitDone();
  };
  const atCard = async () => p.evaluate(() => document.querySelector(".answer-card")?.scrollIntoView({ block: "start" }));
  shots.push(
    ["ask-answer", "#/today", async () => { await ask("Is my LDL cholesterol going up, and should I worry?", members[0])(); }],
    ["ask-card", null, atCard],
    ["ask-symptom", "#/today", async () => { await ask("Lucy has had a fever of 101 and a sore throat since yesterday. What should we do?", members[2])(); await atCard(); }],
    ["ask-emergency", "#/today", async () => { await ask("My mother has crushing chest pain and is short of breath and sweating", members[3])(); }],
    ["explain", `#/health/hba1c?member=${members[3]}`, async () => {
      await chartReady(p);
      await p.getByRole("button", { name: "Explain this" }).click();
      await p.waitForFunction(() => !!document.querySelector(".explain") && ![...document.querySelectorAll(".explain button")].some((x) => x.textContent?.includes("Stop")), null, { timeout: SLOW });
    }],
    ["visit-brief", "#/visits", async () => {
      await p.locator(".visit-row").first().click();
      await p.waitForTimeout(800);
      await p.getByRole("button", { name: /Prepare the brief|Prepare again/ }).first().click();
      await p.waitForFunction(() => !!document.querySelector(".paper") && ![...document.querySelectorAll(".brief-actions button")].some((x) => x.textContent?.includes("Stop")), null, { timeout: SLOW });
    }],
  );
} else {
  console.log("No model ready: skipping Ask, Explain this and the visit brief.");
}

for (const [name, hash, act] of shots) {
  await p.keyboard.press("Escape").catch(() => {});
  if (hash) await go(p, hash);
  if (act) await act();
  await both(p, name);
}
await ctx.close();
await b.close();
console.log("real screenshots in", OUT);
