// A synthetic family for development and screenshots. Nobody here is real.
// Maya (38, "me"), Dev (41, partner), Anika (9, daughter), Nani (72, Maya's mother).
// Today is pinned to Monday, December 7, 2026.

import type { Extra } from "../lib/extras";
import type {
  Conversation,
  Flag,
  HealthRecord,
  Import,
  Member,
  Message,
  RecordKind,
  Settings,
  Source,
  Visit,
} from "../api/types";

export const TODAY = "2026-12-07";
const T = "2026-12-07T09:00:00Z";

function member(id: string, name: string, relation: string, birth: string, sex: Member["sex"], color: string, extra: Partial<Member> = {}): Member {
  return {
    id,
    name,
    relation,
    birth_date: birth,
    sex,
    color,
    created_at: "2026-01-04T10:00:00Z",
    updated_at: T,
    locked: false,
    unlocked: false,
    ...extra,
  };
}

export function makeMembers(): Member[] {
  return [
    member("m_maya", "Maya Shah", "Me", "1988-04-12", "female", "clay", { height_cm: 165, weight_kg: 63.5, blood_type: "O+" }),
    member("m_dev", "Dev Shah", "Partner", "1985-09-03", "male", "forest", { height_cm: 178, weight_kg: 82.6, blood_type: "A+" }),
    member("m_anika", "Anika Shah", "Daughter", "2017-06-21", "female", "sage", { height_cm: 134, weight_kg: 29 }),
    member("m_nani", "Nani", "Mother", "1954-02-17", "female", "oat-deep", {
      height_cm: 155,
      weight_kg: 62.6,
      notes: "Prefers appointments in the morning. Hard of hearing in the left ear.",
    }),
  ];
}

let seq = 0;
function rec(
  member_id: string,
  kind: RecordKind,
  title: string,
  occurred_at: string,
  extra: Partial<HealthRecord> = {},
  source: Source = "fhir",
): HealthRecord {
  seq += 1;
  const { id, ...rest } = extra;
  return {
    member_id,
    kind,
    title,
    occurred_at,
    source,
    detail: {},
    reviewed: true,
    confidence: 1,
    created_at: "2026-01-04T10:00:00Z",
    updated_at: T,
    ...rest,
    id: id ?? `r_${member_id.slice(2)}_${seq}`,
  };
}

function flagFor(v: number, low?: number | null, high?: number | null): Flag {
  if (low != null && v < low) return "low";
  if (high != null && v > high) return "high";
  return "normal";
}

function series(
  member_id: string,
  title: string,
  code: string,
  unit: string,
  low: number | null,
  high: number | null,
  points: [string, number][],
  opts: { kind?: RecordKind; source?: Source; provider?: string; summary?: (v: number, f: Flag) => string; idPrefix?: string } = {},
): HealthRecord[] {
  return points.map(([date, v], i) => {
    const flag = flagFor(v, low, high);
    return rec(
      member_id,
      opts.kind ?? "lab",
      title,
      date,
      {
        id: opts.idPrefix ? `${opts.idPrefix}_${i + 1}` : undefined,
        code_system: "LOINC",
        code,
        value_num: v,
        unit,
        ref_low: low,
        ref_high: high,
        flag,
        provider: opts.provider,
        summary: opts.summary?.(v, flag),
      },
      opts.source ?? (opts.kind === "vital" ? "apple_health" : "fhir"),
    );
  });
}

/** Daily roll-ups thinned to one per ~10 days for trends. */
function trend(start: string, days: number, every: number, f: (i: number) => number): [string, number][] {
  const out: [string, number][] = [];
  const d0 = new Date(start + "T00:00:00Z");
  for (let i = 0; i <= days; i += every) {
    const d = new Date(d0.getTime() + i * 86_400_000);
    out.push([d.toISOString().slice(0, 10), Math.round(f(i) * 10) / 10]);
  }
  return out;
}

/** Blood pressure as one series of pairs (value = systolic, detail.diastolic), like the vault. */
function bp(member_id: string, sys: [string, number][], dia: (i: number) => number): HealthRecord[] {
  return sys.map(([date, v], i) => {
    const d = Math.round(dia(i));
    const flag: Flag = v > 129 || d > 80 ? "high" : v < 90 ? "low" : "normal";
    return rec(member_id, "vital", "Blood pressure", date, {
      code_system: "LOINC",
      code: "85354-9",
      value_num: Math.round(v),
      unit: "mmHg",
      ref_low: 90,
      ref_high: 129,
      flag,
      detail: { diastolic: d },
    }, "apple_health");
  });
}

