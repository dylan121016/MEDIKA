# How MEDIKA is built

MEDIKA has a Mac record service, a locally bundled interface, an optional native shell and separate iPhone and Android projects. The same HTTP API and production bundle serve the native window, browser edition and isolated sample family. Health questions never need a hosted inference service.

```text
iPhone app                    Mac app (Swift, WKWebView)
  └── one local transfer ────► native approval sheet
  ◄── selected visit copy ────┘     │
                                    │ authenticated loopback requests
React app in WKWebView or browser ──┼──► FastAPI
                                         ├── SQLCipher and encrypted originals
Android ─► encrypted ZIP ─► file picker ──┼── import and review queue
                                         ├── knowledge and deterministic calculations
                                         └── answer service ──► local llama-server
```

## The parts

| Code | Responsibility |
| --- | --- |
| [macos](../macos/) | Starts the server and checks the origin, handles files, printing, authentication and transfer sheets. The optional DocRead helper uses Apple's page structure recognition on supported systems. |
| [companion](../companion/README.md) | SwiftUI, read-only HealthKit, test lookup, document capture, protected visit copy and the shared transfer protocol. |
| [android](../android/README.md) | Java reader for Health Connect or a FHIR file. Shares the iPhone glossary and exports selected labs as a password-protected ZIP. |
| [db](../server/medika/db/) | Schema 9, migrations, SQLCipher, authenticated file encryption, profile sessions, reports, portable backups, restore and erase. |
| [importers](../server/medika/importers/) | Patient and date checks, duplicate detection, format-specific parsing, review and correction. |
| [knowledge](../server/medika/knowledge/) | Catalog of tests and aliases, ranges, unit conversions, calculators, short reading guides, care notes and a local MedlinePlus index. |
| [specialists](../server/medika/specialists/) | Optional note tagging and privacy helpers, medicine names and the label index. |
| [brain](../server/medika/brain/) | Risk screening, fact selection, calculated comparisons, model prompts, streamed checks, citations, visit briefs and follow-up review. |
| [runtime](../server/medika/runtime/) | Model selection, downloads, resident memory budget, local server lifecycle and streaming. |
| [contracts.py](../server/medika/contracts.py) and [types.ts](../web/src/api/types.ts) | Wire formats. Update the two together. |
| [web](../web/) | React UI, keyboard and pointer interactions, accessible charts, review tools and the isolated tour. The installer ships [webdist](../server/medika/webdist/). |
| [install.sh](../install.sh) | Uses a private Python environment and an available or downloaded llama.cpp runtime. Builds the native Mac app with a suitable Swift toolchain or a browser launcher otherwise. |

## Follow one result

1. **Receive.** The user selects files, shares an iPhone snapshot, scans paper, or enters a table. The folder sheet checks the chosen directory only while open. The iPhone transfer uses a separate Bonjour service and a short-lived encrypted session. The Android reader has no internet permission and hands an encrypted file to the system picker. None of these interfaces expose the vault service to the LAN.
2. **Read.** The [queue](../server/medika/importers/queue.py) routes formats and checks identity hints. A confirmed mixed-patient file stops. Some structured facts can enter directly. Photo extractions, spreadsheet rows, HL7 observations and uncertain readings take the review path. Typed and pasted rows are validated separately on preview and save.
3. **Verify.** A held row stays out of normal queries. A reviewer can compare the exact source page with the proposed test, value, date and interval. The page service renders a bounded preview on demand after checking access. [PDFium calls](../server/medika/importers/pdf_pages.py) share a process-wide lock.
4. **Group.** The [vault](../server/medika/db/store.py) builds series by person, test and compatible units. A reading keeps its original unit, date, flag, range origin, revision status and source. A limit such as `<5` stays text. The latest interval is never applied to the entire history.
5. **Read a page.** The [reader](../web/src/components/DocumentViewer.tsx) requests series for a particular file and profile. Only the file’s own saved readings get source locations. The history can include earlier measurements from other reports. A PDF request can mark up to 48 lines on a single rendering. It returns normalized coordinates in the same order, with gaps for missing or ambiguous matches. [Page controls](../web/src/lib/report.ts) and the [reading guide](../web/src/components/ReportGuide.tsx) share the selected record ID. Draft visit questions live in memory only for that instance of the reader.
6. **Compare.** Health offers a report view, a date grid and test details. [Selection](../server/medika/selected_labs.py) resolves up to eight record IDs again on the server. Both [Ask](../server/medika/brain/selection.py) and [selective reports](../server/medika/db/lab_report.py) use this check. Reports contain only explicitly eligible fields and omit name and provider by default.

