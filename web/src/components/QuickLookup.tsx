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
  if (!data) return <Loading>正在查找本地资料库…</Loading>;
  if (data.emergency) return <EmergencyCard e={data.emergency} />;
  const topic = data.topics[current];
  return <section className="quick-reading" aria-label="资料库结果">
    {data.topics.length > 1 && <div className="today-prompts" aria-label="匹配的主题">
      {data.topics.map((t, i) => <button type="button" key={i} aria-pressed={i === current} onClick={() => choose(i)}>{t.title}</button>)}
    </div>}
    {!topic ? <div role="status">
      <h2>没有相近的匹配项</h2>
      <p>试试简短的主题，比如“嗓子痛”、“背痛”或“A1c”。快速查询无法评估症状。如遇紧急情况，请立即拨打当地急救电话。</p>
    </div> : <div key={topic.title} className="quick-article">
      <div className="quick-credit"><Icon name="book" size={15} /> {topic.source}{topic.source === "MedlinePlus" && "，美国国家医学图书馆"}</div>
      <h2 aria-live="polite">{topic.title}</h2>
      <p>{topic.summary}</p>
      {Object.entries(topic.sections).map(([title, body]) => <details key={title}>
        <summary>{title}</summary><p>{body}</p>
      </details>)}
      {topic.question && <div className="quick-question"><strong>给你的医生的问题</strong><p>{topic.question}</p></div>}
      {topic.reference_id && <button type="button" className="trend-link" onClick={() =>
        openPanel({ kind: "ref", id: topic.reference_id!, label: topic.title })}>
        阅读完整指南 <Icon name="arrowRight" size={15} />
      </button>}
    </div>}
    <footer>
      <span>仅提供一般性信息。如需个人建议，请咨询临床医生。</span>
      <Button size="sm" variant="quiet" onClick={clear}>清除查找</Button>
    </footer>
  </section>;
}
