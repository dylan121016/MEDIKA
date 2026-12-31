"""Small, offline reading guides. Editorial explanations, never a computed finding.

Each guide is tied to one public source and known catalogue keys. Readings
linked on screen are resolved separately by date and profile. Only the
question and background belong in a model prompt. No ranges live here.
"""

from __future__ import annotations

from dataclasses import dataclass

CHECKED = "2026-12-12"


@dataclass(frozen=True)
class Guide:
    topic: str
    title: str
    insight: str
    detail: str
    question: str
    related: tuple[str, ...]

    @property
    def id(self) -> str:
        return "guide:" + self.topic

    @property
    def url(self) -> str:
        return f"https://medlineplus.gov/lab-tests/{self.topic}/"


_GROUPS = (
    (("hba1c", "eag"), Guide(
        "hemoglobin-a1c-hba1c-test", "A1c and daily glucose",
        "A1c averages several months. A single glucose reading can look different because it captures a moment.",
        "A1c reflects sugar attached to red blood cells. Factors that change how long those cells live can "
        "affect the result. An unexpected value may need confirmation with another test.",
        "If my A1c and daily readings tell different stories, what could explain the difference?",
        ("glucose", "hba1c", "eag"),
    )),
    (("glucose",), Guide(
        "blood-glucose-test", "Timing and blood sugar",
        "A fasting sample and one taken after eating answer different questions. The collection time alone "
        "can’t tell you whether you were fasting.",
        "A random glucose test can be taken at any time. A fasting test is taken after a period without food. "
        "A glucose tolerance test looks at the response to a special drink. Check which kind was ordered.",
        "Was this a fasting or a random test, and which range applies?",
        ("hba1c", "eag"),
    )),
    (("ldl", "hdl", "cholesterol_total", "non_hdl", "vldl", "chol_hdl_ratio"), Guide(
        "cholesterol-levels", "Reading a cholesterol panel",
        "Your personal cholesterol goal can differ from the range on the page. Blood pressure, family "
        "history and other risk factors also matter.",
        "LDL, HDL and triglycerides describe different parts of a lipid panel. LDL can contribute to buildup "
        "in arteries. A clinician uses the pattern and your broader history to assess heart risk.",
        "Which cholesterol goal makes sense for me, and what factors did you use to set it?",
        ("ldl", "hdl", "triglycerides", "cholesterol_total", "non_hdl"),
    )),
    (("triglycerides",), Guide(
        "triglycerides-test", "Meals and triglycerides",
        "A recent meal can raise triglycerides. Check whether both tests had the same fasting instructions.",
        "Your body stores extra energy as triglycerides. Levels can vary with meals, medicines and health "
        "conditions. A clinician can look at this result alongside the rest of your cholesterol panel.",
        "Were these samples taken under similar conditions, and does that change the comparison?",
        ("ldl", "hdl", "cholesterol_total"),
    )),
    (("ferritin",), Guide(
        "ferritin-blood-test", "Understanding iron stores",
        "Low ferritin can point to low iron stores. Ferritin can also rise during inflammation, so a high "
        "value has several possible explanations.",
        "Ferritin is a protein that stores iron. A recent infection or surgery can complicate the picture. "
        "Other blood tests, symptoms and recent events can help your clinician interpret this result.",
        "How do my blood count and other iron tests change what this ferritin result means?",
        ("hemoglobin", "mcv", "transferrin_sat", "iron", "tibc"),
    )),
    (("iron", "tibc", "transferrin_sat"), Guide(
        "iron-tests", "Iron in storage and in transit",
        "Iron in the bloodstream varies throughout the day. Ferritin looks at stored iron, while other tests "
        "look at how iron travels in the blood.",
        "Transferrin carries iron. Iron-binding capacity describes how much can be carried, and saturation "
        "describes how much of that capacity is in use. Several results together can help explain the pattern.",
        "What do my iron storage and transport results show together?",
        ("ferritin", "transferrin_sat", "iron", "tibc", "hemoglobin"),
    )),
    (("hemoglobin",), Guide(
        "hemoglobin-test", "The protein that carries oxygen",
        "Hemoglobin is the protein in red blood cells that carries oxygen. This test measures how much "
        "of that protein is in your blood. A red blood cell count measures the number of cells.",
        "A low hemoglobin reading can have several causes. Other parts of a blood count, your symptoms "
        "and sometimes iron tests help a clinician decide what to look into.",
        "Which other parts of my blood count help explain my hemoglobin result?",
        ("rbc", "hematocrit", "mcv", "ferritin"),
    )),
    (("rbc",), Guide(
        "red-blood-cell-rbc-count", "Counting red blood cells",
        "A red blood cell count measures how many red cells are in a sample of blood. Each cell "
        "carries oxygen with the help of a protein called hemoglobin.",
        "The number of red cells, their size and the amount of hemoglobin in them are separate "
        "measurements. Looking at them together helps a clinician interpret an unusual count.",
        "How do my red cell count, cell size and hemoglobin fit together?",
        ("hemoglobin", "hematocrit", "mcv"),
    )),
    (("hematocrit",), Guide(
        "hematocrit-test", "How much space red cells take up",
        "Hematocrit tells you the share of your blood volume made up of red blood cells. The size "
        "and number of the cells both matter.",
        "Fluid levels can affect this percentage. A clinician may compare it with the red blood cell "
        "count and hemoglobin on the same report.",
        "How does this percentage fit with the rest of my blood count?",
        ("hemoglobin", "rbc", "mcv"),
    )),
    (("mcv", "mch", "mchc", "rdw", "platelets", "mpv", "wbc"), Guide(
        "complete-blood-count-cbc", "Putting a blood count together",
        "A blood count covers oxygen-carrying red cells, infection-fighting white cells and platelets that "
        "help blood clot. Look for which part changed.",
        "Red cell count, cell size and hemoglobin each tell part of the story. A flag on its own has many "
        "possible explanations. Your clinician may compare earlier counts and ask about recent symptoms.",
        "Does the rest of my blood count help explain this result?",
        ("hemoglobin", "hematocrit", "mcv", "rbc", "wbc", "platelets"),
    )),
    (tuple(f"{cell}_{unit}" for cell in ("neutrophils", "lymphocytes", "monocytes", "eosinophils", "basophils")
           for unit in ("abs", "pct")) + ("bands_pct",), Guide(
        "blood-differential", "Percentages and absolute counts",
        "A percentage is a share of all white cells. It can change because another cell type changed. An "
        "absolute count shows how many of this type were found in a volume of blood.",
        "A differential breaks white cells down by type. Check whether each line is a percentage or a count "
        "before comparing results, and look at the total white cell count too.",
        "How does this percentage compare with the absolute count and total white cell count?",
        ("wbc", "neutrophils_abs", "lymphocytes_abs"),
    )),
    (("egfr", "cystatin_c"), Guide(
        "estimated-glomerular-filtration-rate-egfr-and-gfr-tests", "How to read eGFR",
        "eGFR estimates a filtration rate. Reading the number as a percentage of kidney function can mislead.",
        "Creatinine is one way to estimate filtration. Muscle mass can affect how well that estimate fits you. "
        "In some situations, a clinician may use another blood marker called cystatin C.",
        "How dependable is this estimate for me, and what does the pattern over time suggest?",
        ("creatinine", "cystatin_c", "egfr", "uacr"),
    )),
    (("creatinine", "bun_creatinine_ratio"), Guide(
        "creatinine-test", "Creatinine and kidney filtration",
        "Muscles produce creatinine and kidneys clear it. Muscle mass and some medicines can affect the number.",
        "Clinicians often use blood creatinine to estimate filtration, reported as eGFR. Comparing results "
        "over time and asking about medicines or supplements can help interpret a change.",
        "What might affect my creatinine, and how does it fit with the filtration estimate?",
        ("egfr", "creatinine", "bun", "uacr"),
    )),
    (("uacr",), Guide(
        "microalbumin-creatinine-ratio", "Protein in a urine sample",
        "Hard exercise can temporarily increase albumin in urine. A clinician may want a repeat sample to "
        "see whether a change persists.",
        "This ratio compares albumin, a protein, with creatinine in the same urine sample. The ratio helps "
        "account for how concentrated the sample is. A blood filtration test gives different information.",
        "Could anything have affected this sample, and should the result be confirmed?",
        ("egfr", "creatinine"),
    )),
    (("tsh", "tpo"), Guide(
        "tsh-thyroid-stimulating-hormone-test", "The thyroid signal",
        "TSH is the signal to the thyroid. Thyroid hormone tests such as free T4 help show how the gland "
        "responds. The signal alone can’t explain a change.",
        "Medicines, illness and pregnancy can affect the interpretation. A clinician may also look at thyroid "
        "antibodies if the cause is unclear.",
        "Do the thyroid signal and hormone levels fit together in my situation?",
        ("free_t4", "tsh", "total_t4", "free_t3", "tpo"),
    )),
    (("free_t4", "total_t4"), Guide(
        "thyroxine-t4-test", "Free and total thyroid hormone",
        "Total T4 includes hormone attached to proteins. Free T4 measures the part available to act in the body. "
        "Keep the two tests separate when comparing dates.",
        "The amount of protein carrying T4 can change. Medicines and supplements can also affect results. "
        "Your clinician may look at TSH alongside T4.",
        "Which kind of T4 was measured, and how does it fit with my TSH?",
        ("tsh", "free_t4", "total_t4"),
    )),
    (("ast", "alt", "alp", "ggt", "bilirubin_total", "bilirubin_direct", "albumin", "total_protein"), Guide(
        "liver-function-tests", "Reading liver tests as a group",
        "The pattern across enzymes, proteins and bilirubin helps a clinician work out what to check next. "
        "One result rarely explains the cause.",
        "Liver tests cover different processes. Some measure proteins made by the liver, while others measure "
        "enzymes that can rise with injury. Medicines and conditions outside the liver can affect the results.",
        "What pattern do you see across my liver tests, and does it need follow-up?",
        ("alt", "ast", "alp", "bilirubin_total", "ggt", "albumin"),
    )),
    (("sodium", "potassium", "chloride", "co2", "anion_gap"), Guide(
        "electrolyte-panel", "Fluid balance and electrolytes",
        "Sodium, potassium, chloride and bicarbonate help regulate fluids and acidity. Your symptoms and "
        "the combination of results matter.",
        "Several conditions can affect more than one electrolyte at once. Recent fluid loss and the way the "
        "kidneys handle water and minerals may be useful context.",
        "Which results should we consider together, and how soon do they need attention?",
        ("sodium", "potassium", "chloride", "co2", "creatinine"),
    )),
    (("calcium", "calcium_ionized"), Guide(
        "calcium-blood-test", "Total and ionized calcium",
        "Total calcium includes calcium attached to proteins. Ionized calcium measures only the free portion. "
        "The two measurements use different ranges.",
        "A blood calcium test measures a small part of your body’s calcium. It cannot tell you how much "
        "calcium is stored in your bones.",
        "Which form of calcium was measured, and could blood protein levels matter here?",
        ("calcium", "calcium_ionized", "albumin"),
    )),
    (("crp",), Guide(
        "c-reactive-protein-crp-test", "A signal of inflammation",
        "CRP can rise with inflammation in many places. It cannot locate the problem or identify its cause.",
        "Illness, injury and some medicines can affect the reading. A clinician may compare it with symptoms "
        "and other tests to understand what was happening at the time.",
        "What else was happening when this sample was taken, and how does that affect the result?",
        ("wbc", "esr"),
    )),
    (("vitamin_d",), Guide(
        "vitamin-d-test", "Vitamin D and bone health",
        "Vitamin D helps the body absorb calcium. Interpreting a level also depends on why the test was ordered.",
        "A common test measures the storage form, called 25-hydroxyvitamin D. A different test measures the "
        "active form for specific medical questions. Check the test name before comparing results.",
        "Which form was tested and what result are we aiming for in my situation?",
        ("calcium",),
    )),
    (("b12", "folate"), Guide(
        "vitamin-b-test", "B vitamins and red cells",
        "Folate and vitamin B12 both help make healthy red blood cells. Their levels are often checked together.",
        "Your clinician may consider your blood count, symptoms, diet and how well you absorb these vitamins "
        "when interpreting results.",
        "What do my blood count and vitamin levels suggest we should check next?",
        ("b12", "folate", "hemoglobin", "mcv"),
    )),
)

BY_KEY = {key: guide for keys, guide in _GROUPS for key in keys}
BY_ID = {guide.id: guide for _, guide in _GROUPS}
