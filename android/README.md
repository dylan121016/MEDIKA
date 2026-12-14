# Haven for Android

Look up a lab test, follow your readings over time and choose what to take back to your Mac. The library and example work without a permission prompt. Medical model answers run on the Mac.

**Source preview.** The reader, screens and exchange with the Mac have been exercised in JVM tests using Android framework code and fictional records. The Android project has generated its resources. APK assembly, real Health Connect permission screens, provider behavior, hardware and Play distribution remain unverified. There is no published APK.

| Start with an example | Inspect an earlier date | Review a selection |
| --- | --- | --- |
| ![Android test library and sample ferritin chart](../docs/readme/android-home.png) | ![Selecting July 19, 2025 shows the reported low value and its comparison](../docs/readme/android-low.png) | ![Confirmed fields before encrypted file creation](../docs/readme/android-check.png) |

These are Android framework renders from the [screen tests](app/src/test/java/org/haven/phone/ReaderTest.java). The records are fictional.

## Try it

1. Tap the ferritin chart. Step back two dates to see the reading marked low. The caption compares the selected date to the previous one. You can also tap a point or read the dated rows.
2. Open **Look up a test** and search for `718-7`, `Hgb` or `hemoglobin`. The [shared library](../companion/Haven/LabGlossary.json) includes 107 definitions, 22 short guides used across 63 entries, references and questions to ask at a visit.
3. Choose **Open a lab file** to open supported FHIR R4 JSON through Android’s system picker. One option is the Mac’s [selected FHIR export](../docs/importing.md#export-selected-results). That JSON is unencrypted, so protect the original and any copies.
4. On a supported device choose **Choose Health Connect data**. The permission is for reading laboratory results only. Select a source after authorizing access. You can revoke it in Health Connect.

The file reader and library target Android 8 or newer. Health Connect labs require [medical record support](https://developer.android.com/health-and-fitness/health-connect/medical-records/read-data). Haven checks for Android 16 or the Android 14 [SDK extension](https://developer.android.com/guide/sdk-extensions) level 16 or later, and the lab permission. Provider support and system updates vary. The standard [Health Connect backup](https://support.google.com/android/answer/15323271) omits medical records. An empty result does not prove a test was never done.

## What the reader checks

- [LabImport](app/src/main/java/org/haven/phone/LabImport.java) accepts a supported laboratory Observation or a collection, document or searchset Bundle with explicit patient references. Use one patient per file. The reader checks [relative patient references](https://hl7.org/fhir/R4/bundle.html#references) against the provider and service path of REST entries. It refuses inconsistent or missing references, duplicate IDs, repeated object keys, partial page links and excessive nesting. It does not validate a complete FHIR implementation guide or verify who supplied a record.
- [Observation](app/src/main/java/org/haven/phone/Observation.java) handles supported quantities, limits, text, coded values and components. It keeps the local collection day and ignores the report release date. Check omitted, amended, corrected and unknown-status results in the original. Unsupported interpretation codes and ranges can be absent. A blank flag is not reassurance.
- A chart needs one LOINC code, identical units, final numeric results and distinct known dates. A line between measurements is only a visual aid. Lab methods can vary. Review the original ranges and [discuss the results with your clinician](https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/).
- The file limit is 4 MiB. A session accepts up to 1,000 resources with additional limits on pages, components, text and total results. Some records and media are intentionally outside this reader. Try a smaller report if a file is refused.
- For a possible emergency, call your local emergency number now. Do not wait for an app to check a report.

## Take selected results to a Mac

On the phone tap **Choose results for Mac** and select up to 100 readings. No rows are preselected. Review the fields before choosing **Save encrypted ZIP**. Choose a trusted folder. The review clears even if you cancel the save.

Keep the displayed code separate from the file. It includes three dashes. Use it before leaving Haven or keep it somewhere protected. The app has no recovery service. The code unlocks every copy of that file, even after it disappears from the screen.

On the Mac choose the correct person in **Add a record**, add `Haven.zip` and type the code. Check the dates, values, units, flags and status before accepting the results. A wrong password leaves the file locked. The unselected rows stay out. A sample cannot be exported.

## Privacy boundaries

- The [manifest](app/src/main/AndroidManifest.xml) requests one read permission. Haven for Android has no Internet, camera or broad storage permission. It does not perform background sync or send analytics. The [system file picker](https://developer.android.com/training/data-storage/shared/documents-files) can still use a provider that syncs data elsewhere. Keyboard, accessibility and device software have their own privacy boundaries.
- The app keeps one review in memory and clears it on close, backgrounding or five minutes of inactivity. While saving, only the encrypted copy and code need to survive the picker. Process death or a restart can invalidate the save. The app sets `FLAG_SECURE`, disables app backup and avoids saving report content to instance state. Clearing a view cannot guarantee erasure of every memory copy or protect a compromised phone.
- [Transfer](app/src/main/java/org/haven/phone/Transfer.java) creates an AES-256 AE-2 ZIP in memory using [Zip4j](https://github.com/srikanth-lingala/zip4j). Each file has a new random code of 20 symbols drawn from 32 choices. The ZIP entry name, size and other archive metadata are visible. The encrypted CSV includes test name, result, unit, date, range, flag, LOINC and status. There are no provider, patient, account, note or ID columns. Test text and dates can still identify a person. Anyone with the file and code can read it.
- The Mac decrypts a temporary copy while importing. See [the Mac security notes](../docs/security.md) for the distinction between staged files and long-term vault storage.

## Build or test

Use a full checkout so the shared glossary, font license, and app icon are available. From the repository root with a JDK 21, run the reader checks on Linux or macOS.

```sh
cd android
./gradlew -p checks test -Pframes
```

The [standalone build](checks/build.gradle) uses Android framework artifacts, Robolectric and native graphics on the JVM. The first run needs network access to download the pinned Gradle distribution, libraries and test frameworks. The frame renders go to `checks/build/screens`. The Android SDK is unnecessary for this path.

For the complete round trip on macOS, set up [Haven’s server](../docs/architecture.md#working-on-it) and run `make test-android` at the repository root. [The exchange check](exchange.py) generates a three-row FHIR report in a temporary encrypted vault. Android selects two results and encrypts them. A separate Mac vault rejects an incorrect code, decrypts the file, holds both readings for review and verifies the imported limit and dates. Only synthetic files and codes are used.

To build the phone app, open the `android` folder in Android Studio or use a JDK 21 and Android SDK with platform `android-36-ext18` installed. Run from this folder.

```sh
./gradlew :app:assembleDebug :app:testDebugUnitTest
```

Before using real records, test release signing, accessibility, permission denial and revocation, system file providers, background interruptions and Health Connect on physical devices using designated test data. Confirm the final merged manifest and follow [Google’s current Health Connect requirements](https://developer.android.com/health-and-fitness/health-connect/get-started) for any distribution.