export function makeRecords(): HealthRecord[] {
  seq = 0;
  const QUEST = "Quest Diagnostics";
  const RUIZ = "Dr. Elena Ruiz, Family Medicine";
  const r: HealthRecord[] = [];

  // ---------------------------------------------------------------- Maya
  r.push(
    // A result in words over time (vault: points with text, no value).
    rec("m_maya", "lab", "Urine nitrite", "2025-06-12", { code: "5802-4", value_text: "Negative", flag: "normal", provider: "Quest Diagnostics" }),
    rec("m_maya", "lab", "Urine nitrite", "2026-11-20", { code: "5802-4", value_text: "Positive", flag: "abnormal", provider: "Quest Diagnostics" }),
    ...series("m_maya", "LDL cholesterol", "13457-7", "mg/dL", null, 100, [
      ["2024-03-14", 162],
      ["2025-03-20", 141],
      ["2026-03-18", 131],
      ["2026-11-20", 118],
    ], { provider: QUEST, idPrefix: "r_maya_ldl", summary: (v) => `LDL, the cholesterol that can build up in arteries, was ${v} mg/dL.` }),
    ...series("m_maya", "HDL cholesterol", "2085-9", "mg/dL", 40, null, [
      ["2024-03-14", 58],
      ["2025-03-20", 61],
      ["2026-03-18", 63],
      ["2026-11-20", 64],
    ], { provider: QUEST }),
    ...series("m_maya", "Total cholesterol", "2093-3", "mg/dL", null, 200, [
      ["2024-03-14", 238],
      ["2025-03-20", 219],
      ["2026-03-18", 205],
      ["2026-11-20", 196],
    ], { provider: QUEST }),
    ...series("m_maya", "Hemoglobin", "718-7", "g/dL", 12, 15.5, [
      ["2025-09-22", 11.4],
      ["2026-03-18", 11.8],
      ["2026-11-20", 12.6],
    ], { provider: QUEST, idPrefix: "r_maya_hgb" }),
    ...series("m_maya", "Ferritin", "2276-4", "ng/mL", 15, 150, [
      ["2025-09-22", 9],
      ["2026-03-18", 14],
      ["2026-11-20", 31],
    ], { provider: QUEST, idPrefix: "r_maya_ferritin" }),
    ...series("m_maya", "Vitamin D", "1989-3", "ng/mL", 30, 100, [
      ["2026-03-18", 21],
      ["2026-11-20", 34],
    ], { provider: QUEST }),
    ...series("m_maya", "TSH", "3016-3", "mIU/L", 0.4, 4, [
      ["2025-03-20", 2.1],
      ["2026-03-18", 1.8],
    ], { provider: QUEST }),
    ...series("m_maya", "Hemoglobin A1c", "4548-4", "%", null, 5.6, [
      ["2024-03-14", 5.4],
      ["2025-03-20", 5.5],
      ["2026-03-18", 5.5],
    ], { provider: QUEST }),
    ...series("m_maya", "Weight", "29463-7", "kg", null, null, trend("2026-06-01", 189, 7, (i) => 64.6 - i * 0.0055 + Math.sin(i / 9) * 0.27), { kind: "vital" }),
    ...series("m_maya", "Resting heart rate", "40443-4", "bpm", 50, 90, trend("2026-06-01", 189, 7, (i) => 63 + Math.sin(i / 11) * 2 - i * 0.008), { kind: "vital" }),
    ...series("m_maya", "Sleep", "93832-4", "hours", 7, 9, trend("2026-06-01", 189, 7, (i) => 7.1 + Math.sin(i / 5) * 0.5 - (i > 150 ? 0.4 : 0)), { kind: "vital" }),
    ...series("m_maya", "Steps", "55423-8", "steps", null, null, trend("2026-06-01", 189, 7, (i) => 8200 + Math.sin(i / 6) * 1400), { kind: "vital" }),
    ...bp("m_maya", trend("2026-06-01", 189, 14, (i) => 116 + Math.sin(i / 13) * 3), (i) => 74 + Math.sin(i / 3) * 2),
    rec("m_maya", "medication", "Ferrous sulfate", "2025-09-30", {
      id: "r_maya_iron",
      status: "active",
      summary: "An iron supplement for low iron.",
      detail: { dose: "325 mg", frequency: "Once a day, with orange juice", reason: "Low iron (iron deficiency anemia)", prescriber: "Dr. Elena Ruiz" },
      code_system: "RxNorm",
      code: "310325",
      provider: RUIZ,
    }),
    rec("m_maya", "medication", "Vitamin D3", "2026-03-25", {
      status: "active",
      summary: "A vitamin D supplement.",
      detail: { dose: "2,000 IU", frequency: "Once a day", reason: "Low vitamin D in March" },
      provider: RUIZ,
    }),
    rec("m_maya", "medication", "Cetirizine", "2026-03-01", {
      status: "stopped",
      ended_at: "2026-06-15",
      summary: "An allergy tablet for hay fever.",
      detail: { dose: "10 mg", frequency: "As needed in spring", reason: "Seasonal allergies" },
    }),
    rec("m_maya", "condition", "Iron deficiency anemia", "2025-09-22", { status: "active", summary: "Low iron causing a low red blood cell count.", provider: RUIZ, code_system: "ICD-10", code: "D50.9" }),
    rec("m_maya", "condition", "Seasonal allergies", "2019-04-02", { status: "active", summary: "Hay fever in spring." }),
    rec("m_maya", "allergy", "Penicillin", "2009-07-10", { status: "active", summary: "Hives after amoxicillin.", detail: { reaction: "Hives", severity: "Moderate" } }),
    rec("m_maya", "immunization", "Flu vaccine", "2026-10-04", { status: "completed", provider: "CVS Pharmacy" }),
    rec("m_maya", "immunization", "COVID-19 vaccine", "2026-10-04", { status: "completed", provider: "CVS Pharmacy" }),
    rec("m_maya", "immunization", "Tdap", "2021-05-11", { status: "completed" }),
    rec("m_maya", "encounter", "Annual physical", "2026-03-18", { provider: RUIZ, summary: "Routine check-up. Iron still a little low; vitamin D low; started vitamin D." }),
    rec("m_maya", "document", "Quest lab report", "2026-11-20", {
      id: "r_maya_doc_quest",
      file_id: "f_quest_nov",
      summary: "Cholesterol panel, blood count, iron and vitamin D.",
      provider: QUEST,
    }, "pdf"),
  );

  // ---------------------------------------------------------------- Dev
  r.push(
    ...series("m_dev", "LDL cholesterol", "13457-7", "mg/dL", null, 100, [
      ["2025-02-10", 118],
      ["2026-02-16", 124],
    ], { provider: QUEST }),
    ...series("m_dev", "Triglycerides", "2571-8", "mg/dL", null, 150, [
      ["2025-02-10", 152],
      ["2026-02-16", 168],
    ], { provider: QUEST }),
    ...series("m_dev", "Glucose, fasting", "1558-6", "mg/dL", 70, 99, [
      ["2025-02-10", 98],
      ["2026-02-16", 104],
    ], { provider: QUEST }),
    ...series("m_dev", "ALT", "1742-6", "U/L", 7, 56, [
      ["2025-02-10", 31],
      ["2026-02-16", 28],
    ], { provider: QUEST }),
    ...bp("m_dev", trend("2026-05-01", 220, 10, (i) => 138 - i * 0.05 + Math.sin(i / 8) * 3), (i) => 87 - i * 0.6 + Math.sin(i) * 2),
    ...series("m_dev", "Weight", "29463-7", "kg", null, null, trend("2026-05-01", 220, 10, (i) => 83.5 - i * 0.0045), { kind: "vital" }),
    ...series("m_dev", "Resting heart rate", "40443-4", "bpm", 50, 90, trend("2026-05-01", 220, 10, (i) => 67 + Math.sin(i / 10)), { kind: "vital" }),
    rec("m_dev", "medication", "Lisinopril", "2025-11-02", {
      status: "active",
      summary: "Lowers blood pressure.",
      detail: { dose: "10 mg", frequency: "Once a day, in the morning", reason: "High blood pressure", prescriber: "Dr. Samuel Okafor" },
      code_system: "RxNorm",
      code: "314076",
    }),
    rec("m_dev", "condition", "High blood pressure", "2025-10-20", { status: "active", summary: "Stage 1 hypertension.", code_system: "ICD-10", code: "I10" }),
    rec("m_dev", "immunization", "Flu vaccine", "2026-10-04", { status: "completed", provider: "CVS Pharmacy" }),
    rec("m_dev", "encounter", "Blood pressure follow-up", "2026-06-10", { provider: "Dr. Samuel Okafor, Internal Medicine", summary: "Readings improving on lisinopril." }),
  );

  // ---------------------------------------------------------------- Anika
  r.push(
    ...series("m_anika", "Height", "8302-2", "cm", null, null, [
      ["2024-06-25", 124],
      ["2025-06-24", 129.5],
      ["2026-06-23", 134],
    ], { kind: "vital", source: "fhir" }),
    ...series("m_anika", "Weight", "29463-7", "kg", null, null, [
      ["2024-06-25", 24.5],
      ["2025-06-24", 26.8],
      ["2026-06-23", 29],
    ], { kind: "vital", source: "fhir" }),
    rec("m_anika", "lab", "Rapid strep test", "2026-11-02", { value_text: "Negative", flag: "normal", provider: "Dr. Hannah Cole, Pediatrics", summary: "No strep found." }),
    rec("m_anika", "condition", "Mild asthma", "2023-02-14", { id: "r_anika_asthma", status: "active", summary: "Wheeze with colds and in cold air.", provider: "Dr. Hannah Cole, Pediatrics" }),
    // Importers could not merge this on their own (the existing one is from the portal and
    // starts later): it waits for the person's "Same?" (detail.same_as).
    rec("m_anika", "condition", "Mild intermittent asthma", "2022-11-30", { status: "active", detail: { same_as: "r_anika_asthma", same_as_reason: "This may be the same as “Mild asthma” (since 2023-02-14)." } }, "apple_health"),
    rec("m_anika", "allergy", "Peanuts", "2020-08-02", { status: "active", summary: "Severe allergy. Carries an epinephrine auto-injector.", detail: { reaction: "Swelling of lips and hives", severity: "Severe" } }),
    rec("m_anika", "medication", "Albuterol inhaler", "2023-02-14", {
      status: "active",
      summary: "A reliever inhaler that opens the airways.",
      detail: { dose: "90 mcg per puff", frequency: "2 puffs as needed for wheeze or cough, with a spacer", reason: "Asthma" },
    }),
    rec("m_anika", "medication", "Epinephrine auto-injector", "2020-08-02", {
      status: "active",
      summary: "For a severe allergic reaction.",
      detail: { dose: "0.15 mg", frequency: "Carry at all times; use in a severe reaction, then call 911", reason: "Peanut allergy" },
    }),
    rec("m_anika", "immunization", "Flu vaccine", "2026-10-10", { status: "completed" }),
    rec("m_anika", "immunization", "MMR (second dose)", "2021-07-02", { status: "completed" }),
    rec("m_anika", "immunization", "DTaP (fifth dose)", "2021-07-02", { status: "completed" }),
    rec("m_anika", "encounter", "Asthma check", "2026-08-19", { provider: "Dr. Hannah Cole, Pediatrics", summary: "Doing well. Keep the reliever inhaler at school." }),
    rec("m_anika", "symptom", "Dry cough at night", "2026-12-05", { id: "r_anika_cough", summary: "Dry cough at night for four days. No fever. Playing as usual during the day.", source: "manual" }, "manual"),
  );

  // ---------------------------------------------------------------- Nani
  r.push(
    ...series("m_nani", "Hemoglobin A1c", "4548-4", "%", null, 5.6, [
      ["2025-06-12", 7.8],
      ["2025-12-04", 7.4],
      ["2026-06-09", 7.1],
      ["2026-11-24", 6.9],
    ], { provider: "LabCorp", idPrefix: "r_nani_a1c", summary: (v) => `Average blood sugar over about three months: ${v}%.` }),
    ...series("m_nani", "eGFR", "98979-8", "mL/min/1.73m²", 60, null, [
      ["2025-06-12", 64],
      ["2025-12-04", 61],
      ["2026-06-09", 61],
      ["2026-11-24", 58],
    ], { provider: "LabCorp", idPrefix: "r_nani_egfr", summary: () => "An estimate of how well the kidneys filter blood." }),
    ...series("m_nani", "Creatinine", "2160-0", "mg/dL", 0.5, 1.1, [
      ["2025-06-12", 0.9],
      ["2025-12-04", 1.0],
      ["2026-11-24", 1.1],
    ], { provider: "LabCorp" }),
    ...series("m_nani", "LDL cholesterol", "13457-7", "mg/dL", null, 100, [
      ["2025-06-12", 92],
      ["2026-06-09", 88],
      ["2026-11-24", 79],
    ], { provider: "LabCorp" }),
    ...series("m_nani", "Potassium", "2823-3", "mmol/L", 3.5, 5.1, [
      ["2025-12-04", 4.4],
      ["2026-11-24", 4.6],
    ], { provider: "LabCorp" }),
    ...bp("m_nani", trend("2026-04-01", 250, 10, (i) => 142 - i * 0.03 + Math.sin(i / 9) * 3), (i) => 82 + Math.sin(i / 2) * 3),
    ...series("m_nani", "Weight", "29463-7", "kg", null, null, trend("2026-04-01", 250, 14, (i) => 63.0 - i * 0.002), { kind: "vital" }),
    rec("m_nani", "medication", "Metformin", "2019-05-20", {
      status: "active",
      summary: "Helps control blood sugar.",
      detail: { dose: "500 mg", frequency: "Twice a day with meals", reason: "Type 2 diabetes", prescriber: "Dr. Priya Menon" },
      code_system: "RxNorm",
      code: "861007",
    }),
    rec("m_nani", "medication", "Amlodipine", "2021-01-12", {
      status: "active",
      summary: "Lowers blood pressure.",
      detail: { dose: "5 mg", frequency: "Once a day", reason: "High blood pressure" },
    }),
    rec("m_nani", "medication", "Atorvastatin", "2020-03-03", {
      status: "active",
      summary: "Lowers cholesterol.",
      detail: { dose: "20 mg", frequency: "Once a day, at night", reason: "Cholesterol and heart protection" },
    }),
    rec("m_nani", "medication", "Glipizide", "2019-05-20", {
      status: "stopped",
      ended_at: "2023-02-01",
      summary: "Was used for blood sugar; stopped after low sugar episodes.",
      detail: { dose: "5 mg", frequency: "Once a day" },
    }),
    rec("m_nani", "condition", "Type 2 diabetes", "2019-05-20", { status: "active", code_system: "ICD-10", code: "E11.9", provider: "Dr. Priya Menon, Endocrinology" }),
    rec("m_nani", "condition", "High blood pressure", "2021-01-12", { status: "active" }),
    rec("m_nani", "condition", "Osteoarthritis of the knees", "2018-10-01", { status: "active", summary: "Knee pain on stairs." }),
    rec("m_nani", "allergy", "Sulfa drugs", "1998-01-01", { status: "active", summary: "Rash.", detail: { reaction: "Rash", severity: "Mild" } }),
    rec("m_nani", "imaging", "Chest X-ray", "2025-11-12", {
      id: "r_nani_cxr",
      file_id: "f_cxr",
      summary: "Clear lungs. Heart a normal size. No sign of pneumonia.",
      provider: "Bay Imaging Center",
    }, "dicom"),
    rec("m_nani", "immunization", "Shingles vaccine (second dose)", "2024-04-18", { status: "completed" }),
    rec("m_nani", "immunization", "Pneumococcal vaccine", "2023-09-30", { status: "completed" }),
    rec("m_nani", "immunization", "Flu vaccine, high dose", "2026-10-04", { status: "completed" }),
    rec("m_nani", "document", "LabCorp results", "2026-11-24", { file_id: "f_labcorp", summary: "A1c, kidney panel and cholesterol.", provider: "LabCorp" }, "pdf"),
    rec("m_nani", "encounter", "Diabetes check-in", "2026-06-09", { provider: "Dr. Priya Menon, Endocrinology", summary: "A1c improving. Continue metformin. Walk after dinner." }),
  );

  // Items MEDIKA read from a document and is waiting for someone to check (import i_review).
  const review = (title: string, v: number, unit: string, low: number | null, high: number | null, code: string, reason?: string): HealthRecord =>
    rec("m_nani", "lab", title, "2026-12-01", {
      held: true,
      ...(reason ? { detail: { review_reason: reason } } : {}),
      code_system: "LOINC",
      code,
      value_num: v,
      unit,
      ref_low: low,
      ref_high: high,
      flag: flagFor(v, low, high),
      import_id: "i_review",
      file_id: "f_menon",
      confidence: 0.82,
      reviewed: false,
      provider: "Menon Endocrine Clinic",
    }, "pdf");
  r.push(
    // The reader was unsure of this one: it needs its own tick.
    review("Glucose, fasting", 132, "mg/dL", 70, 99, "1558-6", "The picture and the text read this number differently (132 or 182). Check it against the document."),
    review("Microalbumin, urine", 24, "mg/g", null, 30, "14959-1"),
    review("Vitamin B12", 318, "pg/mL", 232, 1245, "2132-9"),
  );
  // A phone photo of a clinic printout for Anika (import i_photo): the stricter picture review.
  const photo = (kind: RecordKind, title: string, extra: Partial<HealthRecord>, detail: { [k: string]: unknown }): HealthRecord =>
    rec("m_anika", kind, title, "2026-11-30", {
      held: true,
      reviewed: false,
      import_id: "i_photo",
      file_id: "f_photo",
      confidence: 0.7,
      provider: "Northside Pediatrics",
      ...extra,
      detail: { read_from: "picture", ocr: true, rotate: 0, ...detail },
    }, "image");
  r.push(
    photo("allergy", "Penicillin", { status: "active" }, { reaction: "Rash", evidence: "ALLERGIES: Penicillin (rash)" }),
    photo("lab", "Hemoglobin", { value_num: 12.1, unit: "g/dL", ref_low: 11.5, ref_high: 15.5, code: "718-7" }, { evidence: "HGB  12.1  g/dL  11.5-15.5", range_band: "Child 6-12 y", box: [0.06, 0.423, 0.88, 0.036] }),
    photo("lab", "Ferritin", { value_num: 9, unit: "ng/mL", ref_low: 15, ref_high: 150, code: "2276-4", flag: "low" }, {
      evidence: "FERRITIN 9 L ng/mL 15-150",
      range_band: "Child 6-15 y",
      review_reason: "Only one of MEDIKA's two readers saw this line. Check it against the picture.",
    }),
    photo("medication", "Amoxicillin 250 mg", { status: "stopped" }, { dose: "250 mg", evidence: "Amoxicillin 250mg TID x10d - completed" }),
  );
  // A Kaiser health summary (L13): done, with things only mentioned in notes as suggestions.
  const sugg = (kind: RecordKind, title: string, evidence: string, note_date: string, note_kind = "visit note"): HealthRecord =>
    rec("m_maya", kind, title, note_date, { held: true, reviewed: false, import_id: "i_kp", file_id: "f_kp", detail: { suggestion: true, evidence, note_date, note_kind } }, "ccda");
  r.push(
    sugg("condition", "Knee joint pain", "Right knee pain after a fall while running, worse on stairs.", "2024-03-04"),
    sugg("condition", "Seasonal allergic rhinitis", "Sneezing and itchy eyes every spring; uses cetirizine as needed.", "2025-04-18"),
    sugg("medication", "Cetirizine 10 mg", "Takes cetirizine 10 mg as needed for allergies.", "2025-04-18"),
    // Never shown: only the document's own title.
    sugg("condition", "Patient Health Summary", "", "2026-12-08"),
  );
  // A structured file waiting for review (QA): 20 copies of one item and 3 different ones.
  const dup = (title: string, n: number): HealthRecord =>
    rec("m_maya", "condition", title, "2026-11-0" + ((n % 9) + 1), { held: true, reviewed: false, import_id: "i_dup", file_id: "f_dup", detail: {} }, "ccda");
  for (let n = 0; n < 20; n++) r.push(dup("Iron deficiency anemia", n));
  r.push(dup("Vitamin D deficiency", 1), dup("Seasonal allergies", 2), dup("Low back pain", 3));
  return r;
}

