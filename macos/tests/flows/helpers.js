// Shared helpers for the flow checks (macos/tests/flows.sh prepends this to each phase).
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const bridge = window.webkit.messageHandlers.medika;
const call = (msg) => bridge.postMessage(msg).then((v) => v, (e) => "rejected: " + e.message);
const finishAnimations = () => document.getAnimations().forEach((a) => { try { a.finish(); } catch { /* infinite */ } });
const snap = async (name) => { finishAnimations(); await sleep(150); return call({ type: "debugSnapshot", name }); };
const go = async (hash, ms = 2000) => { location.hash = hash; await sleep(ms); };
const waitFor = async (fn, ms = 10000) => {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { const v = fn(); if (v) return v; } catch { /* not yet */ }
    await sleep(150);
  }
  return null;
};
const byText = (selector, pattern) =>
  [...document.querySelectorAll(selector)].find((e) => pattern.test((e.textContent || "").trim()) && !e.disabled);
const clickText = async (selector, pattern, ms = 900) => {
  const el = await waitFor(() => byText(selector, pattern), 6000);
  if (!el) return false;
  el.click();
  await sleep(ms);
  return true;
};
const setValue = (el, value) => {
  const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
};
const api = async (method, path, body) => {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch { /* not json */ }
  return { status: r.status, data };
};
const pngFile = (name) => {
  // A tiny real PNG (1x1), for paste and drop tests.
  const b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  return new File([bytes], name, { type: "image/png" });
};
const out = { visibility: document.visibilityState };
for (let i = 0; i < 60 && !document.querySelector("#main") && !document.querySelector(".welcome, [class*=welcome]"); i++) await sleep(250);
