// Chinese-friendly data export. Pulls the selected member's records and
// produces (1) a UTF-8 CSV with Chinese column headings and (2) a plain-text
// summary grouped by record kind. Both are saved locally by the caller.

import { api } from "../api/client";
import type { HealthRecord, Member, RecordKind } from "../api/types";
import { translate } from "./i18n";

const KIND_CN: Record<RecordKind, string> = {
  lab: "检验结果",
  vital: "测量数据",
  medication: "药品",
  condition: "病症",
  allergy: "过敏",
  immunization: "疫苗",
  procedure: "处置",
  encounter: "就诊",
  document: "文档",
  imaging: "影像",
  note: "笔记",
  symptom: "症状",
};

const FLAG_CN: Record<string, string> = {
  normal: "正常",
  high: "偏高",
  low: "偏低",
  discuss: "需讨论",
  urgent: "紧急",
};

function csvCell(v: unknown): string {
  if (v === null || v === undefined || v === "") return "";
  const s = String(v);
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

/** Fetch every record for a member (up to a generous cap) in pages. */
export async function fetchAllRecords(memberId: string | null, kinds?: RecordKind[]): Promise<HealthRecord[]> {
  const out: HealthRecord[] = [];
  let cursor: string | null | undefined = null;
  for (let i = 0; i < 200; i++) {
    const page = await api.records({
      member_id: memberId,
      kind: kinds,
      limit: 200,
      cursor: cursor ?? undefined,
    });
    out.push(...page.items);
    cursor = page.next_cursor;
    if (!cursor) break;
  }
  return out;
}

/** Simplified-Chinese CSV with a UTF-8 BOM so Excel opens it correctly. */
export function toChineseCsv(records: HealthRecord[]): string {
  const header = ["类型", "名称", "日期", "数值", "文字结果", "单位", "参考下限", "参考上限", "范围说明", "标记", "机构/来源", "备注"];
  const rows: (string | number)[][] = [header];
  for (const r of records) {
    rows.push([
      KIND_CN[r.kind] ?? translate(r.kind),
      r.display_name || r.title || "",
      (r.occurred_at ?? "").slice(0, 10),
      r.value_num ?? "",
      r.value_text ?? "",
      r.display_unit || r.unit || "",
      r.ref_low ?? "",
      r.ref_high ?? "",
      r.ref_text ?? "",
      r.flag ? (FLAG_CN[r.flag] ?? translate(r.flag)) : "",
      r.provider || "",
      r.summary ?? "",
    ]);
  }
  const body = rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
  return "\uFEFF" + body; // BOM for Excel / Numbers
}

/** Plain-text summary grouped by record kind. */
export function toChineseSummary(records: HealthRecord[], member: Member | undefined): string {
  const name = member?.name ?? "未指定成员";
  const lines: string[] = [];
  lines.push(`MEDIKA 健康记录摘要`);
  lines.push(`成员：${name}`);
  lines.push(`导出时间：${new Date().toLocaleString("zh-CN")}`);
  lines.push(`记录总数：${records.length}`);
  lines.push("");
  lines.push("说明：本文件仅供参考，不构成医疗诊断。请核对原始报告，并与医生讨论相关决定。");
  lines.push("────────────────────────────");

  const byKind = new Map<RecordKind, HealthRecord[]>();
  for (const r of records) {
    const list = byKind.get(r.kind) ?? [];
    list.push(r);
    byKind.set(r.kind, list);
  }
  for (const [kind, list] of byKind) {
    lines.push("");
    lines.push(`【${KIND_CN[kind] ?? kind}】共 ${list.length} 条`);
    for (const r of list.slice(0, 200)) {
      const date = (r.occurred_at ?? "").slice(0, 10) || "日期未知";
      const value = r.value_num ?? r.value_text ?? "";
      const unit = r.display_unit || r.unit || "";
      const flag = r.flag ? `（${FLAG_CN[r.flag] ?? r.flag}）` : "";
      const main = `${r.display_name || r.title || "未命名"}${value !== "" ? `：${value}${unit}` : ""}${flag}`;
      lines.push(`  • ${date}  ${main}`);
      if (r.summary) lines.push(`      ${r.summary}`);
    }
    if (list.length > 200) lines.push(`  … 另有 ${list.length - 200} 条，请见 CSV 文件。`);
  }
  return lines.join("\n");
}

export function saveTextFile(text: string, filename: string, mime = "text/plain;charset=utf-8"): void {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
