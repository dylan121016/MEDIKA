// Phase "restore": a fresh vault; "Restore from a backup" on the first Welcome step.
const FIX = window.__fixtures;
// Note the restore request's answer the moment it arrives (the page may reload after it).
const realFetch = window.fetch;
window.fetch = async (...args) => {
  const r = await realFetch(...args);
  const url = String(args[0] && args[0].url || args[0]);
  if (url.includes("/api/vault/restore")) {
    let body = "";
    try { body = (await r.clone().text()).slice(0, 300); } catch { /* stream */ }
    await call({ type: "debugNote", note: { restore: r.status, body } });
  }
  return r;
};
out.welcomeShown = !document.querySelector("#main");
const label = await waitFor(() => [...document.querySelectorAll("label")].find((l) => /Restore from a backup/.test(l.textContent || "")));
out.restoreButton = !!label;
if (label) { out.click = await call({ type: "debugGestureClick", selector: 'input[accept=".medikabackup,.zip"]' }); await sleep(2000); }
const pass = await waitFor(() => document.querySelector("#restore-form input"), 8000);
out.passphraseAsked = !!pass;
await snap("restore-dialog");
if (pass) {
  setValue(pass, FIX.passphrase);
  await sleep(300);
  await call({ type: "debugNote", note: { step: "about to replace" } });
  out.replaceClicked = await clickText("button", /Replace with the backup/, 8000);
}
out.dialogText = (document.querySelector("[role=dialog]")?.innerText || "").slice(0, 300);
out.status = (await api("GET", "/api/status")).data;
const members = await api("GET", "/api/members");
out.members = Array.isArray(members.data) ? members.data.map((m) => m.name) : members.status;
out.reachedApp = !!document.querySelector("#main");
await snap("restore-result");
return out;
