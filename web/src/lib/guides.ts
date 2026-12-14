// Links and dates in docs/sources.md, "Getting your records".
// Keep steps and supported files in sync with docs/importing.md.

import type { IconName } from "../components/Icon";

export interface Guide {
  id: string;
  title: string;
  short: string; // one line on the tile
  icon: IconName;
  gets: string; // what you get
  steps: string[];
  notes: string[];
  /** The one thing that most often goes wrong, and what to do. */
  pitfall: string;
  illustrated?: boolean; // Apple Health draws each step
}

export const GUIDES: Guide[] = [
  {
    id: "apple-health",
    title: "Apple Health",
    short: "Everything from the Health app on your iPhone",
    icon: "apple",
    gets: "One .zip file of your Health data, usually called export.zip. Records from hospitals you connected in the Health app come along in it.",
    illustrated: true,
    steps: [
      "On your iPhone, open the Health app and tap Summary.",
      "Tap your picture or initials at the top of the screen.",
      "Scroll down and tap Export All Health Data. If it asks you to confirm, tap Export.",
      "Wait while it prepares the file. Keep the Health app open and the screen on; with years of data this can take several minutes.",
      "Choose AirDrop and your Mac (the file lands in Downloads), or Save to Files and pick iCloud Drive.",
      "Drop the .zip here as it is. Do not open or unzip it first.",
    ],
    pitfall: "Tapping the file in Files, or double-clicking it on the Mac, unzips it into a folder. The .zip is still there beside the folder: drop the .zip, not the folder.",
    notes: [
      "The file can be hundreds of megabytes. Email often cannot carry it; AirDrop or Files can.",
      "On an iPad: tap Summary in the sidebar, then Profile at the top left, then Export All Health Data.",
    ],
  },
  {
    id: "android",
    title: "Android",
    short: "Lab reports and Health Connect",
    icon: "iphone",
    gets: "A report from your clinic or an encrypted Haven.zip with just the lab results you chose on Android.",
    steps: [
      "The easiest way is to sign in to your clinic on your Mac. Download a PDF or FHIR report for one person and drop it here.",
      "If you built the Haven app for Android, you can also tap Choose Health Connect data on a supported phone. Allow lab results and choose one source.",
      "Tap Choose results for Mac. Select your readings, review them and tap Save encrypted ZIP. Save to a trusted folder.",
      "Keep the code separate. Make a private note of it before leaving the app. Move the ZIP to this Mac.",
      "Choose the right person here, drop in Haven.zip and enter the code including all three dashes. Check each result before saving.",
    ],
    pitfall: "Google’s Health Connect backup leaves out medical records. If you have Health Connect.zip, get a report from your clinic instead.",
    notes: [
      "Haven for Android is a source preview. There is no Play Store download yet. Health Connect labs need a compatible phone and provider.",
      "The file has no patient name column. Anyone with the ZIP and code can read the selected results.",
    ],
  },
  {
    id: "lab-csv",
    title: "Lab spreadsheet",
    short: "Blood tests and other results in CSV or TSV",
    icon: "health",
    gets: "A table with one result per row. You can check each row before it goes into Health.",
    steps: [
      "Keep one person per file. Start with the column names below and add one test per row.",
      "Use YYYY-MM-DD for dates. Keep units, flags and limits exactly as printed. A result such as <5 stays as written.",
      "Export as a UTF-8 CSV or tab-separated TSV, with up to 1,000 results and 4 MB per file.",
      "Choose the person in Haven, drop the file here, then compare the rows with the report before saving.",
    ],
    pitfall: "Use a single header row. Check for missing columns or an ambiguous date on the row Haven identifies.",
    notes: [
      "Test and Result are required. The other columns are optional. You can also include Patient, Date of Birth and LOINC.",
      "For a range with two limits you can use separate Low and High columns instead of Range. Use a decimal point for numbers.",
    ],
  },
  {
    id: "lab-hl7",
    title: "HL7 lab report",
    short: "Final results exported by a clinic or lab",
    icon: "document",
    gets: "Individual final results from an HL7 v2 ORU^R01 file. Only results you review enter your chart.",
    steps: [
      "If your lab offers an HL7 v2 export, save the latest final report as a file. Use one message for one person.",
      "Choose the person in Haven and drop the .hl7 file here.",
      "Check the test names, dates, units, limits and flags against the original. Read any notes in the original report.",
    ],
    pitfall: "If a result has been corrected, check with the lab and review any earlier copy already in Haven. A new file won’t replace it.",
    notes: [
      "Haven reads standard separators and UTF-8 or ASCII text. Each message can contain up to 1,000 results and 4 MB.",
      "For reports with narrative sections, multiple people or preliminary results, ask the lab for a final PDF or spreadsheet.",
    ],
  },
  {
    id: "mychart",
    title: "MyChart",
    short: "Most large hospitals and health systems (Epic)",
    icon: "portal",
    gets: "A .zip file, often named HealthSummary with a date. Inside are your clinical documents and a PDF summary. Haven reads the .zip as it is.",
    steps: [
      "Sign in to your hospital's MyChart in a web browser on your Mac. The phone app sends you to the website for this anyway.",
      "Open Menu and find Document Center. Your hospital may put it under Health, or offer Sharing Hub instead.",
      "Choose Visit Records. In Sharing Hub it may read Download health and visit summary.",
      "Choose All Visits to get everything (or Date Range, or Single Visit), then click Download. If it asks, click Request.",
      "Wait while MyChart prepares the file. Open Requested Records and refresh the page until it says the download is ready.",
      "Click Download, and Download again if it asks. If it offers a password, either choice is fine: if there is one, Haven asks for it once.",
      "Drop the .zip here as it is. Do not unzip it first.",
    ],
    pitfall: "The first Download often only starts the request. If nothing arrived, go back to Requested Records, wait until it is ready, and download it from there.",
    notes: [
      "Each hospital names things a little differently. Look for Download my record, Visit Records, Sharing Hub or Health Summary. A short summary may be called Lucy.",
      "A formal copy of your whole record (Sharing Hub, then Request formal copy of health record) is prepared by the records office and can take about a week. It appears under Requested Records, often for about 30 days.",
      "If the download is password-protected, Requested Records shows the password (Show Password).",
      "If the download also holds someone else's records (for example a child you look after), Haven reads each person's part separately and asks whose each is.",
      "If Safari already opened the download into a folder, drop that folder instead: Haven reads it the same way.",
    ],
  },
  {
    id: "athena",
    title: "athenahealth",
    short: "Many smaller practices and clinics",
    icon: "portal",
    gets: "A .zip file containing your health record.",
    steps: [
      "Sign in to your practice's patient portal in a web browser on your Mac.",
      "Click My health on the left, then open the Health Records tab.",
      "Choose All time (or a date range).",
      "With the Download tab selected, click Download.",
      "Drop the .zip here as it is. Do not unzip it first.",
    ],
    pitfall: "Practices switch portal features on and off, so you may see fewer choices than this. If there is no Download, ask the practice to turn it on or to send you your health record.",
    notes: ["Your practice may also offer separate documents, such as visit or discharge summaries. You can add each one.", "If Safari already opened the download into a folder, drop that folder instead: Haven reads it the same way."],
  },
  {
    id: "oracle",
    title: "Oracle Health",
    short: "Formerly Cerner HealtheLife; often has your hospital's name",
    icon: "portal",
    gets: "A PDF to read and an XML file with your record.",
    steps: [
      "Sign in to your hospital's portal in a web browser on your Mac. If you manage several people, switch to the right person first.",
      "Choose Share Record, then Download.",
      "Choose Entire record, or Single visit (Select Visit) for one visit.",
      "Select Download, then drop the XML and the PDF here together (or just the XML).",
    ],
    pitfall: "Things you typed into the portal yourself, and some restricted details, are left out of the download. That is the hospital's choice, not a fault in the file.",
    notes: ["If you add the PDF another day, what it lists shows as already in Haven, not twice.", "Older versions of this portal put it under Health Record, then Visit Summaries, with a choice of Download Viewable (PDF) or Download Codified (XML). Choose Download Codified."],
  },
  {
    id: "ecw",
    title: "eClinicalWorks or healow",
    short: "Practices using eClinicalWorks, and the healow app",
    icon: "portal",
    gets: "An XML file (your health record, sometimes called CCD) and a readable PDF or web page.",
    steps: [
      "In the practice's patient portal on your Mac, look for Medical Records, then Personal Health Record. Your portal may call this something close to that.",
      "Choose Download PHR (CCD) for the file Haven reads. Download PHR (Readable) gives you a page to read.",
      "In the healow app you can get one visit at a time: Access your Health Records, Appointments, a past visit, Visit Summary, then Download XML or Download PDF.",
      "Drop the XML and the PDF here together (or just the XML).",
    ],
    pitfall: "A visit summary appears only after the clinician finishes the notes, which can take a few days after the visit.",
    notes: ["If you add the PDF another day, what it lists shows as already in Haven, not twice.", "The web portal's wording comes from a 2018 guide; practices set it up differently, so look for Download and CCD."],
  },
  {
    id: "fmh",
    title: "FollowMyHealth",
    short: "Practices and hospitals using Veradigm (formerly Allscripts)",
    icon: "portal",
    gets: "An XML file with your record (a CCD), or a .zip of them.",
    steps: [
      "Sign in to FollowMyHealth in a web browser on your Mac.",
      "Open My Health, then Export.",
      "Choose Download, then Select All (or the documents you want).",
      "Choose the CCD in XML format, then Save.",
      "Drop the file or the .zip here as it is.",
    ],
    pitfall: "The phone app's Export only emails or faxes records. Use the website to download them.",
    notes: ["The HTML option makes a page for reading; choose the XML for Haven."],
  },
  {
    id: "nextgen",
    title: "NextGen",
    short: "Practices using NextGen Patient Portal or NextGen Office",
    icon: "portal",
    gets: "A .zip of PDFs, or a record file, depending on how your practice set it up.",
    steps: [
      "Sign in to your practice's portal in a web browser on your Mac.",
      "Look for Health Record (your portal may call it Review Medical Record).",
      "Tick the records you want (ticking Date selects all), then Download Selected. Some practices offer a Patient Summary download instead.",
      "Drop the .zip here as it is.",
    ],
    pitfall: "NextGen portals differ from practice to practice, and the published guides disagree. If you cannot find a download, ask the practice for your Consolidated Health Record; it arrives later as a portal message.",
    notes: ["A .zip of PDFs works: Haven reads each one."],
  },
  {
    id: "meditech",
    title: "MEDITECH",
    short: "Hospitals using MEDITECH's patient portal",
    icon: "portal",
    gets: "A .zip of your medical record: record files, PDFs and sometimes images.",
    steps: [
      "Sign in to your hospital's patient portal in a web browser on your Mac.",
      "Open Health Record, then Download Medical Record, then Request Medical Record.",
      "Wait for the email that says it is ready (usually 5 to 10 minutes), then come back and click Download.",
      "Drop the .zip here as it is. Do not unzip it first.",
    ],
    pitfall: "Sometimes the file cannot be built, for example when part of the record is amended or kept private. If no email comes, try again later or ask the hospital's records office.",
    notes: ["Each hospital chooses what goes into the file, so it may hold more or less than you expect.", "If Safari already opened the download into a folder, drop that folder instead: Haven reads it the same way."],
  },
  {
    id: "va",
    title: "VA health records",
    short: "Medical records on VA.gov (My HealtheVet)",
    icon: "portal",
    gets: "A Continuity of Care Document: an XML file whose name starts with VA-Continuity-of-care-document. If you like, also a Blue Button report (PDF or text file).",
    steps: [
      "Sign in to VA.gov on your Mac and open My HealtheVet, then Medical records.",
      "Select Go to download your medical records reports.",
      "Under Download your Continuity of Care Document, choose the XML download. This is the file Haven reads best.",
      "For more detail, also get the Blue Button report: under Download your VA Blue Button report, use Select records and download report. Choose All time and Select all VA records, then PDF or Text file, and Download report.",
      "Drop the files here.",
    ],
    pitfall: "If you see Some of your records aren't available in this report, those records come from a facility on VA's newer record system. Download the Continuity of Care Document for those facilities too; the page lists them.",
    notes: [
      "The Continuity of Care Document includes consult notes and procedures that the Blue Button report leaves out. Neither includes the images from scans.",
      "VA has no public help page showing these screens, so the wording here comes from VA.gov itself and may differ slightly from what you see.",
    ],
  },
  {
    id: "quest",
    title: "Quest Diagnostics",
    short: "Lab results from MyQuest",
    icon: "flask",
    gets: "One PDF per lab result.",
    steps: [
      "Sign in to MyQuest on your Mac and open your test results.",
      "Click the three dots (…) next to a result and choose Download PDF.",
      "Drop the PDF here. Repeat for each result you want.",
    ],
    pitfall: "Older results are not shown at first. Click Find my historical Quest results (back to 2010); they take a day or two to appear.",
    notes: ["Some results, such as pre-employment drug screens, are not in MyQuest, and some old ones exist only on paper. You can photograph paper results."],
  },
  {
    id: "labcorp",
    title: "Labcorp",
    short: "Lab results from MyLabcorp",
    icon: "flask",
    gets: "A PDF of your Official Report, the same document your doctor gets.",
    steps: [
      "Sign in to MyLabcorp on your Mac. For a family member, choose their name under Results.",
      "Open the result and select Download Your Official Report.",
      "Drop the PDF here.",
    ],
    pitfall: "If nothing downloads, turn off ad or pop-up blockers and private browsing for the site, or try another browser.",
    notes: ["Many results arrive within two days; some take up to two weeks."],
  },
  {
    id: "kaiser",
    title: "Kaiser Permanente",
    short: "Health summary from kp.org",
    icon: "portal",
    gets: "A .zip named HealthSummary and the date, for example HealthSummary_Mar_14_2026.zip, with a PDF and a summary file. It is a summary, not your full chart.",
    steps: [
      "Sign in at kp.org in a web browser on your Mac.",
      "Open Records & Documents and choose Health summary. Some pages show this as Records, then Other records.",
      "Select Download My Data. If it offers to encrypt the file, either choice is fine: if you set a password, Haven asks for it once.",
      "Drop the .zip here as it is. Do not unzip it first.",
    ],
    pitfall: "The file name has only a date, so downloads for different family members look alike. Add each one right after you download it, and say whose it is.",
    notes: [
      "It covers allergies, vaccines, conditions, procedures, test results and prescriptions. For one visit or hospital stay, use Past visit information; for your full record, use Request records, forms & certifications.",
      "It is made fresh each time, so it includes your latest information.",
      "Use the kp.org website: the Kaiser app may not offer the download.",
      "If the download also holds someone else's records (for example a child you look after), Haven reads each person's part separately and asks whose each is.",
      "If Safari already opened the download into a folder, drop that folder instead: Haven reads it the same way.",
    ],
  },
  {
    id: "imaging",
    title: "Scans and imaging",
    short: "X-ray, CT or MRI on a disc or a download link",
    icon: "scan",
    gets: "DICOM image files: a disc, a folder, or a .zip from a sharing site.",
    steps: [
      "For a disc: most Macs have no disc drive, so use a USB drive such as Apple's USB SuperDrive, plugged straight into the Mac. Open the disc in Finder.",
      "Drag the whole disc, or the folder that contains a file called DICOMDIR, onto this window.",
      "For a link (for example PowerShare or Ambra): open it, choose to download the images as DICOM, and drop the .zip or folder here as it is.",
    ],
    pitfall: "Sharing links expire, often after 45 to 90 days. Download the images soon after you get the link.",
    notes: [
      "Add the whole disc or folder, not single files, so the images of one scan stay together.",
      "If the disc has no DICOMDIR file, it is not a standard disc. Ask the hospital for a DICOM disc.",
      "Discs often include a viewer program; Haven does not need it. A report PDF on the disc is read too.",
    ],
  },
  {
    id: "paper",
    title: "Paper",
    short: "Letters, results, vaccine cards, prescription labels",
    icon: "photo",
    gets: "A photo (JPG, PNG, HEIC) or a scanned PDF.",
    steps: [
      "Lay the page flat on a dark, plain surface, in good even light.",
      "Hold your phone straight above it so all four corners show, and check the text is sharp.",
      "Take one photo per page and AirDrop them to your Mac.",
      "Drop the photos here. Haven reads the words and asks you to check what it found.",
    ],
    pitfall: "Shadows, glare and a tilted page are the usual reasons a photo reads poorly. Retake it flat, in even light, with the whole page in view.",
    notes: ["A scanned multi-page letter works best as one PDF."],
  },
];
