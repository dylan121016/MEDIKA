// Run inside MEDIKA.app's web view by the debug-only self-test (macos/tests/selftest.sh).
// The body of an async function: its return value becomes "page" in the report.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const bridge = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.medika;
const call = (msg) => bridge.postMessage(msg).then((v) => v, (e) => "rejected: " + e.message);
const out = {};
const commands = [];
window.addEventListener("medika:command", (e) => commands.push(e.detail && e.detail.command));

out.hasBridge = !!bridge;
out.medikaShell = window.medikaShell;
out.dataShell = document.documentElement.dataset.shell;

// openExternal: only exact https links on the allow-list.
out.extNotListed = await call({ type: "openExternal", url: "https://example.com/" });
out.extHttp = await call({ type: "openExternal", url: "http://www.apache.org/licenses/LICENSE-2.0" });
out.extWithQuery = await call({ type: "openExternal", url: "https://www.apache.org/licenses/LICENSE-2.0?x=1" });
out.extLookalike = await call({ type: "openExternal", url: "https://www.apache.org.evil.example/licenses/LICENSE-2.0" });
out.extJavascript = await call({ type: "openExternal", url: "javascript:alert(1)" });
out.extListed = await call({ type: "openExternal", url: "https://www.apache.org/licenses/LICENSE-2.0" });
out.extDailyMed = await call({ type: "openExternal", url: "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=abc-123" });
out.extMedline = await call({ type: "openExternal", url: "https://medlineplus.gov/ency/article/003491.htm" });
out.extMedlineHttp = await call({ type: "openExternal", url: "http://medlineplus.gov/" });
out.extMedlineSub = await call({ type: "openExternal", url: "https://x.medlineplus.gov/" });

// Input checks.
out.unknownType = await call({ type: "nope" });
out.noType = await call({});
out.revealRelative = await call({ type: "revealInFinder", path: "relative/path" });
out.revealMissing = await call({ type: "revealInFinder", path: "/no/such/medika/file" });
out.printCrossOrigin = await call({ type: "print", url: "https://example.com/" });
out.printOtherPort = await call({ type: "print", url: "http://127.0.0.1:1/print.html" });
out.resetBadId = await call({ type: "resetPasscode", member_id: "../../etc", reason: "x" });
out.openFilesBadMember = await call({ type: "openFiles", member_id: "../x" });
out.folderBadMember = await call({ type: "reportFolder", member_id: "../x" });
out.receiveBadMember = await call({ type: "receiveHealth", member_id: "../x" });
const selection = { type: "sendVisit", member_id: "member", record_ids: ["one"], include_name: false, include_provider: false, questions: [] };
out.visitBadMember = await call({ ...selection, member_id: "../x" });
out.visitBadRecord = await call({ ...selection, record_ids: ["bad/record"] });
out.visitNoRecord = await call({ ...selection, record_ids: [] });
out.visitDuplicate = await call({ ...selection, record_ids: ["one", "one"] });
out.visitLongQuestion = await call({ ...selection, questions: ["x".repeat(501)] });
out.visitBadQuestion = await call({ ...selection, questions: ["test\nsplit"] });
out.visitTooMany = await call({ ...selection, questions: Array(9).fill("question") });
out.takeOpenedInitially = await call({ type: "takeOpenedFiles" });
let waiting = 0;
window.addEventListener("medika:files-waiting", () => waiting++);

// Navigation away from the local server is blocked; the page stays put.
const here = location.href;
location.href = "https://example.com/";
await sleep(600);
out.navHttpsBlocked = location.href === here;
location.href = "http://127.0.0.1:1/";
await sleep(600);
out.navOtherPortBlocked = location.href === here;
location.href = "data:text/html,<p>hi</p>";
await sleep(600);
out.navDataBlocked = location.href === here;
const w = window.open("https://example.com/");
out.windowOpenIsNull = w === null;
const a = document.createElement("a");
a.href = "https://example.com/x";
a.target = "_blank";
document.body.appendChild(a);
a.click();
await sleep(400);
out.stillHereAfterBlankLink = location.href === here;

// The page cannot navigate to a file: URL (WebKit or the shell stops it).
location.href = "file:///etc/hosts";
await sleep(600);
out.navFileBlocked = location.href === here;

// The bridge refuses calls from frames other than the main one.
const frame = document.createElement("iframe");
frame.src = "/frame.html";
document.body.appendChild(frame);
await new Promise((r) => (frame.onload = r));
const fb = frame.contentWindow.webkit && frame.contentWindow.webkit.messageHandlers.medika;
out.iframeBridge = fb
  ? await fb.postMessage({ type: "takeOpenedFiles" }).then((v) => v, (e) => "rejected: " + e.message)
  : "no bridge in frame";

// Print a same-origin page offscreen (the self-test writes it to a PDF, no dialog).
out.printSameOrigin = await call({ type: "print", url: "/print.html" });
out.printSameOriginAbsolute = await call({ type: "print", url: location.origin + "/print.html" });

// A download (Content-Disposition: attachment) goes through the download path.
document.getElementById("dl").click();
await sleep(1500);
out.stillHereAfterDownload = location.href === here;

// A blob download, the way the Settings backup works (fetch, Blob, <a download>).
const blobUrl = URL.createObjectURL(new Blob(["synthetic backup"], { type: "application/zip" }));
const b = document.createElement("a");
b.href = blobUrl;
b.download = "MEDIKA backup test.zip";
document.body.appendChild(b);
b.click();
await sleep(1500);
out.stillHereAfterBlobDownload = location.href.split("#")[0] === here.split("#")[0];

// Files opened with MEDIKA (selftest.sh runs `open -a MEDIKA.app FILE` once it sees the
// download): the shell queues them and fires the cancelable medika:files-waiting; this page
// doesn't take it, so the shell opens #/add itself; the page takes the paths.
await new Promise((resolve) => {
  if (location.hash === "#/add") return resolve();
  const done = () => location.hash === "#/add" && resolve();
  window.addEventListener("hashchange", done);
  setTimeout(resolve, 15000);
});
await sleep(200);
out.commandsSeen = commands;
out.hashAfterOpen = location.hash;
out.filesWaitingEvents = waiting;
out.takeOpenedAfterOpen = await call({ type: "takeOpenedFiles" });
out.takeOpenedEmptyAgain = await call({ type: "takeOpenedFiles" });

return out;