## Follow one question

- **Quick lookup** on Today takes a separate path. A local POST carries only the search text. [The endpoint](../server/medika/api/ask.py) uses the configured emergency number and the text-only safety screen before the [topic search](../server/medika/knowledge/lookup.py). It opens no conversation, model or patient chart. A matching title or synonym can show a test explanation, a guide or sections from the locally installed MedlinePlus library. Selecting a source opens its local copy. The person can choose to visit a publisher’s site separately.

- Ask screens the user's words before waiting on attachments. A recognized immediate emergency uses fixed instructions. An additional local model check can raise the urgency while the answer is being prepared. See [safety](safety.md) for the limitations.
- [Comparison](../server/medika/brain/comparison.py) handles narrowly matched history questions with no model. It uses up to eight readings per named test for one to three tests, or only the exact records selected in Health. It compares two trajectories on their last two shared dates. A dated answer stores a snapshot on each citation so the chart does not change when new records arrive.
- Other questions use [the answer service](../server/medika/brain/service.py). It resolves the person and attachments, assembles relevant records, and sends a context event followed by the facts. For a selected lab explanation, the context stays on those readings. It excludes current treatments, unrelated history and general record lookup tools.
- The selected MedGemma 2 model runs locally. The [stream filter](../server/medika/brain/stream.py) checks generated sentences and citation aliases. [Reading checks](../server/medika/brain/checks.py) test recognizable claims about dates, numbers, units, differences and trends. Additional checks cover the summary card and automated review. These checks can miss plausible mistakes.
- A turn stores the profiles used, source links and actual model IDs when available. The UI can open the underlying record or a local reference. Current profile access is required when reading the conversation. Older conversations with uncertain scope wait for all profiles to be unlocked.

## Privacy boundaries

The [app](../server/medika/app.py) and the local model runtime use separate credentials. The API listens only on loopback. The built interface uses relative assets and scopes all HTTP requests to a per-launch browser directory. The server removes the directory before checking consent, sample restrictions and API routes. A second instance on another port can use the same browser without replacing the first instance’s cookie. The shell has its own launch secret for selected privileged operations. The optional phone connection carries only the requested transfer. See [key storage, profile limits and the transfer protocol](security.md).

Automatic locking uses a shared [server session](../server/medika/db/profile_session.py). A generation change invalidates pending unlocks. The interface uses session status and a signal without patient data to clear stale views across windows. The sample tour creates its own [temporary encrypted vault](../server/medika/sample.py) and never opens the user's database.

## Working on it

Use fictional data only. From the repository root on an Apple silicon Mac with uv, Node and pnpm installed, run the commands you need.

```sh
make setup
make demo                   # open the printed localhost link, stop with Control-C
make demo-installed         # same temporary family with compatible local models
make dev                    # persistent .dev-vault and the Vite interface
make web                    # rebuild the tracked bundle after web changes
make test                   # server tests, including native readers
(cd web && pnpm typecheck && pnpm test)
make test-review            # production bundle, real API and local browser
PW_WEBKIT=1 make test-review
macos/tests/run-tests.sh
make test-companion
make test-android           # JDK 21, JVM checks and encrypted file exchange
make test-sample
```

The browser checks require a matching Playwright browser. The native checks require a suitable Swift toolchain. See [the iPhone project](../companion/README.md#verification) for simulator and physical device checks. Use `VITE_MOCK=1 pnpm dev` inside `web/` for interface fixtures alone. The development server uses a known test token and a local key file. Never point it at real health data.

After changing the test library, regenerate the shared phone copy with `cd server && uv run --all-extras python ../companion/glossary.py`. Commit the generated resource with the code. The browser bundle is also tracked so users can install without Node.

Read [import support](importing.md), [medical references](sources.md), [models and limitations](brain-eval.md), [specialists](specialists.md), [dependencies](dependencies.md) and [known issues](known-issues.md) before extending a reader or model.
