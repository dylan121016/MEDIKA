// Phase "firstrun": a fresh vault. A file opened with MEDIKA before the agreement must wait,
// then reach Add a record once the person has agreed.
let waiting = 0;
window.addEventListener("medika:files-waiting", () => waiting++);
out.welcomeShown = !document.querySelector("#main");
await snap("firstrun-ready"); // flows.sh waits for this picture, then runs `open -a MEDIKA.app FILE`
await waitFor(() => waiting > 0, 30000);
await sleep(1500);
out.filesWaitingAtWelcome = waiting;
out.stillWelcome = !document.querySelector("#main");
out.importsBeforeConsent = (await api("GET", "/api/imports")).status;
await snap("firstrun-after-open");

// Walk the first run the way a person would.
out.getStarted = await clickText("button", /Get started/, 1200);
const box = await waitFor(() => document.querySelector("input[type=checkbox]"));
if (box) { box.click(); await sleep(400); }
out.agreed = await clickText("button", /Agree and continue/, 2500);
out.consentAccepted = (await api("GET", "/api/status")).data?.consent_accepted;
const name = await waitFor(() => document.querySelector(".welcome-form input[type=text], .welcome-form input:not([type])"));
if (name) { setValue(name, "Sam Tester"); await sleep(300); }
out.savedMe = await clickText(".welcome-form button", /Continue/, 2500);
for (let i = 0; i < 6 && !document.querySelector("#main"); i++) {
  const primary = [...document.querySelectorAll(".welcome-actions button")].filter((b) => !b.disabled && /primary/.test(b.className)).pop();
  if (!primary) break;
  out[`welcomeStep${i}`] = primary.textContent.trim();
  primary.click();
  await sleep(2500);
}
out.reachedApp = !!document.querySelector("#main");
await go("#/add", 3000);
out.waitingListed = (document.querySelector("#main")?.innerText || "").includes("sample-lab");
const imports = await api("GET", "/api/imports");
out.importsAfterConsent = Array.isArray(imports.data) ? imports.data.length : imports.status;
await snap("firstrun-waiting-files");
const add = [...document.querySelectorAll("[class*=waiting] button")].find((b) => /^Add/.test((b.textContent || "").trim()));
out.addClicked = add ? add.textContent.trim() : null;
if (add) { add.click(); await sleep(3000); }
const after = await api("GET", "/api/imports");
out.importsAfterAdd = Array.isArray(after.data) ? after.data.map((i) => `${i.label}: ${i.status}`) : after.status;
return out;
