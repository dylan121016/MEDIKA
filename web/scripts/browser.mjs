// Use an explicit path first, then the Mac browser cache if present.
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { chromium, webkit } from "playwright";

function cached(prefix, file) {
  const dir = join(homedir(), "Library/Caches/ms-playwright");
  if (!existsSync(dir)) return undefined;
  for (const s of readdirSync(dir).filter(d => d.startsWith(prefix)).sort().reverse()) {
    const p = join(dir, s, file);
    if (existsSync(p)) return p;
  }
}

export function launch() {
  if (process.env.PW_WEBKIT) return webkit.launch({
    executablePath: process.env.PW_WEBKIT_PATH || cached("webkit-", "pw_run.sh"),
  });
  return chromium.launch({
    executablePath: process.env.PW_CHROMIUM || cached("chromium_headless_shell-", "chrome-headless-shell-mac-arm64/chrome-headless-shell"),
  });
}
