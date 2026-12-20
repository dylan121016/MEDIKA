import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { EnteredLab, LabEntryRequest } from "../api/types";
import { useApp } from "../app/state";
import { isLockedNow, isoDate, longDate, plural, today } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { flagLabel } from "../lib/labs";
import { navigate } from "../lib/router";
import { Button, Dialog, IconButton, Segmented, Select, TextArea, TextInput } from "./ui";

const columns = ["检测", "结果", "单位", "参考范围"];
const examples = ["铁蛋白", "24", "ng/mL", "15–150"];
type PanelRow = { id: number; cells: string[] };
type Mode = "type" | "paste";

const row = (id: number): PanelRow => ({ id, cells: columns.map(() => "") });
const quoted = (s: string) => '"' + s.trim().replaceAll('"', '""') + '"';

// Give the server the original strings. A leading zero, a "<" or a decimal
// comma can change what gets saved. Both modes use the same CSV parser.
export function panelTable(rows: PanelRow[]): string {
  const filled = rows.filter((r) => r.cells.some((v) => v.trim()));
  return [columns.join("\t"), ...filled.map((r) => r.cells.map(quoted).join("\t"))].join("\n");
}

function Entry({ initial, close }: { initial: string | null; close: () => void }) {
  const { members, dataChanged, toast } = useApp();
  const [memberId, setMemberId] = useState(initial ?? (members.length === 1 ? members[0]!.id : ""));
  const person = members.find((m) => m.id === memberId);
  const [mode, setMode] = useState<Mode>("type");
  const [date, setDate] = useState("");
  const [provider, setProvider] = useState("");
  const [paste, setPaste] = useState("");
  const [rows, setRows] = useState<PanelRow[]>([row(0)]);
  const next = useRef(1);
  const list = useId();
  const library = useResource(api.labLibrary, []);
  const [preview, setPreview] = useState<{ request: LabEntryRequest; results: EnteredLab[] }>();
  const [keep, setKeep] = useState<number[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const unavailable = !person || isLockedNow(person);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    if (preview) heading.current?.focus();
  }, [preview]);

  const changeCell = (id: number, col: number, value: string) => {
    setRows((prev) => prev.map((r) => r.id === id
      ? { ...r, cells: r.cells.map((v, j) => j === col ? value : v) } : r));
  };
  const send = async () => {
    if (busy || unavailable) return;
    setBusy(true);
    setError("");
    const ctrl = new AbortController();
    active.current = ctrl;
    try {
      if (preview) {
        const saved = await api.labEntry(memberId, { ...preview.request, keep }, ctrl.signal);
        if (ctrl.signal.aborted) return;
        const count = saved.filter((r) => !r.duplicate).length;
        close();
        dataChanged();
        toast(count ? `已为${person.name}保存${plural(count, "result")}` : "这些结果已在 MEDIKA 中。",
          { label: "核对结果", run: () => navigate("/health", { member: memberId, kind: "lab" }) });
      } else {
        const request = { table: mode === "paste" ? paste : panelTable(rows), date: date || null, provider: provider.trim() || null };
        if (request.table.length > 65536) return setError("请粘贴一个较小的表格，或将电子表格作为文件添加。");
        const results = await api.labEntry(memberId, request, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setKeep(results.flatMap((r, i) => r.duplicate || r.note ? [] : [i]));
        setPreview({ request, results });
      }
    } catch (e) {
      if (!ctrl.signal.aborted) setError(errorWords(toApiError(e)));
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  };

  const empty = mode === "paste" ? !paste.trim() : !rows.some((r) => r.cells.some((v) => v.trim()));
  return (
    <Dialog open width={830} title={preview ? "核对你的结果" : "录入化验结果"} onClose={() => { if (!busy) close(); }}
      footer={<div className="entry-footer">
        {error && <p className="field-hint field-hint-error" role="alert">{error}</p>}
        <div>
          <Button variant="quiet" disabled={busy} onClick={() => {
            if (!preview) close();
            else {
              setError("");
              setPreview(undefined);
            }
          }}>{preview ? "返回编辑" : "取消"}</Button>
          <Button variant="primary" busy={busy} onClick={send} disabled={unavailable || (preview ? !keep.length : empty)}>
            {preview ? keep.length ? `保存${plural(keep.length, "result")}` : "选择结果" : "核对结果"}
          </Button>
        </div>
      </div>}>
      {preview ? <section className="entry-review">
        <h3 tabIndex={-1} ref={heading}>For {person?.name}</h3>
        <p className="soft">将每一行与原件核对。只有勾选的读数会被保存。</p>
        {preview.results.map((r, i) => (
          <label className="entry-check" key={i}>
            <input type="checkbox" checked={keep.includes(i)} disabled={busy || r.duplicate}
              aria-label={`Keep ${r.title}, row ${i + 1}`} onChange={(e) => {
                const selected = e.target.checked;
                setKeep((prev) => selected ? [...prev, i] : prev.filter((v) => v !== i));
              }} />
            <span>
              <strong>{r.title}</strong>
              {r.display_name !== r.title && <span>Shown as {r.display_name}</span>}
              <span>{[r.date ? longDate(r.date) : "日期未知", r.provider, r.loinc && "LOINC " + r.loinc].filter(Boolean).join(" · ")}</span>
              {r.duplicate ? <span className="entry-note">找到匹配条目。此行将被跳过。</span>
                : r.note && <span className="entry-note">{r.note}</span>}
            </span>
            <span className="num"><strong>{r.value} {r.unit}</strong>
              {r.reference && <span>Report range {r.reference}</span>}
              {r.flag && <span>Report flag · {flagLabel(r.flag)}</span>}
            </span>
          </label>
        ))}
      </section> : <fieldset className="lab-entry" disabled={busy}>
        <div className="entry-mode">
          <Segmented label="录入人" value={mode} options={[{ value: "type", label: "输入结果" }, { value: "paste", label: "粘贴表格" }]}
            onChange={(v) => { setMode(v); setError(""); }} />
          <span className="soft small">确认之前不会保存任何内容。</span>
        </div>
        <div className="entry-meta">
          <label><span>对象：</span>
            <Select value={memberId} onChange={(e) => setMemberId(e.target.value)}>
              <option value="">选择一个人</option>
              {members.map((m) => <option key={m.id} value={m.id} disabled={isLockedNow(m)}>
                {m.name}{isLockedNow(m) ? " (locked)" : ""}
              </option>)}
            </Select>
          </label>
          <label><span>检验日期</span>
            <TextInput type="date" value={date} max={isoDate(today())} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label><span>实验室或医疗机构</span>
            <TextInput autoComplete="off" value={provider} maxLength={150} onChange={(e) => setProvider(e.target.value)} placeholder="可选" />
          </label>
        </div>
        {mode === "type" ? <>
          <p className="soft small">Copy the units and ranges as printed. Keep signs like &lt; or &gt;. Leave missing fields blank.</p>
          <datalist id={list}>{library.data?.map((t) => <option key={t.key} value={t.title} />)}</datalist>
          <div className="entry-rows">
            {rows.map(({ cells, id }, i) => <div key={id} className="entry-row">
              {cells.map((value, j) => (
                <label key={j}><span>{columns[j]}</span>
                  <TextInput autoComplete="off" autoCapitalize="off" spellCheck={false} placeholder={i ? undefined : examples[j]}
                    aria-label={`${columns[j]}, row ${i + 1}`} value={value} list={j === 0 ? list : undefined}
                    data-autofocus={i === 0 && j === 0 || undefined}
                    onChange={(e) => changeCell(id, j, e.target.value)} />
                </label>
              ))}
              {rows.length > 1 && <IconButton icon="close" label={`移除 row ${i + 1}`} onClick={() => setRows(rows.filter((r) => r.id !== id))} />}
            </div>)}
          </div>
          {rows.length < 100 && <Button size="sm" variant="quiet" icon="plus" onClick={() => {
            setRows([...rows, row(next.current++)]);
          }}>添加另一项检验</Button>}
        </> : <>
          <label className="entry-paste">
            <span>带列名的表格</span>
            <TextArea value={paste} rows={6} spellCheck={false} autoComplete="off" autoCapitalize="off"
              onChange={(e) => setPaste(e.target.value)} placeholder={"Test\tResult\tUnit\tRange\nFerritin\t24\tng/mL\t15–150"} />
          </label>
          <p className="soft small">Paste up to 100 rows with Test and Result. You can also include Unit, Range, Date (YYYY-MM-DD), Flag, LOINC and Lab. If a column has the date or lab, leave that field above blank.</p>
          <p className="soft small">使用制表符、逗号或分号分隔。请勿包含患者身份信息。MEDIKA 只保留您选择的结果。</p>
        </>}
      </fieldset>}
    </Dialog>
  );
}

export function LabEntry({ memberId, label = "录入结果" }: { memberId: string | null; label?: string }) {
  const [open, setOpen] = useState(false);
  const { status } = useApp();
  if (status.sample) return null;
  return <>
    <Button icon="pencil" onClick={() => setOpen(true)}>{label}</Button>
    {open && <Entry initial={memberId} close={() => setOpen(false)} />}
  </>;
}
