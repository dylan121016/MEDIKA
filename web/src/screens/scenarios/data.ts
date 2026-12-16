// 健康场景的共享数据工具。
// 场景页直接写中文，指标/药物的中文名在这里做确定性映射，不依赖 i18n 的 DOM 时序。
// 所有视图都从真实记录派生，不编造医学结论。

import type { HealthRecord, LabPoint, Member } from "../../api/types";
import { ageParts, isDiscuss } from "../../lib/format";

/** 常见指标的确定性中文名。未在表中的名称原样显示，交由 i18n 兜底。 */
export const ZH_NAMES: Record<string, string> = {
  // 化验
  "LDL cholesterol": "低密度脂蛋白胆固醇（LDL-C）",
  "HDL cholesterol": "高密度脂蛋白胆固醇（HDL-C）",
  "Total cholesterol": "总胆固醇",
  "Triglycerides": "甘油三酯",
  "Hemoglobin A1c": "糖化血红蛋白（HbA1c）",
  "Glucose, fasting": "空腹血糖",
  "Glucose": "血糖",
  "Hemoglobin": "血红蛋白",
  "Ferritin": "铁蛋白",
  "Vitamin D": "维生素 D",
  "TSH": "促甲状腺激素（TSH）",
  "eGFR": "估算肾小球滤过率（eGFR）",
  "Creatinine": "肌酐",
  "Potassium": "血钾",
  "ALT": "谷丙转氨酶（ALT）",
  "Urine nitrite": "尿亚硝酸盐",
  "Rapid strep test": "快速链球菌检测",
  // 日常测量
  "Blood pressure": "血压",
  "Weight": "体重",
  "Height": "身高",
  "Resting heart rate": "静息心率",
  "Sleep": "睡眠时长",
  "Steps": "每日步数",
  // 药物
  "Ferrous sulfate": "硫酸亚铁",
  "Vitamin D3": "维生素 D3",
  "Cetirizine": "西替利嗪",
  "Lisinopril": "赖诺普利",
  "Metformin": "二甲双胍",
  "Amlodipine": "氨氯地平",
  "Atorvastatin": "阿托伐他汀",
  "Glipizide": "格列吡嗪",
  "Albuterol inhaler": "沙丁胺醇吸入剂",
  "Epinephrine auto-injector": "肾上腺素自动注射笔",
  // 疫苗
  "Flu vaccine": "流感疫苗",
  "Flu vaccine, high dose": "流感疫苗（高剂量）",
  "COVID-19 vaccine": "新冠疫苗",
  "Tdap": "百白破加强针",
  "MMR (second dose)": "麻腮风疫苗（第二剂）",
  "DTaP (fifth dose)": "百白破疫苗（第五剂）",
  "Shingles vaccine (second dose)": "带状疱疹疫苗（第二剂）",
  "Pneumococcal vaccine": "肺炎球菌疫苗",
  // 病症
  "Iron deficiency anemia": "缺铁性贫血",
  "Seasonal allergies": "季节性过敏",
  "High blood pressure": "高血压",
  "Type 2 diabetes": "2 型糖尿病",
  "Mild asthma": "轻度哮喘",
  "Mild intermittent asthma": "间歇性轻度哮喘",
  "Osteoarthritis of the knees": "膝骨关节炎",
  "Penicillin": "青霉素",
  "Peanuts": "花生",
  "Sulfa drugs": "磺胺类药物",
};

export function zhName(title: string | null | undefined): string {
  if (!title) return "";
  return ZH_NAMES[title] ?? title;
}

export function recordName(r: HealthRecord): string {
  return zhName(r.display_name || r.title);
}

/** 从记录里抽出某个名称的数值序列，按日期升序，供趋势图使用。 */
export function seriesFor(records: HealthRecord[], title: string): LabPoint[] {
  return records
    .filter((r) => (r.display_name || r.title) === title && r.value_num != null && r.occurred_at)
    .map((r) => ({
      date: r.occurred_at!,
      value: r.value_num ?? null,
      value2: (r.detail?.diastolic as number | undefined) ?? (r.detail?.value2 as number | undefined) ?? null,
      ref_low: r.ref_low,
      ref_high: r.ref_high,
      flag: r.flag,
      record_id: r.id,
    }))
    .sort((a, b) => a.date.localeCompare(b.date));
}

/** 把某个成员的记录按名称去重，取最新一条。 */
export function latestByTitle(records: HealthRecord[], title: string): HealthRecord | undefined {
  return records
    .filter((r) => (r.display_name || r.title) === title)
    .sort((a, b) => (b.occurred_at ?? b.created_at).localeCompare(a.occurred_at ?? a.created_at))[0];
}

export function ofKind(records: HealthRecord[], memberId: string, kind: HealthRecord["kind"]): HealthRecord[] {
  return records
    .filter((r) => r.member_id === memberId && r.kind === kind)
    .sort((a, b) => (b.occurred_at ?? b.created_at).localeCompare(a.occurred_at ?? a.created_at));
}

export function needsAttention(records: HealthRecord[], memberId: string): HealthRecord[] {
  return records.filter((r) => r.member_id === memberId && isDiscuss(r.flag));
}

/** 记录值是否落在参考范围内（没有参考范围时返回 null，表示无法判断）。 */
export function inRange(r: HealthRecord): boolean | null {
  if (r.value_num == null) return null;
  if (r.flag) return !isDiscuss(r.flag);
  if (r.ref_low != null && r.value_num < r.ref_low) return false;
  if (r.ref_high != null && r.value_num > r.ref_high) return false;
  return r.ref_low != null || r.ref_high != null ? true : null;
}

export function yearsOld(m: Member): number | null {
  return ageParts(m.birth_date)?.years ?? null;
}

/** 有明确慢性病诊断的成员。用于慢病随访场景的自动识别。 */
const CHRONIC_HINT = /diabet|blood pressure|hypertension|anemia|asthma|osteoarthritis|thyroid|肾病|糖尿病|高血压|贫血|哮喘/i;

export function chronicOf(records: HealthRecord[], memberId: string): HealthRecord[] {
  return ofKind(records, memberId, "condition").filter((r) => CHRONIC_HINT.test(r.title));
}

export function chronicMembers(members: Member[], records: HealthRecord[]): Member[] {
  return members.filter((m) => chronicOf(records, m.id).length > 0);
}

export function childMembers(members: Member[]): Member[] {
  return members.filter((m) => {
    const age = yearsOld(m);
    return age != null && age < 18;
  });
}

export function elderMembers(members: Member[]): Member[] {
  return members.filter((m) => {
    const age = yearsOld(m);
    return age != null && age >= 60;
  });
}

/** 有化验结果的成员。用于体检解读场景的自动识别。 */
export function labMembers(members: Member[], records: HealthRecord[]): Member[] {
  return members.filter((m) => records.some((r) => r.member_id === m.id && r.kind === "lab" && r.value_num != null));
}

/** 趋势的中文方向描述：只陈述数值变化，不作好坏判断。 */
export function trendWord(points: LabPoint[]): string {
  const vals = points.filter((p) => p.value != null).map((p) => p.value as number);
  if (vals.length < 2) return "数据较少";
  const first = vals[0]!;
  const last = vals[vals.length - 1]!;
  const diff = last - first;
  const scale = Math.max(Math.abs(first), 1);
  if (Math.abs(diff) / scale < 0.02) return "总体平稳";
  return diff > 0 ? "较前上升" : "较前下降";
}
