// Only used in a signed debug build against two disposable vaults.
const until = async (selector) => {
  for (let i = 0; i < 200; i++) {
    const node = document.querySelector(selector);
    if (node) return node;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw Error("Missing " + selector);
};
const call = (type) => window.webkit.messageHandlers.medika.postMessage({type});
const status = await fetch("./api/status").then(r => r.json());
if (!status.sample) {
  const intro = await until(".welcome-intro");
  const start = [...intro.querySelectorAll("button")].find(b => b.textContent.includes("Explore a sample family"));
  if (!start || !window.medikaShell.openSample || window.medikaShell.closeSample) throw Error("No sample launcher");
  start.click();
  await call("openSample"); // re-focus instead of starting a second sample process
  return { window: "main", firstRun: !status.consent_accepted, port: location.port };
}
if (!window.medikaShell.closeSample || window.medikaShell.openSample || window.medikaShell.receiveHealth ||
    window.medikaShell.reportFolder || window.medikaShell.sendVisit) throw Error("Wrong capabilities");
for (const type of ["openFiles", "receiveHealth", "reportFolder", "sendVisit", "openSample"]) {
  const rejected = await call(type).then(() => false, () => true);
  if (!rejected) throw Error("Unexpected permission " + type);
}
if (status.ready || status.consent_accepted) throw Error("Setup was inherited");
(await until(".welcome-agreement input")).click();
(await until(".welcome-actions .btn-primary:not(:disabled)")).click();
(await until(".sample-stops a")).click();
await until(".hd-history .link-cell");
const summary = { window: "tour", count: document.querySelectorAll(".hd-history .link-cell").length, port: location.port };
const end = await until(".sample-notice button");
setTimeout(() => end.click(), 500);
return summary;
