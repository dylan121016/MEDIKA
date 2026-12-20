import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { LabSeries, LabTopic } from "../api/types";
import { useApp } from "../app/state";
import { plural } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { href } from "../lib/router";
import { Icon } from "./Icon";
import { Button, Dialog, ErrorNote, Loading, TextInput } from "./ui";

type Props = {
  memberId: string | null;
  labs: LabSeries[];
  label?: string;
};

const norm = (s: string) => s.toLowerCase().replace(/[^\p{L}\d]+/gu, " ").trim();

// Prefer exact test names and codes. Everyday terms like "iron" can also
// match a description. The query never leaves this component.
export function findTopics(topics: LabTopic[], query: string) {
  const q = norm(query);
  if (!q) return topics;
  const words = q.split(" ");
  return topics.flatMap((topic) => {
    const primary = [topic.key, topic.title, ...topic.codes].map(norm);
    const aliases = topic.aliases.map(norm);
    const all = [...primary, ...aliases].join(" ");
    const text = all + " " + norm(topic.what);
    if (!words.every((word) => text.includes(word))) return [];
    const rank = primary.includes(q) ? 0 : aliases.includes(q) ? 1 :
      primary.some((name) => name.startsWith(q)) ? 2 : all.includes(q) ? 3 : 4;
    return [{ topic, rank }];
  }).sort((a, b) => a.rank - b.rank).map(({ topic }) => topic);
}

function Library({ memberId, labs, close }: Props & { close: () => void }) {
  const { openPanel } = useApp();
  const res = useResource(api.labLibrary, []);
  const [q, setQ] = useState("");
  const [mine, setMine] = useState(false);
  const byKey = useMemo(() => {
    const map = new Map<string, LabSeries[]>();
    for (const lab of labs) {
      if (!lab.what) continue;
      const key = lab.key.split("--")[0]!;
      map.set(key, [...(map.get(key) ?? []), lab]);
    }
    return map;
  }, [labs]);
  const rows = useMemo(() => findTopics((res.data ?? []).filter((t) => !mine || byKey.has(t.key)), q),
    [res.data, mine, byKey, q]);
  return (
    <Dialog open onClose={close} title="检验项目库" width={685}
      description="在本机搜索。你的报告中有该检验的参考范围。">
      <div className="library">
        <div className="search">
          <Icon name="search" size={17} />
          <TextInput type="search" value={q} onChange={(e) => setQ(e.target.value)} data-autofocus
            aria-label="按名称、主题或LOINC编码查找检验项目" autoComplete="off" spellCheck={false}
            placeholder="试试查铁、A1c 或 4548-4" />
        </div>
        <div className="library-tools">
          <span role="status" className="small soft">{res.data ? plural(rows.length, "test") : ""}</span>
          {(byKey.size > 0 || mine) && <label className="check-row"><input type="checkbox" checked={mine}
            onChange={(e) => setMine(e.target.checked)} />仅显示此档案中的检验</label>}
        </div>
        {res.error ? <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
          : res.loading ? <Loading>正在打开资料库…</Loading>
          : <div className="library-list" role="region" aria-label="检验定义" tabIndex={0} key={q + mine}>
            {rows.length === 0 && <div className="library-empty">
              <h3>没有匹配的检验</h3>
              <p>尝试更短的名称，或核对报告上的拼写。</p>
              <Button size="sm" onClick={() => { setQ(""); setMine(false); }}>查看所有检验</Button>
            </div>}
            {rows.map(({ key, title, what, codes, guide }) => (
              <article key={key} className="library-entry">
                <div>
                  <h3>{title}</h3>
                  {codes.length > 0 && <span className="small soft num">LOINC {codes.join(", ")}</span>}
                </div>
                <p>{what}</p>
                {guide && <p className="soft">{guide.insight}</p>}
                <div>
                  {guide && <button type="button" className="trend-link" onClick={() => {
                    close();
                    openPanel({ kind: "ref", id: guide.reference_id, label: guide.title });
                  }}><Icon name="book" size={16} />{guide.title}</button>}
                  {memberId && byKey.get(key)?.map((s) =>
                    <a className="trend-link" key={s.key}
                      href={href(`/health/${encodeURIComponent(s.key)}`, { member: memberId })} onClick={close}>
                      See results{byKey.get(key)!.length > 1 && s.unit ? " in " + s.unit : ""} <Icon name="chevronRight" size={14} />
                    </a>)}
                </div>
              </article>
            ))}
          </div>}
      </div>
    </Dialog>
  );
}

export function LabLibrary(props: Props) {
  const [open, setOpen] = useState(false);
  return <>
    <Button icon="book" onClick={() => setOpen(true)}>{props.label ?? "检测库"}</Button>
    {open && <Library {...props} close={() => setOpen(false)} />}
  </>;
}
