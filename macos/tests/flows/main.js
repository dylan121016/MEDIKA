// Phase "main": a consented demo vault. Every bridge flow the interface uses.
// Env given by flows.sh: MEDIKA_SELFTEST_PICK = a lab PDF and a chest X-ray PNG.
const FIX = window.__fixtures; // set by flows.sh
const step = async (name, fn) => {
  try { out[name] = await fn(); } catch (e) { out[name] = "error: " + (e && e.message); }
};
const importCount = async () => { const r = await api("GET", "/api/imports"); return Array.isArray(r.data) ? r.data.length : `status ${r.status}`; };
const chips = () => document.querySelectorAll(".attach-chip").length;

await go("#/today");

await step("addMenu", async () => {
  document.querySelector(".sidebar-add").click();
  await sleep(600);
  const open = !!document.querySelector(".add-menu-list[role=menu]");
  await snap("flows-add-menu");
  const clicked = await clickText(".add-menu-list [role=menuitem]", /Add files/);
  return { menuOpens: open, addFilesClicked: clicked, hash: location.hash };
});

await step("openFilesFromAddRecord", async () => {
  await go("#/add", 2200);
  const before = await importCount();
  const btn = [...document.querySelectorAll(".dropzone-wrap button, .dropzone button")].find((b) => /choose|browse|files|add/i.test(b.textContent || ""));
  if (!btn) return { error: "no choose button", buttons: [...document.querySelectorAll(".dropzone-wrap button")].map((b) => b.textContent) };
  btn.click();
  await sleep(3500);
  const after = await importCount();
  const text = document.querySelector("#main")?.innerText || "";
  await snap("flows-openfiles-add");
  return { button: btn.textContent.trim(), before, after,
           refusedShown: /not added/i.test(text) && text.includes("in-temp-folder.pdf"),
           refusedReasonShown: text.includes("MEDIKA only adds files from your own folders") };
});

await step("openFilesBridgeReply", async () => {
  // The same call the Add a record button makes; the preset choice has one file the
  // importers refuse (a system temp folder) and one they accept.
  const r = await call({ type: "openFiles" });
  return r;
});

await step("attachPlus", async () => {
  await go("#/ask", 2200);
  const before = chips();
  const plus = document.querySelector(".attach-btn");
  if (!plus) return { error: "no .attach-btn" };
  const how = await call({ type: "debugGestureClick", selector: ".attach-btn" });
  await waitFor(() => chips() > before, 8000);
  await sleep(1500);
  await snap("flows-ask-attach");
  return { click: how, before, after: chips(), words: [...document.querySelectorAll(".attach-chip span")].map((s) => s.textContent) };
});

await step("pasteImage", async () => {
  const box = document.querySelector("textarea");
  box.focus();
  const before = chips();
  const dt = new DataTransfer();
  dt.items.add(pngFile("pasted.png"));
  const ev = new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: dt });
  if (!ev.clipboardData) Object.defineProperty(ev, "clipboardData", { value: dt });
  box.dispatchEvent(ev);
  await waitFor(() => chips() > before, 6000);
  return { before, after: chips(), defaultPrevented: ev.defaultPrevented };
});

await step("dropFileOnAsk", async () => {
  const before = chips();
  const dt = new DataTransfer();
  dt.items.add(pngFile("dropped.png"));
  const target = document.querySelector("textarea")?.closest("form, section, div") || document.querySelector("#main");
  for (const type of ["dragenter", "dragover", "drop"]) {
    target.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
    await sleep(100);
  }
  await waitFor(() => chips() > before, 6000);
  return { before, after: chips() };
});

await step("dropFileOnAddRecord", async () => {
  await go("#/add", 2000);
  const before = await importCount();
  const zone = document.querySelector(".dropzone");
  if (!zone) return { error: "no .dropzone" };
  const dt = new DataTransfer();
  dt.items.add(pngFile("dropped-on-add.png"));
  for (const type of ["dragenter", "dragover", "drop"]) {
    zone.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
    await sleep(100);
  }
  await sleep(3000);
  return { before, after: await importCount() };
});

// A folder dropped on the window (native path), on Today, Ask and Add a record.
for (const where of ["today", "ask", "records"]) {
  await step(`folderDrop_${where}`, async () => {
    await go(`#/${where}`, 1800);
    await call({ type: "debugDrop", paths: [FIX.folder] });
    await sleep(2500);
    const text = document.querySelector("#main")?.innerText || "";
    await snap(`flows-folder-drop-${where}`);
    return { hash: location.hash, listed: text.includes(FIX.folderName),
             addMenuOpen: !!document.querySelector(".add-menu-list[role=menu]") };
  });
}

await step("waitingFilesImport", async () => {
  await go("#/add", 1500);
  const before = await importCount();
  const listed = (document.querySelector("#main")?.innerText || "").includes(FIX.folderName);
  const btn = [...document.querySelectorAll("#main button")].find((b) => /^(Add|Read|Import|Bring in)/i.test((b.textContent || "").trim()) && b.closest("[class*=waiting]"));
  const buttons = [...document.querySelectorAll("[class*=waiting] button")].map((b) => b.textContent.trim());
  if (btn) { btn.click(); await sleep(3000); }
  return { listed, buttons, clicked: btn ? btn.textContent.trim() : null, before, after: await importCount() };
});