export function makeVisits(): Visit[] {
  return [
    {
      id: "v_nani",
      member_id: "m_nani",
      title: "Diabetes check-in",
      clinician: "Dr. Priya Menon",
      visit_date: "2026-12-18",
      reason: "Review the A1c and the kidney number.",
      brief_md: null,
      after_notes: null,
      created_at: "2026-11-25T10:00:00Z",
      updated_at: "2026-11-25T10:00:00Z",
      questions: ["Is the drop in eGFR to 58 something to watch, or expected at 72?", "Should metformin change if the kidney number keeps falling?"],
    },
    {
      id: "v_anika",
      member_id: "m_anika",
      title: "Asthma review",
      clinician: "Dr. Hannah Cole",
      visit_date: "2027-01-12",
      reason: "Winter cough and whether she needs a preventer inhaler.",
      brief_md: null,
      after_notes: null,
      questions: [],
      created_at: "2026-12-01T10:00:00Z",
      updated_at: "2026-12-01T10:00:00Z",
    },
    {
      id: "v_maya",
      member_id: "m_maya",
      title: "Annual physical",
      clinician: "Dr. Elena Ruiz",
      visit_date: "2026-03-18",
      reason: "Yearly check-up; iron follow-up.",
      brief_md:
        "## Maya Shah, 37\n\n**Visit:** Annual physical with Dr. Elena Ruiz, March 18, 2026\n\n### Why we are here\nYearly check-up and a follow-up on low iron.\n\n### Since last time\n- Started ferrous sulfate 325 mg daily in September 2025.\n- Hemoglobin 11.4 g/dL in September (usual 12 to 15.5).\n\n### Questions\n- Is the iron working, and how long should I take it?\n- Should I have my vitamin D checked?",
      after_notes: "Iron improving but still a little low. Vitamin D 21, start 2,000 IU a day. Recheck both in the fall.",
      questions: ["Is the iron working, and how long should I take it?"],
      created_at: "2026-03-10T10:00:00Z",
      updated_at: "2026-03-18T18:00:00Z",
    },
  ];
}

