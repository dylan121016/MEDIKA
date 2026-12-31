// Debug-only tour of the interface in the real app (macos/tests/tour.sh): visits each screen
// and asks the shell for a named window picture. Runs as the body of an async function.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const bridge = window.webkit.messageHandlers.medika;
const mode = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
// A hidden window (screen locked, window covered) freezes CSS animations at their first frame;
// finish them so the picture shows the settled state.
const snap = async (name) => {
  document.getAnimations().forEach((a) => { try { a.finish(); } catch { /* infinite ones */ } });
  await sleep(150);
  return bridge.postMessage({ type: "debugSnapshot", name: `${mode}-${name}` });
};
const go = async (hash, ms = 2200) => { location.hash = hash; await sleep(ms); };
const click = async (selector, pattern, ms = 1800) => {
  const all = [...document.querySelectorAll(selector)];
  const el = pattern ? all.find((e) => pattern.test(e.textContent || "")) : all[0];
  if (!el) return false;
  el.click();
  await sleep(ms);
  return true;
};
const active = () => {
  const a = document.activeElement;
  return a ? `${a.tagName.toLowerCase()}${a.getAttribute("placeholder") ? ` "${a.getAttribute("placeholder")}"` : ""}` : "none";
};
const escape = async () => {
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await sleep(500);
};
const out = { mode, visibility: document.visibilityState };

for (let i = 0; i < 40 && !document.querySelector("#main"); i++) await sleep(250);
if (!document.querySelector("#main")) {
  await snap("welcome");
  out.welcome = true;
  return out;
}

await go("#/today");
await snap("today");
await bridge.postMessage({ type: "debugCommand", command: "ask" });
await sleep(800);
out.askCommandOnToday = { hash: location.hash, focused: active() };
await go("#/today");
out.panelOpened = await click(".result-row");
await snap("side-panel");
await escape();

await go("#/ask");
await snap("ask-empty");
document.body.focus();
await bridge.postMessage({ type: "debugCommand", command: "ask" });
await sleep(800);
out.askCommandOnAsk = { hash: location.hash, focused: active() };

await go("#/health");
await snap("health");
out.healthDetail = await click(".series-row", /LDL|A1c/i, 2500);
await snap("health-detail");

await go("#/family");
await snap("family");
out.personPage = await click(".person-card", null, 2500);
await snap("family-person");

await go("#/records", 2500);
await snap("records");
const scroller = [...document.querySelectorAll("*")].find(
  (e) => e.scrollHeight > e.clientHeight + 200 && /(auto|scroll)/.test(getComputedStyle(e).overflowY));
if (scroller) { scroller.scrollTop = 900; await sleep(700); }
out.recordsScrolled = !!scroller;
await snap("records-scrolled");
if (scroller) scroller.scrollTop = 0;
out.viewer = await click(".tl-item", /report|pdf|scan|x-ray|letter|summary|document/i, 2500);
await snap("records-viewer");
await escape();

await go("#/settings/advanced");
await snap("settings-advanced");
return out;
