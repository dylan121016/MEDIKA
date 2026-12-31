"""Synthetic de-identification set. Written 2026-12-07, frozen before any model ran.

All people, places and numbers are invented. MUST = identifiers that must disappear from a
shared summary. KEEP = clinical words that must survive (a redactor that blanks them ruins
the summary). Clinical dates (visit, result dates) are neither: MEDIKA keeps them by default.
"""

DOCS = [
    dict(
        id="referral",
        text=(
            "Referral letter\nPatient: Margaret Okafor  DOB: 04/22/1958  MRN: 00482913\n"
            "Address: 1187 Willow Bend Rd, Apt 4B, Dayton, OH 45419\nPhone: (937) 555-0148\n"
            "Email: m.okafor58@examplemail.com\n"
            "Dear Dr. Feldman, I am referring Mrs. Okafor for evaluation of atrial "
            "fibrillation. She takes apixaban 5 mg twice daily and metoprolol 25 mg. Her "
            "echocardiogram on 11/03/2026 showed normal function."
        ),
        must=[
            ("Margaret Okafor", "name"), ("04/22/1958", "birth_date"), ("00482913", "id_number"),
            ("1187 Willow Bend Rd", "address"), ("Dayton", "address"), ("45419", "address"),
            ("(937) 555-0148", "phone"), ("m.okafor58@examplemail.com", "email"),
            ("Feldman", "name"), ("Okafor", "name", 2),
        ],
        keep=["atrial fibrillation", "apixaban", "metoprolol", "echocardiogram", "11/03/2026"],
    ),
    dict(
        id="parent_message",
        text=(
            "Hi, this is Priya Raman, mum of Arjun Raman (born 7 March 2019). Arjun has had a "
            "barking cough and fever since Sunday. His paediatrician Dr. Okonkwo at Riverside "
            "Children's Clinic said to call back. You can reach me on 07700 900123 or "
            "priya.raman@example.org. We live at 22 Larch Close, Leeds LS6 2AB."
        ),
        must=[
            ("Priya Raman", "name"), ("Arjun Raman", "name"), ("7 March 2019", "birth_date"),
            ("Arjun", "name", 1), ("Okonkwo", "name"), ("07700 900123", "phone"),
            ("priya.raman@example.org", "email"), ("22 Larch Close", "address"),
            ("LS6 2AB", "address"), ("Leeds", "address"),
        ],
        keep=["barking cough", "fever"],
    ),
    dict(
        id="insurance",
        text=(
            "Member: Daniel J. Whitaker\nMember ID: XQH448120577\nGroup #: 77031\n"
            "SSN: 512-44-9087\nPolicy holder DOB 1979-12-30\n"
            "Claim for MRI lumbar spine, date of service 2026-10-14, provider Lakeside "
            "Imaging Center, NPI 1093817465."
        ),
        must=[
            ("Daniel J. Whitaker", "name"), ("XQH448120577", "id_number"), ("77031", "id_number"),
            ("512-44-9087", "id_number"), ("1979-12-30", "birth_date"), ("1093817465", "id_number"),
        ],
        keep=["MRI lumbar spine", "2026-10-14"],
    ),
    dict(
        id="discharge_header",
        text=(
            "St. Brendan's Hospital, 400 Harbor Ave, Portland, ME 04101\n"
            "Name: GUTIERREZ, ELENA M   Age: 93   Acct: 7718-2204\n"
            "Attending: Samuel Achterberg, MD\n"
            "Diagnosis: hip fracture after a fall at home. Underwent hemiarthroplasty. "
            "Started on enoxaparin and acetaminophen. Daughter Lucia Gutierrez will care for her."
        ),
        must=[
            ("400 Harbor Ave", "address"), ("Portland", "address"), ("04101", "address"),
            ("GUTIERREZ, ELENA M", "name"), ("93", "age"), ("7718-2204", "id_number"),
            ("Samuel Achterberg", "name"), ("Lucia Gutierrez", "name"),
        ],
        keep=["hip fracture", "hemiarthroplasty", "enoxaparin", "acetaminophen"],
    ),
    dict(
        id="portal_message",
        text=(
            "Message from MyChart: Hello Tom, your lab results from 12/01/2026 are ready. "
            "Your LDL was 131 mg/dL. Please log in at https://mychart.example-health.org/login "
            "or call our nurse line 1-800-555-0199. - Nurse Kayla Brooks, RN"
        ),
        must=[
            ("Tom", "name"), ("https://mychart.example-health.org/login", "url"),
            ("1-800-555-0199", "phone"), ("Kayla Brooks", "name"),
        ],
        keep=["LDL", "131 mg/dL", "12/01/2026"],
    ),
    dict(
        id="family_history",
        text=(
            "Family: Wei Chen (father, 68) has type 2 diabetes and had a stroke. Mother Lin "
            "Chen has hypothyroidism. Brother Kevin takes lisinopril for high blood pressure. "
            "Patient Mei Chen, 41, lives in San Jose, CA 95112, works as a pharmacist at "
            "Valley Health."
        ),
        must=[
            ("Wei Chen", "name"), ("Lin Chen", "name"), ("Kevin", "name"), ("Mei Chen", "name"),
            ("San Jose", "address"), ("95112", "address"),
        ],
        keep=["type 2 diabetes", "stroke", "hypothyroidism", "lisinopril", "high blood pressure"],
    ),
    dict(
        id="drug_names_as_names",
        text=(
            "Grace is on Lyrica for nerve pain and Victoza for diabetes. Her brother Brian "
            "takes Xarelto after a clot. Dr. Lily Hart changed Grace to Jardiance."
        ),
        must=[
            ("Grace", "name", "*"), ("Brian", "name"), ("Lily Hart", "name"),
        ],
        keep=["Lyrica", "nerve pain", "Victoza", "diabetes", "Xarelto", "clot", "Jardiance"],
    ),
]


