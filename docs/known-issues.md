# Known issues

MEDIKA is early software. Review the original source before relying on a result. Structured data can arrive without a separate review screen. Incorrect records, dates, names and advice are possible even when the UI shows no warning. See [the safety notes](safety.md) and [development measurements](brain-eval.md).

## Reading photos and scans

- **Dates are the weakest part.** A handwritten log with the year written once at the top,
  or a table whose dates sit in an unusual place, can come back with no date. MEDIKA flags
  these ("No year on the page; check the date") and waits for you.
- **Report highlights** are navigation aids. The reader lists saved results from the selected file and profile. Lines with repeated text or overlapping positions can lack a marker. A marker can cover more than one value or point to the wrong one. Check the original page and column headings.
- **Previous result columns** need an unambiguous layout and date. MEDIKA can skip earlier values or mistake a date. Check both columns. Enter missing results by hand after checking the original.
- **Extra ticks.** MEDIKA flags some correct items out of caution, most often a correct date
  taken from a table header. In our last test 12 of 68 correct items asked for a tick.
- **Handwriting** is read by the main helper from the picture and is less reliable than
  print. Compare every line.
- **The table reader needs macOS 26 or later.** On older systems MEDIKA reads pages the
  earlier way, which is more likely to mix up multi-date tables.
- **A pause is not a stop.** "Hold for five days, then restart" can be read as stopped.
  MEDIKA flags every medicine it thinks was stopped or paused; check it.
- **Procedures and past operations** can be listed as conditions. Every condition read from
  a picture is flagged for you to confirm.

- **Needless flags on correct lines.** Units MEDIKA does not recognise ("mg/dL (calc)",
  "% of total Hgb") and a few correct values can be flagged for a check.
- **A value can be stored with its unit inside it** ("9.1 x10^3/uL"), so it carries no
  in-range mark. Use Fix to separate them.
- **A child's page filed under an adult** is judged against the adult's range and flagged.
  File it under the child.

- **A name can be missed on a turned or unusual page.** MEDIKA then asks who the page is for
  ("This page names someone born December 1, 1990") or, rarely, does not ask at all. Check
  the person at the top of the review before keeping anything.
- **"Same?" keeps the fuller record.** When you confirm two records are the same, the one
  with the more specific name and the earlier start date is kept, which may not be the one
  you typed.

## Answers

- **Speed.** Model startup, PDFs and long answers may take much longer than an ordinary question. If memory is tight, use Compact or work with the records and library without a model.
- **Chart questions** work for specific test names and a few forms of wording. In Health, select the exact dates when there are synonyms or multiple sets of units. Comparisons can miss a change of laboratory or method if it isn't recorded. A saved answer can be out of date after a correction. Repeat the comparison.
- **Checks in generated answers** may suppress a sensible question about a medicine, confuse dates, repeat themselves or miss an incorrect inference. A review can use the same model that wrote the answer. A missing warning is no assurance of safety.
- **A file attached in chat** is read carefully before the answer, which takes about a
  minute for a scan (the notice may say half a minute). You can send without waiting.
- **A page attached in chat that names someone else** is described as that person's page
  with no advice. If the name is printed surname first it may read oddly ("On Kearney's
  page").
- **Urgency checks** can miss emergencies or recommend help unnecessarily. They respond to what you type. Do not wait for them to interpret an attachment or recognize an emergency.
- **Small Macs** (under 24 GB) use a smaller helper that makes more mistakes with numbers
  and wording; the second look catches many but not all.
- **Sometimes too cautious about when to get care**, for example "today" for ordinary morning sickness in early pregnancy.
- **The second look can object to an older result** shown beside a page you attached, as if the two disagreed.

## Other

- **One Mac, one vault.** There is no sync between Macs. Use an encrypted backup to move.
- **iPhone** requires a separately signed build. Health Records provisioning, biometric authentication, camera capture, local network discovery and full transfers with real devices need physical-device testing. The simulator and local protocol tests cannot cover those conditions.
- **Android** is a [source preview](../android/README.md). JVM tests cover the reader, screens and file transfer. There is no published APK. App assembly, Health Connect permissions, actual providers and physical devices remain unverified. Transfers are manual and the ordinary Health Connect database backup omits lab records.
- **Refreshing records** is user-initiated. Apple Health supports a ZIP export or a selected snapshot. Deletions and corrections on one device do not propagate automatically. Existing portal integrations read downloaded files. The native Mac folder sheet stops checking when closed.
- **Formats** are partial. An HL7 report must be a supported final ORU message. CSV and TSV use named test and result columns. FHIR and C-CDA readers support a subset of clinical records. Unsupported findings can remain only in an original document. Some mixed files are refused to avoid assigning data to the wrong person.
- **Privacy** depends on the macOS account and the device. A profile passcode does not create a separate encryption key. An exported PDF, JSON or CSV can be read outside MEDIKA. See [security](security.md).
- **English only**, United States reference ranges and medicine labels.
- **The medicine "together" check** shows what FDA labels say about each other. It is not a
  complete interaction checker; a pharmacist is.
