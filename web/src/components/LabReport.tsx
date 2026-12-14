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
  a.download = fhir ? "Haven-results.fhir.json" : "Haven-results.csv";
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
        Questions for my visit
        <textarea value={text} rows={3} autoComplete="off" spellCheck={false} onChange={e => setText(e.target.value)}
          placeholder="What should we watch for before the next test?" />
      </label>
      {saved.length > 0 && <select aria-label="Add a saved visit question" value="" onChange={e => {
        if (e.target.value) setText([...new Set([...lines(text), e.target.value])].join("\n"));
      }}>
        <option value="">Add a saved visit question…</option>
        {saved.map(q => <option value={q} key={q}>{q}</option>)}
      </select>}
      <p className="soft small">One per line, up to eight. Included on paper, in a PDF and on iPhone. CSV and FHIR contain only results.</p>
    </div>
  );
}

const lines = (s: string) => s.split(/\r?\n/).map(q => q.trim()).filter(Boolean);

function Paper({ report, questions }: { report: Report; questions: string[] }) {
  return (
    <article className="lab-print">
      <header>
        <div><span>Haven</span><span>{plural(report.readings.length, "reading")}</span></div>
        <h3>Selected lab results</h3>
        {report.name && <p>{report.name}</p>}
      </header>
      <table className="num">
        <thead><tr><th scope="col">Test</th><th scope="col">Result</th><th scope="col">Record range</th><th scope="col">Haven flag</th></tr></thead>
        <tbody>{report.readings.map((r, i) =>
          <tr key={i}>
            <th scope="row">{r.title}
              <span>{longDate(r.date) || "Date unknown"}</span>
              {r.revision && <span>{revisionLabel(r.revision)}</span>}
              {r.provider && <span>{r.provider}</span>}
              {r.loinc && <span>LOINC {r.loinc}</span>}
            </th>
            <td data-label="Result"><strong>{result(r)}</strong></td>
            <td data-label="Record range">{r.reference ?? "Not listed"}</td>
            <td data-label="Haven flag">{r.flag === "normal" ? "In range" : r.flag ? flagLabel(r.flag) : "—"}</td>
          </tr>)}
        </tbody>
      </table>
      {questions.length > 0 && <div className="paper-questions">
        <h4>Questions for my visit</h4>
        <ol>{questions.map((q, index) => <li key={index}>{q}</li>)}</ol>
      </div>}
      <p>Personal copy in the units saved with each result. Ranges come from the stored records. Haven may calculate flags. Check against the original reports before making care decisions.</p>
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
    <Dialog title="Prepare a report" width={760} open onClose={close} footer={
      <>
        <Button onClick={() => data && save(data.csv, "csv")} disabled={!data} icon="download">CSV</Button>
        <Button onClick={() => data && save(data.fhir, "fhir")} disabled={!data} icon="download">FHIR</Button>
        {supportsSource("sendVisit") && <Button icon="iphone" disabled={!data || invalid} busy={sending} onClick={transfer}>Take to iPhone</Button>}
        <Button variant="primary" disabled={!data || invalid} icon="print" onClick={() => printPage()}>Print or save PDF</Button>
      </>
    }>
      <div className="report-options" role="group" aria-label="Include in report">
        {currentIds.length < ids.length && <label><input type="checkbox" checked={earlier} onChange={e => setEarlier(e.target.checked)} /> Earlier readings</label>}
        <label><input type="checkbox" checked={name} onChange={e => setName(e.target.checked)} /> Profile name</label>
        <label><input type="checkbox" checked={provider} onChange={e => setProvider(e.target.checked)} /> Lab names</label>
        <label><input type="checkbox" checked={withQuestions} onChange={e => setWithQuestions(e.target.checked)} /> Visit questions</label>
      </div>
      {withQuestions && <QuestionPicker memberId={memberId} text={draft} setText={setDraft} />}
      {invalid && <Notice tone="discuss">Use up to 8 questions of 500 characters each. Remove tabs and hidden characters.</Notice>}
      {problem && <Notice tone="discuss">{problem}</Notice>}
      <p className="report-advice">Check the preview for identifying details. PDF, CSV and FHIR files are unencrypted.
        {supportsSource("sendVisit") && " iPhone transfers use a private code and require confirmation."}
        {!hasShell() && " Turn off browser headers and footers when printing to hide the page address."}</p>
      {error ? <Notice tone="discuss" action={<Button onClick={reload}>Try again</Button>}>{errorWords(error)}</Notice> :
        data ? <Paper report={data} questions={invalid ? [] : questions} /> : <p role="status">Preparing your preview…</p>}
      <p className="report-advice">Use CSV for a spreadsheet or FHIR R4 for a compatible health app. FHIR leaves out Haven’s flags.</p>
    </Dialog>
  );
}
