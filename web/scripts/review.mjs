// make test-review. Works only against the disposable vault from review.py.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { launch } from "./browser.mjs";

const { REVIEW_PORT, REVIEW_TOKEN } = process.env;
assert(REVIEW_TOKEN && /^\d+$/.test(REVIEW_PORT), "Run make test-review");
const origin = "http://127.0.0.1:" + REVIEW_PORT;
const b = await launch();
try {
  const context = await b.newContext({ reducedMotion: "reduce", viewport: { width: 1280, height: 840 } });
  const p = await context.newPage();
  p.setDefaultTimeout(7000);
  const errors = [], urls = [], messages = [], previews = [], fileRequests = [];
  const go = hash => p.evaluate(s => { window.location.hash = s; }, hash);
  const read = path => p.evaluate(s => fetch("." + s).then(r => r.json()), path);
  p.on("pageerror", e => errors.push(e.message));
  p.on("framenavigated", frame => urls.push(new URL(frame.url()).hash));
  await p.route("**/*", route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.url().includes("private-query-804") || req.postData()?.includes("private-query-804")) {
      errors.push("A test library query left the window");
    }
    if (url.origin !== origin) {
      errors.push("Off-device request to " + url.origin);
      return route.abort();
    }
    const apiPath = url.pathname.replace(/^\/_medika\/[^/]+/, "");
    if (req.method() === "POST" && ["/api/upload", "/api/imports"].includes(apiPath)) fileRequests.push(apiPath);
    if (req.method() === "POST" && url.pathname.endsWith("/messages")) messages.push(req.postDataJSON());
    if (req.method() === "POST" && url.pathname.endsWith("/lab-report")) previews.push(req.postDataJSON());
    return route.continue();
  });
  await p.goto(origin + "/?token=" + REVIEW_TOKEN + "#/today");
  const root = new URL(p.url()).pathname;
  assert.match(root, /^\/_medika\/[a-zA-Z0-9_-]{32}\/$/);
  assert(!p.url().includes(REVIEW_TOKEN));
  assert.deepEqual(await context.cookies(origin + "/"), [], "The root must not receive browser credentials");
  const $ = selector => p.locator(selector);
  const click = name => p.getByRole("button", { name, exact: true }).click();
  const fit = async () => {
    const over = await $(".main").evaluate(async el => {
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (el.scrollWidth <= el.clientWidth + 1) return [];
      return [el, ...el.querySelectorAll("*")].filter(c => c.scrollWidth > c.clientWidth + 1)
        .slice(0, 10).map(c => [c.className, c.clientWidth, c.scrollWidth]);
    });
    assert.deepEqual(over, [], "page is too wide");
  };
  const members = await p.evaluate(() => fetch("./api/members").then(r => r.json()));
  const daniel = members.find(m => m.name === "Daniel Rivera");
  await $(".lab-picks").waitFor();
  await $(".avatar-row [role=radio]").filter({ hasText: "Daniel" }).click();
  await $(".reading-title h3").filter({ hasText: "Hemoglobin A1c" }).waitFor();
  const conversations = await read("/api/conversations");
  await click("Describe a symptom");
  assert.match(await $("#today-ask").inputValue(), /feeling/);
  await click("Quick lookup");
  assert.equal(await $("#today-ask").inputValue(), "");
  await click("Sleep better");
  const book = $(".quick-reading");
  await book.locator("summary").filter({ hasText: /better sleep/i }).click();
  assert.equal(await book.locator("details[open]").count(), 1);
  await $("#today-ask").fill("Throat hurts");
  await $("#today-ask").press("Enter");
  await book.getByRole("heading", { name: "Sore Throat" }).waitFor();
  await click("Read the full guide");
  await $(".record-view").waitFor();
  await p.keyboard.press("Escape");
  await $("#today-ask").fill("I have pressure in the center of my chest and a cold sweat");
  await click("Search health library");
  await $(".today-ask .emergency").waitFor();
  assert.equal(await book.count(), 0);
  assert.deepEqual(await read("/api/conversations"), conversations);
  await $(".question-modes button").first().click();
  assert.match(await $("#today-ask").inputValue(), /feeling/);
  await $("#today-ask").fill("");
  await click("Quick lookup");
  assert.equal(await $("#today-ask").inputValue(), "");
  await $(".question-modes button").first().click();
  // A file in an unsent question must not be in a profile or in the vault.
  const photo = { name: "private-sample.png", mimeType: "image/png", buffer: await $(".avatar-row").screenshot() };
  const document = { name: "private-report.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-draft") };
  await $(".today-ask input[type=file]").setInputFiles([photo, document]);
  await $(".attach-chip img").waitFor();
  assert.match(await $(".attach-chip.is-record").innerText(), /Daniel.*on send/);
  assert.deepEqual(fileRequests, []);
  await click("Remove private-sample.png");
  await click("Remove private-report.pdf");
  assert.deepEqual(fileRequests, []);
  // The file stays in memory when a question names someone else. Confirm
  // that the browser has neither uploaded the draft nor started an answer.
  await $(".today-ask input[type=file]").setInputFiles(document);
  await $(".today-ask textarea").fill("What does Rosa's report say?");
  await $(".today-ask textarea").press("Enter");
  const recipient = $(".turn-profile select");
  await recipient.waitFor();
  assert.equal(await recipient.inputValue(), daniel.id);
  await recipient.selectOption(members.find(m => m.name === "Rosa Delgado").id);
  await p.setViewportSize({ width: 375, height: 740 });
  await fit();
  assert.deepEqual(fileRequests, []);
  assert.deepEqual(messages, []);
  await p.setViewportSize({ width: 1280, height: 840 });
  await go("#/today");
  await $(".avatar-row [role=radio]").filter({ hasText: "Daniel" }).click();
  await $(".reading-title h3").filter({ hasText: "Hemoglobin A1c" }).waitFor();
  await click("Source");
  await p.getByRole("dialog").getByText(/5\.7/).first().waitFor();
  await click("Open page 2 of the original");
  const image = $(".viewer-image img");
  await $(".viewer-mark").waitFor();
  assert.equal(await image.getAttribute("alt"), "Page 2 from Hemoglobin A1c");
  const firstUrl = await image.getAttribute("src");
  assert.ok(firstUrl.startsWith("blob:"));
  assert.match(await $(".viewer-text-body").textContent(), /Hemoglobin A1c/);
  await p.keyboard.press("ArrowLeft");
  await p.getByAltText("Page 1 from Hemoglobin A1c").waitFor();
  assert.equal(await $(".viewer-mark").count(), 0);
  assert.match(await $(".viewer-text-body").textContent(), /LDL Cholesterol/);
  assert.notEqual(await image.getAttribute("src"), firstUrl);
  await click("Back to result");
  await $(".viewer-mark").waitFor();
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForFunction(() => innerWidth === 390);
  await image.evaluate(async el => {
    await el.decode();
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  const bounds = await $(".viewer-image").boundingBox();
  const mark = await $(".viewer-mark").boundingBox();
  assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390 && mark.y > bounds.y && mark.y < bounds.y + bounds.height);
  assert.equal(await $(".viewer").evaluate(el => el.scrollWidth <= el.clientWidth), true);
  await p.setViewportSize({ width: 1280, height: 840 });
  await click("Previous page");
  await p.getByAltText("Page 1 from Hemoglobin A1c").waitFor();
  await p.getByLabel("Go to page").fill("2");
  await p.getByLabel("Go to page").press("Enter");
  await $(".viewer-mark").waitFor();
  await click("Close viewer");
  await $(".record-evidence").waitFor();
  await p.keyboard.press("Escape");
  await p.getByRole("link", { name: "Review all results" }).click();
  await $(".review-tap").first().waitFor();
  await click("Test library");
  const library = p.getByRole("dialog", { name: "Lab test library" });
  const lookup = library.getByRole("searchbox");
  await library.locator("article").first().waitFor();
  assert.ok(await library.locator("article").count() >= 100);
  await lookup.fill("private-query-804");
  await library.getByText("No matching tests").waitFor();
  await lookup.fill("4548-4");
  await library.getByLabel("Only tests in this profile").check();
  await library.getByRole("heading", { name: "Hemoglobin A1c" }).waitFor();
  assert.equal(await library.locator("article").count(), 1);
  await library.getByRole("button", { name: "A1c and daily glucose" }).click();
  const guide = p.getByRole("dialog", { name: "A1c and daily glucose" });
  await guide.getByText(/Based on MedlinePlus/).waitFor();
  await p.keyboard.press("Escape");
  await guide.waitFor({ state: "hidden" });
  assert.ok(urls.every(url => !url.includes("private-query-804")));
  const search = p.getByRole("searchbox");
  await search.fill("a1c");
  assert.equal(await $(".review-tap").count(), 1);
  await search.clear();
  await $(".review-tap").first().click();
  assert.equal(await $(".reading-source").count(), 2);
  await click("Read the guide");
  await guide.getByText("A question for your clinician").waitFor();
  await p.keyboard.press("Escape");
  await guide.waitFor({ state: "hidden" });
  await $(".paired-source").first().click();
  await p.getByRole("dialog").waitFor();
  await p.keyboard.press("Escape");
  await click("Save a question");
  const question = "Are these two results from the same lab?";
  const editor = $(".visit-question textarea");
  await editor.click();
  await editor.selectText();
  await p.keyboard.type(question);
  assert.equal(await editor.inputValue(), question, "The editor should contain the typed question");
  await $(".visit-question select").selectOption("");
  assert.equal(await editor.inputValue(), question, "Choosing a visit should keep the edit");
  await click("Create visit and save");
  await p.getByText("Question saved for Lab review").waitFor();
  const visits = await p.evaluate(() => fetch("./api/visits").then(r => r.json()));
  const visit = visits.find(v => v.title === "Lab review");
  assert.deepEqual(visit.questions, [question]);
  assert.equal(visit.member_id, daniel.id);
  await $(".review-cols input").first().check();
  await $(".review-cols input").nth(1).check();
  await p.getByText("4 readings selected").waitFor();
  const dates = $("select").first();
  await dates.selectOption({ index: 1 });
  assert.equal(await $(".ask-selection").count(), 0);
  await dates.selectOption({ index: 0 });
  await $(".review-cols input").first().check();
  await $(".review-cols input").nth(1).check();
  // Only the selected rows may leave the vault. The name and earlier
  // comparisons are independently selectable, and exports must match.
  await click("Prepare a report");
  const report = p.getByRole("dialog", { name: "Prepare a report" });
  const rows = report.locator("tbody tr");
  await rows.nth(3).waitFor();
  assert.equal(await rows.count(), 4);
  for (const row of await rows.all()) assert.match(await row.innerText(), /, 20\d\d/);
  assert.doesNotMatch(await $(".lab-print").innerText(), /Rivera/);
  await report.getByLabel("Profile name").check();
  await report.getByText(daniel.name).waitFor();
  await report.getByLabel("Profile name").uncheck();
  await report.getByLabel("Earlier readings").uncheck();
  await rows.nth(1).waitFor();
  assert.equal(await rows.count(), 2);
  assert.doesNotMatch(await $(".lab-print").innerText(), /Rivera/);
  const take = report.getByRole("button", { name: "Take to iPhone" });
  assert.equal(await take.count(), 0);
  // Simulate the native Mac capability with a recorder. It receives only
  // authorized IDs and options, never a copy of the rendered results.
  await p.evaluate(() => {
    window.visitSelections = [];
    window.medikaShell = { sendVisit: true };
    Object.defineProperty(window, "webkit", { configurable: true, value: { messageHandlers: {
      medika: { postMessage: msg => {
        if (msg.type === "sendVisit") window.visitSelections.push(msg);
        return Promise.resolve({});
      } },
    } } });
  });
  await report.getByLabel("Visit questions").check();
  const picker = report.getByLabel("Add a saved visit question");
  await picker.waitFor();
  await picker.selectOption({ label: question });
  assert.match(await $(".paper-questions").innerText(), /Questions for my visit/);
  assert.ok((await $(".paper-questions").innerText()).includes(question));
  const note = "How should I track changes between visits?";
  await report.getByRole("textbox", { name: "Questions for my visit" }).fill(question + "\n" + note);
  await take.click();
  const sent = await p.evaluate(() => window.visitSelections);
  assert.deepEqual(sent, [{
    ...previews.at(-1), type: "sendVisit", member_id: daniel.id, questions: [question, note],
  }]);
  assert.equal(sent[0].record_ids.length, 2);
  assert.equal(sent[0].include_name, false);
  assert.equal(sent[0].include_provider, false);
  const questionField = report.getByRole("textbox", { name: "Questions for my visit" });
  await questionField.fill("x".repeat(501));
  assert.ok(await take.isDisabled());
  await questionField.fill(Array(9).fill(note).join("\n"));
  assert.ok(await take.isDisabled());
  await report.getByLabel("Visit questions").uncheck();
  await take.click();
  assert.deepEqual(await p.evaluate(() => window.visitSelections.at(-1).questions), []);
  await p.evaluate(() => {
    delete window.visitSelections;
    delete window.webkit;
    delete window.medikaShell;
  });
  await report.getByLabel("Visit questions").check();
  await questionField.fill(question + "\n" + note);
  await p.emulateMedia({ media: "print" });
  assert.equal(await $(".lab-print").isVisible(), true);
  assert.equal(await $(".main").isVisible(), false);
  assert.equal(await report.locator(".dialog-foot").isVisible(), false);
  assert.equal(await $(".report-questions").isVisible(), false);
  assert.ok((await $(".paper-questions").innerText()).includes(note));
  await p.emulateMedia({ media: "screen" });
  for (const format of ["CSV", "FHIR"]) {
    const [download] = await Promise.all([p.waitForEvent("download"), click(format)]);
    const exported = await readFile(await download.path(), "utf8");
    assert.doesNotMatch(exported, /Rivera/);
    assert.ok(!exported.includes(daniel.id));
    assert.ok(!exported.includes(question) && !exported.includes(note));
    if (format === "CSV") assert.equal(exported.trim().split("\n").length, 3);
    else assert.equal(JSON.parse(exported).entry.length, 3);
    await download.delete();
  }
  await p.keyboard.press("Escape");
  await report.waitFor({ state: "hidden" });
  const ask = "Compare just these flagged readings in plain language.";
  await $(".ask-selection input").fill(ask);
  await $(".ask-selection button[type=submit]").click();
  await $(".answer-body .chip-source").nth(3).waitFor();
  assert.equal(messages.length, 1);
  assert.equal(new Set(messages[0].lab_ids).size, 4);
  assert.equal(messages[0].member_id, daniel.id);
  assert.equal(messages[0].content, ask);
  assert.ok(urls.every(url => !/(flagged|language|\bq=|5\.7|A1c|lab_ids)/i.test(url)));
  await $(".answer-body .chip-source.is-ref").first().click();
  await p.getByRole("dialog").getByText(/Based on MedlinePlus/).waitFor();
  await p.keyboard.press("Escape");
  await $(".answer-body .chip-source").first().click();
  await p.getByRole("dialog").waitFor();
  await p.keyboard.press("Escape");
  await p.reload();
  await $(".answer-body .chip-source").nth(3).waitFor();
  assert.equal(messages.length, 1, "opening a saved thread must not send a question");
  const saved = await p.evaluate(() => window.location.hash);
  await click("Add to visit");
  const questionDialog = p.getByRole("dialog", { name: "Save to a visit" });
  await questionDialog.getByText("Daniel Rivera").waitFor();
  await questionDialog.locator("select").selectOption(visit.id);
  const edited = "What should I bring to my follow-up?";
  await questionDialog.locator("textarea").fill(edited);
  await click("Save question");
  await questionDialog.waitFor({ state: "hidden" });
  assert.deepEqual((await read("/api/visits/" + visit.id)).questions, [question, edited]);
  await p.setViewportSize({ width: 390, height: 844 });
  await p.emulateMedia({ colorScheme: "dark" });
  await fit();
  await go("#/health?member=" + daniel.id + "&kind=history");
  const gridValues = $(".matrix-value");
  await gridValues.first().waitFor();
  await fit();
  const values = await read("/api/members/" + daniel.id + "/labs");
  const glucose = values.find(s => s.key === "glucose").points;
  const cells = $(".matrix-scroll tbody tr").filter({ hasText: "Glucose" }).locator(".matrix-value");
  assert.equal(await cells.count(), 2);
  await cells.first().focus();
  await p.keyboard.press("ArrowRight");
  assert.equal(await cells.last().evaluate(el => el === document.activeElement), true);
  await p.keyboard.press("Space");
  await click("Earlier dates");
  await cells.first().click();
  const chosen = [glucose.at(-1).record_id, glucose.at(-4).record_id];
  await p.getByRole("searchbox", { name: "Find a test" }).fill("A1c");
  assert.equal(await $(".matrix-value[aria-pressed=true]").count(), 0);
  await click("Review 2 selected");
  assert.equal(await $(".matrix-record").count(), 2);
  await fit();
  await click("Prepare a report");
  await $(".lab-print").waitFor();
  assert.deepEqual(previews.at(-1).record_ids, chosen);
  await p.keyboard.press("Escape");
  await $(".matrix-chosen input").fill("What do these nonconsecutive readings show?");
  await $(".matrix-chosen button[type=submit]").click();
  await $(".answer-body .chip-source").first().waitFor();
  assert.deepEqual(messages.at(-1).lab_ids, chosen);
  assert.ok(urls.every(url => !url.includes("nonconsecutive") && !chosen.some(id => url.includes(id))));
  await go("#/health?member=" + daniel.id + "&kind=history");
  await $(".matrix-scroll thead button").last().click();
  await click("Review 8 selected");
  assert.equal(await $(".matrix-record").count(), 8);
  assert.equal(await $(".matrix-value:enabled:not([aria-pressed=true])").count(), 0);
  await click("Clear selection");
  await p.getByRole("radio", { name: "Results", exact: true }).click();
  await $(".review-tap").first().click();
  await fit();
  await p.getByRole("link", { name: "Full history" }).click();
  await $(".hd-history").waitFor();
  await fit();
  await p.getByRole("link", { name: "Today", exact: true }).click();
  await $(".lab-picks").waitFor();
  await fit();
  await p.setViewportSize({ width: 1200, height: 840 });
  const elena = members.find(m => m.name === "Elena Rivera");
  await go("#/add?member=" + elena.id);
  await $("#drop-who").waitFor();
  assert.equal(await $("#drop-who").inputValue(), elena.id);
  // A paste stays transient. Check the private selection and date on a narrow window.
  await p.setViewportSize({ width: 390, height: 844 });
  await click("Type or paste lab results");
  const entry = p.getByRole("dialog");
  await entry.getByRole("radio", { name: "Paste a table" }).click();
  const grid = entry.getByLabel("Table with column names");
  await grid.fill("Test\tResult\tUnit\tDate\nExample marker\t0.0021\tU/L\t01/02/2025");
  await click("Review results");
  await entry.getByRole("alert").filter({ hasText: "YYYY-MM-DD" }).waitFor();
  await grid.fill("Test\tResult\tUnit\tDate\nExample marker\t0.0021\tU/L\t2025-02-01\nSkip marker\t22\t\t");
  await click("Review results");
  await entry.getByText("For " + elena.name).waitFor();
  assert.equal(await entry.getByRole("checkbox").nth(1).isChecked(), false);
  assert.equal(await entry.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true);
  const custom = async () => (await read("/api/members/" + elena.id + "/labs")).filter(r => r.title.endsWith("marker"));
  assert.equal((await custom()).length, 0);
  await click("Save 1 result");
  await entry.waitFor({ state: "hidden" });
  const manual = await custom();
  assert.equal(manual.length, 1);
  assert.equal(manual[0].latest.value, 0.0021);
  assert.equal(manual[0].latest.date, "2025-02-01");
  assert.ok(urls.every(url => !/marker|0\.0021/.test(url)));
  await p.setViewportSize({ width: 1200, height: 840 });
  const csv = "Test,Result,Units,Collected,Range,Flag,LOINC,Lab\nFerritin,27,ng/mL,2025-05-05,15-150,N,2276-4,Example Lab\n";
  await $(".add-record input[type=file][multiple]").setInputFiles({
    name: "example-results.csv", mimeType: "text/csv", buffer: Buffer.from(csv),
  });
  await $(".import-item").filter({ hasText: "example-results.csv" }).getByRole("button", { name: "Check them" }).click().catch(async e => {
    console.error("Import state", (await $(".add-record").innerText()).slice(0, 660), errors);
    throw e;
  });
  await $(".review-foot").waitFor();
  const endpoint = "/api/members/" + elena.id + "/labs";
  const containsReading = rows => rows.some(r => r.points.some(x => x.value === 27 && x.provider === "Example Lab"));
  assert(!containsReading(await read(endpoint)), "held values must stay out of Health");
  await click("Keep all");
  await $(".review-foot").waitFor({ state: "hidden" });
  assert(containsReading(await read(endpoint)), "reviewed lab did not arrive in Health");
  assert(!containsReading(await read("/api/members/" + daniel.id + "/labs")), "import leaked to a different profile");

  // A current/previous panel needs a separate check for every earlier value.
  const jane = await p.evaluate(() => fetch("./api/members", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({name:"Jane Doe", birth_date:"1984-03-09", sex:"female"}),
  }).then(r => r.json()));
  assert(jane.id);
  await go("#/add?member=" + jane.id);
  await p.reload();
  await p.waitForFunction(id => document.querySelector("#drop-who")?.value === id, jane.id);
  await $(".add-record input[type=file][multiple]").setInputFiles({
    name: "prior-panel.pdf", mimeType: "application/pdf",
    buffer: await readFile(new URL("../../fixtures/generated/pdf/labcorp_like_lab_report.pdf", import.meta.url)),
  });
  await p.getByRole("button", { name: "Check them", exact: true }).click().catch(async e => {
    console.error("Panel state", (await $(".add-record").innerText()).slice(-800), errors);
    throw e;
  });
  const earlier = $(".review-item").filter({hasText: "Earlier result"});
  await earlier.first().waitFor();
  assert.equal(await earlier.count(), 6);
  const priorGlucose = earlier.filter({hasText: "Glucose"});
  assert.match(await priorGlucose.innerText(), /05\/12\/2026/);
  await priorGlucose.getByRole("button", { name: /Compare with page/ }).click();
  await $(".viewer-evidence").filter({hasText: "Glucose"}).waitFor();
  await click("Close viewer");
  await priorGlucose.getByRole("checkbox").check();
  const janeLabs = "/api/members/" + jane.id + "/labs";
  assert.deepEqual(await read(janeLabs), []);
  await click("Keep the rest (5 to check)");
  await p.getByText(/Saved your choices\. 5 items still need a closer look/).first().waitFor();
  assert.equal(await earlier.count(), 5);
  assert.equal(await p.getByRole("button", {name: /^Keep the rest/}).count(), 0);
  await click("Leave all out");
  await $(".review-foot").waitFor({ state: "hidden" });
  const savedLabs = await read(janeLabs);
  assert.equal(savedLabs.flatMap(s => s.points).length, 20);
  assert.deepEqual(savedLabs.find(s => s.key === "glucose").points.map(x => x.value), [95, 102]);

  // A real import containing a previous-result column. Only the retained earlier
  // reading should join the 19 current ones in the new report reader.
  await click("Read report");
  await $(".report-nav").waitFor();
  assert.match(await $(".report-nav").innerText(), /20 results/);
  await $(".report-all").click();
  const reportSearch = p.getByRole("searchbox", { name: "Search this report" });
  await reportSearch.fill("glucose");
  assert.equal(await $(".report-index button").count(), 2);
  await $(".report-index button").filter({ hasText: "102" }).click();
  assert.match(await $(".report-change").innerText(), /7 mg.dL higher/);
  await click("Close viewer");

  // Open a second view of the saved conversation and lock Daniel in the first.
  const other = await p.context().newPage();
  other.setDefaultTimeout(7000);
  await other.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) {
      errors.push("Off-device request to " + url.origin);
      return route.abort();
    }
    return route.continue();
  });
  await other.goto(origin + root + saved);
  await other.locator(".answer-body .chip-source").nth(3).waitFor();
  await go("#/family/" + daniel.id);
  await click("Edit");
  const photoUploads = () => fileRequests.filter(path => path === "/api/upload").length;
  const beforePhoto = photoUploads();
  await $(".photo-pick input").setInputFiles(photo);
  await p.getByRole("button", { name: "Remove photo" }).waitFor();
  assert.equal(photoUploads(), beforePhoto);
  await p.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await $(".photo-pick").waitFor({ state: "hidden" });
  assert.equal(photoUploads(), beforePhoto + 1);
  const profile = await read("/api/members/" + daniel.id);
  const avatar = await read("/api/files/" + profile.photo_file_id + "/info");
  assert.equal(avatar.original_name, "Profile.png");
  assert.equal(avatar.mime, "image/png");
  await other.locator(".composer input[type=file]").setInputFiles(photo);
  await other.locator(".attach-chip img").waitFor();
  await click("Add a passcode");
  const codes = p.getByRole("dialog").locator("input[type=password]");
  await codes.nth(0).fill("1234");
  await codes.nth(1).fill("1234");
  await click("Add passcode");
  await $(".unlock-form").waitFor();
  await other.getByText(/profile is locked/i).first().waitFor();
  assert.equal(await other.locator(".answer-body").count(), 0);
  assert.equal(await other.locator(".attach-chip").count(), 0);
  assert.equal((await read("/api/members/" + daniel.id)).photo_file_id, null);
  assert.equal((await p.request.get(origin + root + "api/files/" + avatar.id)).status(), 423);
  assert(!await other.getByText(ask, { exact: true }).count());
  assert(!(await read("/api/conversations")).some(c => saved.endsWith(c.id)));
  await other.close();
  await $("#unlock-code").fill("1234");
  await click("Unlock");
  await $(".unlock-form").waitFor({ state: "hidden" });
  await go(saved);
  await $(".answer-body .chip-source").nth(3).waitFor();
  await click("Lock protected profiles");
  await p.getByText(/profile is locked/i).first().waitFor();
  assert.equal(await p.locator(".answer-body").count(), 0);
  assert.equal((await read("/api/profile-session")).remaining_ms, 0);
  await go("#/settings/passcodes");
  await p.getByLabel("Lock protected profiles after").selectOption("1");
  await p.getByText("Lock time saved").waitFor();
  assert.equal((await read("/api/settings")).profile_lock_minutes, 1);
  await go("#/family/" + daniel.id);
  await $("#unlock-code").fill("1234");
  await click("Unlock");
  await p.getByRole("button", { name: "Lock protected profiles", exact: true }).waitFor();
  await go(saved);
  await $(".answer-body .chip-source").nth(3).waitFor();
  const remaining = (await read("/api/profile-session")).remaining_ms;
  assert.ok(remaining > 0 && remaining <= 60_000);
  if (process.env.PW_IDLE_TEST) {
    await p.getByText(/will lock soon/i).waitFor({ timeout: 40_000 });
    await p.getByText(/profile is locked/i).first().waitFor({ timeout: 40_000 });
  } else {
    // Same signal as a screen going to sleep in the native application.
    await p.evaluate(() => window.dispatchEvent(new Event("medika:screen-sleep")));
    await p.getByText(/profile is locked/i).first().waitFor();
  }
  assert.equal(await p.locator(".answer-body").count(), 0);
  assert.equal((await read("/api/profile-session")).remaining_ms, 0);
  assert.deepEqual(errors, []);
  console.log("Passed profile changes, sources, visit edits, selected dates, private URL, narrow layout, CSV review, cross-window lock and offline requests.");
} finally {
  await b.close();
}
