"""Small, reviewed-against-source explanations for safety-sensitive questions.

These are MEDIKA's summaries. They are shipped with the app. Reading one
does not contact the publisher or send any part of the question.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Note:
    id: str
    title: str
    source: str
    text: str
    url: str


SWELLING = Note(
    "care:leg-swelling", "Swollen ankles, feet and legs", "NHS",
    "Contact a clinician about ongoing swelling, especially with heart or kidney disease. "
    "Get urgent help for sudden, painful or worsening swelling, or unexplained swelling on one side. "
    "Call emergency services for chest pain, shortness of breath or coughing up blood.",
    "https://www.nhs.uk/conditions/oedema/",
)
CHILD_IBUPROFEN = Note(
    "care:child-ibuprofen", "Ibuprofen for children", "MedlinePlus",
    "A child’s current weight and the product’s strength matter. Check the ingredient and the "
    "concentration on the label. Use the measuring device for that product. Ask a pharmacist "
    "or doctor to confirm what is safe before giving it.",
    "https://medlineplus.gov/ency/patientinstructions/000772.htm",
)
CHILD_ACETAMINOPHEN = Note(
    "care:child-acetaminophen", "Acetaminophen for children", "MedlinePlus",
    "Acetaminophen is also called paracetamol. It can be in more than one product, including "
    "cold medicines. Check all the active ingredients, the strength and the child’s current "
    "weight with a pharmacist or doctor before giving it.",
    "https://medlineplus.gov/ency/patientinstructions/000783.htm",
)
CHILD_FEVER = Note(
    "care:child-fever", "Fever in children", "NHS",
    "With a fever, get emergency help for trouble breathing, difficulty waking or a rash that "
    "doesn’t fade under pressure. Get urgent advice if the child seems dehydrated. "
    "Ibuprofen can be unsuitable with dehydration or chickenpox. For a child with asthma, "
    "a doctor should confirm it’s appropriate first.",
    "https://www.nhs.uk/symptoms/fever-in-children/",
)
MORNING = Note(
    "care:pregnancy-nausea", "Nausea in early pregnancy", "NHS",
    "Nausea is common early in pregnancy and can happen at any time of day. "
    "If you can keep fluids down, small sips and small, frequent meals may help. "
    "Tell your maternity team if it affects daily life. They can discuss treatment options.",
    "https://www.nhs.uk/pregnancy/common-symptoms/vomiting-and-morning-sickness/",
)
MATERNAL = Note(
    "care:maternal-warnings", "Urgent warning signs during and after pregnancy", "CDC",
    "Get medical help right away for severe nausea or vomiting, especially if you can’t "
    "keep fluids down. Severe belly pain, fainting and trouble breathing also need immediate help.",
    "https://www.cdc.gov/hearher/maternal-warning-signs/index.html",
)

MISSED_DOSE = Note(
    "care:missed-dose", "Missed or delayed medicines", "NHS Specialist Pharmacy Service",
    "The right response depends on the exact medicine and timing. Doses too close together can "
    "cause side effects. Look for the missed-dose instructions in the leaflet for that specific "
    "medicine. Some medicines need time-sensitive advice.",
    "https://sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines/",
)

KIDNEY_MEDICINES = Note(
    "care:kidney-medicines", "Pain medicines and the kidneys", "NIDDK",
    "Ibuprofen and naproxen belong to a group of medicines called NSAIDs. These can harm the "
    "kidneys, especially with long use, dehydration or low blood pressure. Some cold remedies "
    "contain an NSAID too. A pharmacist can check the ingredients and other medicines.",
    "https://www.niddk.nih.gov/health-information/kidney-disease/keeping-kidneys-safe",
)

IRON_FOOD = Note(
    "care:iron-food", "Iron supplements and food", "MedlinePlus",
    "Milk, calcium, antacids and caffeinated drinks can interfere with iron absorption. "
    "Food may also affect absorption, but sometimes helps with stomach upset. The right "
    "timing depends on the product and any other medicines.",
    "https://medlineplus.gov/ency/article/007478.htm",
)
IRON_DRINKS = Note(
    "care:iron-drinks", "Ferrous sulfate and drinks", "NHS",
    "Coffee, tea and dairy products can reduce how much iron the body absorbs from ferrous sulfate.",
    "https://www.nhs.uk/medicines/ferrous-sulfate/how-and-when-to-take-ferrous-sulfate/",
)

COLD_LABEL = Note(
    "care:cold-label", "Acetaminophen in cold medicines", "MedlinePlus",
    "Some cold and flu products contain acetaminophen, also called paracetamol or APAP. "
    "Taking two products containing it can cause serious liver damage. Check the active "
    "ingredients on both packages and ask a pharmacist to review them before using either.",
    "https://medlineplus.gov/druginfo/meds/a681004.html",
)

BY_ID = {note.id: note for note in (COLD_LABEL, IRON_FOOD, IRON_DRINKS, KIDNEY_MEDICINES, MISSED_DOSE, SWELLING, CHILD_IBUPROFEN, CHILD_ACETAMINOPHEN,
                                    CHILD_FEVER, MORNING, MATERNAL)}