/** A portal health-summary zip (IHE XDM) holding 37 summaries with the same title: one drop,
 *  one row on Add a record (owner feedback). The first summary adds most; the others add a
 *  vaccine or a visit each; one has a page to check; one item was in MEDIKA before the drop. */
export function makeSummaryZip(): Import[] {
  return Array.from({ length: 37 }, (_, n) => {
    const k = n + 1;
    const counts: { [k: string]: number } = k === 1 ? { conditions: 2, immunizations: 1, visits: 1, notes: 5, labs: 140, documents: 1 } : { immunizations: 1, ...(k <= 12 ? { visits: 1 } : {}) };
    return {
      id: `i_xdm_${String(k).padStart(2, "0")}`,
      member_id: "m_maya",
      source: "ccda",
      label: "Health summary",
      status: k === 5 ? "needs_review" : "done",
      progress: 1,
      message: k === 5 ? "Read 1 note. Waiting for you to check it." : null,
      needs: k === 5 ? "review" : null,
      counts,
      already_had: k === 2 ? { conditions: 1 } : {},
      source_org: "Riverbend Health",
      batch_id: "b_xdm",
      origin: "HealthSummary_Mar_14_2026.zip",
      file_id: `f_xdm_${k}`,
      created_at: `2026-12-08T09:${String(Math.min(59, k)).padStart(2, "0")}:00Z`,
      finished_at: `2026-12-08T10:00:00Z`,
    } as Import;
  });
}

