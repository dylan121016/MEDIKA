import { useState } from "react";
import { api } from "../api/client";
import type { Visit } from "../api/types";
import { useApp } from "../app/state";
import { isoDate, isLockedNow, shortDate, today } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { navigate } from "../lib/router";
import { Button, ErrorNote, Notice } from "./ui";

export type QuestionDraft = { questions: string[]; selected: string | null };

// Lab review and chat use the same confirmation step. For an older answer
// without a known subject, require a choice before listing any visits.
export function VisitQuestions({ initial, memberId, close, newTitle, draft, onEdit }: {
  draft?: QuestionDraft; onEdit?: (draft: QuestionDraft) => void;
  initial: string[]; memberId: string | null; close: (saved: boolean) => void; newTitle: string;
}) {
  const { members, toast } = useApp();
  const [questions, setQuestions] = useState(draft?.questions ?? initial);
  const [who, setWho] = useState(memberId ?? "");
  const [selected, setSelected] = useState<string | null>(draft?.selected ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const available = members.filter((m) => !isLockedNow(m));
  const person = available.find((m) => m.id === who);
  const visits = useResource<Visit[]>(() => person ? api.visits(person.id) : Promise.resolve([]), [person?.id]);
  const candidates = (visits.data ?? []).filter((v) => v.member_id === person?.id && (!v.visit_date || v.visit_date >= isoDate(today())))
    .sort((a, b) => (a.visit_date || "9999").localeCompare(b.visit_date || "9999"));
  const id = selected ?? candidates[0]?.id ?? "";
  const missingVisit = !!id && !candidates.some(v => v.id === id);
  const clean = [...new Set(questions.map((q) => q.trim()).filter(Boolean))];

  async function save() {
    if (busy || !person || !clean.length || missingVisit) return;
    setBusy(true);
    try {
      const v = id ? await api.updateVisit(id, { add_questions: clean }) :
        await api.createVisit({ member_id: person.id, title: newTitle, questions: clean });
      toast(`${clean.length === 1 ? "Question" : "Questions"} saved for ${v.title}`, {
        label: "Open visit", run: () => navigate(`/visits/${v.id}`),
      });
      close(true);
    } catch (e) {
      setError(errorWords(toApiError(e)));
      setBusy(false);
    }
  }

  return (
    <div className="visit-question">
      {memberId ? person ? <strong>{person.name}</strong> : <Notice>Open this profile in Family first.</Notice> : (
        <label>Who is this visit for?
          <select value={who} onChange={(e) => { setWho(e.target.value); setSelected(null); }} disabled={busy}>
            <option value="">Choose a profile</option>
            {available.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
      )}
      {questions.map((text, i) => (
        <label key={i}>{questions.length === 1 ? "Question for your clinician" : `Question ${i + 1}`}
          <textarea rows={questions.length === 1 ? 3 : 2} value={text} disabled={busy} onChange={(e) => {
            const next = [...questions];
            next[i] = e.target.value;
            setQuestions(next);
            onEdit?.({ questions: next, selected: visits.loading ? selected : id });
          }} />
        </label>
      ))}
      {visits.error ? <ErrorNote message={errorWords(visits.error)} onRetry={visits.reload} /> : person ? (
        <label>Visit
          <select aria-label="Choose visit" value={id} onChange={e => {
            setSelected(e.target.value);
            onEdit?.({ questions, selected: e.target.value });
          }} disabled={visits.loading || busy}>
            {missingVisit && <option value={id} disabled>
              {visits.loading ? "Loading visit…" : "Choose another visit"}
            </option>}
            {candidates.map((v) => <option key={v.id} value={v.id}>{v.title}{v.visit_date ? ", " + shortDate(v.visit_date) : ""}</option>)}
            <option value="">Create “{newTitle}” without a date</option>
          </select>
        </label>
      ) : null}
      {error && <Notice>{error}</Notice>}
      <div className="reading-actions">
        <Button size="sm" variant="primary" onClick={save} disabled={!person || visits.loading || !!visits.error || !clean.length || missingVisit} busy={busy}>
          {id ? clean.length === 1 ? "Save question" : "Save questions" : "Create visit and save"}
        </Button>
        <Button size="sm" variant="quiet" onClick={() => close(false)} disabled={busy}>Cancel</Button>
      </div>
    </div>
  );
}
