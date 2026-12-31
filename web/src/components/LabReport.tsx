import { useState } from "react";
import { api } from "../api/client";
import { useApp } from "../app/state";
import type { LabReport as Report, ReportReading } from "../api/types";
import { plural, longDate, unitGap } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { flagLabel, revisionLabel } from "../lib/labs";
import { hasShell, printPage, sendVisit, supportsSource } from "../lib/shell";
import { Button, Dialog, Notice } from "./ui";

function save(data: string, format: "fhir" | "csv") {
  const fhir = format === "fhir";
  const blob = new Blob([data], { type: fhir ? "application/fhir+json" : "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fhir ? "MEDIKA-results.fhir.json" : "MEDIKA-results.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

function result(r: ReportReading) {
  return r.unit && !r.value.toLowerCase().endsWith(r.unit.toLowerCase())
    ? r.value + unitGap(r.unit) + r.unit
    : r.value;
}

function QuestionPicker({ memberId, text, setText }: { memberId: string; text: string; setText: (value: string) => void }) {
  const visits = useResource(() => api.visits(memberId), [memberId]);
  const saved = [...new Set((visits.data ?? []).filter(v => v.member_id === memberId)
    .flatMap(v => v.questions ?? []).map(q => q.replace(/\s+/g, " ").trim()).filter(Boolean))];
  return (
    <div className="report-questions">
      <label>
        就诊时要问的问题
        <textarea value={text} rows={3} autoComplete="off" spellCheck={false} onChange={e => setText(e.target.value)}
          placeholder="在下一次检查前，我们应该留意什么？" />
      </label>
      {saved.length > 0 && <select aria-label="添加已保存的就诊问题" value="" onChange={e => {
        if (e.target.value) setText([...new Set([...lines(text), e.target.value])].join("\n"));
      }}>
        <option value="">添加已保存的就诊问题…</option>
        {saved.map(q => <option value={q} key={q}>{q}</option>)}
      </select>}
      <p className="soft small">每行一项，最多八项。纸质报告、PDF 和 iPhone 上都会包含这些信息。CSV 和 FHIR 只包含结果。</p>
    </div>
  );
}

const lines = (s: string) => s.split(/\r?\n/).map(q => q.trim()).filter(Boolean);

function Paper({ report, questions }: { report: Report; questions: string[] }) {
  return (
    <article className="lab-print">
      <header>
        <div><span>MEDIKA</span><span>{plural(report.readings.length, "reading")}</span></div>
        <h3>已选中的化验结果</h3>
        {report.name && <p>{report.name}</p>}
      </header>
      <table className="num">
        <thead><tr><th scope="col">检测</th><th scope="col">结果</th><th scope="col">记录范围</th><th scope="col">MEDIKA 标记</th></tr></thead>
        <tbody>{report.readings.map((r, i) =>
          <tr key={i}>
            <th scope="row">{r.title}
              <span>{longDate(r.date) || "日期未知"}</span>
              {r.revision && <span>{revisionLabel(r.revision)}</span>}
              {r.provider && <span>{r.provider}</span>}
              {r.loinc && <span>LOINC {r.loinc}</span>}
            </th>
            <td data-label="结果"><strong>{result(r)}</strong></td>
            <td data-label="记录范围">{r.reference ?? "未列出"}</td>
            <td data-label="MEDIKA 标记">{r.flag === "normal" ? "在范围内" : r.flag ? flagLabel(r.flag) : "—"}</td>
          </tr>)}
        </tbody>
      </table>
      {questions.length > 0 && <div className="paper-questions">
        <h4>就诊时要问的问题</h4>
        <ol>{questions.map((q, index) => <li key={index}>{q}</li>)}</ol>
      </div>}
      <p>个人副本采用各项结果保存时的单位。参考范围来自已存储的记录。MEDIKA 可能会计算异常标记。在做医疗决策前，请与原报告核对。</p>
    </article>
  );
}

export function LabReport({ memberId, ids, currentIds, close }: {
  memberId: string;
  ids: string[];
  currentIds: string[];
  close: () => void;
}) {
  const [name, setName] = useState(false);
  const [provider, setProvider] = useState(false);
  const [earlier, setEarlier] = useState(true);
  const selected = earlier ? ids : currentIds;
  const { toast } = useApp();
  const [withQuestions, setWithQuestions] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState("");
  const questions = withQuestions ? lines(draft) : [];
  const invalid = questions.length > 8 || questions.some(q => q.length > 500 || /[\p{Cc}\p{Cf}]/u.test(q));
  const transfer = async () => {
    if (!data || invalid || sending) return;
    setProblem("");
    setSending(true);
    try {
      const result = await sendVisit({ member_id: memberId, record_ids: selected, include_name: name, include_provider: provider, questions });
      if (result.error) setProblem(result.error);
      if (result.message) toast(result.message);
    } finally {
      setSending(false);
    }
  };
  const { data, error, reload } = useResource(
    signal => api.labReport(memberId, { record_ids: selected, include_name: name, include_provider: provider }, signal),
    [memberId, selected.join(","), name, provider],
  );
  return (
    <Dialog title="准备报告" width={760} open onClose={close} footer={
      <>
        <Button onClick={() => data && save(data.csv, "csv")} disabled={!data} icon="download">CSV</Button>
        <Button onClick={() => data && save(data.fhir, "fhir")} disabled={!data} icon="download">FHIR</Button>
        {supportsSource("sendVisit") && <Button icon="iphone" disabled={!data || invalid} busy={sending} onClick={transfer}>传输到 iPhone</Button>}
        <Button variant="primary" disabled={!data || invalid} icon="print" onClick={() => printPage()}>打印或保存 PDF</Button>
      </>
    }>
      <div className="report-options" role="group" aria-label="加入报告">
        {currentIds.length < ids.length && <label><input type="checkbox" checked={earlier} onChange={e => setEarlier(e.target.checked)} /> 更早的读数</label>}
        <label><input type="checkbox" checked={name} onChange={e => setName(e.target.checked)} /> 档案名称</label>
        <label><input type="checkbox" checked={provider} onChange={e => setProvider(e.target.checked)} /> 检验名称</label>
        <label><input type="checkbox" checked={withQuestions} onChange={e => setWithQuestions(e.target.checked)} /> 就诊问题</label>
      </div>
      {withQuestions && <QuestionPicker memberId={memberId} text={draft} setText={setDraft} />}
      {invalid && <Notice tone="discuss">最多使用 8 个问题，每个不超过 500 字符。请移除制表符和隐藏字符。</Notice>}
      {problem && <Notice tone="discuss">{problem}</Notice>}
      <p className="report-advice">Check the preview for identifying details. PDF, CSV and FHIR files are unencrypted.
        {supportsSource("sendVisit") && "iPhone 传输使用私人代码，并且需要确认。"}
        {!hasShell() && "打印时关闭浏览器的页眉和页脚，以隐藏页面地址。"}</p>
      {error ? <Notice tone="discuss" action={<Button onClick={reload}>重试</Button>}>{errorWords(error)}</Notice> :
        data ? <Paper report={data} questions={invalid ? [] : questions} /> : <p role="status">正在准备预览…</p>}
      <p className="report-advice">要导入电子表格请使用 CSV，要导入兼容的健康 App 请使用 FHIR R4。FHIR 不会包含 MEDIKA 的标记。</p>
    </Dialog>
  );
}