export function makeImports(): Import[] {
  return [
    ...makeSummaryZip(),
    {
      id: "i_kp",
      member_id: "m_maya",
      source: "ccda",
      label: "Patient Health Summary",
      status: "done",
      progress: 1,
      message: "Added 2 conditions, 37 vaccines and 12 visits.",
      counts: { conditions: 2, immunizations: 37, visits: 12, suggestions: 3 },
      already_had: {},
      file_id: "f_kp",
      origin: null,
      created_at: "2026-12-08T11:00:00Z",
      finished_at: "2026-12-08T11:01:00Z",
    } as Import,
    {
      id: "i_dup",
      member_id: "m_maya",
      source: "ccda",
      label: "Visit summaries.xml",
      status: "needs_review",
      progress: 1,
      message: "Read 23 conditions. Waiting for you to check them.",
      needs: "review",
      counts: {},
      already_had: {},
      file_id: "f_dup",
      created_at: "2026-12-08T10:30:00Z",
      finished_at: "2026-12-08T10:31:00Z",
    },
    {
      id: "i_review",
      member_id: "m_nani",
      source: "pdf",
      label: "Menon Endocrine Clinic, results.pdf",
      status: "needs_review",
      progress: 1,
      message: "3 results to check",
      needs: "review",
      counts: { labs: 3 },
      already_had: {},
      file_id: "f_menon",
      created_at: "2026-12-06T16:02:00Z",
      finished_at: "2026-12-06T16:03:10Z",
    },
    {
      id: "i_photo",
      member_id: "m_anika",
      source: "image",
      label: "Photo of a clinic printout",
      status: "needs_review",
      progress: 1,
      message: "Read 4 items from the photo. Waiting for you to check them.",
      needs: "review",
      counts: {},
      already_had: {},
      file_id: "f_photo",
      created_at: "2026-12-07T18:20:00Z",
      finished_at: "2026-12-07T18:21:00Z",
    },
    {
      id: "i_apple",
      member_id: "m_maya",
      source: "apple_health",
      label: "Apple Health export",
      status: "done",
      progress: 1,
      message: null,
      counts: { measurements: 1284, results: 12, vaccines: 3 },
      already_had: {},
      created_at: "2026-11-28T20:14:00Z",
      finished_at: "2026-11-28T20:16:41Z",
    },
    {
      id: "i_quest",
      member_id: "m_maya",
      source: "pdf",
      label: "Quest lab report, November.pdf",
      status: "done",
      progress: 1,
      message: null,
      counts: { results: 14 },
      already_had: {},
      file_id: "f_quest_nov",
      created_at: "2026-11-21T08:40:00Z",
      finished_at: "2026-11-21T08:41:02Z",
    },
    {
      // A file that names someone else than the person it was filed for: the gentle caution.
      id: "i_portal",
      member_id: "m_maya",
      source: "ccda",
      label: "Visit summary, Northside Clinic",
      status: "done",
      progress: 1,
      message: "Added 6 results. 2 were already in MEDIKA. This file names Anita Rao. If that is not Maya Shah, you can move these records to the right person.",
      counts: { results: 6 },
      already_had: { results: 2 },
      patient: { name: "Anita Rao" } as Import["patient"],
      created_at: "2026-12-07T09:10:00Z",
      finished_at: "2026-12-07T09:10:20Z",
    },
  ];
}

