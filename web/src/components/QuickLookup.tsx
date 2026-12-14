import { useState } from "react";
import { api } from "../api/client";
import { useApp } from "../app/state";
import { errorWords, useResource } from "../lib/hooks";
import { EmergencyCard } from "./Answer";
import { Icon } from "./Icon";
import { Button, ErrorNote, Loading } from "./ui";

export function QuickLookup({ question, clear }: { question: string; clear: () => void }) {
  const { openPanel } = useApp();
  const [current, choose] = useState(0);
  const { data, error, reload } = useResource(s => api.quickLookup(question, s), [question]);
  if (error) return <ErrorNote message={errorWords(error)} onRetry={reload} />;
  if (!data) return <Loading>Looking in the local library…</Loading>;
  if (data.emergency) return <EmergencyCard e={data.emergency} />;
  const topic = data.topics[current];
  return <section className="quick-reading" aria-label="Library results">
    {data.topics.length > 1 && <div className="today-prompts" aria-label="Matching topics">
      {data.topics.map((t, i) => <button type="button" key={i} aria-pressed={i === current} onClick={() => choose(i)}>{t.title}</button>)}
    </div>}
    {!topic ? <div role="status">
      <h2>No close match</h2>
      <p>Try a short topic like “sore throat”, “back pain” or “A1c”. Quick lookup can’t assess symptoms. In an emergency, call your local emergency number now.</p>
    </div> : <div key={topic.title} className="quick-article">
      <div className="quick-credit"><Icon name="book" size={15} /> {topic.source}{topic.source === "MedlinePlus" && ", National Library of Medicine"}</div>
      <h2 aria-live="polite">{topic.title}</h2>
      <p>{topic.summary}</p>
      {Object.entries(topic.sections).map(([title, body]) => <details key={title}>
        <summary>{title}</summary><p>{body}</p>
      </details>)}
      {topic.question && <div className="quick-question"><strong>A question for your clinician</strong><p>{topic.question}</p></div>}
      {topic.reference_id && <button type="button" className="trend-link" onClick={() =>
        openPanel({ kind: "ref", id: topic.reference_id!, label: topic.title })}>
        Read the full guide <Icon name="arrowRight" size={15} />
      </button>}
    </div>}
    <footer>
      <span>General information only. For personal advice, ask a clinician.</span>
      <Button size="sm" variant="quiet" onClick={clear}>Clear lookup</Button>
    </footer>
  </section>;
}
