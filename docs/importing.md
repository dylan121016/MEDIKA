# Getting your records into MEDIKA

You can [enter results by hand](#type-or-paste-results), [bring in a spreadsheet](#lab-spreadsheets), [check a folder](#incoming-reports), [transfer from iPhone](#apple-health-iphone), [bring labs from Android](#android-health-connect) or download records from your portal. You never need to give MEDIKA your portal password.

Open **Add a record**, choose the person and drop the file or select it on your Mac. Import one person's records at a time. When a file names more than one patient, separate it at the source. A file can still contain a second person's information that MEDIKA fails to detect. Check the name, birth date and test date on every page.

Portals change their menus often, and every hospital sets up its portal a little differently. We checked these steps against each company's own help pages in December 2026. Where we could not confirm a step, we say so. If your screen looks different, look for words like **Download**, **Share**, **Records** or **Health summary**.

## At a glance

| Source | What you get | File type |
|---|---|---|
| Lab table | One row per result with a header | CSV, TSV, or paste directly |
| Lab information system | One final report for one person | [HL7 v2 ORU^R01](#hl7-v2-lab-reports) |
| Apple Health (iPhone) | A full Apple export or a hand-picked group of readings | `export.zip` or [the companion](../companion/README.md) |
| Android | Supported lab results selected in [MEDIKA for Android](#android-health-connect) | Encrypted `MEDIKA.zip` |
| Paper report | Up to four pages in a transfer | iPhone companion scanner |
| Epic MyChart (most hospitals) | A health summary or visit records | A `.zip` with XML records and a PDF inside |
| athenahealth patient portal | Your health record (a "continuity of care document") | A `.zip` |
| Oracle Health patient portal (formerly Cerner HealtheLife) | Your whole record or one visit | PDF and XML |
| VA.gov (My HealtheVet) | Blue Button report, or a summary for non-VA providers | PDF or text file; XML for the summary |
| Quest Diagnostics (MyQuest) | Lab results | PDF |
| Labcorp | Lab results | PDF |
| Kaiser Permanente (kp.org) | Health summary | A `.zip` with a PDF and a summary file inside |
| eClinicalWorks or healow | Your health record (CCD) or one visit | XML file, and a PDF or web page to read |
| FollowMyHealth | Your health record (CCD) | XML file, or a `.zip` |
| NextGen | Clinical summaries | A `.zip` of PDFs, or a record file |
| MEDITECH | Your medical record | A `.zip` with record files, PDFs and sometimes images |
| Imaging CD or emailed scans | X-ray, CT, MRI and ultrasound images | DICOM files, a folder, or a `.zip` |
| Paper | Letters, results, vaccine cards | Photo (JPG, PNG, HEIC) or PDF |

MEDIKA also takes FHIR files (JSON or NDJSON), C-CDA or CCD files (XML), zips or folders of either, Word documents (`.docx`), plain text and Markdown, if you get records in those forms from somewhere else.

## Before you start: a few things that trip people up

- **Use a computer if you can.** Many portals only offer full downloads on their website, not in their phone app. Sign in on your Mac in Safari or another browser.
- **Some downloads are not instant.** Some portals make you request the file, then tell you when it is ready. That can take minutes, hours, or a few days.
- **Some downloads expire.** If the portal says the file is ready, download it soon. Some portals remove it after a few weeks.
- **Keep the original private.** If MyChart or kp.org offers a password-protected download, store the password separately from the file. MEDIKA may need the password again to open a page. The original in Downloads remains outside the MEDIKA vault.
- **Add the zip as it is.** You do not need to unzip anything. If your Mac already unzipped the download for you (Safari does this unless you untick **Open "safe" files after downloading** in Safari > Settings > General), you will see a folder instead of a `.zip`. That works too: add the whole folder.
- **Add each person's records to their own profile.** If you look after someone else's portal account (a child or a parent), make sure you have switched to their name in the portal before you download.

## Type or paste results

Choose **Type or paste lab results** in Add a record. Pick the correct person. In **Type**, enter the test, result, unit and range just as they appear. In **Paste**, include the column names and paste up to 100 rows. Omit personal identifiers, unrelated columns and notes. If the table includes dates or laboratory names, leave the matching field above the table empty.

Choose **Review results**. Check each row and select the ones to save. The server validates the submitted table again before saving the selection together. Pasting does not create a document or index the clipboard text. Other apps and the system clipboard may still have a copy. Use a file import instead if you need to keep the original.

## Lab spreadsheets

Use a UTF-8 CSV or TSV with the first row as a header. Commas, tabs and semicolons are supported. Export a worksheet as values, without formulas, merged cells or decorative rows. A file can contain up to 1,000 results and 4 MiB.

[Download a fictional example](example-labs.csv). Replace its values with the ones printed on your report before adding it to your profile. These example ranges are not a general reference.

```csv
Test,Result,Unit,Date,Reference range,Flag,LOINC,Provider
Ferritin,24,ng/mL,2026-01-17,15-150,N,2276-4,Example Lab
Ferritin,38,ng/mL,2026-08-06,15-150,N,2276-4,Example Lab
```

| Field | What to use |
| --- | --- |
| Test and Result | Both are required. Use one row per reading. Keep words or limits such as `<5` intact. |
| Date | Prefer `YYYY-MM-DD`. Ambiguous dates such as `04/05/2026` need clarification. A blank date stays unknown. |
| Unit | Keep the printed unit. A missing unit can prevent comparison. |
| Reference range | Use the interval printed next to this result. Separate `Low` and `High` columns are also supported. |
| Flag, LOINC, Provider, Result status | Include these only when supplied by the report. Use a final report. Verify any corrected, amended or uncertain version before keeping it. |

Choose the correct profile and check the original row for each value. If a row is malformed, fix it and retry the file. Open **Health → History** to see readings by test and date. [The parser](../server/medika/importers/labcsv.py) lists the accepted column names and validation rules.

## Read a report

After importing a PDF or image, review the proposed readings. Open **Read report** after saving or from a linked lab result in Health. If you're viewing the source page in Records, choose **Results** when available. Try [Daniel’s fictional report](../README.md#try-it-with-a-fictional-family) first.

1. Select a marked line, use the previous and next result buttons, or open the result count. On a longer list, search by name or abbreviation. The flagged count opens a shorter list.
2. Compare the date, value, unit and interval with the original. **Full page** shows the surrounding notes. **Text** shows what MEDIKA extracted. A high or low flag needs context. A general reference may differ from the range on your report.
3. For a result with an earlier compatible measurement, review the change. A related reading from the same day may help you understand how two tests differ. Guides are available for some tests.
4. Choose **Save a question** to edit a suggestion. Pick a visit or create one. Edits stay with that reading while you browse this report. Save before closing the reader or switching to Ask. With a model available, **Ask MEDIKA** can explain the selected reading and its linked comparison.

Only saved lab results linked to this file and person appear in the list. A missing highlight can mean there was no unique match, the original has no text layer, or the page is crowded. More than one value can share a line. Always check the column headings, original dates, notes and any pages with no marked results.

## Export selected results

In **Health**, select readings from **Results** or **History** and choose **Prepare a report**. Check the dates and the preview. Include up to eight readings. Where available, the **Earlier readings** box controls the comparison points. Profile and laboratory names are off by default.

| Destination | What it includes |
| --- | --- |
| Print, PDF or [iPhone visit copy](../companion/README.md#a-visit-copy-from-mac) | Selected readings and up to eight optional questions. |
| CSV | Tests, dates, values, units, reference intervals, MEDIKA flags and available LOINC codes. Revision status and names can add columns. Treat spreadsheet contents as untrusted. |
| FHIR R4 | A collection Bundle with a Patient and one Observation per result. Each export uses new identifiers. Numeric limits can retain a comparator. Ranges are text. MEDIKA omits its own flags and uses status `unknown`. A note identifies a known amended or corrected source. |

Questions are omitted from CSV and FHIR. These formats are personal copies. A receiving app may not accept them, recognize duplicates or associate them with the right chart. The [export code](../server/medika/db/lab_report.py) and [format references](sources.md#data-exchanged-with-other-apps) describe the fields. Reports omit the original documents and birth date, but printed values, test names, text and dates can still identify a person. Check the destination. The PDF, CSV and FHIR files are unencrypted.

## HL7 v2 lab reports

Use a saved, single-patient `ORU^R01` message with standard separators, ASCII or UTF-8 text and final observations. Recognized extensions include `.hl7`, `.hl7v2`, `.er7` and `.oru`. This is a [file reader](../server/medika/importers/hl7.py). It does not open a hospital feed or send acknowledgments.

MEDIKA reads a subset of numeric, structured numeric, string and coded observations. It prefers the observation date in OBX-14, then OBR-7. It does not substitute the message transmission date. Batches, multiple patients, repeated observation values, cancellations, preliminary reports and corrections that need revision tracking are unsupported. Ask for a final single-patient export. Compare every result before saving. The encrypted original can include identifying fields and NTE notes that are excluded from the list of results and from Ask.

The field mapping follows the HL7 v2.5.1 descriptions of [message structure](https://www.hl7.eu/HL7v2x/v251/std251/ch02.html), [data types](https://www.hl7.eu/HL7v2x/v251/std251/ch02a.html), [patient identification](https://www.hl7.eu/HL7v2x/v251/std251/ch03.html) and [observations](https://www.hl7.eu/HL7v2x/v251/std251/ch07.html).

## Incoming reports

In the native Mac app, choose **Check a folder** and select a small local folder for this person. While the sheet is open, MEDIKA checks it every five seconds. Select up to 20 files and confirm before they enter the ordinary import queue. Closing the sheet stops the checks. MEDIKA leaves the original files in place. The folder itself can be visible to other apps or sync services.

Keep the folder to 500 entries or fewer and files to 32 MiB each. PDFs, photos, spreadsheets, HL7, JSON, XML, text and ZIP files are supported. Subfolders, hidden files, links and online-only items are skipped. If a file changes while you select it, let the download finish and select it again. For a larger export, use the ordinary file picker.

## Android Health Connect

The simplest way to bring in a clinic report is to download a PDF or [FHIR](https://hl7.org/fhir/R4/) file from the clinic on your Mac. Google’s [Health Connect backup](https://support.google.com/android/answer/15323271) omits medical records. A Health Connect database won’t supply your lab results.

The optional [MEDIKA for Android source preview](../android/README.md) can read a supported FHIR file or ask Health Connect for lab results on [compatible devices](https://developer.android.com/health-and-fitness/health-connect/medical-records/read-data). It requires a separate build. Check a test file first.

1. Open a file or choose a Health Connect source on Android. Check that the results are yours.
2. Tap **Choose results for Mac**, select up to 100 readings and review the exact fields. Choose **Save encrypted ZIP** and a folder you trust.
3. Record the displayed code privately before leaving the app. Keep it separate from `MEDIKA.zip`. If you lose the code, make a new file.
4. Move the encrypted file to your Mac. Under **Add a record** select the correct person and drop in the ZIP. Type the code with all three dashes.
5. Check the date, units, result, flag and status against the original before accepting any rows. The file has no patient name column.

## Apple Health (iPhone)

**Select just what to share.** With [MEDIKA for iPhone](../companion/README.md), choose Apple Health categories and dates, review the readings and pair with **Receive from iPhone** in the native Mac app. Repeat to refresh. There is no background subscription or account. This route needs a signed build of the companion and suitable Apple entitlements.

**Use the built-in export.** The following steps work without the companion. The result is a file called `export.zip`.

1. On your iPhone, open the **Health** app.
2. Tap **Summary** at the bottom.
3. Tap your picture or initials at the top right.
4. Tap **Export All Health Data** (scroll down if you do not see it).
5. If your iPhone asks you to confirm, tap **Export**.
6. Wait while your iPhone prepares the file. If you have years of data this can take several minutes. Keep the Health app open.
7. When the share sheet appears, send the file to your Mac (see below).

**Getting the file to your Mac**

- **AirDrop (quickest):** in the share sheet, tap **AirDrop**, then tap your Mac. The file lands in your Mac's Downloads folder.
- **iCloud Drive:** in the share sheet, tap **Save to Files**, choose **iCloud Drive**, and tap **Save**. On your Mac, open Finder and click **iCloud Drive** in the sidebar. The file appears there once it has finished syncing.

**What is inside**

Apple does not publish a full description of the export, but it is usually a folder called `apple_health_export` containing:

- `export.xml`: your steps, heart rate, weight, sleep, blood pressure and other measurements.
- A `clinical-records` folder, if you connected health records from your doctor or hospital to the Health app. These are your allergies, conditions, medicines, vaccines and lab results from those providers.
- An `electrocardiograms` folder, if you have taken ECG readings on an Apple Watch.
- Sometimes a `workout-routes` folder with maps of outdoor workouts.

If you have connected hospitals or clinics to the Health app (in Health, these appear under **Health Records**), their records come along in the same `export.zip`. For many families this is the easiest way to collect records from several providers at once.

**Things to know**

- The file can be large, sometimes several hundred megabytes. Make sure your iPhone and Mac have space.
- Add `export.zip` to MEDIKA as it is. You do not need to open it.

## Epic MyChart

Most large US hospitals and health systems use MyChart. What you get: a `.zip` file. Inside is usually a PDF you can read, and XML files (called C-CDA or CCD) that MEDIKA reads.

Each health system sets up its own MyChart, so the menu names below vary. Your hospital's MyChart may call this **Download or send your record**, **Share My Record**, **Document Center**, **Visit Records**, **Health Summary** or **Lucy Summary**.

**Steps (the most common layout)**

1. Sign in to your hospital's MyChart on a computer, in a web browser. The phone app often sends you to the website for this anyway.
2. Open the menu and look for **Sharing Hub**. In some MyChart sites it is under **Document Center** instead (sometimes inside the **Health** menu).
3. Choose the option to download your record. Some sites call it **Visit Records**.
4. Choose what to include: one visit, a date range, or all visits. Choose all visits if you want everything.
5. If MyChart encrypts the download, keep the password for when MEDIKA asks for it.
6. Some MyChart sites prepare the file in the background. If you see **Requested Records** or a message that your download is being prepared, wait, then refresh the page until a **Download** button appears.
7. Click **Download** and save the `.zip` file.
8. Add the `.zip` to MEDIKA as it is.

**What is inside the zip**

A MyChart download usually contains a PDF of your summary (named something like `1 of 1 - My Health Summary.PDF`), an `INDEX.HTM` file that opens a viewer (with an `HTML` folder of its pictures), a README, and a folder called `IHE_XDM` holding the actual records as XML files. MEDIKA reads the zip directly, so you do not need to open any of these. It keeps the PDF as a readable copy and does not count its contents twice.

If your Mac or the hospital's instructions had you unzip it first, add the folder, or select the files inside it and drop them together: MEDIKA treats them the same as the zip. If the download holds more than one person's records (proxy access), MEDIKA reads each person's part separately.

**Things to know**

- Records you ask the hospital to send you formally (a "release of information" request) can take several days to two weeks. They usually appear under **Requested Records** in the Document Center. Some of these are password-protected; MyChart shows the password on the **Requested Records** page (look for **Show Password**). MEDIKA asks for it when you add a protected PDF.
- Downloaded files may only stay available for a limited time, sometimes about 30 days. Save it when it is ready.
- Older guides talk about **Lucy**, which was Epic's separate personal health record. Epic was reported to be closing Lucy at the end of 2025, and its old sign-in address now leads to an ordinary MyChart sign-in page. Some MyChart sites still use the name **Lucy Summary** for the health summary download, which still works the same way.
- If you only want lab results, MyChart can also save a PDF of one test over time: open **Test Results**, select a test, select **Compare result trends**, then select **Download** at the bottom of the page.

## athenahealth patient portal

Many smaller practices and clinics use athenahealth. What you get: a `.zip` file containing your health record as a "continuity of care document" (CCD).

1. Sign in to your practice's patient portal on a computer.
2. Click **My Health** on the left side of the page.
3. Open the **Health Records** tab.
4. Choose a time frame: **All time**, **Single date**, or **Custom date range**. Choose **All time** for everything.
5. Make sure the **Download** tab is selected (it usually is), then click **Download**.
6. Save the `.zip` file and add it to MEDIKA as it is.

**Things to know**

- Each practice has its own portal address. If you are not sure of yours, check an email or text from your practice.
- athenahealth's help pages describe these steps for the website. We could not confirm whether the athenaPatient phone app can download the full record, so use a computer.
- Depending on your practice, you may be offered more than one document, such as a complete health record, visit summaries, or a hospital discharge summary. You can download and add each one.

## Oracle Health patient portal (formerly Cerner HealtheLife)

Hospitals that use Oracle Health (the company that used to be Cerner) often give their portal their own name. You may know it as HealtheLife or something else. What you get: a PDF you can read and an XML file (C-CDA) that MEDIKA reads.

1. Sign in to your hospital's patient portal on a computer.
2. If you manage more than one person's records, switch to the person you want first.
3. Open the menu and choose **Share Record**.
4. Select **Download**.
5. Choose your **entire record**, or use **Select Visit** to pick one visit.
6. Select **Download**. The files save to your browser's usual download folder.
7. Drop the XML and the PDF together (or just the XML). Dropped together, the PDF is kept as a readable copy of the same record. If you add the PDF on its own another day, what it lists shows as already in MEDIKA, not twice.

**Things to know**

- Oracle's current help page (updated November 2026) uses the names above. Older versions of the portal put this under **Health Record** and **Visit Summaries**, with buttons called **Download Viewable** (PDF) and **Download Codified** (XML). If you see those, choose **Download Codified**.
- Some details may be left out of the download if your hospital restricts them. Notes you typed into the portal yourself are not included.

## VA health records (VA.gov)

My HealtheVet has moved onto VA.gov. You sign in with Login.gov or ID.me. What you get: a Blue Button report as a PDF or text file, and a summary for non-VA providers as an XML file.

1. Go to VA.gov and sign in.
2. Open My HealtheVet, then **Medical records**.
3. Find the section called **Download your medical records reports** and open it.

**Blue Button report (PDF or text)**

The VA's own pages confirm the section name above. The steps below come from a guide written in late 2026 and may change:

4. Choose a date range (for example the last 3, 6 or 12 months, or all time).
5. Choose which types of records to include, or select all.
6. Choose **PDF** or **Text file**, then download the report.

Either file works in MEDIKA. The PDF is easier for you to read; the text file is plain text.

**Summary for non-VA providers (XML)**

On the same page, look for the **Continuity of Care Document** (sometimes called the VA Health Summary). Download it as XML if offered. This is the most complete form for MEDIKA.

**Things to know**

- You need to be enrolled in VA health care and registered as a patient at a VA facility.
- Some new results are not posted right away, because your care team reviews them first.
- If your VA facility uses the newer Oracle Health system (the My VA Health portal), you may need separate reports for different dates or facilities for a while. The VA says it is working to bring them together.
- The VA reminds you that once you download records, keeping them safe is up to you. Avoid downloading on a shared or public computer.

## Quest Diagnostics (MyQuest)

What you get: one PDF per lab result.

1. Sign in to MyQuest on a computer.
2. Go to the **Results** page.
3. Find the result you want. Click the menu next to it and choose **Download PDF**.
4. Save the PDF and add it to MEDIKA.
5. Repeat for each result you want.

**Things to know**

- We could not open Quest's help page directly to check these labels; they come from Quest's published help text. If you do not see **Download PDF**, open the result and look for a print or download option.
- Some older results are not available electronically. Quest says you can ask for a paper copy, which you can then photograph or scan (see "Paper" below).
- MyQuest does not show some kinds of results, such as pre-employment drug tests.
- In some states (California, Pennsylvania, Oregon and Maryland), results may be held for a time before they are released to you.
- If your doctor uses MyChart or another portal, the same Quest results may also appear there.

## Labcorp

What you get: a PDF of your lab results, the same report your doctor receives.

Labcorp's patient website is still called Labcorp Patient. Its phone app is now called MyLabcorp.

1. Sign in to the Labcorp Patient website on a computer.
2. Find the lab visit on your dashboard. To see a family member's results, click **Results** in the main menu and pick their name from the drop-down.
3. Select **View**.
4. Look for **Download Results PDF** and save the file.
5. Add the PDF to MEDIKA.

**Things to know**

- Labcorp confirms you can view, download and print results, but its own help page does not name the buttons. The labels above come from another company's guide (March 2026). Labcorp's menu names change; look for **View**, then a download or PDF option.
- Many results arrive within one or two days. Some take up to two weeks, and some genetic tests up to three weeks.
- If results seem to be missing, check that your name and date of birth in your Labcorp profile match what your doctor has on file.

## Kaiser Permanente (kp.org)

Kaiser Permanente runs on Epic, and much of kp.org now lives in a **MyChart** section. What you get: a `.zip` file named something like `HealthSummary` plus the date, containing a PDF and a summary file.

1. Sign in at kp.org on a computer.
2. Go to **Records** and look under **Other records** for **Health summary**. You may also find download options in the **Sharing Hub**.
3. Select the **Download My Data** Blue Button (sometimes labeled **Download my health summary**).
4. Keep the password for an encrypted download. You may need it when adding the file to MEDIKA.
5. The file saves to your Downloads folder. Add the `.zip` to MEDIKA as it is.

**Things to know**

- The health summary is made fresh each time you download it, so it includes your latest information.
- The summary is not the complete official medical record. For notes from one visit or hospital stay, look at **Past visit information**. For the full record, kp.org has a request process under records and forms.
- Kaiser's regions (Northern California, Southern California, Colorado, Georgia and others) have slightly different kp.org pages. If you do not see these names, look for **Health summary** or **Download**.

## eClinicalWorks or healow

Practices that use eClinicalWorks, and the healow app. What you get: an XML file (your health record, sometimes called CCD), and a readable PDF or web page.

1. In the practice's patient portal on your Mac, look for **Medical Records**, then **Personal Health Record**. Your portal may call this something close to that.
2. Choose **Download PHR (CCD)** for the file MEDIKA reads. **Download PHR (Readable)** gives you a page to read; MEDIKA keeps that page but cannot read it.
3. In the healow app you can get one visit at a time: **Access your Health Records**, **Appointments**, a past visit, **Visit Summary**, then **Download XML** or **Download PDF**.
4. Drop the XML and the PDF together (or just the XML).

A visit summary appears only after the clinician finishes the notes, which can take a few days.

## FollowMyHealth

Practices and hospitals using Veradigm (formerly Allscripts). What you get: an XML file with your record (a CCD), or a `.zip` of them.

1. Sign in to FollowMyHealth in a web browser on your Mac.
2. Open **My Health**, then **Export**.
3. Choose **Download**, then **Select All** (or the documents you want).
4. Choose the **CCD in XML format**, then **Save**. (The HTML option makes a page for reading, which MEDIKA keeps but cannot read.)
5. Add the file or the `.zip` to MEDIKA as it is.

The phone app's Export only emails or faxes records; use the website to download them. If your practice gives you a full export (a `.zip` named with a long code), add that too: MEDIKA reads its record files and skips the extra copies inside it.

## NextGen

Practices using NextGen Patient Portal or NextGen Office. What you get: a `.zip` of PDFs, or a record file, depending on how your practice set it up.

1. Sign in to your practice's portal in a web browser on your Mac.
2. Look for **Health Record** (your portal may call it **Review Medical Record**).
3. Tick the records you want (ticking **Date** selects all), then **Download Selected**. Some practices offer a **Patient Summary** download instead.
4. Add the `.zip` to MEDIKA as it is. MEDIKA reads each PDF.

NextGen portals differ from practice to practice. If you cannot find a download, ask the practice for your **Consolidated Health Record**; it arrives later as a portal message.

## MEDITECH

Hospitals using MEDITECH's patient portal. What you get: a `.zip` of your medical record, with record files, PDFs and sometimes images.

1. Sign in to your hospital's patient portal in a web browser on your Mac.
2. Open **Health Record**, then **Download Medical Record**, then **Request Medical Record**.
3. Wait for the email that says it is ready (usually 5 to 10 minutes), then come back and click **Download**.
4. Add the `.zip` to MEDIKA as it is. If Safari already opened it into a folder, add that folder instead.

Sometimes the file cannot be built, for example when part of the record is amended or kept private. If no email comes, try again later or ask the hospital's records office.

## What MEDIKA keeps but cannot read

A readable HTML export, older Word files, Excel spreadsheets, Medicare claims and Android Health Connect’s database can remain unread. MEDIKA has no claims reader for insurer explanation-of-benefits PDFs. Save a lab spreadsheet as CSV or a letter as `.docx` and check the import status. Some unsupported files are skipped. Keep your originals. See the [format research](sources.md).

## Imaging CDs and scans

Hospitals and imaging centers often give you X-rays, CT scans or MRIs on a CD, or send a download link by email. These are DICOM files.

**From a CD**

1. Put the CD in your Mac. Most Macs need a USB CD drive for this.
2. Open the CD in Finder. You will often see a file called `DICOMDIR` and folders with names like `DICOM` or long numbers. There may also be a viewer program; you do not need it.
3. Drag the whole CD (or the folder that contains `DICOMDIR`) onto **Add a record** in MEDIKA. If that is too much, copy the whole CD to a folder on your Mac first, then add that folder.

Add the whole folder, not single files, so MEDIKA keeps the images of one scan together. A report PDF on the disc is read too; the viewer program, its start-up files and the disc's web pages are left alone. If the disc is encrypted, MEDIKA says so and cannot open it; ask the imaging center for a copy without encryption or for the sharing-site download.

**From an email or download link**

1. Download the file. It is usually a `.zip`.
2. Add the `.zip` to MEDIKA as it is.

Download links from imaging centers often expire after a few days, so save the file soon.

## Paper

The optional [iPhone scanner](../companion/README.md#paper-to-mac) can send a short paper report directly to the native Mac app. Keep the paper until you have verified all pages. For a PDF with a **Previous** column, check its own date and unit independently. A printed range for today's test may not be the previous test's range. Open the original page from the result to verify the text. An encrypted PDF may ask for its password again when you open the source.

For letters, printed results, vaccine cards and anything else on paper.

**Taking a photo**

1. Lay the page flat on a dark, plain surface.
2. Use good, even light. Daylight near a window works well. Avoid shadows across the page and glare from a lamp.
3. Hold your phone straight above the page so all four corners are in the picture.
4. Make sure the text is sharp before you take the photo. Zoom in to check.
5. Take one photo per page.
6. Send the photos to your Mac (AirDrop works well) and add them to MEDIKA. JPG, PNG and HEIC (the iPhone's usual format) all work. A page photographed sideways or upside down is turned the right way before it is read.

Check proposed readings from a photo or scan against the original. Pay special attention to handwritten corrections, temporary medicine changes and diagnoses described as possibilities. MEDIKA can miss these distinctions. A report with embedded text or structured data can follow a different import path.

**Scanning to PDF**

If you have a scanner, or use the iPhone Notes or Files app to scan documents, save the pages as a PDF and add that. A multi-page letter as one PDF keeps the pages together.

If a PDF or a zip from anywhere is password-protected, MEDIKA asks you for the password when you add it. Letters saved as Word documents (`.docx`) work too.

## Sources

All checked on 2026-12-07.

- Apple, Share your data in Health on iPhone (iPhone User Guide): https://support.apple.com/guide/iphone/share-your-health-data-iph5ede58c3d/ios
- Apple, View health records in Health on iPhone: https://support.apple.com/guide/iphone/view-health-records-iph2b3a37ddd/ios
- Epic, MyChart help: https://www.mychart.org/help
- Epic, MyChart help, download test results: https://www.mychart.org/l/en-us/help/download-results/
- Epic, MyChart Central sign-in page (former Lucy address): https://central.mychart.org/
- Duke MyChart, Instructions for Downloading Documents in MyChart (PDF, 2019): https://dukemychart-poc.duhs.duke.edu/home/en-US/docs/DownloadingDocumentsInMyChart.pdf
- St. Jude, MyChart user guide, medical records access and sharing: https://www.stjude.org/care-treatment/patient-families/mychart/user-guide/medical-records-access-sharing.html
- Austin Regional Clinic, Download your visit and health summaries: https://www.austinregionalclinic.com/patient-guide/mychart-tips/download-visit-and-health-summaries
- Cleveland Clinic, MyChartCentral and Lucy instructions (PDF, 2018): https://mychart.clevelandclinic.org/public/MyChartCentral-and-Lucy-QRG.pdf
- Keptwell, How to download medical records from MyChart (August 2026): https://keptwell.org/guides/download-medical-records-from-mychart
- Search results only (page could not be opened): Johns Hopkins, Download Health Records in MyChart tip sheet, for the 30-day availability: https://www.hopkinsmedicine.org/-/media/patient-care/documents/mychart/download-health-records-tip-sheet.pdf
- Search results only (page could not be opened): MyChartCentral notice that Lucy would close on December 31, 2025: https://wwwps.mychartcentral.com/RequestHelp.aspx
- athenahealth, To download and transmit health records from the Patient Portal: https://help.athenahealth.com/Ohelp/Content/Breakout/Bcom_To_view_download_and_transmit_health_record_on_PP_and_PIC_B.htm
- athenahealth, Patient Portal quick reference (what patients see): https://help.athenahealth.com/Ohelp/Content/Features/aCom_Patient_Portal_Quick_Reference_new_GUI_A.htm
- Oracle Health, Download or Share a Health Record, Patient Portal user guide (updated November 2026): https://wiki.cerner.com/display/MG2B/Download+or+Share+a+Health+Record+Patient+User+Guide
- Wellstar, Cerner MyHealthRec guide, How to Download Your Health Record (PDF, 2018): https://mychart.wellstar.org/mychart/en-us/docs/HowtoDownloadRecordsfromMyHealthRec.pdf
- VA, VA Blue Button and medical records: https://www.va.gov/bluebutton/
- VA, Review medical records online: https://www.va.gov/health-care/review-medical-records/
- VA, About reviewing medical records online: https://www.va.gov/resources/about-reviewing-medical-records-online/
- VA, My HealtheVet on VA.gov, what to know: https://www.va.gov/resources/my-healthevet-on-vagov-what-to-know/
- HealthViewer, How to download your lab results from the VA (October 2026): https://healthviewer.net/blog/how-to-download-your-lab-results-from-the-va/
- Search results only (page could not be opened): Quest, How do I print a lab test result? (MyQuest help): https://myquest.questdiagnostics.com/myquest-faq1/MyQuest/3064.htm
- Quest Diagnostics, Test results: https://www.questdiagnostics.com/patients/test-results
- Labcorp, Test results: https://labcorp.com/patients/results
- Labcorp, MyLabcorp app: https://www.labcorp.com/patients/mylabcorp
- Levels, How do I get a copy of my lab results outside the Levels app? (Labcorp steps, March 2026): https://support.levels.com/article/475-how-do-i-get-a-copy-of-my-lab-results-outside-the-levels-app
- Kaiser Permanente, Help with downloading health summaries: https://healthy.kaiserpermanente.org/support/help/medical-record/download-health-record
- Kaiser Permanente, Learn more about MyChart improvements in your kp.org account: https://healthy.kaiserpermanente.org/nevada/support/help-with-mychart
