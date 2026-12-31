# How MEDIKA handles your family's records

MEDIKA keeps one encrypted family vault on your Mac. Reading a report, comparing results, searching and asking a downloaded model all work offline. MEDIKA has no accounts, analytics service or hosted inference endpoint. You control imports, [iPhone transfers](#iphone-transfers), [Android files](#android-files), backups, printing and exports.

Before adding real records, use a private macOS account, enable FileVault and check the vault and key storage shown in **Settings → Privacy**. Keep an encrypted backup and its passphrase in separate places. Consider who has access to this Mac, your phone, the original files and any copies.

## Where your records live

The normal home is `~/Library/Application Support/MEDIKA/`. The vault directory is private to the macOS user. It sits outside iCloud Drive and is marked to discourage Spotlight indexing. Other backup tools, administrators and programs with access to this account may still read files here.

| Location | Contents | Protection by MEDIKA |
| --- | --- | --- |
| `medika.db` | Profiles, records, settings, chats, reading snapshots, visits and import metadata | SQLCipher |
| `files/`, `previews/` | Original files, photos and derived previews | Authenticated file encryption |
| `run/` | Temporary work, including plain copies needed by some readers | User permissions, cleanup |
| `logs/` | Diagnostics | User permissions |
| `models/` | Local model files | User permissions |
| `app/`, `venv/`, `bin/`, `runtime/`, `tools/`, `cache/` | Application, dependencies and support files | User permissions |

Treat logs, screenshots and crash reports as sensitive. Inspect and redact them before sharing. [FileVault](https://support.apple.com/guide/security/volume-encryption-with-filevault-sec4c6dc1b6e/1/web/1) helps protect the whole disk when it is locked.

## What is encrypted, and how

The [vault](../server/medika/db/vault.py) requires a working key store, SQLCipher and the file encryption library. If any is unavailable the normal app stops before opening the vault. For an older plain database, MEDIKA obtains and checks the key first, migrates the database and finishes encrypting stored files before normal use. Historical copies of plaintext may still exist in backups or storage snapshots.

- SQLCipher uses a random 256-bit vault key. It encrypts database pages and checks their integrity. See the [SQLCipher design](https://www.zetetic.net/sqlcipher/design/).
- [File encryption](../server/medika/db/crypto.py) derives separate keys using HKDF-SHA256. Original files and previews are sealed with AES-256-GCM in 64 KiB chunks. Numbered chunks and a final marker allow detection of reordering, modification and truncation. Stored names use a keyed digest. Counts, approximate sizes and modification times can remain visible.
- Encryption cannot tell whether a report was accurate when imported, prevent someone from deleting files or reliably detect replacement of the entire vault with an older valid copy.

## Where the key lives

The normal installation stores **MEDIKA vault key** in the macOS login Keychain. The [key store](../server/medika/db/keys.py) uses Apple's `security` tool. The key is supplied privately on standard input when stored. The Keychain account name depends on the resolved vault path.

If access is refused, unlock the login Keychain and allow access if you trust this installation. If the key is missing, preserve the original folder and look for a Keychain or encrypted MEDIKA backup. A new random key cannot open the existing database. MEDIKA has no recovery server.

**Developer installations have different protections.** A custom home or `MEDIKA_KEYSTORE=file` can place `vault.key` next to the database. Someone with a copy of that folder may have everything needed to read it. Use disposable data for development. The normal home ignores `MEDIKA_ENCRYPT=0`. A separate test home can explicitly opt into plaintext development storage. The temporary sample family uses a fresh in-memory key and a separate directory, which is removed on normal exit. A crash can leave temporary files behind. Keep real information out of the sample.

## While MEDIKA is open

The record service and model processes bind to loopback. [Each app launch](../server/medika/app.py) has a secret. A browser exchanges its launch link for a separate HttpOnly, SameSite=Strict cookie. The server redirects to a random directory for that launch and checks the browser's origin and request context headers when present. The cookie works only with that directory and cannot be used as the API header secret. API responses and the launch redirect specify `Cache-Control: no-store`. Treat the original link as a password and keep it out of screenshots, clipboard history and logs.

[Cookies can cross ports on the same host](https://datatracker.ietf.org/doc/html/rfc6265#section-8.5). Scoping the cookie to a fresh directory keeps it off ordinary requests to other local apps and lets separate launches coexist. [Path scoping has limits](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie#pathpath-value). It cannot protect against software with access to your browser session or local account. The native shell uses an in-memory web data store per window and a separate capability for privileged operations. Internal model traffic ignores proxy environment settings. [Native requests](../macos/Sources/Core/NonceClient.swift) carrying credentials or report data stay on loopback and refuse redirects.

Opening records can place plaintext in memory. Some importers and viewers need temporary files, including under `run/plain/`. MEDIKA removes working copies on cleanup and checks for leftovers on startup. A crash or forced quit may interrupt cleanup. Text pasted into MEDIKA may remain in the system clipboard. Draft photo and report attachments stay in the window until you send. Once sent, they can be saved with the conversation or imported records.

The installer downloads software and public reference data. Model downloads, updates and external links can contact the relevant host. The host can see connection metadata such as your IP address and the resource requested. Reference links open only on request. No cloud service needs your reports or questions. The optional native phone link uses a separate, short-lived local network listener.

## Profile passcodes

A passcode hides a profile from casual browsing. All profiles share one database, one encryption key and one unlock session across windows.

- A locked profile still shows its name, color and basic picker metadata. Its photo, personal details, results, documents and visits stay hidden. Family answers omit locked profiles. A conversation using several profiles stays hidden until all of them are available. For older conversations without reliable scope information, all profiles must be unlocked.
- Set **Settings → Profile passcodes → Automatic lock**. The default is five minutes. The interface offers one, five, fifteen and thirty minutes. Activity in an open window can keep the shared session active. Background reads and an answer still generating do not renew it. The [server checks time](../server/medika/db/profile_session.py) when accessing a profile.
- Save changes before stepping away. Relocking can close unsaved forms and drafts. Use **Lock profiles now** or **⌘L** in the native app. The Mac app also requests a lock on sleep and when leaving the active user session. Quit MEDIKA before handing the Mac to someone else.
- A recognized emergency can still show immediate instructions with a profile locked. No automated screen catches every emergency.
- A salted scrypt hash is stored for each passcode. Five consecutive failures trigger a 30-second wait. The native app can authorize removal with Touch ID or the Mac password.
- Before backing up, replacing or erasing the vault, unlock all protected profiles, including archived ones. This also prevents an unlocked person from silently exporting a protected profile through a whole-vault backup.

Someone with access to the macOS account, Keychain or running process can bypass these controls. Use separate macOS accounts for independent access. Information you enter into another profile's notes, a visit or a chat may remain in that other profile. A lock cannot retract records already seen or copied.

## iPhone transfers

The [iPhone app](../companion/README.md) is a separate source project. Pair once per transfer on a trusted local network. Keep the QR code private, compare all six digits on both devices, and cancel if they differ. Check the selected person before saving. Neither the QR code nor the digits verify a medical identity.

| Direction | Included data | Before saving |
| --- | --- | --- |
| iPhone → Mac, Apple Health | Chosen readings and clinical lab fields, up to 5,000 readings and 2 MiB | Review on both devices. Check the destination profile. Titles and free text can identify someone even though the app omits structured patient identifiers and the original clinical file. |
| iPhone → Mac, paper | One to four redrawn JPEG pages, up to 12 MiB total | Check every page. All visible text, names and barcodes travel with it. Mac approval creates a PDF for review. Check extracted results before accepting them. |
| Mac → iPhone, visit | Up to eight readings, plus optional questions, name and provider details | Review the preview and matching digits. Approve on the Mac. The copy is a snapshot and does not update after corrections. |

The [local link](../companion/Shared/LocalTransfer.swift) advertises a temporary Bonjour service while pairing. It accepts local connections for a specific purpose. The vault API never listens for phone connections. There is no relay or permanent pairing. Other devices on the network may see discovery traffic, addresses, timing and approximate transfer size. They can interfere with delivery.

Each [invitation](../companion/Shared/Pairing.swift) contains a fresh recipient public key, a random 256-bit secret, a purpose and a three-minute expiry. Apple [CryptoKit HPKE](https://developer.apple.com/documentation/cryptokit/hpke) in preshared-key mode uses Curve25519, HKDF-SHA256 and ChaCha20-Poly1305. The purpose and invitation context are authenticated. The six digits are a comparison aid. The QR carries the secret, so someone who obtains it may be able to join or impersonate a sender. Never share a photograph of it.

For a visit the phone first sends a sealed return invitation. The Mac displays the phone's comparison digits and checks the selected report again before encrypting it for that phone. Acknowledgments are authenticated. If the connection fails after sending, check the receiving device before retrying. There is no automatic deletion on the other device.

The iPhone requests read-only access to chosen Apple Health categories. Review and scan sessions clear when backgrounded. A visit can be viewed once or explicitly saved for seven days. [Saved copies](../companion/MEDIKA/VisitStorage.swift) use AES-GCM, complete file protection and a [passcode-bound, device-only Keychain key](https://developer.apple.com/documentation/security/ksecattraccessiblewhenpasscodesetthisdeviceonly) requiring user presence. The encrypted file is excluded from backups. Expiry is checked on the device and cleanup runs when the app checks the copy. This does not guarantee physical erasure at an exact clock time. Choose **Remove copy** to remove it sooner. Anyone able to authenticate on this phone may be able to read it. MEDIKA does not control Apple Health's own sync or backup settings.

## Android files

The [Android source preview](../android/README.md#privacy-boundaries) reads one supported FHIR file or a single Health Connect source on request. It has no Internet permission. Its system file picker can still use cloud providers. Choose a local folder if you want the file to remain on your device.

Each selected export gets its own random code. The Android app creates an encrypted ZIP in memory and sends only the encrypted archive to the chosen provider. Archive size and entry names are visible. The protected results and dates can still identify someone. Keep the code separate from the archive. Copies of both remain useful after the review clears.

The Mac stages decrypted content during import. Check the person before accepting the results. Remove unwanted exported files and codes on each device and check what your file provider keeps. The Android reader and Mac exchange have been exercised with fictional data. Real phones and providers still need testing.

## Backups

Create a `.medikabackup` in Settings. It contains all profiles, records, passcode hashes, documents, previews, conversations, visits and settings. Model files and the original vault key are excluded. [Backups](../server/medika/db/backup.py) use a separate key derived with scrypt from a passphrase you choose, and AES-256-GCM. Choose a long unique passphrase. The minimum is eight characters. Keep it separate from the file. Losing it can make the backup unrecoverable.

Restoring a backup **replaces the current vault contents**. Back up the current vault first. Use the same or a newer compatible MEDIKA version. Restore does not undo exports or copies on a phone.

**Reports and exports can be read without MEDIKA.** Printed pages, PDFs, CSV and FHIR JSON are not encrypted by MEDIKA. Even without names, combinations of dates, values, test names and questions can identify someone. Check the preview, destination, print queue and sharing permissions.

## Delete everything

**Delete everything** in Settings removes the active database, originals, previews, working files and vault key. You can also remove model downloads. MEDIKA stays installed and creates a new empty vault. It cannot erase original files outside the vault, exported documents, backups, screenshots, the iPhone visit copy or Time Machine history. Older backups of your login Keychain might contain the old key.

## Threat model, in plain words

MEDIKA limits casual access and protects encrypted records if someone obtains the vault files without the key. It cannot defend against a compromised device, malicious software running under your account, an administrator with access to your secrets, a person who can unlock your devices or access to screenshots and exports. Local processing is a privacy choice. It does not guarantee accurate medical information. See [safety and limitations](safety.md).

## Reporting a problem

Follow the [private security reporting instructions](../SECURITY.md). Always reproduce a problem with fictional records. Do not send real reports, pairing codes, launch links, logs containing private information or key files.