export function makeSettings(): Settings {
  return { emergency_number: "120", country: "CN", appearance: "system", second_look: true, keep_loaded_minutes: 30, profile_lock_minutes: 5, doctor_model: null, units: "metric", use_document_reader: false };
}

// The 64 GB tier after L10: Q8 by default, the Q4 build as the optional lighter fallback,
// full precision offered but never recommended. Labels and notes stand in for the server's.
export function makeModels(ready: boolean): Extra[] {
  return [
    { role: "doctor", id: "medgemma-2-26b-q4_k_m", name: "MedGemma 2 26B (Q4_K_M)", label: "Lighter version", note: "MEDIKA switches to it when memory is tight. Takes about 17 GB of disk space.", size_gb: 16.4, state: "missing", progress: 0, message: null, recommended: false, optional_followup: true, skipped: false },
    { role: "doctor", id: "medgemma-2-26b-q8_0", name: "MedGemma 2 26B (Q8_0)", label: "Recommended", note: "The best fit for this Mac. Takes about 28 GB of disk space.", size_gb: 27.7, state: ready ? "ready" : "missing", progress: 0, message: null, recommended: true, optional_followup: false, skipped: false },
    { role: "doctor", id: "medgemma-2-26b-bf16", name: "MedGemma 2 26B (BF16)", label: "Full precision", note: "Needs almost all of a 64 GB Mac's memory. No more accurate in our tests.", size_gb: 51.7, state: "missing", progress: 0, message: null, recommended: false, optional_followup: false, skipped: false },
    { role: "doctor", id: "medgemma-2-e4b-q4_k_m", name: "MedGemma 2 E4B (Q4_K_M)", label: "Small", note: "For Macs with less than 24 GB. Takes about 6 GB of disk space.", size_gb: 6.2, state: "missing", progress: 0, message: null, recommended: false, optional_followup: false, skipped: false },
    { role: "clerk", id: "qwen4-35b-a3b-q4_k_m", name: "Qwen4 35B-A3B (Q4_K_M)", label: "Separate document reader", note: "Reads scanned documents instead of the main helper. No more accurate in our tests, and takes 33 GB.", size_gb: 33.5, state: "missing", progress: 0, message: null, recommended: false, optional_followup: false, skipped: false },
  ];
}

