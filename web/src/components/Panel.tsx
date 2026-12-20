// The side panel that opens from any source chip or record row, and the document viewer.

import { useEffect, useState } from "react";
import { api, previewUrl } from "../api/client";
import type { HealthRecord, RecordCreate } from "../api/types";
import { useApp } from "../app/state";
import { KIND_WORDS, firstName, flagWords, frequencyWords, present, isDiscuss, longDate, possessive, rangeText, recordValue } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { askHaven, navigate } from "../lib/router";
import { evidenceLine, sourcePage } from "../lib/page";
import { ReferenceView } from "./ReferenceView";
import { DocumentViewer } from "./DocumentViewer";
export { DocumentViewer } from "./DocumentViewer";
import { labTitle } from "../lib/labels";
import { Avatar } from "./Avatar";
import { RangeBar } from "./Charts";
import { Icon, KIND_ICON } from "./Icon";
import { Button, ErrorNote, Loading, Select, Sheet } from "./ui";

const SOURCE_WORDS: { [k: string]: string } = {
  apple_health: "Apple 健康",
  fhir: "患者门户",
  ccda: "患者门户",
  pdf: "PDF",
  image: "照片",
  dicom: "Scan",
  text: "笔记",
  manual: "在 MEDIKA 中输入",
};

export function sourceWords(source: string): string {
  return SOURCE_WORDS[source] ?? "File";
}

// Internal working fields, shown elsewhere in plain words or not at all.
const DETAIL_SKIP = new Set([
  "raw", "fhir", "id", "source_id", "history", "updates", "changes", "evidence", "review_reason", "read_from", "ocr", "rotate", "draft",
  "second_look", "box", "page", "source_page", "possible_conditions", "family_history", "ruled_out", "range_band", "range_label", "printed_date", "date_guess",
  "picture", "certainty", "change", "reactions", "diastolic", "value2",
]);

