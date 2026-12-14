// Contact sheets of docs/screens for review: one sheet per screen (light/dark x 1280/1000).
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright";
import { homedir } from "node:os";
const SRC = new URL("../../docs/screens/", import.meta.url).pathname;
const OUT = process.argv[2];
const filter = process.argv[3] ?? "";
const exe = join(homedir(), "Library/Caches/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-mac-arm64/chrome-headless-shell");
const files = readdirSync(SRC).filter((f) => f.endsWith(".png"));
const names = [...new Set(files.map((f) => f.replace(/-(light|dark)-(1280|1000)\.png$/, "")))].filter((n) => n.includes(filter));
const b = await chromium.launch({ executablePath: exe });
const p = await b.newPage({ viewport: { width: 1600, height: 1000 } });
for (const n of names) {
  const img = (t, s) => `<img src="data:image/png;base64,${readFileSync(join(SRC, `${n}-${t}-${s}.png`)).toString("base64")}">`;
  await p.setContent(`<style>body{margin:0;background:#888;display:grid;grid-template-columns:1280fr 1000fr;gap:6px;padding:6px;font:12px sans-serif}img{width:100%;display:block}</style>${img("light", 1280)}${img("light", 1000)}${img("dark", 1280)}${img("dark", 1000)}`);
  await p.screenshot({ path: join(OUT, `${n}.png`), fullPage: true });
}
await b.close();
console.log(names.length, "sheets");