// ---------------------------------------------------------------- saved conversations

const CHOL_ANSWER = `Yes, it is moving the right way, and steadily.

## What your records show

- Your LDL cholesterol has come down at every check: 162 in March 2024 [[record:r_maya_ldl_1]], 141 in 2025 [[record:r_maya_ldl_2]], 131 in March 2026 [[record:r_maya_ldl_3]] and **118 mg/dL** in November [[record:r_maya_ldl_4]].
- That is 44 points lower in under three years. It is still above the usual target of under 100.
- Your HDL, the protective kind, has risen from 58 to 64.

## What it could mean

The changes you have made are working. For most adults without heart disease or diabetes, an LDL between 100 and 129 is called "near optimal", so you are close [[ref:medlineplus:ldl]].

Whether to aim lower, and whether you need medicine at all, depends on your overall risk: blood pressure, family history and smoking. That is a good conversation to have with Dr. Ruiz at your next physical.`;

const COUGH_ANSWER = `I am sorry Anika is coughing at night; that is tiring for everyone.

## What your records show

- Anika has **mild asthma** [[record:r_anika_asthma]] and a reliever inhaler, albuterol, to use as needed.
- Her strep test on November 2 was negative.
- You noted a dry cough at night for four days, no fever, and normal play during the day [[record:r_anika_cough]].

## What it could mean

A night-time cough in a child with asthma is often the asthma itself, especially after a cold or in colder air. A lingering cough after a cold is also very common and settles on its own within two or three weeks.

Because she has asthma, it is worth checking how often she needs her reliever. Needing it more than twice a week is a sign her asthma needs a review.`;

