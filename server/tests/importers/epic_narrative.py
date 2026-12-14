"""A synthetic 30-document Epic MyChart download with realistic narrative sections.

Built for the question "why does one portal summary hold 22 conditions for review?". Every
document is a C-CDA like Epic's visit summaries: a coded problem list and medicine list, and
around them the narrative-only sections Epic fills from the chart (layout from Epic's
"Summary of Care" and "Clinical Summary" samples on open.epic and the C-CDA R2.1 section
list; every name, date and value here is invented):

- the portal's own lists sent as tables, not coded entries: Past Medical History (11348-0),
  Resolved Problems (problem list code 11450-4), Visit Diagnoses in the Encounters section
  (46240-8);
- Reason for Visit (29299-5), repeated per visit;
- Progress Notes (11506-3), the clinician's prose, with the same conditions in different
  wordings from visit to visit (HTN, high blood pressure, essential hypertension...);
- sections whose condition words are not this person's conditions: Family History
  (10157-6), Review of Systems (10187-3, negations), Plan of Treatment (18776-5: screenings
  and vaccines due), Patient Instructions (69730-0: education titles, "call if" symptoms),
  Immunizations (11369-6, a narrative table with vaccine names), Goals (61146-7).

``build(n)`` returns {zip entry name: bytes} in Epic's current layout (IHE_XDM/<Name>1/).
``GENUINE`` lists what a careful reader would put on this person's record.
"""

from __future__ import annotations

from datetime import date, timedelta
from html import escape

# What should end up on the record. Coded (written directly): the problem list.
CODED = ["Essential hypertension", "Type 2 diabetes mellitus without complication", "Hyperlipidemia"]
# The portal's own lists, sent as tables: the person's history and visit diagnoses.
LISTED = {"Appendicitis", "Fracture of left wrist", "Migraine", "Acute bronchitis", "Gestational diabetes",
          "Acute pharyngitis", "Low back pain", "Acute cough"}
# Read only in a clinician's note: worth asking about, once each.
NOTE_ONLY = {"Obstructive sleep apnea", "GERD", "Obesity"}

_HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<?xml-stylesheet type="text/xsl" href="STYLE.XSL"?>
<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<realmCode code="US"/><typeId root="2.16.840.1.113883.1.3" extension="POCD_HD000040"/>
<templateId root="2.16.840.1.113883.10.20.22.1.1" extension="2015-08-01"/>
<templateId root="2.16.840.1.113883.10.20.22.1.2" extension="2015-08-01"/>
<id root="1.2.840.114350.1.13.999.2.7.8.688883.{n}"/>
<code code="34133-9" codeSystem="2.16.840.1.113883.6.1" displayName="Summarization of Episode Note"/>
<title>{title}</title>
<effectiveTime value="{printed}103000-0500"/>
<confidentialityCode code="N" codeSystem="2.16.840.1.113883.5.25"/>
<languageCode code="en-US"/>
<recordTarget><patientRole><id extension="Z1234567" root="1.2.840.114350.1.13.999.2.7.5.737384.14"/>
<patient><name use="L"><given>Jane</given><given>Q</given><family>Doe</family></name>
<administrativeGenderCode code="F" codeSystem="2.16.840.1.113883.5.1"/>
<birthTime value="19840309"/></patient></patientRole></recordTarget>
<author><time value="{printed}"/><assignedAuthor><id root="1.2.3"/>
<representedOrganization><name>{org}</name></representedOrganization>
</assignedAuthor></author>
<custodian><assignedCustodian><representedCustodianOrganization><id root="1.2.3"/>
<name>{org}</name></representedCustodianOrganization></assignedCustodian></custodian>
{encounter}<component><structuredBody>
"""
ORG = "Riverbend Health (synthetic test data)"
PRINTED = date(2026, 1, 6)  # the day the person downloaded it: every document's own time
_ENCOUNTER = ('<componentOf><encompassingEncounter><id root="1.2.3.4" extension="{n}"/>'
              '<effectiveTime><low value="{when}091500-0500"/><high value="{when}100000-0500"/></effectiveTime>'
              "</encompassingEncounter></componentOf>\n")
_TAIL = "</structuredBody></component></ClinicalDocument>\n"


def _table(head: list[str], rows: list[list[str]]) -> str:
    th = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _section(code: str, title: str, text: str, entries: str = "", template: str | None = None) -> str:
    tid = f'<templateId root="{template}" extension="2015-08-01"/>' if template else ""
    return (f'<component><section>{tid}<code code="{code}" codeSystem="2.16.840.1.113883.6.1"/>'
            f"<title>{escape(title)}</title><text>{text}</text>{entries}</section></component>\n")


def _problem_entries(when: str) -> str:
    codes = {"Essential hypertension": "59621000", "Type 2 diabetes mellitus without complication": "313436004",
             "Hyperlipidemia": "55822004"}
    out = []
    for i, (name, code) in enumerate(codes.items()):
        out.append(
            f'<entry typeCode="DRIV"><act classCode="ACT" moodCode="EVN">'
            f'<templateId root="2.16.840.1.113883.10.20.22.4.3"/><id root="p{i}"/>'
            f'<code code="CONC" codeSystem="2.16.840.1.113883.5.6"/><statusCode code="active"/>'
            f'<effectiveTime><low value="2019{i + 1:02d}15"/></effectiveTime>'
            f'<entryRelationship typeCode="SUBJ"><observation classCode="OBS" moodCode="EVN">'
            f'<templateId root="2.16.840.1.113883.10.20.22.4.4"/><id root="o{i}"/>'
            f'<code code="55607006" codeSystem="2.16.840.1.113883.6.96" displayName="Problem"/>'
            f'<statusCode code="completed"/><effectiveTime><low value="2019{i + 1:02d}15"/></effectiveTime>'
            f'<value xsi:type="CD" code="{code}" codeSystem="2.16.840.1.113883.6.96" displayName="{name}"/>'
            f"</observation></entryRelationship></act></entry>")
    return "".join(out)


def _med_entry() -> str:
    return ('<entry typeCode="DRIV"><substanceAdministration classCode="SBADM" moodCode="INT">'
            '<templateId root="2.16.840.1.113883.10.20.22.4.16"/><id root="m1"/><statusCode code="active"/>'
            '<effectiveTime xsi:type="IVL_TS"><low value="20200520"/></effectiveTime>'
            '<consumable><manufacturedProduct><templateId root="2.16.840.1.113883.10.20.22.4.23"/>'
            '<manufacturedMaterial><code code="617312" codeSystem="2.16.840.1.113883.6.88" '
            'displayName="Atorvastatin 10 mg Tablet"/></manufacturedMaterial></manufacturedProduct></consumable>'
            "</substanceAdministration></entry>")


# A visit's own content: (reason, visit diagnoses, the note's prose). The same three
# long-standing conditions come back in other words at every follow-up.
_FOLLOW_UP = [
    ("HTN, T2DM and HLD", "Essential hypertension", "Type 2 diabetes mellitus without complication",
     "Hyperlipidemia"),
    ("high blood pressure, type 2 diabetes and high cholesterol", "Hypertension, unspecified type",
     "Diabetes mellitus type 2", "Hypercholesterolemia"),
    ("hypertension, DM2 and hyperlipidemia", "HTN (hypertension)", "DM2 (diabetes mellitus, type 2)",
     "Elevated cholesterol"),
]
_ACUTE = [
    ("Cough", ["Acute cough"], "She has had a cough for five days. Lungs clear. Likely viral; "
     "acute bronchitis. Supportive care."),
    ("Sore Throat", ["Acute pharyngitis"], "Sore throat for three days. Rapid strep negative. "
     "Acute pharyngitis, viral."),
    ("Back Pain", ["Low back pain"], "Low back pain after lifting a box. No numbness or weakness. "
     "Lumbar strain."),
]


def _note(i: int) -> tuple[str, list[str], str]:
    if i % 4 == 3:
        reason, dx, prose = _ACUTE[(i // 4) % len(_ACUTE)]
        return reason, dx, prose
    words, htn, dm, lip = _FOLLOW_UP[i % len(_FOLLOW_UP)]
    prose = (
        f"SUBJECTIVE:\nJane Q Doe is a 42 y.o. female with {words} who presents for follow-up. "
        "She denies chest pain, shortness of breath or palpitations. No history of stroke. "
        "Family history of breast cancer in her mother.\n"
        "ASSESSMENT/PLAN:\n"
        f"1. {htn}: well controlled on lisinopril.\n"
        f"2. {dm}: A1c 6.8%. Continue metformin.\n"
        f"3. {lip}: continue atorvastatin.\n"
        "4. Snoring: rule out obstructive sleep apnea; sleep study ordered.\n"
        "5. Heartburn after meals, consistent with GERD. Start omeprazole.\n"
        "6. Obesity: BMI 32. Discussed diet and exercise.\n"
        "DIABETES MANAGEMENT:\nFoot exam normal. Referred for diabetic eye exam.\n"
        "Depression screening: PHQ-2 score 0, negative.")
    return "Follow-up", [htn, dm], prose


def document(i: int, when: date, org: str | None = None) -> bytes:
    """Document ``i``: the first is the whole-record summary, the rest visit summaries, each
    about one visit on ``when`` but, like Epic's, all stamped with the download day."""
    w = when.strftime("%Y%m%d")
    reason, dx, prose = _note(i)
    title = "Patient Health Summary" if i == 0 else "Summary of Care"
    parts = [_HEAD.format(n=i, title=title, printed=PRINTED.strftime("%Y%m%d"), org=escape(org or ORG),
                          encounter="" if i == 0 else _ENCOUNTER.format(n=i, when=w))]
    parts.append(_section("48765-2", "Allergies", "No Known Allergies",
                          template="2.16.840.1.113883.10.20.22.2.6.1"))
    parts.append(_section("10160-0", "Medications", "Atorvastatin 10 mg Tablet, take 1 nightly", _med_entry(),
                          template="2.16.840.1.113883.10.20.22.2.1.1"))
    parts.append(_section(
        "11450-4", "Problem List",
        _table(["Problem", "Noted"], [[p, "2019"] for p in CODED]), _problem_entries(w),
        template="2.16.840.1.113883.10.20.22.2.5.1"))
    parts.append(_section("11450-4", "Resolved Problems", _table(
        ["Problem", "Noted", "Resolved"],
        [["Acute bronchitis", "03/2021", "04/2021"], ["Gestational diabetes", "2012", "2012"]])))
    parts.append(_section("11348-0", "Past Medical History", _table(
        ["Diagnosis", "Date"],
        [["Appendicitis", "2005"], ["Fracture of left wrist", "2016"], ["Migraine", ""],
         ["Hypertension", "2019"]])))
    parts.append(_section("10157-6", "Family History", _table(
        ["Problem", "Relation", "Age of Onset"],
        [["Breast cancer", "Mother", "52"], ["Heart attack", "Father", "60"],
         ["Diabetes", "Maternal Grandmother", ""], ["Colon cancer", "Paternal Uncle", ""]])
        + "<paragraph>Mother: breast cancer, hypertension. Father: coronary artery disease.</paragraph>"))
    parts.append(_section("29299-5", "Reason for Visit", _table(["Reason", "Comments"], [[reason, ""]])))
    parts.append(_section("46240-8", "Encounter Details", _table(
        ["Date", "Type", "Department", "Care Team"],
        [[when.strftime("%m/%d/%Y"), "Office Visit", "Riverbend Family Medicine", "Pat Lee, MD"]])
        + "<paragraph>Visit Diagnoses</paragraph>" + _table(["Diagnosis"], [[d] for d in dx])))
    parts.append(_section("11506-3", "Progress Notes",
                          "".join(f"<paragraph>{escape(ln)}</paragraph>" for ln in prose.split("\n"))))
    parts.append(_section("10187-3", "Review of Systems",
                          "<paragraph>Constitutional: Negative for fever and chills.</paragraph>"
                          "<paragraph>Respiratory: Negative for cough and wheezing.</paragraph>"
                          "<paragraph>Cardiovascular: Negative for chest pain.</paragraph>"
                          "<paragraph>Psychiatric: Negative for depression.</paragraph>"))
    parts.append(_section("18776-5", "Plan of Treatment", "<paragraph>Health Maintenance Due</paragraph>" + _table(
        ["Topic", "Due"],
        [["Colon Cancer Screening", "03/09/2034"], ["Hepatitis C Screening", "Overdue"],
         ["Diabetic Eye Exam", "Overdue"], ["Breast Cancer Screening (Mammogram)", "Overdue"],
         ["Pneumococcal Vaccine", "Overdue"], ["Zoster Vaccine", "Overdue"], ["HPV Vaccine", "Aged out"]])))
    parts.append(_section("69730-0", "Patient Instructions",
                          "<paragraph>Learning About High Blood Pressure</paragraph>"
                          "<paragraph>Diabetes: Care Instructions</paragraph>"
                          "<paragraph>Call your doctor if you have chest pain, trouble breathing, or a fever "
                          "over 101 F.</paragraph><paragraph>Asthma Action Plan: not on file.</paragraph>"))
    parts.append(_section("11369-6", "Immunizations", _table(
        ["Name", "Date", "Reason"],
        [["Hepatitis B vaccine", "2010", "Hepatitis B prevention"], ["Influenza vaccine", "10/2025", ""],
         ["Tdap", "2019", "Tetanus, diphtheria and pertussis"]])))
    parts.append(_section("61146-7", "Goals", "<paragraph>Lose 10 pounds. Keep A1c below 7 to prevent diabetic "
                          "kidney disease.</paragraph>"))
    parts.append(_TAIL)
    return "".join(parts).encode()


def build(n: int = 30, org: str | None = None) -> dict[str, bytes]:
    """Epic's current layout with ``n`` documents (one summary, then visit summaries)."""
    start = date(2025, 1, 6)
    files: dict[str, bytes] = {
        "INDEX.HTM": b"<html><body>Open the IHE_XDM folder.</body></html>",
        "README - Open for Instructions.TXT": b"This download contains your health record.",
        "IHE_XDM/JANE1/METADATA.XML": b"<SubmitObjectsRequest/>",
        "IHE_XDM/JANE1/STYLE.XSL": b"<xsl:stylesheet/>",
    }
    for i in range(n):
        files[f"IHE_XDM/JANE1/DOC{i + 1:04d}.XML"] = document(i, start + timedelta(days=12 * i), org)
    return files
