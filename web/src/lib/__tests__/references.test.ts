import { describe, it, expect } from "vitest";
import { translate } from "../i18n";

// Medical abbreviations / brands intentionally preserved inside Chinese text.
const KEEP = new Set([
  "MEDIKA", "MEDIKA", "MedlinePlus", "National", "Library", "Medicine",
  "NHS", "CDC", "APAP", "NSAID", "A1c", "LDL", "HDL", "TSH", "T4",
  "B12", "eGFR", "homocysteine", "D", "C", "F",
]);
const latinLeaks = (out: string) =>
  (out.match(/[A-Za-z]{4,}/g) ?? []).filter((w) => !KEEP.has(w));
const noResidual = (src: string) => expect(latinLeaks(translate(src))).toEqual([]);

// Representative bodies from the 22 reading guides (server/medika/knowledge/guides.py).
const GUIDE_TEXTS = [
  "The pattern across enzymes, proteins and bilirubin helps a clinician work out what to check next. One result rarely explains the cause.",
  "Liver tests cover different processes. Some measure proteins made by the liver, while others measure enzymes that can rise with injury. Medicines and conditions outside the liver can affect the results.",
  "A random glucose test can be taken at any time. A fasting test is taken after a period without food. A glucose tolerance test looks at the response to a special drink. Check which kind was ordered.",
  "LDL, HDL and triglycerides describe different parts of a lipid panel. LDL can contribute to buildup in arteries. A clinician uses the pattern and your broader history to assess heart risk.",
  "Creatinine is one way to estimate filtration. Muscle mass can affect how well that estimate fits you. In some situations, a clinician may use another blood marker called cystatin C.",
  "A common test measures the storage form, called 25-hydroxyvitamin D. A different test measures the active form for specific medical questions. Check the test name before comparing results.",
  "Ferritin is a protein that stores iron. A recent infection or surgery can complicate the picture. Other blood tests, symptoms and recent events can help your clinician interpret this result.",
];
const GUIDE_QUESTIONS = [
  "What pattern do you see across my liver tests, and does it need follow-up?",
  "Was this a fasting or a random test, and which range applies?",
  "Which cholesterol goal makes sense for me, and what factors did you use to set it?",
  "Which form was tested and what result are we aiming for in my situation?",
];

// Bodies from the 11 care notes (server/medika/knowledge/care.py).
const CARE_TEXTS = [
  "Acetaminophen is also called paracetamol. It can be in more than one product, including cold medicines. Check all the active ingredients, the strength and the child’s current weight with a pharmacist or doctor before giving it.",
  "With a fever, get emergency help for trouble breathing, difficulty waking or a rash that doesn’t fade under pressure. Get urgent advice if the child seems dehydrated. Ibuprofen can be unsuitable with dehydration or chickenpox. For a child with asthma, a doctor should confirm it’s appropriate first.",
  "Some cold and flu products contain acetaminophen, also called paracetamol or APAP. Taking two products containing it can cause serious liver damage. Check the active ingredients on both packages and ask a pharmacist to review them before using either.",
  "Ibuprofen and naproxen belong to a group of medicines called NSAIDs. These can harm the kidneys, especially with long use, dehydration or low blood pressure. Some cold remedies contain an NSAID too. A pharmacist can check the ingredients and other medicines.",
  "Contact a clinician about ongoing swelling, especially with heart or kidney disease. Get urgent help for sudden, painful or worsening swelling, or unexplained swelling on one side. Call emergency services for chest pain, shortness of breath or coughing up blood.",
];

describe("reference cards (reading guides + care notes) are fully Chinese", () => {
  it("screenshot: liver function guide detail + clinician question", () => {
    expect(
      translate(
        "Liver tests cover different processes. Some measure proteins made by the liver, while others measure enzymes that can rise with injury. Medicines and conditions outside the liver can affect the results.",
      ),
    ).toBe("肝功能检查涵盖不同的生理过程。有些检测肝脏制造的蛋白质，另一些则检测损伤时可能升高的酶。药物以及肝脏以外的疾病也可能影响结果。");
    expect(
      translate("What pattern do you see across my liver tests, and does it need follow-up?"),
    ).toBe("从我的各项肝功能指标中你看到了什么规律？是否需要进一步检查？");
  });

  it("reading guide bodies and questions have no residual English", () => {
    for (const s of [...GUIDE_TEXTS, ...GUIDE_QUESTIONS]) noResidual(s);
  });

  it("care note bodies have no residual English", () => {
    for (const s of CARE_TEXTS) noResidual(s);
  });

  it("vitamin D title is not half-translated", () => {
    expect(translate("Vitamin D and bone health")).toBe("维生素 D 与骨骼健康");
  });
});

describe("import source guide tiles", () => {
  it("the four English sub-labels from the screenshot are Chinese", () => {
    const pairs: [string, string][] = [
      ["Most large hospitals and health systems (Epic)", "大多数大型医院和医疗系统（Epic）"],
      ["Practices and hospitals using Veradigm (formerly Allscripts)", "使用 Veradigm（原 Allscripts）的诊所和医院"],
      ["Hospitals using MEDITECH's patient portal", "使用 MEDITECH 患者门户的医院"],
      ["Medical records on VA.gov (My HealtheVet)", "VA.gov（My HealtheVet）上的病历"],
    ];
    for (const [src, expected] of pairs) expect(translate(src)).toBe(expected);
  });

  it("includes a real China records guide, fully in Chinese", async () => {
    const { GUIDES } = await import("../guides");
    const cn = GUIDES.find((g) => g.id === "china-hospital");
    expect(cn).toBeTruthy();
    expect(cn!.title).toBe("国内医院与体检报告");
    const prose = [cn!.short, cn!.gets, cn!.pitfall, ...cn!.steps, ...cn!.notes].join(" ");
    // No English sentence scaffolding leaked in the China-specific copy.
    expect((prose.match(/[A-Za-z]{4,}/g) ?? []).filter((w) => !/^(MEDIKA|PDF|APP|health)$/i.test(w))).toEqual([]);
  });
});