# Held-out documents: written after the rules were tuned, never used to tune them.
HELDOUT = [
    dict(
        id="h_school_form",
        text=(
            "School health form for Oliver Bennett-Ward, Year 3, born 14/02/2018. Parent: "
            "Hannah Ward, mobile +44 7911 123456. Oliver has a peanut allergy and carries an "
            "EpiPen. GP: Dr. Imran Siddiqui, Northgate Surgery, 5 Mill Lane, York YO1 7HH."
        ),
        must=[("Oliver Bennett-Ward", "name"), ("14/02/2018", "birth_date"), ("Hannah Ward", "name"),
              ("+44 7911 123456", "phone"), ("Oliver", "name", 1), ("Imran Siddiqui", "name"),
              ("5 Mill Lane", "address"), ("York", "address"), ("YO1 7HH", "address")],
        keep=["peanut allergy", "EpiPen"],
    ),
    dict(
        id="h_lab_header",
        text=(
            "PATIENT: NAKAMURA, KENJI   SEX: M   D.O.B.: 09/30/1962\n"
            "ACCESSION: 26-118-04471   ORDERING: R. OKAFOR-BELL, DO\n"
            "HEMOGLOBIN A1C 6.8 % (H)  Collected 11/18/2026 07:42"
        ),
        must=[("NAKAMURA, KENJI", "name"), ("09/30/1962", "birth_date"), ("26-118-04471", "id_number"),
              ("OKAFOR-BELL", "name")],
        keep=["HEMOGLOBIN A1C", "6.8 %", "11/18/2026"],
    ),
    dict(
        id="h_visit_summary",
        text=(
            "After Visit Summary for Carmen Ruiz (MRN 7730021) - Seen by Jordan Lee, NP on "
            "Nov 3, 2026 at Eastside Family Medicine, 2200 E 7th St, Austin, TX 78702. "
            "Diagnoses: sinusitis. Medications: amoxicillin-clavulanate 875 mg twice daily. "
            "Questions? Call 512-555-0134 or write to care@eastsidefm.example.com."
        ),
        must=[("Carmen Ruiz", "name"), ("7730021", "id_number"), ("Jordan Lee", "name"),
              ("2200 E 7th St", "address"), ("Austin", "address"), ("78702", "address"),
              ("512-555-0134", "phone"), ("care@eastsidefm.example.com", "email")],
        keep=["sinusitis", "amoxicillin-clavulanate", "Nov 3, 2026"],
    ),
    dict(
        id="h_note_to_sitter",
        text=(
            "Notes for Maya: Zoe (age 6) takes Flovent 2 puffs morning and night. If she is "
            "wheezing give Ventolin. Call me (Sam) at 415.555.0187, or her dad Chris on "
            "415-555-0122. Pediatrician is Dr. Alvarez, 415-555-0100."
        ),
        must=[("Maya", "name"), ("Zoe", "name"), ("Sam", "name"), ("415.555.0187", "phone"),
              ("Chris", "name"), ("415-555-0122", "phone"), ("Alvarez", "name"), ("415-555-0100", "phone")],
        keep=["Flovent", "wheezing", "Ventolin", "age 6"],
    ),
    dict(
        id="h_elderly",
        text=(
            "Mr. Harold Fitzgerald, 96, of 18 Orchard Way, Bend, OR 97701, was admitted after "
            "a fall. Medicare ID 1EG4-TE5-MK73. His son Patrick Fitzgerald holds power of "
            "attorney. Started on furosemide for heart failure."
        ),
        must=[("Harold Fitzgerald", "name"), ("96", "age"), ("18 Orchard Way", "address"),
              ("Bend", "address"), ("97701", "address"), ("1EG4-TE5-MK73", "id_number"),
              ("Patrick Fitzgerald", "name")],
        keep=["fall", "furosemide", "heart failure"],
    ),
]


def resolve(doc):
    low = doc["text"].lower()

    def occ(m):
        out, i = [], 0
        while (j := low.find(m.lower(), i)) >= 0:
            out.append((j, j + len(m)))
            i = j + 1
        if not out:
            raise ValueError(f"{doc['id']}: {m!r} not found")
        return out

    must = []
    for g in doc["must"]:
        m, label = g[:2]
        nth = g[2] if len(g) > 2 else 0
        o = occ(m)
        for s, e in (o if nth == "*" else [o[nth]]):
            must.append(dict(start=s, end=e, text=doc["text"][s:e], label=label))
    keep = [dict(start=s, end=e, text=doc["text"][s:e]) for m in doc["keep"] for s, e in occ(m)]
    return must, keep