export function makeConversations(): { conversation: Conversation; messages: Message[] }[] {
  return [
    {
      conversation: { id: "c_chol", member_id: "m_maya", title: "Is my cholesterol getting better?", created_at: "2026-12-02T19:20:00Z", updated_at: "2026-12-02T19:21:00Z" },
      messages: [
        { id: "msg1", conversation_id: "c_chol", role: "user", import_ids: [], content: "Is my cholesterol getting better?", attachments: [], sources: [], created_at: "2026-12-02T19:20:00Z" },
        {
          id: "msg2",
          conversation_id: "c_chol",
          role: "assistant", import_ids: [],
          content: CHOL_ANSWER,
          attachments: [],
          sources: [
            { record_id: "r_maya_ldl_1", label: "LDL cholesterol", kind: "lab", date: "2024-03-14" },
            { record_id: "r_maya_ldl_2", label: "LDL cholesterol", kind: "lab", date: "2025-03-20" },
            { record_id: "r_maya_ldl_3", label: "LDL cholesterol", kind: "lab", date: "2026-03-18" },
            { record_id: "r_maya_ldl_4", label: "LDL cholesterol", kind: "lab", date: "2026-11-20" },
            { reference_id: "medlineplus:ldl", label: "LDL: the \"bad\" cholesterol", kind: "reference" },
          ],
          summary: {
            kind: "result",
            care: "routine",
            care_reason: "Nothing urgent. Bring it up at your next check-up.",
            possibilities: [],
            at_home: ["Keep up the changes you have made to food and activity.", "Recheck in about a year, or as Dr. Ruiz suggests."],
            watch_for: [],
            ask_the_doctor: ["What LDL should I aim for, given my overall risk?", "Do I need anything besides diet and exercise?"],
          },
          second_look: { verdict: "ok", note: null },
          created_at: "2026-12-02T19:21:00Z",
        },
      ],
    },
    {
      conversation: { id: "c_cough", member_id: "m_anika", title: "Anika's night-time cough", created_at: "2026-12-05T21:02:00Z", updated_at: "2026-12-05T21:03:00Z" },
      messages: [
        { id: "msg3", conversation_id: "c_cough", role: "user", import_ids: [], content: "Anika has had a dry cough at night for four days. No fever. Should I worry?", attachments: [], sources: [], created_at: "2026-12-05T21:02:00Z" },
        {
          id: "msg4",
          conversation_id: "c_cough",
          role: "assistant", import_ids: [],
          content: COUGH_ANSWER,
          attachments: [],
          sources: [
            { record_id: "r_anika_asthma", label: "Mild asthma", kind: "condition", date: "2023-02-14" },
            { record_id: "r_anika_cough", label: "Dry cough at night", kind: "symptom", date: "2026-12-05" },
          ],
          summary: {
            kind: "symptom",
            care: "this_week",
            care_reason: "She is well in the day, but a cough with asthma is worth a call to her doctor if it keeps up.",
            possibilities: [
              { name: "Asthma flaring at night", why_it_fits: "She has asthma, and the cough is worse at night and dry.", why_it_may_not: "No wheeze has been noticed.", common: true },
              { name: "Cough after a cold", why_it_fits: "Very common in winter; often lasts two to three weeks.", why_it_may_not: "No cold was mentioned before the cough began.", common: true },
              { name: "Postnasal drip", why_it_fits: "Mucus running down the throat when lying down causes night cough.", why_it_may_not: "No runny or blocked nose noted.", common: true },
            ],
            at_home: ["Try two puffs of her reliever with the spacer at bedtime and note whether it helps.", "Keep her bedroom free of smoke and strong smells.", "A warm drink with honey before bed can ease the cough."],
            watch_for: ["Fast breathing, or the skin pulling in between the ribs", "Needing the reliever more than every four hours", "Fever over 102°F (38.9°C) or a cough that lasts beyond three weeks"],
            ask_the_doctor: ["Does she need a daily preventer inhaler for the winter?", "Should we have an asthma action plan for school?"],
          },
          second_look: { verdict: "recheck", note: "The answer says no wheeze has been noticed. Your records do not say either way, so it is worth listening for one tonight." },
          created_at: "2026-12-05T21:03:00Z",
        },
      ],
    },
    {
      conversation: { id: "c_egfr", member_id: "m_nani", title: "What does eGFR mean?", created_at: "2026-11-26T11:00:00Z", updated_at: "2026-11-26T11:01:00Z" },
      messages: [
        { id: "msg5", conversation_id: "c_egfr", role: "user", import_ids: [], content: "What does eGFR mean? Mom's went down to 58.", attachments: [], sources: [], created_at: "2026-11-26T11:00:00Z" },
        {
          id: "msg6",
          conversation_id: "c_egfr",
          role: "assistant", import_ids: [],
          content:
            "## What your records show\n\n- Nani's eGFR was 64 in June 2025, 61 twice, and **58** on November 24 [[record:r_nani_egfr_4]].\n- Her creatinine is 1.1, at the top of the usual range.\n\n## What it could mean\n\neGFR estimates how well the kidneys filter blood [[ref:medlineplus:egfr]]. Above 60 is usual; between 45 and 59 is a mild decrease. It falls gently with age, and diabetes and blood pressure can speed that up. One reading is not a trend, so doctors usually recheck in a few months.",
          attachments: [],
          sources: [
            { record_id: "r_nani_egfr_4", label: "eGFR", kind: "lab", date: "2026-11-24" },
            { reference_id: "medlineplus:egfr", label: "Glomerular filtration rate", kind: "reference" },
          ],
          summary: null,
          second_look: { verdict: "ok" },
          created_at: "2026-11-26T11:01:00Z",
        },
      ],
    },
  ];
}

export const REFERENCES: { [id: string]: { title: string; summary_md: string } } = {
  "medlineplus:ldl": {
    title: "LDL: the \"bad\" cholesterol",
    summary_md:
      "LDL stands for low-density lipoprotein. It carries cholesterol to the body's cells. Too much of it can build up in the walls of the arteries and narrow them over time.\n\n- **Under 100 mg/dL** is optimal for most people.\n- **100 to 129** is near optimal.\n- **130 to 159** is borderline high.\n\nFood, activity, weight and family history all play a part. Some people also need medicine; that depends on their overall risk.",
  },
  "medlineplus:egfr": {
    title: "Glomerular filtration rate",
    summary_md:
      "The glomerular filtration rate (GFR) shows how well the kidneys filter waste from the blood. The lab estimates it (eGFR) from a blood test for creatinine, with age and sex.\n\n- **60 or above** is in the usual range.\n- **45 to 59** is a mild to moderate decrease.\n- **Under 15** may mean kidney failure.\n\nA single result can vary; doctors look at the trend over months.",
  },
  "medlineplus:asthma-children": {
    title: "Asthma in children",
    summary_md: "Asthma causes the airways to swell and narrow. In children, a cough at night can be the only sign. Reliever inhalers open the airways quickly; preventer inhalers calm the swelling over time.",
  },
};

export const SUGGESTIONS: { [memberId: string]: { text: string; kind: "result" | "medicine" | "visit" | "general"; record_id?: string }[] } = {
  m_maya: [
    { text: "Is my cholesterol getting better?", kind: "result", record_id: "r_maya_ldl_4" },
    { text: "My iron was low. Is it back to normal now?", kind: "result" },
    { text: "Can I take ferrous sulfate and vitamin D together?", kind: "medicine" },
    { text: "What should I ask at my next physical?", kind: "general" },
  ],
  m_dev: [
    { text: "Is Dev's blood pressure improving on lisinopril?", kind: "result" },
    { text: "What does a fasting glucose of 104 mean?", kind: "result" },
    { text: "What are common side effects of lisinopril?", kind: "medicine" },
  ],
  m_anika: [
    { text: "Anika has a cough at night. Should I worry?", kind: "general" },
    { text: "When should she use her reliever inhaler?", kind: "medicine" },
    { text: "What should the school know about her peanut allergy?", kind: "general" },
  ],
  m_nani: [
    { text: "What does Nani's eGFR of 58 mean?", kind: "result" },
    { text: "Is her A1c going in the right direction?", kind: "result" },
    { text: "Prepare for her visit with Dr. Menon on December 18", kind: "visit" },
  ],
};
