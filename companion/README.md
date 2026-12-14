# Haven for iPhone

Look up the test in front of you, review lab results and measurements from Apple Health, scan a paper report, or take a short list of questions and results to an appointment. You can use the test library and fictional examples without a Mac or Health access. Medical model answers run on the Mac.

| Start here | Review a result | Take it to a visit |
| --- | --- | --- |
| ![Home screen showing an interactive sample ferritin result](../docs/readme/iphone-home.png) | ![Sample A1c history with dated values, range and an explanation](../docs/readme/iphone-result.png) | ![Sample visit with questions and selected readings](../docs/readme/iphone-visit.png) |

The images show fictional records in the iOS simulator. This is an iPhone source project for iOS 17 and later. There is no public App Store or TestFlight build here. See [what still needs a device](#verification) before using real records.

## Try it without health data

1. Open [Haven.xcodeproj](Haven.xcodeproj) with Xcode and choose the **Haven** scheme and an iPhone simulator. The shared Swift sources and licensed fonts live in this repository. Open the project in a complete checkout.
2. Run the app and tap **Explore a sample**. Open Hemoglobin A1c, pick different dates and expand the reading guide. Notice how it keeps each date’s own interval and expresses a change in percentage points.
3. Go back, choose **Look up a test** and try “iron”, “A1c” or “4548-4”. On supported phones the camera can recognize a printed test name. Only a match from the local dictionary opens a definition. This feature does not add a reading.
4. Open **Take to a visit** and choose **Explore a sample visit**. Check a question, close and reopen the example. Checkmarks last for that session.

## Run on your own phone

Use an Xcode release with Swift 6 support and an SDK compatible with your iPhone. The Xcode project is checked in. XcodeGen is needed only to regenerate it after editing [project.yml](project.yml).

- In **Signing & Capabilities**, select your development team and a bundle identifier you control. Keep the **HealthKit** capability with **Clinical Health Records** enabled. Use a provisioning profile that includes the entitlements in [Haven.entitlements](Haven.entitlements). A personal team may not support them.
- Choose your connected iPhone as the run destination and follow Xcode’s device setup prompts. [Apple’s guide to Health Records](https://developer.apple.com/documentation/healthkit/accessing-health-records) explains the additional access requirements.
- On the Mac, install the [native build of Haven](../README.md#install) from the same checkout. The browser edition works with Apple’s export ZIP. The local transfer buttons require the native Mac app.
- Use a trusted local network. Allow Local Network access on both devices and camera access on the phone when requested. A guest network, client isolation or a VPN can prevent discovery. There is no relay. [Apple explains local network privacy](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy).

## Choose what moves

### Apple Health to Mac

Tap **Choose Health data**. Select a period from today to one year and the categories to read, then **Review on iPhone**. Apple Health asks for read permission. The app requests no write access. Results depend on your connected providers, their supported records and what you allow. An empty list does not prove a test was never done.

| Choose categories | Review before sharing | Search the offline library |
| --- | --- | --- |
| ![Apple Health category selection](../docs/readme/iphone-health.png) | ![Fictional lab overview with flags from the report](../docs/readme/iphone-review.png) | ![A1c lookup and question to ask](../docs/readme/iphone-library.png) |

Haven supports lab results, paired blood pressure, resting heart rate, weight, steps, sleep, exercise, walking and running distance, oxygen saturation, respiratory rate, heart rate variability and blood glucose. The [reader](Haven/HealthReader.swift) and [date rules](Haven/ReadingWindow.swift) describe the individual readings and daily aggregates. Values can differ from Apple’s summaries. Lab results use supported FHIR Observation values and components. An amended or corrected result may coexist with an older copy.

1. Select the groups or individual readings you want to share. Review the dates, values, units, codes, flags and reference ranges. The limit is 5,000 readings and 2 MiB per transfer. Choose a shorter period if needed.
2. On the Mac open **Add a record**, choose the person and select **Receive from iPhone** → **Apple Health** → **Show pairing code**.
3. Use **Scan Mac code** in Haven on the phone. Keep the QR code private. Compare the six digits on both devices and send only if they match.
4. Review on the Mac and confirm the person before saving. Since the phone omits patient identifiers and original clinical files, Haven cannot verify that you picked the right person. Check the Mac for a saved copy if confirmation is interrupted.

Repeat when you want to refresh. Matching records are deduplicated. A newer snapshot can update an unedited daily total from this companion. It does not mirror deletions or run in the background.

### Paper to Mac

Open **Scan a report**. Capture one to four pages for one person, zoom in to check the print, and remove any unrelated pages. Everything visible on the page travels with it, including names, signatures, barcodes and identifiers. Pages are redrawn as JPEGs up to 2,400 pixels per side and 12 MiB total. Keep the paper original.

Choose **Paper report** under **Receive from iPhone** on the Mac, pair and compare the digits. The Mac shows the pages before you choose **Import for review**. That saves a PDF for local reading. Check every extracted result and date before accepting it. Confirmation of the transfer only means the report reached the import queue.

### A visit copy from Mac

In **Health** on the Mac select up to eight readings and choose **Prepare a report**. Check the preview. Including a name, lab names and up to eight visit questions is optional. Values and questions can identify someone even without a name.

Choose **Take to iPhone** on the Mac. On the phone open **Take to a visit** → **Scan Mac code**. Check the digits displayed after the phone connects and approve **Send report** on the Mac. The copy is separate from Apple Health. It will not change if your Mac records change.

Close the report to discard it or choose **Keep for 7 days** on a passcode-protected phone. One encrypted copy can be saved. Reopening requires device authentication. Anyone who can unlock this device may be able to see it. Remove it early with **Remove copy**. Haven checks the expiry before opening the report and removes expired data when the app next checks it. The device clock matters.

## Privacy and implementation

- [HealthSnapshot.swift](Shared/HealthSnapshot.swift) defines the fields allowed across the link. The Mac validates them again before writing. Test titles, free-text results and the contents of a scan can still be sensitive.
- [Pairing.swift](Shared/Pairing.swift) creates a fresh key pair and random secret for each three-minute invitation. [LocalTransfer.swift](Shared/LocalTransfer.swift) uses Bonjour and a temporary TCP listener on the Mac. The QR is a secret. Never send a screenshot of it. Read [the protocol and threat model](../docs/security.md#iphone-transfers).
- Reading sessions are cleared on backgrounding. A saved visit uses [VisitStorage.swift](Haven/VisitStorage.swift), authenticated encryption, a passcode-bound device-only Keychain key and file protection. The file is excluded from backups. Haven does not control Apple Health’s own sync settings or copies you make outside the app.
- No analytics SDK, account, persistent pairing or background HealthKit subscription is required. This source tree contains the offline test library. Run `cd server && uv run --all-extras python ../companion/glossary.py` to regenerate it from the Mac library.

## Verification

From the repository root, `make test-companion` checks the generated library, lab projection, calendar and chart logic, encryption, invalid packets, refusals, visit-copy storage with test keys, paper capture fixtures, loopback transfers, a real local API and OCR against made-up pages. Run the **Haven** scheme’s UI tests on an iPhone simulator. Camera fixtures are limited to debug simulator builds and cannot be sent.

Simulator and loopback tests cannot establish how real providers, permissions, provisioning or a particular Wi-Fi network will behave. Before distribution, verify on physical devices with synthetic or designated test data.

- Grant and deny Health access independently by category. Test a supported clinical record, a corrected result and a repeated import.
- Confirm that a mismatched code, backgrounding, expiry, a declined preview and a locked Mac profile cannot authorize a new save.
- Scan a multipage test report and compare every page and row. Interrupt Wi-Fi before confirmation and check for an existing import before retrying.
- Keep a test visit, lock and restart the phone, cancel authentication, reopen it, and remove it. Check expiry and device passcode removal.

Haven can miss or misread information. Compare with the original report and use a clinician for medical decisions. See the [safety notes](../docs/safety.md).
