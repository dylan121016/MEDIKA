# How MEDIKA checks an answer

**Use MEDIKA to understand records and prepare questions. It can miss emergencies, misunderstand a report and give incorrect advice.** A plausible answer, a citation or a successful automated check is no guarantee of accuracy. Confirm decisions with a qualified professional. If you think you may have an emergency, call your local emergency number immediately. Do not wait for an upload, a download or an answer. See [MedlinePlus on recognizing emergencies](https://medlineplus.gov/ency/article/001927.htm) and the [disclaimer](../DISCLAIMER.md).

## 1. What happens before a model answers

When you send a question, [fixed rules](../server/medika/brain/redflags.py) check the words you entered. The interface can request this screen before attachment upload. The answer service checks again. Known age and country settings can affect which instructions appear. Rules look for patterns such as difficulty breathing, sudden confusion, a possible poisoning or some pregnancy and childhood warning signs. They attempt to distinguish current symptoms from past or hypothetical ones.

An immediate alert takes priority over file handling and generation. It uses instructions and phone numbers chosen in code. The alert can appear when the model is missing and when a profile is locked. If the question can be saved, the alert stays with the conversation. A recognized immediate emergency does not get a model-generated differential diagnosis, dose or treatment plan.

The screen does **not** monitor a person, watch for changes, call for help or read all your attachments for signs of an emergency. A missed word, a short follow-up, unsupported language or incorrect profile age can change the result. No alert does not imply that waiting is safe.

## 2. A second emergency check

For ordinary model-backed questions the [local classifier](../server/medika/brain/triage.py) checks the message before the model writes an explanation. The records section may already be visible. An additional alert can increase the urgency. Cards use fixed text. If the model fails, times out or is unavailable, this check may be absent. A calculation in response to a narrowly recognized lab history question runs without it.

**Development evidence.** In the original tests on four sets of fictional messages, fixed rules caught 60–72% of emergency examples before tuning on each set. The remaining misses are why waiting for a red card is unsafe. Later tests combined both screens and found a mixture of misses and unnecessary alerts across urgency levels. All four sets have since informed development. The [evaluation notes](brain-eval.md) describe the labels, excluded borderline cases, counts, model settings and limits. These are regression checks, with no prospective clinical validation.

## 3. What the records show

MEDIKA resolves the selected profile, record IDs and attachment hints before choosing context. A selected group can contain up to eight visible lab readings from the same person. A held, missing, locked or cross-profile record makes the selection unavailable. A historical selection excludes newer treatment details and prior turns from its explanation context.

For a question like **How have my ferritin and hemoglobin changed together?** [MEDIKA calculates the answer](../server/medika/brain/comparison.py) and links each plotted value to a record. A named test can show up to its last eight readings. For a selection from Health, only the chosen readings are eligible. These are different windows. The chart and its dates reflect the answer at the time it was written. If a report is later corrected, ask again.

- A shared cursor compares the same date across separate scales. A gap means that no matching reading is shown for that test on that date. A line is a visual aid between reported values, with no measurement implied between them.
- The last two shared dates can differ from the last two dates for either individual test. Co-occurrence cannot establish a cause, treatment effect or prognosis.
- Different recorded providers, changed test codes, multiple results on one day, missing dates or units, words, limits and revision status can prevent a numeric comparison. Matching names alone cannot establish that methods or specimens were equivalent. Missing metadata may conceal real differences.
- A reference interval belongs to that result. A general range is labeled separately when available. Neither is an individual treatment target. A result outside a range can have several explanations, and a result inside it can still need attention. See [MedlinePlus on lab results](https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/).

Check the source, especially when a result is marked critical. Do not rely on MEDIKA to detect every critical value or replace instructions from your laboratory.

## 4. What a model can add

Other questions can ask a medical model to explain what the findings could mean, what information is missing and what to ask at a visit. Local code prepares ages, compatible units, dates, ranges, trends and supported calculations. Short [reading guides](../server/medika/knowledge/guides.py) cover selected tests and link to the references they draw on. The [sources](sources.md) also document age-sensitive ranges and calculators.

Open a citation to verify the record or reference. A chip identifies a source available to the answer. It does not establish that the source supports every nearby inference. A model can overlook missing information, confuse family members, repeat old results, misstate dates or give too much reassurance.

## 5. Generated text and automated review

The [stream filter](../server/medika/brain/stream.py) holds generated sentences for checks before displaying them. The [reading checker](../server/medika/brain/checks.py) recognizes common statements about a named test, person, date, unit, value, direction or interval. It can withhold a conflicting claim and mark the answer for review. A summary card also goes through checks. For routine result explanations the card leaves out proposed diagnoses and at-home plans. A separate check can turn some generated glucose testing schedules into a question for the care team. See [NIDDK on discussing how often to check blood sugar](https://www.niddk.nih.gov/health-information/diabetes/overview/managing-diabetes). An escalation for a more urgent concern still takes precedence. Unfinished drafts are withheld on recognized failure paths.

These checks cover particular patterns. A statement can contain only true numbers and still give them the wrong meaning. For example, a change from 19 to 31 is 12. A model may describe that as a change of 7 because it also saw a later reading of 38. Tests include this failure. A selected pair of comparable results also has a known order. A model can correctly say the earlier reading was higher, then suggest asking why that earlier value increased. There is no baseline for that claim in the pair. The checker looks for this mistake in both explanations and visit questions. Unusual phrasing and statements spread over several sentences can escape detection.

For eligible answers, a [second look](../server/medika/brain/second_look.py) can re-read the draft in a fresh context. A model objection must quote the answer. The same model may write and review the text. Its review can miss errors or challenge something accurate. Check **How MEDIKA answered** for model and review information when available. Older messages may lack this metadata. The automatic review is separate from a clinical review.

## 6. Photos and scans

An image can be blurry, cropped, rotated or show several people. Check the patient, test, date, result, unit, interval and any words such as “previous”, “amended” or “hold”. Compare every proposed reading with the original. A value may be wrong even without a warning. If in doubt, leave it out. A scan from an iPhone enters the review queue after you confirm the pages on the Mac.

MEDIKA checks names, birth dates and patient references where available. It tries to stop detected mixed-patient files, distinguish relatives with the same birthday, and ask when ownership is unclear. An unnamed page or an unreadable identifier can still be assigned incorrectly. Confirm the person yourself. Keep the original if it contains details the reader does not support.

Earlier document tests used synthetic pages. The second hard set recovered 22 of 40 expected items. The fourth set recovered 67 of 77 before the table reader, 63 with it, and 68 after a date-preservation change based on that same set. The last run still produced an incorrect item without an individual warning. The review step kept proposed items out of the chart until confirmation in those tests. Scoring rules and results changed between tests. See [the original document experiments](specialists.md) for details. These results do not measure the accuracy of a new scan.

## 7. Medicines

MEDIKA can show saved medication details, [local label excerpts](../server/medika/specialists/medicine_labels.py) and limited [source-based notes](../server/medika/knowledge/care.py). The [medicine filter](../server/medika/brain/guard.py) attempts to withhold unsupported dosing or instructions to start, stop, continue or change treatment. It can remove a reasonable question or miss an unsafe suggestion. The local label collection covers only some medicines. A missing interaction warning does not establish that a combination is safe.

Discuss personal decisions with a clinician or pharmacist. Never use MEDIKA alone to decide on a dose, change treatment or delay urgent care. See [the FDA's guidance on using medicines safely](https://www.fda.gov/drugs/information-consumers-and-patients-drugs/think-it-through-managing-benefits-and-risks-medicines).

## 8. Privacy

The Mac runs the checks locally. Printing, exporting or transferring a visit report creates a separate copy. Read [how MEDIKA handles access, pairing, backups and deletion](security.md) before working with real records. Report mistakes with fictional examples only.
