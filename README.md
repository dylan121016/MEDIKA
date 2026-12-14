<h1 align="center">Haven</h1>

<p align="center"><strong>See what changed since your last lab test.</strong><br>
Compare years of results, check the original report and take better questions to your visit.<br>
Your records and the medical model live on your Mac.</p>

<p align="center">
<a href="#install">Install</a> ·
<a href="#ask-a-question">Ask a question</a> ·
<a href="#try-it-with-a-fictional-family">Try the sample</a> ·
<a href="#bring-your-records">Connect your records</a> ·
<a href="#on-iphone">iPhone</a> ·
<a href="#on-android">Android</a> ·
<a href="docs/security.md">Privacy</a> ·
<a href="docs/safety.md">Safety</a>
</p>

![Haven compares five dates of ferritin and hemoglobin readings from the Rivera family's fictional records, with a shared date control and questions to save](docs/readme/family-comparison.png)

**“How have my ferritin and hemoglobin changed together?”** In Elena’s records, both reached
their lowest recorded values on July 19, 2025. Pick that date to check the numbers, units and
ranges on the two reports. Haven calculates the comparison directly from the records.
The chart works offline, even without a model. The results alone can’t tell you why they changed.

> Haven provides health information and can make mistakes. Check the original report and
> discuss decisions with a clinician. In an emergency, call 911 or your local emergency
> number immediately. Read the [disclaimer](DISCLAIMER.md) and [known issues](docs/known-issues.md).

## Install

On an **Apple silicon Mac with macOS 14 or newer**, review the [installer](install.sh) and run it in Terminal.

```sh
curl -fsSL https://raw.githubusercontent.com/OjasMor/haven-health/main/install.sh | bash -s -- --no-models
```

Open **Haven** in Applications. This installs the app, runtime and public reference texts.
Start with records, charts and the offline test library. You can add local medical answers
during setup or later in Settings. No account, API key or subscription is required.

- With a compatible Swift toolchain, the installer builds a native Mac app with iPhone transfers and a folder picker. Otherwise it opens the same local interface in your browser. Some document features require newer macOS versions or developer tools.
- The app is signed locally and has no Apple notarization. The installer uses `~/Library/Application Support/Haven` and requires internet access for downloads. Allow time and space for them.
- To update, back up your vault, quit Haven and run the command again. The [uninstaller](uninstall.sh) can keep or remove your records.

## Ask a question

Open **Today**. You can start without importing a single record.

- **Quick lookup** finds health topics and lab guides on your Mac. Try **Sleep better**, open **How can I get better sleep?**, or type “What is ferritin?” You can read the full source offline. This mode uses no model, reads no family records and saves no conversation. Use **Clear** to remove your lookup from the screen.
- **Ask Haven** starts a conversation using the medical model you download. Describe a symptom in your own words, check what to ask a pharmacist or choose a lab result to explain. Check the name beside the question before sending. Conversations stay in the local vault.
- **Bring the evidence.** Ask “How have my ferritin and hemoglobin changed together?” or choose exact readings in Health. Select a date, open the original lab report and save questions for your next appointment.

Quick lookup matches topic names. It can miss a topic or a warning sign. It cannot assess your symptoms. Use the [safety notes](docs/safety.md) to understand the limits of both modes.

## Try it with a fictional family

Choose **Explore a sample family** on the native Mac welcome screen. Or run `make demo`
from a [source checkout](#build-and-test) and open the private local link in Terminal.
The Riveras live in a temporary encrypted vault. It closes separately from your own
records. Keep real names, questions and files out of the tour.

1. **Follow Elena’s iron results.** Compare the two tests in Ask Haven. Change the date and follow a reading to its source. Save a question for a visit.
2. **Check Daniel’s A1c.** Choose **Read report**. Click the glucose line on page two. See its range and the earlier reading, then follow the link back to A1c.
3. **Get ready for Rosa’s visit.** Open Health → History and select the results you want to discuss. Preview a short report. Choose whether to include the person’s name, lab names, earlier readings or visit questions.

![The reader highlights A1c on page two of Daniel’s fictional report, with its own range, the change since March, a reading guide and a link to glucose](docs/readme/family-reader.png)

**Read the report line by line.** Choose a marked result on the page or search the list of
saved results. Check its [history](docs/readme/family-open.png) and [original text](docs/readme/family-page.png).
Open a reading guide or edit a question for your clinician. These steps work without a model.
[What the reader can show](docs/importing.md#read-a-report) depends on the file and the results you keep.

## Your results, over time

![Results across eight dates, with gaps for tests that were not recorded on that date](docs/readme/family-history.png)

**Follow one result or compare a group.** Search names and abbreviations. Filter by a flag,
choose an earlier date or select up to eight readings. Each reading keeps its own unit and
range when available. Limits like `<5` stay visible. Haven can decline a comparison when
the dates, units, sources or revisions make it unreliable. A flag alone cannot tell you
whether you need treatment.

**Ask the next question.** Select results and ask what they measure, why two labs might
use different ranges, or what to ask at the next visit. With a downloaded model, Haven
can explain those readings using local medical references. Expand **How Haven answered**
and check the sources. A link helps you verify an answer. It cannot guarantee the answer
is correct.

**Bring only what you choose.** Print or save a PDF with your questions. Export selected
results as CSV or a FHIR R4 collection. The [export formats](docs/importing.md#export-selected-results) have
different fields. Exported files are unencrypted. A clinic may need a different format.

## Bring your records

| What you have | How to bring it in |
| --- | --- |
| A few numbers | Enter results by hand, paste a table or import a [sample CSV](docs/example-labs.csv). Check each row before saving. |
| Lab reports | Open a PDF, photo or scan. Compare extracted values and dates with the page. The Mac app can check a chosen local folder while the import window is open. |
| Apple Health | Use an export ZIP or send selected readings from the [iPhone app](companion/README.md). |
| Android | Download a portal report or bring over selected labs from the [Android source preview](android/README.md). |
| A patient portal | Download a supported FHIR or C-CDA record, portal ZIP or report. [Instructions by portal](docs/importing.md) cover MyChart, VA, Kaiser, Quest, Labcorp and more. |
| Other clinical files | Import a supported single-patient [HL7 v2 lab report](docs/importing.md#hl7-v2-lab-reports) or view DICOM imaging files. |

Import one person at a time and verify who the records belong to. Some structured records
can be saved immediately. Photos, ambiguous rows and proposed corrections may need your
review. Haven can miss a second person, a date, a result or a correction. It has no
continuous portal connection and never needs your hospital password.

## On iPhone

| Look up a test | Review a result | Take questions along |
| --- | --- | --- |
| ![Offline iPhone library](docs/readme/iphone-library.png) | ![A1c history with the range for a selected date](docs/readme/iphone-result.png) | ![A sample visit and questions on iPhone](docs/readme/iphone-visit.png) |

The **[iPhone companion](companion/README.md)** is an iOS 17+ source project. You can look up
a test offline, review supported Apple Health readings or scan a paper report. Share a
selection with the native Mac app on your local network. Check the matching codes and
approve each transfer. Take a visit copy back to your phone and optionally keep it for up
to seven days.

Transfers are manual. The phone has no background sync. Medical model answers run on the
Mac. Running on a physical phone needs Xcode, an Apple development team and the required
entitlements. Device testing is still needed. There is no App Store or TestFlight build.

## On Android

| Look up a test | Select a date | Check what leaves your phone |
| --- | --- | --- |
| ![Haven’s guide to hemoglobin on Android](docs/readme/android-guide.png) | ![The same sample ferritin result on Android](docs/readme/android-low.png) | ![Android selection review before saving an encrypted file](docs/readme/android-check.png) |

The **[Android source preview](android/README.md)** reads supported FHIR lab files and can
request read-only access to lab results in Health Connect on compatible devices. Look up
tests offline, check past readings and take a selection to your Mac in an encrypted ZIP.
The app requests no internet permission. You choose where to save the file.

These images come from Android framework tests with fictional records. The reader targets
Android 8 and newer. Health Connect requires newer system support. The APK build and
physical device flow are unverified. There is no published APK or Play Store build.

## One place for the family

![Today shows a family member’s latest labs, changes and measurements](docs/readme/family-today.png)

Each profile has a timeline, documents, medicines, allergies, daily measurements and visits.
Keep a running list of questions, print a visit brief, and record what you heard afterward.
Look up medicine labels locally and ask a pharmacist about possible interactions.
Never start, stop or change a medicine based on a Haven answer.

## Privacy and safety

- **Local processing.** No hosted model or analytics service. Network use includes installation, downloads, links you open and transfers you start. The Mac record service listens on loopback. Phone transfers temporarily open a separate encrypted local connection.
- **Encrypted storage.** The standard install uses SQLCipher, encrypted files and a Keychain key. Protect your Mac account, use FileVault and make an encrypted Haven backup. Original downloads, exports, printouts and some temporary files need separate protection.
- **Shared Mac.** Optional profile passcodes and idle locking hide records in the app. Profiles share one vault and key. A passcode cannot keep out someone with control of your macOS account. See the [security model](docs/security.md).
- **Limits.** Haven checks for emergency language, verifies some claims about your readings and can withhold unsafe text. It can still miss an emergency or give a convincing wrong answer. Read the [safety notes](docs/safety.md), [test results and failures](docs/brain-eval.md) and [reference sources](docs/sources.md). The tests use fictional cases and do not establish clinical accuracy.

## What runs on your Mac

**Automatic** chooses a Google MedGemma 2 model for your memory. **Compact** uses E4B.
These are approximate downloads for the main model, its vision component and the small
helpers. The app, public references and any optional models use additional space.

| Unified memory | Automatic choice | Approximate download |
| --- | --- | ---: |
| Under 24 GB | E4B Q4_K_M | 7 GB |
| 24–47 GB | 26B Q4_K_M | 18 GB |
| 48–95 GB | 26B Q8_0 | 28 GB |
| 96 GB or more | 26B BF16 | 52 GB |

To install with a model included, omit `-s -- --no-models` from the command above or
replace `--no-models` with `--small` for Compact. The [measurements](docs/brain-eval.md)
come from one 64 GB Mac. Available memory, other apps and model choice affect speed.

Haven runs the published medical models with [llama.cpp](https://github.com/ggml-org/llama.cpp).
It retrieves records, calculates comparisons and checks some answers in code. It does
not retrain the models on your family. See the [model catalogue](server/haven/config.py),
[Google’s model card](https://developers.google.com/health-ai-developer-foundations/medgemma/model-card),
[OpenMed and optional helpers](docs/specialists.md) and [dependency licences](docs/dependencies.md).
Downloaded models have separate publisher terms, including Google's Health AI Developer
Foundations terms for MedGemma.

Public references include FDA labels via openFDA and health topics from MedlinePlus.
This product uses publicly available data from the U.S. National Library of Medicine.
NLM is not responsible for the product and does not endorse it.

## Why I built this

I wanted one calm place for my family's health records that explained them in plain words
and helped me walk into an appointment with the right questions, without handing our
medical history to a company. I could not find one, so I built it.

I am sharing it free and open source because every family has this problem, and because
software that holds your health records should be something you can inspect.

## Build and test

With [uv](https://docs.astral.sh/uv/), Node and pnpm installed on your Mac, run the commands
below from a fresh checkout. The sample command prints a private local link. Keep it out of
screenshots and press Control-C in Terminal to end the session.

```sh
git clone https://github.com/OjasMor/haven-health.git
cd haven-health
make setup
make demo
```

Use `make demo-installed` to try the sample with already downloaded models. Use `make test`,
`make test-review` and `make test-companion` for server, browser and transfer checks.
With JDK 21, `make test-android` adds the Android reader and encrypted file exchange.
See the [architecture and build guide](docs/architecture.md) for prerequisites and more commands.

The screenshots use fictional family records. Some sample scans are public-domain images
of other people, with [sources and credits](server/haven/db/demo_assets/README.md).

## Feedback and contributing

[Open an issue](https://github.com/OjasMor/haven-health/issues) with a fictional example if
a screen is confusing or a file is read incorrectly. **Never post personal health records,
tokens, screenshots of real records or unredacted logs.** Report security issues privately
using [SECURITY.md](SECURITY.md). Pull requests are welcome.

Haven's code is available under the [MIT licence](LICENSE).