function humanKey(k: string): string {
  if (k === "fhir_status") return "来源状态";
  const s = k.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function DetailList({ detail }: { detail: { [k: string]: unknown } }) {
  const rows = Object.entries(detail).filter(
    ([k, v]) => !DETAIL_SKIP.has(k) && (typeof v === "string" ? present(v) !== null : typeof v === "number" || typeof v === "boolean"),
  );
  if (!rows.length) return null;
  return (
    <dl className="kv">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{humanKey(k)}</dt>
          <dd>{typeof v === "boolean" ? (v ? "是" : "No") : k === "frequency" ? frequencyWords(String(v)) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function RecordView({ record, onOpenFile }: { record: HealthRecord; onOpenFile: (id: string, name: string) => void }) {
  const { memberById, status } = useApp();
  const member = memberById(record.member_id);
  const value = recordValue(record);
  const discuss = isDiscuss(record.flag);
  const page = record.source === "pdf" ? sourcePage(record) : null;
  const evidence = record.file_id ? evidenceLine(record) : "";
  const readByHaven = record.confidence != null && record.confidence < 1 && !record.reviewed;
  return (
    <div className="record-view">
      <div className="record-view-meta">
        <span className="tag">
          <Icon name={KIND_ICON[record.kind] ?? "document"} size={13} />
          {KIND_WORDS[record.kind].one}
        </span>
        {member ? (
          <span className="record-view-who">
            <Avatar member={member} size={20} />
            {member.name}
          </span>
        ) : null}
        {record.occurred_at ? <span className="soft">{longDate(record.occurred_at)}</span> : null}
      </div>

      {value ? (
        <div className={`record-view-value${discuss ? " is-discuss" : ""}`}>
          <span className="num big-value">{value}</span>
          {record.flag ? <span className="flag-words">{flagWords(record.flag)}</span> : null}
        </div>
      ) : null}
      {record.value_num != null && (record.ref_low != null || record.ref_high != null) ? (
        <div className="record-view-range">
          <RangeBar value={record.value_num} low={record.ref_low} high={record.ref_high} flag={record.flag} unit={record.unit} showLabels />
          <p className="soft small">Usual range {rangeText(record.ref_low, record.ref_high, record.unit)}</p>
        </div>
      ) : record.ref_text ? (
        <p className="soft small">Usual range: {record.ref_text}</p>
      ) : null}

      {record.summary ? <p className="record-view-summary">{record.summary}</p> : null}
      {historyLines(record.detail).map((line) => (
        <p key={line} className="soft small record-view-history">{line}</p>
      ))}
      {documentNotes(record.detail).map((line) => (
        <p key={line} className="soft small record-view-possible">{line}</p>
      ))}
      {evidence ? (
        <figure className="record-evidence">
          <figcaption>MEDIKA 读取的文字{page ? ` · 第 ${page} 页` : ""}</figcaption>
          <blockquote>{evidence}</blockquote>
        </figure>
      ) : null}
      <DetailList detail={record.detail} />

      {readByHaven ? (
        <p className="read-by-haven">
          <Icon name="info" size={16} />
          这是 MEDIKA 从文档中识别出来的。请先与原件核对，再据此判断。
        </p>
      ) : null}

      <dl className="kv kv-quiet">
        {record.provider ? (
          <div>
            <dt>来源</dt>
            <dd>{record.provider}</dd>
          </div>
        ) : null}
        <div>
          <dt>来源</dt>
          <dd>{record.detail.hl7_line != null || record.detail.format === "hl7" ? "HL7 化验报告" :
            record.detail.csv_row != null || record.detail.format === "csv" ? "化验表格" : sourceWords(record.source)}</dd>
        </div>
        {record.status && record.status !== "unknown" ? (
          <div>
            <dt>状态</dt>
            <dd>{humanKey(record.status)}</dd>
          </div>
        ) : null}
      </dl>

      {record.held ? (
        // The page attached in chat, or anything still waiting for review: open its review.
        <p className="read-by-haven">
          <Icon name="info" size={16} />
          <span>
            尚未加入记录：MEDIKA 已读取此内容，正在等待你核对其读取结果。{" "}
            {record.import_id ? (
              <a href={`#/add/review/${record.import_id}`} className="link-quiet">
                核对 MEDIKA 读取的内容
              </a>
            ) : null}
          </span>
        </p>
      ) : null}
      <div className="record-view-actions">
        {record.file_id ? (
          <Button icon="document" onClick={() => onOpenFile(record.file_id!, record.title)}>
            {page ? `打开原件第 ${page} 页` : "打开原件"}
          </Button>
        ) : null}
        {!record.held && (record.kind === "lab" || record.kind === "vital") ? (
          <Button
            variant="quiet"
            icon="trend"
            onClick={() => navigate(`/health/${encodeURIComponent(record.code || record.title.toLowerCase())}`, { member: record.member_id, kind: record.kind })}
          >
            查看趋势
          </Button>
        ) : null}
        {status.ready && !record.held && <Button
          variant="quiet"
          icon="ask"
          onClick={() => askHaven(record.member_id, `这条${record.kind === "lab" ? "化验结果" : "记录"}「${record.title}」${record.occurred_at ? `（${longDate(record.occurred_at)}）` : ""}是什么意思？`, record.kind === "lab" ? [record.id] : [], record.kind === "lab")}
        >
          询问此事
        </Button>}
      </div>
      {record.held ? null : <RecordActions record={record} />}
    </div>
  );
}

/** Edit, move to someone else, or delete one record. */
function RecordActions({ record }: { record: HealthRecord }) {
  const { members, memberById, openQuickAdd, openPanel, toast, dataChanged } = useApp();
  const [mode, setMode] = useState<"idle" | "move" | "delete">("idle");
  const others = members.filter((m) => m.id !== record.member_id);
  const [to, setTo] = useState(others[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const whose = (id: string) => {
    const m = memberById(id);
    return m ? (m.relation?.toLowerCase() === "me" ? "your" : possessive(firstName(m.name))) : "their";
  };
  const run = async (f: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await f();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  const move = () =>
    run(async () => {
      const from = record.member_id;
      await api.updateRecord(record.id, { member_id: to });
      dataChanged();
      openPanel(null);
      toast(`已移至${whose(to)}的记录`, {
        label: "撤销",
        run: () => void api.updateRecord(record.id, { member_id: from }).then(dataChanged, () => toast("MEDIKA 无法将其移回。")),
      });
    });
  const remove = () =>
    run(async () => {
      await api.deleteRecord(record.id);
      dataChanged();
      openPanel(null);
      // Undo puts a typed-in record back as it was; an imported one comes back by importing
      // its file again, so it is not offered there.
      const again: RecordCreate | null =
        record.source === "manual"
          ? {
              member_id: record.member_id, kind: record.kind, title: record.title, summary: record.summary, occurred_at: record.occurred_at,
              ended_at: record.ended_at, status: record.status, value_num: record.value_num, value_text: record.value_text, unit: record.unit,
              ref_low: record.ref_low, ref_high: record.ref_high, ref_text: record.ref_text, detail: record.detail, provider: record.provider,
            }
          : null;
      toast(
        "Deleted",
        again ? { label: "撤销", run: () => void api.createRecord(again).then(dataChanged, () => toast("MEDIKA 无法将其恢复。")) } : undefined,
      );
    });

  return (
    <div className="record-manage">
      {mode === "idle" ? (
        <div className="record-manage-row">
          <Button size="sm" variant="quiet" icon="pencil" onClick={() => { openPanel(null); openQuickAdd({ kind: "note", record }); }}>
            编辑
          </Button>
          {others.length ? (
            <Button size="sm" variant="quiet" icon="person" onClick={() => setMode("move")}>
              移至另一位人员
            </Button>
          ) : null}
          <Button size="sm" variant="quiet" icon="trash" onClick={() => setMode("delete")}>
            删除
          </Button>
        </div>
      ) : mode === "move" ? (
        <div className="record-manage-confirm" role="group" aria-label="移动这条记录">
          <label htmlFor="move-to">移动到</label>
          <Select id="move-to" value={to} onChange={(e) => setTo(e.target.value)}>
            {others.map((m) => (
              <option key={m.id} value={m.id}>{m.name}</option>
            ))}
          </Select>
          <Button size="sm" variant="primary" busy={busy} disabled={!to} onClick={() => void move()}>移动</Button>
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => setMode("idle")}>取消</Button>
        </div>
      ) : (
        <div className="record-manage-confirm" role="group" aria-label="删除这条记录">
          <span>
            Delete this record from {whose(record.member_id)} records?
            {record.source === "manual" ? "" : "原始文件仍保留在 MEDIKA 中。"}
          </span>
          <Button size="sm" variant="danger" busy={busy} onClick={() => void remove()}>删除</Button>
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => setMode("idle")}>取消</Button>
        </div>
      )}
      {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
    </div>
  );
}

/** Mounted once in the frame: shows whatever `openPanel` was given. */
export function SidePanel() {
  const { panel, openPanel } = useApp();
  const [file, setFile] = useState<{ id: string; name: string } | null>(null);
  const rec = useResource<HealthRecord | null>(
    (s) => (panel?.kind === "record" ? api.record(panel.id, s) : Promise.resolve(null)),
    [panel?.kind, panel?.id],
  );
  const close = () => openPanel(null);
  // Back, or going anywhere else, closes the panel and its scrim (QA).
  useEffect(() => {
    if (!panel) return;
    const on = () => {
      setFile(null);
      openPanel(null);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, [panel, openPanel]);
  const title = panel?.kind === "ref" ? panel.label ?? "Reference" : rec.data ? labTitle(rec.data) : panel?.label ?? "Record";
  return (
    <>
      <Sheet open={!!panel && !file} onClose={close} title={title}>
        {panel?.kind === "ref" ? (
          <ReferenceView id={panel.id} />
        ) : rec.loading ? (
          <Loading>正在打开记录…</Loading>
        ) : rec.error ? (
          <ErrorNote message={errorWords(rec.error)} onRetry={rec.reload} />
        ) : rec.data ? (
          <RecordView record={rec.data} onOpenFile={(id, name) => setFile({ id, name })} />
        ) : null}
      </Sheet>
      {file ? <DocumentViewer fileId={file.id} name={file.name} record={rec.data ?? null} onClose={() => setFile(null)} /> : null}
    </>
  );
}

// ---------------------------------------------------------------- document viewer

/** A document's preview, or a document icon when there is none (Word, text, C-CDA…). */
export function Thumb({ fileId, size = 17, lazy }: { fileId: string; size?: number; lazy?: boolean }) {
  const [failed, setFailed] = useState(false);
  if (failed) return <Icon name="document" size={size} />;
  return (
    <img
      src={previewUrl(fileId)}
      alt=""
      loading={lazy ? "lazy" : undefined}
      onError={() => setFailed(true)}
    />
  );
}

/** "The document mentions as possible: …": names a document only calls possible (importers'
 *  detail.possible_conditions). They are not conditions, so never shown as one. */
export function possibleLine(detail: { [k: string]: unknown } | undefined): string | null {
  return documentNotes(detail).join(" ") || null;
}

/** "Changed on December 8, 2026: dose from 500 mg to 1000 mg." from detail.history (vault). */
export function historyLines(detail: { [k: string]: unknown } | undefined): string[] {
  const h = detail?.history;
  if (!Array.isArray(h)) return [];
  return h
    .map((e: { at?: string; changes?: { [f: string]: [unknown, unknown] } }) => {
      const FIELD_ZH: { [k: string]: string } = { dose: "剂量", frequency: "频次", reaction: "反应", severity: "严重程度", status: "状态" };
      const parts = Object.entries(e?.changes ?? {}).map(([f, [from, to]]) => {
        const key = f.replace(/^detail\./, "").replace(/_num$|_text$/, "");
        const name = FIELD_ZH[key] ?? key.replace(/_/g, " ");
        return `${name}从 ${from ?? "无"} 调整为 ${to ?? "无"}`;
      });
      return parts.length ? `${longDate(e.at ?? "")} 变更：${parts.join("，")}。` : "";
    })
    .filter(Boolean);
}

/** What a document says that is not the person's own condition: possible, in the family, ruled out. */
export function documentNotes(detail: { [k: string]: unknown } | undefined): string[] {
  const list = (v: unknown) => (Array.isArray(v) ? v : typeof v === "string" ? [v] : []).map((x) => String(x).trim()).filter(Boolean);
  const out: string[] = [];
  const possible = list(detail?.possible_conditions);
  const family = list(detail?.family_history);
  const ruled = list(detail?.ruled_out);
  if (possible.length) out.push(`文档中可能提到：${possible.join("、")}。`);
  if (family.length) out.push(`家人中：${family.join("、")}。`);
  if (ruled.length) out.push(`已排除：${ruled.join("、")}。`);
  return out;
}
