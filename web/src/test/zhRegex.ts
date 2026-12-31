// Legacy tests match English UI copy with regular expressions. Map those
// patterns to their Chinese equivalents so the assertions keep working after
// the interface itself became natively Chinese.
const MAP: Record<string, string> = {
  multiple: "多个",
  limits: "限制",
  "at least 2 digits": "至少有 2 位数字",
  Fix: "修正",
  Tick: "勾选",
  Keep: "保留",
  "Keep all": "全部保留",
  "^Keep all": "^全部保留",
  "^Keep the rest": "^保留其余项",
  "^Keep": "^保留",
  "Search the full label on DailyMed": "在 DailyMed 搜索完整说明书",
  "Dose:\\s*500 mg\\s*→\\s*to\\s*1000 mg": "剂量：500 mg → 1000 mg",
  "Get MEDIKA ready \\(28 GB\\)": "准备 MEDIKA（28 GB）",
  "at most 15 digits": "最多输入 15 位数字",
  "digits only": "只能是数字",
};

export function zhRegExp(re: RegExp): RegExp | null {
  const source = MAP[re.source];
  return source ? new RegExp(source, re.flags) : null;
}