const menuState = () => {
  const a = document.activeElement;
  return {
    hash: location.hash,
    menuOpen: !!document.querySelector(".add-menu-list[role=menu]"),
    focusInMenu: !!(a && a.closest && a.closest(".add-menu-list")),
    focused: a ? (a.textContent || a.tagName).trim().slice(0, 30) : "none",
  };
};
const esc = async () => { await call({ type: "debugKey", key: "\u001b", keyCode: 53, modifiers: [] }); await sleep(800); };

await step("keys", async () => {
  await go("#/records", 1500);
  await call({ type: "debugKey", key: "n", modifiers: ["cmd"] });
  await sleep(1000);
  const cmdN = menuState();
  await esc();
  const afterEsc = menuState();
  await call({ type: "debugMenu", title: "Add a Record…" });
  await sleep(1000);
  const menuBar = menuState();
  await esc();
  const menuBarEsc = menuState();
  await go("#/records", 1200);
  await call({ type: "debugKey", key: "k", modifiers: ["cmd"] });
  await sleep(1200);
  const a = document.activeElement;
  const k = { hash: location.hash, focused: a ? a.tagName + (a.placeholder ? ` "${a.placeholder}"` : "") : "none" };
  await call({ type: "debugKey", key: ",", modifiers: ["cmd"] });
  await sleep(1200);
  return { cmdN, afterEsc, menuBar, menuBarEsc, cmdK: k, cmdComma: location.hash };
});

await step("openWithWhileRunning", async () => {
  await go("#/today", 1500);
  let seen = 0;
  const on = () => seen++;
  window.addEventListener("medika:files-waiting", on);
  await snap("openwith-ready"); // flows.sh then runs `open -a MEDIKA.app sample-lab.pdf`
  await waitFor(() => seen > 0, 30000);
  await sleep(2500);
  window.removeEventListener("medika:files-waiting", on);
  const text = document.querySelector("#main")?.innerText || "";
  await snap("flows-openwith-running");
  return { event: seen, hash: location.hash, listed: text.includes("sample-lab"),
           addMenuOpen: !!document.querySelector(".add-menu-list[role=menu]") };
});

await step("printBrief", async () => {
  const members = (await api("GET", "/api/members")).data || [];
  const m = members[0];
  const v = await api("POST", "/api/visits", { member_id: m.id, title: "Check-up", visit_date: "2026-12-20", reason: "Yearly check-up" });
  const patched = await api("PATCH", `/api/visits/${v.data.id}`, { brief_md: "# Visit brief\n\nSynthetic brief for the print test." });
  await go(`#/visits/${v.data.id}`, 2500);
  const clicked = await clickText("button", /Print or save as PDF/, 4000);
  return { visit: v.status, patch: patched.status, clicked };
});

await step("revealInFinder", async () => {
  await go("#/settings/privacy", 2500);
  const clicked = await clickText("button", /Show in Finder/);
  return { clicked };
});

await step("openExternal", async () => {
  await go("#/settings/about", 2000);
  const repo = await clickText("button, a", /github|source|project/i);
  const medline = await call({ type: "openExternal", url: "https://medlineplus.gov/cholesterol.html" });
  const dailymed = await call({ type: "openExternal", url: "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=6a1b2c3d" });
  const other = await call({ type: "openExternal", url: "https://example.com/" });
  await go("#/medicines", 2500);
  const labelLinks = [...document.querySelectorAll("a[href*='dailymed'], a[href*='medlineplus']")].map((a) => a.href).slice(0, 3);
  return { repoButtonClicked: repo, medline, dailymed, other, labelLinksOnMedicines: labelLinks };
});

await step("width800", async () => {
  const size = await call({ type: "debugResize", width: 800, height: 700 });
  for (const h of ["today", "ask", "add", "records", "health"]) {
    await go(`#/${h}`, 1500);
    await snap(`flows-800-${h}`);
  }
  const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
  await call({ type: "debugResize", width: 1200, height: 800 });
  return { size, horizontalOverflowOnHealth: overflow };
});

await step("appearanceLive", async () => {
  await go("#/today", 1200);
  await call({ type: "debugAppearance", mode: "dark" });
  await sleep(800);
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const bgDark = getComputedStyle(document.body).backgroundColor;
  await snap("flows-live-dark");
  await call({ type: "debugAppearance", mode: "light" });
  await sleep(800);
  const light = !matchMedia("(prefers-color-scheme: dark)").matches;
  const bgLight = getComputedStyle(document.body).backgroundColor;
  await call({ type: "debugAppearance", mode: "system" });
  return { darkFollows: dark, lightFollows: light, bgDark, bgLight };
});

await step("startLongImport", async () => {
  const members = (await api("GET", "/api/members")).data || [];
  const r = await api("POST", "/api/imports/path", { path: FIX.bigImport, member_id: members[0].id });
  await sleep(1500);
  const list = (await api("GET", "/api/imports")).data || [];
  return { status: r.status, imports: list.slice(0, 3).map((i) => `${i.label || i.source}: ${i.status} ${Math.round((i.progress || 0) * 100)}%`) };
});

return out;
