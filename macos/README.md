# MEDIKA for Mac: the native shell

A small AppKit app with one WKWebView. It starts the local server (`medika serve`) as a
child, shows the interface the server serves, and adds what a web page can't: native
window and menus, file panels, printing, Touch ID, and opening files from Finder.

## Build

```sh
macos/build.sh [--out DIR] [--launcher PATH] [--debug]   # MEDIKA.app, ad-hoc signed
macos/make-fallback-app.sh [--out DIR] [--launcher PATH] # browser edition, no Swift needed
```

You need only the Command Line Tools (`swiftc`, `codesign`, `iconutil`, `plutil`), with no
Xcode project. `--server` is the same as `--launcher`. The older `--app-src` and `--uv` flags
are accepted and ignored. The launcher is written to
`MEDIKA.app/Contents/Resources/medika.conf` (`launcher=/abs/path`) before signing; if you edit
that file afterwards the signature breaks, so rebuild instead.

## How the app starts its server

1. `MEDIKA_DEV_SERVER_CMD`, run by `/bin/sh -c` (development and tests). In this repo use
   `--all-extras`, for example
   `cd ~/Desktop/medika/server && exec uv run --all-extras medika serve`.
2. Otherwise the installer's launcher: `launcher=` in `medika.conf`, else
   `~/Library/Application Support/MEDIKA/bin/medika`. The app runs
   `<launcher> serve --parent-pid <app pid>`; the launcher sets `MEDIKA_HOME` and uses the
   installed environment. There is no uv and no network at launch.

`Contents/Helpers/medika-docread` (source `Sources/DocRead/`, from specialists) reads a page's
tables, paragraphs and lists with Apple Vision's RecognizeDocumentsRequest, which needs macOS 26
and exits 3 on older systems. The app passes its path to the server as `MEDIKA_DOCREAD`; an
explicit `MEDIKA_DOCREAD` in the environment wins. `macos/build-docread.sh OUTFILE` builds it
alone, for installs without the app. It needs the macOS 26 SDK to compile; where that is missing,
`build.sh` warns and builds the app without it. Lookup order for the server: `MEDIKA_DOCREAD`
(set by the app, by the installer's launcher, or by tests), then
`$MEDIKA_HOME/bin/medika-docread`, then none (the plain Vision reader). It makes no network calls:
`selftest.sh` reads a page with all network denied by `sandbox-exec` and checks it links no
network symbols.

The server runs in its own process group under a small `/bin/sh` watchdog, which holds a pipe
from the app. Quit sends SIGTERM to the group, then SIGKILL after 6 s. If the app crashes,
even with SIGKILL, the pipe closes and the watchdog stops the group. `--parent-pid` is a
second guard. The per-launch shell secret reaches the server in `MEDIKA_SHELL_SECRET` (D29).
The token and the secret are never logged, and "Copy Details" hides both.

## The page bridge

`window.webkit.messageHandlers.medika.postMessage({type, ...})` returns a promise. Calls are
accepted only from the main frame on the server's origin.

| type | arguments | resolves |
|---|---|---|
| `openFiles` | `member_id?` | `{paths, imported}`. The shell sends each chosen file or folder to `POST /api/imports/path` itself; progress arrives on the imports event stream |
| `print` | `url?` (same origin, relative or absolute, e.g. `/api/visits/ID/brief.html`) | `true` / `false` |
| `authenticate` | `reason` ("reset the passcode for Mom's profile") | `true` / `false` |
| `resetPasscode` | `member_id`, `reason?` | `true` when the passcode is gone. After Touch ID or the password, the shell gets the one-time nonce (with the launch secret) and sends `DELETE /api/members/{id}/lock {reset_nonce}` itself; neither the secret nor the nonce reaches the page |
| `revealInFinder` | `path` (absolute, must exist) | `true` / `false` |
| `openExternal` | `url`: https only. Exact pages (licences, the repository) or any page on `medlineplus.gov` and `dailymed.nlm.nih.gov` (exact hosts). List in `Sources/Core/Policy.swift` | `true` / `false` (refused) |
| `takeOpenedFiles` | | `{paths}`, then the queue is cleared |

`memberId` is accepted as well as `member_id`.


Files opened with MEDIKA wait in a queue for the page. That covers Open With, a drop on the
Dock icon, any drop on the window that contains a folder (taken natively even over the
page's drop zone, since a folder arrives in the page as an unusable File), and a `file:`
navigation. The shell fires the cancelable `medika:files-waiting` on `window`. If the page
doesn't call `preventDefault()`, the shell opens `#/add` itself. The page calls
`takeOpenedFiles` (on mount of Add a record and on the event) and imports the paths with
`POST /api/imports/path` for the person it chooses. Drops of plain files reach the
page's HTML drop zone as usual.

`medika:command` is a cancelable `window` event. `detail.command` is `settings` (⌘,),
`add-record` (⌘N: opens the add menu) or `ask` (⌘K). If the page doesn't call
`preventDefault()`, the shell sets `location.hash` to `#/settings`, `#/add` or `#/ask`.

At document start the shell defines `window.medikaShell = {version, platform: "macos"}` and
sets `<html data-shell="macos">`, plus `data-fullscreen="true"` in full screen. The top 28 px
of the window is a native drag strip that sits over the page, so put nothing clickable there.
The traffic lights sit over the top-left of the sidebar.

## Rules the shell enforces

- The web view loads only `http://127.0.0.1:<port>` of its own server. It refuses other
  hosts and ports, `data:`, `javascript:` and `file:`, and opens no new windows. Links on the
  allow-list open in the browser.
- No disk cache and no persistent web storage (a non-persistent data store). Safe Browsing
  look-ups are off. Context-menu items that search the web, translate, share or open
  windows are removed (all items stay in debug builds).
- App Transport Security stays strict, with `NSAllowsLocalNetworking` only. The app is not
  sandboxed.
- Downloads, such as the vault export, always go through a save panel.
- Document types (PDF, images, zip, XML, JSON, DICOM, folders) are declared with rank
  Alternate, so MEDIKA never becomes the default app for them.

## Tests

```sh
macos/tests/run-tests.sh   # unit tests of the pure rules + nonce request against the stub
macos/tests/selftest.sh    # the real app against tests/stub_server.py: bridge, navigation,
                           # print to PDF, download, quit, crash, single instance
macos/tests/tour.sh DIR    # pictures of every main screen, light and dark, on a demo vault
macos/tests/flows.sh DIR   # every bridge flow the interface uses, in the real app (see the script)
```

`MEDIKA_DEBUG=1` turns on the web inspector, Reload and the full context menu; a
`--debug` build shows Reload only. The self-test hooks
(`MEDIKA_SELFTEST_*`, `MEDIKA_PRINT_TO_PDF`, and `MEDIKA_SNAPSHOT_DIR` with SIGUSR1 or the
`debug*` bridge calls: snapshot, command, key, resize, appearance, gesture click, drop, note)
work only when `MEDIKA_DEBUG=1` is set. In the self-test, open panels answer with
`MEDIKA_SELFTEST_PICK`, and outside links and Show in Finder are recorded, not opened. Debug
builds use the bundle id `com.medika.mac.debug`, so they never collide with an installed MEDIKA.

## Icon

`icon/make-icon.sh` draws `MEDIKA.icns` with CoreGraphics from `icon/make-icon.swift`: a
forest tile with an ivory Fraunces "h" and a clay full stop, echoing the `medika.` wordmark.
The output is committed, so builds and the fallback app need no rendering step.
